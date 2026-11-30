"""저신뢰 갭을 채우기 위한 자동 크롤 + 인덱싱.

daily cron에서 호출되어:
  1. gap_analyzer로 missing_specs 산출 + 이전 실패 spec 합류
  2. DocumentCrawler로 해당 spec 크롤
  3. 파서+청커+임베더로 Milvus에 upsert
  4. 성공/실패 spec을 `data/enricher_state.json` 에 기록 (재시도 추적)
"""

from __future__ import annotations

import asyncio
import json
import logging
import time
from pathlib import Path

from .gap_analyzer import analyze

logger = logging.getLogger("qubi.auto_enricher")

PROJECT_ROOT = Path(__file__).resolve().parents[4]
STATE_PATH = PROJECT_ROOT / "data" / "enricher_state.json"


def _load_state() -> dict:
    if not STATE_PATH.exists():
        return {"last_run_ts": 0.0, "failed_specs": [],
                "success_history": [], "forced_queries": []}
    try:
        s = json.loads(STATE_PATH.read_text(encoding="utf-8"))
    except Exception:
        s = {}
    s.setdefault("last_run_ts", 0.0)
    s.setdefault("failed_specs", [])
    s.setdefault("success_history", [])
    s.setdefault("forced_queries", [])
    return s


def _save_state(state: dict) -> None:
    STATE_PATH.parent.mkdir(parents=True, exist_ok=True)
    STATE_PATH.write_text(
        json.dumps(state, ensure_ascii=False, indent=2, default=str),
        encoding="utf-8",
    )


def enrich(max_specs: int = 10) -> dict:
    """한 번의 enrichment 사이클 실행.

    스펙 선정 우선순위:
      1. 이전 실패 spec (enricher_state.json) — 재시도 우선
      2. 현재 갭 분석에서 나온 missing_specs (빈도 순)

    완료 후 state 갱신 — 이번에 성공한 spec은 failed_specs에서 제거,
    새로 실패한 spec은 추가.
    """
    state = _load_state()
    prev_failed = [s for s in state.get("failed_specs", []) if _is_3gpp_number(s)]

    # L7 강제 쿼리 — 부정 피드백에서 추출한 spec 을 최우선으로 처리
    forced_specs: list[str] = []
    forced_consumed_ids: list[int] = []
    for idx, fq in enumerate(state.get("forced_queries", [])):
        if fq.get("consumed"):
            continue
        for s in fq.get("specs_extracted", []):
            if _is_3gpp_number(s) and s not in forced_specs:
                forced_specs.append(s)
        forced_consumed_ids.append(idx)

    gaps = analyze()
    missing_fresh = [s for s in gaps["missing_specs"] if _is_3gpp_number(s)]
    # 강제 spec 최우선 + 재시도분 + 새로운 갭 (중복 제거)
    seen: set[str] = set()
    prioritized: list[str] = []
    for s in forced_specs + prev_failed + missing_fresh:
        if s not in seen:
            prioritized.append(s)
            seen.add(s)
    missing = prioritized[:max_specs]

    result = {
        "analyzed_gaps": gaps,
        "retry_specs": prev_failed[:max_specs],
        "forced_specs": forced_specs,
        "crawled_specs": [],
        "indexed_chunks": 0,
        "elapsed_seconds": 0.0,
        "errors": [],
    }
    if not missing:
        logger.info("No missing specs to crawl; skipping enrichment")
        state["last_run_ts"] = time.time()
        _save_state(state)
        return result

    t0 = time.time()
    logger.info("Auto enrichment: target specs = %s (retry=%d, fresh=%d)",
                missing, len(prev_failed), len(missing_fresh))

    # 1) 크롤링
    try:
        crawled = _crawl_specs(missing)
        result["crawled_specs"] = [s for s, rs in crawled if rs]
    except Exception as e:
        logger.exception("Crawl failed")
        result["errors"].append(f"crawl: {e}")
        # 전면 크롤 실패 — 전 스펙을 failed_specs 로 유지
        state["failed_specs"] = missing
        state["last_run_ts"] = time.time()
        _save_state(state)
        return result

    # 2) 인덱싱
    try:
        indexed = _index_crawled(crawled)
        result["indexed_chunks"] = indexed
    except Exception as e:
        logger.exception("Index failed")
        result["errors"].append(f"index: {e}")
        # 인덱싱 실패 — 크롤은 됐으니 파일은 있음. 다음 run에 재인덱싱.
        state["failed_specs"] = missing
        state["last_run_ts"] = time.time()
        _save_state(state)
        return result

    # 3) state 갱신 — 이번 run에서 크롤링 성공한 spec 은 failed_specs 에서 제거
    succeeded = set(result["crawled_specs"])
    new_failed = [s for s in missing if s not in succeeded]
    state["failed_specs"] = new_failed
    state.setdefault("success_history", []).append({
        "ts": time.time(),
        "succeeded": sorted(succeeded),
        "indexed_chunks": result["indexed_chunks"],
        "forced": sorted(set(forced_specs) & succeeded),
    })
    # 히스토리는 최근 30개만 유지
    state["success_history"] = state["success_history"][-30:]
    # forced_queries: 추출 spec 이 모두 성공했으면 consumed 표시
    fqs = state.get("forced_queries", [])
    for idx in forced_consumed_ids:
        if idx >= len(fqs):
            continue
        wanted = set(fqs[idx].get("specs_extracted", []))
        if wanted and wanted.issubset(succeeded):
            fqs[idx]["consumed"] = True
            fqs[idx]["consumed_ts"] = time.time()
    state["forced_queries"] = [fq for fq in fqs if not fq.get("consumed")][-30:] + \
        [fq for fq in fqs if fq.get("consumed")][-10:]
    state["last_run_ts"] = time.time()
    _save_state(state)

    result["elapsed_seconds"] = round(time.time() - t0, 1)
    return result


def _is_3gpp_number(s: str) -> bool:
    import re
    return bool(re.match(r"^\d{2}\.\d{3}$", s))


def _crawl_specs(specs: list[str]) -> list[tuple[str, list]]:
    """DocumentCrawler로 3GPP 크롤."""
    from qubi.core.data.crawler import DocumentCrawler
    data_dir = PROJECT_ROOT / "data" / "raw"
    crawler = DocumentCrawler(output_dir=str(data_dir))
    results = crawler.crawl_3gpp_ftp(
        specs=set(specs),
        releases=[17, 18],  # 최신 릴리즈만 (용량 절감)
        incremental=True,
    )
    # spec → crawl_results
    by_spec: dict[str, list] = {s: [] for s in specs}
    for r in results:
        # URL에서 spec 추출: ".../38211-i20.zip" → "38.211"
        try:
            fname = Path(r.file_path or r.url).name
            m = __import__("re").search(r"(\d{2})(\d{3})-", fname)
            if m:
                key = f"{m.group(1)}.{m.group(2)}"
                if key in by_spec:
                    by_spec[key].append(r)
        except Exception:
            pass
    return list(by_spec.items())


def _index_crawled(crawled: list[tuple[str, list]]) -> int:
    """크롤된 파일을 파싱→청킹→임베딩→Milvus upsert."""
    from qubi.core.data.chunker import ChunkStrategy, DocumentChunker
    from qubi.core.data.indexer import MultiStoreIndexer
    from qubi.core.data.parser import DocumentParser
    from qubi.core.db.milvus_client import MilvusClient, MilvusConfig
    from qubi.core.rag.embedder import Embedder

    parser = DocumentParser()
    chunker = DocumentChunker(strategy=ChunkStrategy.SEMANTIC, chunk_size=512, chunk_overlap=64)
    embedder = Embedder(model_name="BAAI/bge-m3", device="cuda", batch_size=64)
    milvus = MilvusClient(config=MilvusConfig(
        collection_name="qubi_3gpp_docs",
        db_path=str(PROJECT_ROOT / "data" / "milvus_qubi.db"),
        dimension=1024,
    ))
    indexer = MultiStoreIndexer(milvus_client=milvus, embedder=embedder)

    embedder.load_model()
    milvus.connect()
    milvus.create_collection()

    all_chunks: list[dict] = []
    for spec, results in crawled:
        for r in results:
            if not (r.success and r.file_path):
                continue
            try:
                parsed = parser.parse(r.file_path, doc_type="3gpp")
                if not parsed.content.strip():
                    continue
                chunks = chunker.chunk_with_tables({
                    "title": parsed.title, "content": parsed.content,
                    "sections": parsed.sections, "tables": parsed.tables,
                    "doc_type": parsed.doc_type, "source_path": parsed.source_path,
                    "metadata": parsed.metadata,
                })
                spec_info = parsed.metadata.get("spec_info", {})
                for c in chunks:
                    all_chunks.append({
                        "id": c.chunk_id, "doc_id": c.doc_id,
                        "spec": spec_info.get("spec", ""),
                        "section": c.section, "title": c.title,
                        "content": c.content, "doc_type": parsed.doc_type,
                        "source_file": Path(r.file_path).name,
                    })
            except Exception as e:
                logger.warning("Parse fail %s: %s", r.file_path, e)

    if not all_chunks:
        return 0
    try:
        milvus.reconnect()
    except Exception:
        pass
    res = indexer.index(all_chunks, upsert=True)
    try:
        milvus.close()
    except Exception:
        pass
    return res.milvus_indexed
