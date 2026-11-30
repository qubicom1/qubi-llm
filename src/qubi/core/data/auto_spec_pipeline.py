"""3GPP 공식 TS/TR 문서 자동 수집 → BGE-M3 임베딩 → Milvus 적재 파이프라인.

기존 DataPipeline (수동 run_incremental)을 감싸서 다음을 추가:
  - **중복 방지**: crawler 매니페스트(sha256) + Milvus upsert(id)
  - **변경분 감지**: 매니페스트에 없는 파일만 인덱싱 대상으로 판별
  - **신규 문서 로그**: `logs/new_specs.log` (JSONL) — 추가된 spec/파일/청크 수
  - **Milvus 파일락 안전**: FastAPI가 :8888에서 열려있으면 스킵하고 다음 사이클에 재시도

기존 RAG 파이프라인(`qubi_3gpp_docs` 컬렉션, BGE-M3 1024-dim)에 그대로 upsert되므로
RAG 검색은 코드 변경 없이 최신 인덱스를 바로 반영한다.
"""

from __future__ import annotations

import json
import logging
import socket
import time
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

logger = logging.getLogger("qubi.auto_spec")

PROJECT_ROOT = Path(__file__).resolve().parents[4]
NEW_SPECS_LOG = PROJECT_ROOT / "logs" / "new_specs.log"
RESULT_DIR = PROJECT_ROOT / "logs" / "update_results"


@dataclass
class PipelineRunResult:
    """한 사이클 실행 결과."""
    started_at: str
    finished_at: str
    elapsed_seconds: float
    status: str                       # "ok" | "skipped" | "failed"
    discovered_new: list[str] = field(default_factory=list)   # 신규 파일(매니페스트 기준)
    crawled_count: int = 0
    parsed_count: int = 0
    chunks_created: int = 0
    vectors_indexed: int = 0
    errors: list[str] = field(default_factory=list)
    skip_reason: str | None = None


class AutoSpecPipeline:
    """자동 3GPP 문서 수집·적재 파이프라인 (스케줄러에서 호출)."""

    def __init__(
        self,
        *,
        data_dir: str | None = None,
        milvus_db_path: str | None = None,
        collection_name: str = "qubi_3gpp_docs",
        embedding_model: str = "BAAI/bge-m3",
        embedding_device: str = "cuda",
        include_ietf: bool = False,
        include_itu_r: bool = False,
        include_oran: bool = False,
        include_arxiv: bool = False,
        include_news: bool = False,
        include_vendor_blogs: bool = False,
        skip_if_api_running: bool = True,
    ) -> None:
        self._data_dir = data_dir or str(PROJECT_ROOT / "data" / "raw")
        self._milvus_path = milvus_db_path or str(PROJECT_ROOT / "data" / "milvus_qubi.db")
        self._collection = collection_name
        self._embedding_model = embedding_model
        self._embedding_device = embedding_device
        self._include = {
            "3gpp": True,  # 고정 — 이 파이프라인은 3GPP 전용
            "ietf": include_ietf,
            "itu_r": include_itu_r,
            "oran": include_oran,
            "arxiv": include_arxiv,
            "news": include_news,
            "vendor_blogs": include_vendor_blogs,
        }
        self._skip_if_api_running = skip_if_api_running
        self._last_run: PipelineRunResult | None = None

    # ------------------------------------------------------------------
    # 주 진입점
    # ------------------------------------------------------------------
    def run(self) -> PipelineRunResult:
        """한 사이클 실행 — 스케줄러가 cron에 묶어 호출."""
        started = datetime.now()
        t0 = time.time()
        result = PipelineRunResult(
            started_at=started.isoformat(),
            finished_at="",
            elapsed_seconds=0.0,
            status="ok",
        )

        # 0) Milvus 파일락 안전장치 — FastAPI가 포트 8888 점유 시 skip
        if self._skip_if_api_running and self._is_api_running():
            result.status = "skipped"
            result.skip_reason = "FastAPI running on :8888 (Milvus file lock)"
            self._finalize(result, t0)
            self._last_run = result
            logger.warning("[auto_spec] SKIPPED — %s", result.skip_reason)
            return result

        # 1) 매니페스트 스냅샷 (이번 run으로 새로 추가된 항목 식별용)
        before_keys = self._current_manifest_keys()

        # 2) DataPipeline.run_incremental() 위임 (3GPP만, 나머지는 사용자 구성에 따라)
        try:
            from qubi.core.data.pipeline import DataPipeline
            dp = DataPipeline(config={
                "data_dir":          self._data_dir,
                "milvus_db_path":    self._milvus_path,
                "collection_name":   self._collection,
                "embedding_model":   self._embedding_model,
                "embedding_device":  self._embedding_device,
            })
            pr = dp.run_incremental(
                include_3gpp=True,
                include_ietf=self._include["ietf"],
                include_itu_r=self._include["itu_r"],
                include_oran=self._include["oran"],
                include_arxiv=self._include["arxiv"],
                include_news=self._include["news"],
                include_vendor_blogs=self._include["vendor_blogs"],
            )
            result.crawled_count = pr.documents_crawled
            result.parsed_count = pr.documents_parsed
            result.chunks_created = pr.chunks_created
            result.vectors_indexed = pr.vectors_indexed
            result.errors = list(pr.errors)[:50]
            if pr.status.value != "completed":
                result.status = "failed"
        except Exception as e:
            logger.exception("[auto_spec] pipeline failed")
            result.status = "failed"
            result.errors.append(f"pipeline: {e}")

        # 3) 매니페스트 diff → 신규 파일 로그
        after_keys = self._current_manifest_keys()
        new_keys = sorted(after_keys - before_keys)
        result.discovered_new = new_keys

        if new_keys:
            self._log_new_documents(new_keys, result)
            logger.info("[auto_spec] Added %d new documents (vectors=%d, chunks=%d)",
                        len(new_keys), result.vectors_indexed, result.chunks_created)
        else:
            logger.info("[auto_spec] No new documents (status=%s)", result.status)

        # 4) run 요약 저장
        self._finalize(result, t0)
        self._last_run = result
        return result

    # ------------------------------------------------------------------
    # 상태 조회 (admin endpoint에서 사용)
    # ------------------------------------------------------------------
    def last_run_summary(self) -> dict | None:
        if not self._last_run:
            return None
        r = self._last_run
        return {
            "started_at":      r.started_at,
            "finished_at":     r.finished_at,
            "elapsed_seconds": r.elapsed_seconds,
            "status":          r.status,
            "skip_reason":     r.skip_reason,
            "new_docs":        len(r.discovered_new),
            "new_doc_keys":    r.discovered_new[:20],
            "crawled":         r.crawled_count,
            "parsed":          r.parsed_count,
            "chunks":          r.chunks_created,
            "indexed":         r.vectors_indexed,
            "errors":          r.errors[:10],
        }

    # ------------------------------------------------------------------
    # 내부 헬퍼
    # ------------------------------------------------------------------
    def _is_api_running(self, host: str = "127.0.0.1", port: int = 8888) -> bool:
        try:
            s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            s.settimeout(0.4)
            s.connect((host, port))
            s.close()
            return True
        except Exception:
            return False

    def _current_manifest_keys(self) -> set[str]:
        """크롤러 매니페스트에서 현재 등록된 모든 key set 반환."""
        path = Path(self._data_dir) / ".crawl_manifest.json"
        if not path.exists():
            return set()
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            return set((data.get("files") or {}).keys())
        except Exception as e:
            logger.warning("manifest read failed: %s", e)
            return set()

    def _log_new_documents(self, new_keys: list[str], result: PipelineRunResult) -> None:
        """logs/new_specs.log 에 JSON 라인으로 추가."""
        NEW_SPECS_LOG.parent.mkdir(parents=True, exist_ok=True)
        with NEW_SPECS_LOG.open("a", encoding="utf-8") as f:
            for key in new_keys:
                f.write(json.dumps({
                    "ts":       time.time(),
                    "run_id":   result.started_at,
                    "doc_key":  key,
                    "vectors_total": result.vectors_indexed,
                }, ensure_ascii=False) + "\n")

    def _finalize(self, result: PipelineRunResult, t0: float) -> None:
        result.elapsed_seconds = round(time.time() - t0, 2)
        result.finished_at = datetime.now().isoformat()
        RESULT_DIR.mkdir(parents=True, exist_ok=True)
        out = RESULT_DIR / f"auto_spec_{datetime.now().strftime('%Y%m%d_%H%M%S')}.json"
        out.write_text(
            json.dumps({
                "started_at":     result.started_at,
                "finished_at":    result.finished_at,
                "elapsed":        result.elapsed_seconds,
                "status":         result.status,
                "skip_reason":    result.skip_reason,
                "new_docs":       len(result.discovered_new),
                "new_doc_keys":   result.discovered_new[:100],
                "crawled":        result.crawled_count,
                "parsed":         result.parsed_count,
                "chunks":         result.chunks_created,
                "vectors":        result.vectors_indexed,
                "errors":         result.errors[:30],
            }, ensure_ascii=False, indent=2, default=str),
            encoding="utf-8",
        )


# 싱글턴 (스케줄러 / admin API 에서 공유)
auto_spec_pipeline = AutoSpecPipeline()
