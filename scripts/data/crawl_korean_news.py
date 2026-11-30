#!/usr/bin/env python3
"""한국 통신 뉴스 크롤 + 인덱싱 — 매일 06:00 cron.

파이프라인:
  1. FastAPI :8888 정지 (Milvus 파일 잠금 해제)
  2. DocumentCrawler.crawl_korean_news() — 7개 RSS/HTML 소스에서 키워드 기반 수집
  3. DataPipeline.run_local("data/raw/news/korean", doc_type="korean_news")
  4. FastAPI 재시작 + /api/v1/health/ready 확인

환경:
  - QUBI_KOREAN_MAX_ARTICLES (기본 50) — 피드당 최대 기사 수
  - QUBI_KOREAN_SKIP_RESTART (set이면 FastAPI 재기동 스킵)
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import signal
import socket
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(PROJECT_ROOT / "src"))

LOG_DIR = PROJECT_ROOT / "logs"
RESULT_DIR = LOG_DIR / "update_results"
NEWS_KOREAN_DIR = PROJECT_ROOT / "data" / "raw" / "news" / "korean"

PORT = 8888
FASTAPI_CMD = [
    "python", "-m", "uvicorn",
    "src.qubi.core.api.server:app",
    "--host", "0.0.0.0", "--port", str(PORT),
]
FASTAPI_LOG = Path("/tmp/fastapi_restart.log")


def setup_logging() -> Path:
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    log_file = LOG_DIR / f"crawl_korean_news_{ts}.log"
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        handlers=[
            logging.FileHandler(log_file, encoding="utf-8"),
            logging.StreamHandler(sys.stdout),
        ],
        force=True,
    )
    return log_file


def find_fastapi_pid() -> int | None:
    try:
        out = subprocess.check_output(
            ["ss", "-tlnp"], stderr=subprocess.DEVNULL, text=True, timeout=5,
        )
    except Exception:
        return None
    import re
    for line in out.splitlines():
        if f":{PORT} " in line or line.endswith(f":{PORT}"):
            m = re.search(r"pid=(\d+)", line)
            if m:
                return int(m.group(1))
    return None


MILVUS_LOCK_FILE = PROJECT_ROOT / "data" / ".milvus_qubi.db.lock"


def _children_of(pid: int) -> list[int]:
    try:
        out = subprocess.check_output(
            ["ps", "--no-headers", "-o", "pid", "--ppid", str(pid)],
            stderr=subprocess.DEVNULL, text=True, timeout=5,
        )
    except Exception:
        return []
    return [int(x) for x in out.split() if x.strip().isdigit()]


def _lock_held(path) -> bool:
    if not path.exists():
        return False
    try:
        out = subprocess.run(
            ["lsof", str(path)], capture_output=True, text=True, timeout=5,
        )
        return bool(out.stdout.strip())
    except Exception:
        return False


def stop_fastapi(logger: logging.Logger) -> bool:
    """FastAPI 정지. 자식 milvus 도 정리해 DB lock 해제까지 대기."""
    pid = find_fastapi_pid()
    if not pid:
        logger.info("FastAPI 미실행 — stop 스킵")
        return False

    milvus_pids = _children_of(pid)
    logger.info("FastAPI pid=%d, milvus 자식=%s", pid, milvus_pids)

    logger.info("FastAPI pid=%d SIGTERM", pid)
    try:
        os.kill(pid, signal.SIGTERM)
    except ProcessLookupError:
        return False
    for i in range(30):
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            logger.info("FastAPI 중지 확인 (%ds)", i + 1)
            break
        time.sleep(1)
    else:
        logger.warning("SIGTERM 30s 초과 → SIGKILL")
        try:
            os.kill(pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        time.sleep(2)

    # 남은 milvus 자식 정리 (DB lock 해제용)
    for mpid in milvus_pids:
        try:
            os.kill(mpid, 0)
        except ProcessLookupError:
            continue
        logger.info("milvus 자식 pid=%d 잔존 — SIGTERM", mpid)
        try:
            os.kill(mpid, signal.SIGTERM)
        except ProcessLookupError:
            continue
        for _ in range(15):
            try:
                os.kill(mpid, 0)
            except ProcessLookupError:
                break
            time.sleep(1)
        else:
            try:
                os.kill(mpid, signal.SIGKILL)
            except ProcessLookupError:
                pass

    # lock 해제 대기
    for i in range(30):
        if not _lock_held(MILVUS_LOCK_FILE):
            logger.info("Milvus DB lock 해제 확인 (%ds)", i + 1)
            break
        time.sleep(1)
    else:
        logger.warning("Milvus DB lock 30s 내 해제 안됨 — 그대로 진행")

    return True


def start_fastapi(logger: logging.Logger) -> bool:
    if os.environ.get("QUBI_KOREAN_SKIP_RESTART"):
        logger.info("QUBI_KOREAN_SKIP_RESTART set → 재시작 스킵")
        return True

    # 인덱싱 종료 직후 milvus-lite SQLite WAL 락이 살아 있을 수 있다.
    # 5/10 사고: close() 호출 10초 후 FastAPI 가 connect 시도 → 락 충돌 →
    # standards Milvus = None 으로 19시간 좀비 모드. 시작 전에 락 해제 대기.
    for i in range(30):
        if not _lock_held(MILVUS_LOCK_FILE):
            if i > 0:
                logger.info("Milvus DB lock 해제 확인 (FastAPI 시작 전, %ds)", i + 1)
            break
        time.sleep(1)
    else:
        logger.warning(
            "Milvus DB lock 30s 내 해제 안됨 — FastAPI 시작 강행 "
            "(연결 실패 시 RAGService lazy retry 가 회복 시도)",
        )

    logger.info("FastAPI 재시작")
    with FASTAPI_LOG.open("a") as lf:
        proc = subprocess.Popen(
            FASTAPI_CMD, cwd=str(PROJECT_ROOT),
            stdout=lf, stderr=lf, start_new_session=True,
        )
    logger.info("FastAPI pid=%d 시작", proc.pid)
    import urllib.request
    for i in range(90):
        try:
            # 좀비 모드(RAG dead) 면 /health/ready 가 503 → 200 회복까지 대기.
            with urllib.request.urlopen(
                f"http://127.0.0.1:{PORT}/api/v1/health/ready", timeout=2
            ) as r:
                if r.status == 200:
                    logger.info("FastAPI ready (%ds)", i + 1)
                    return True
        except Exception:
            pass
        time.sleep(1)
    logger.error("FastAPI readiness 타임아웃 — RAG 검색이 좀비 모드일 수 있음")
    return False


async def run_crawl(max_per_feed: int) -> dict:
    from qubi.core.data.crawler import DocumentCrawler

    crawler = DocumentCrawler(output_dir=str(PROJECT_ROOT / "data" / "raw"))
    try:
        before = sum(1 for _ in NEWS_KOREAN_DIR.rglob("*.txt")) if NEWS_KOREAN_DIR.exists() else 0
        results = await crawler.crawl_korean_news(
            max_articles_per_feed=max_per_feed,
            incremental=True,
        )
        after = sum(1 for _ in NEWS_KOREAN_DIR.rglob("*.txt")) if NEWS_KOREAN_DIR.exists() else 0
        success = sum(1 for r in results if r.success)
        by_feed: dict[str, int] = {}
        for r in results:
            key = r.file_path.split("korean/")[-1].split("/")[0] if "korean/" in (r.file_path or "") else "unknown"
            if r.success:
                by_feed[key] = by_feed.get(key, 0) + 1
        return {
            "total_results": len(results),
            "success": success,
            "files_before": before,
            "files_after": after,
            "new_files": after - before,
            "by_feed": by_feed,
        }
    finally:
        await crawler.close()


NEWS_STATE_FILE = PROJECT_ROOT / "data" / "news_indexed_state.json"
NEWS_EXTS = {".pdf", ".txt", ".zip", ".md"}


def _news_state() -> dict:
    try:
        return json.loads(NEWS_STATE_FILE.read_text(encoding="utf-8"))
    except Exception:
        return {}


def _news_todo(state: dict) -> list:
    """신규/변경 파일만 (경로, mtime, size) 기준으로 골라낸다."""
    todo = []
    if not NEWS_KOREAN_DIR.exists():
        return todo
    for f in sorted(NEWS_KOREAN_DIR.rglob("*")):
        if not f.is_file() or f.suffix.lower() not in NEWS_EXTS:
            continue
        st = f.stat()
        key = str(f.relative_to(NEWS_KOREAN_DIR))
        sig = [int(st.st_mtime), int(st.st_size)]
        if state.get(key) != sig:
            todo.append((key, f, sig))
    return todo


def run_index() -> dict:
    """증분 인덱싱 — 신규/변경 뉴스 파일만, DB 경로는 절대경로 고정.

    수정 내역: (1) run_local(디렉토리 전체) 재인덱싱 → 증분,
    (2) DataPipeline() 기본 상대경로(./data/raw) 때문에 CWD 에 따라
        작업 폴더 밖의 data/milvus_qubi.db 로 새던 문제 → 절대경로 명시.
    """
    from qubi.core.data.pipeline import DataPipeline
    import shutil
    import tempfile

    if not NEWS_KOREAN_DIR.exists():
        return {"status": "skipped", "reason": "no korean news dir"}

    state = _news_state()
    todo = _news_todo(state)
    if not todo:
        return {
            "status": "skipped", "reason": "no new/changed news files",
            "new_files": 0, "documents_parsed": 0, "chunks_created": 0,
            "vectors_indexed": 0, "elapsed_seconds": 0.0,
            "error_count": 0, "errors_head": [],
        }

    pipeline = DataPipeline({
        "data_dir": str(PROJECT_ROOT / "data" / "raw"),
        "milvus_db_path": str(PROJECT_ROOT / "data" / "milvus_qubi.db"),
        "collection_name": "qubi_3gpp_docs",
        "embedding_device": "cuda",
    })

    staged = tempfile.mkdtemp(prefix="news_inc_", dir=str(PROJECT_ROOT / "data"))
    try:
        for key, src, _sig in todo:
            dst = Path(staged) / key.replace("/", "__")
            try:
                os.symlink(src, dst)
            except Exception:
                shutil.copy2(src, dst)
        res = pipeline.run_local(staged, doc_type="korean_news")
    finally:
        shutil.rmtree(staged, ignore_errors=True)

    if res.status.value in ("completed", "partial"):
        for key, _src, sig in todo:
            state[key] = sig
        NEWS_STATE_FILE.write_text(
            json.dumps(state, ensure_ascii=False), encoding="utf-8")

    return {
        "status": res.status.value,
        "new_files": len(todo),
        "documents_parsed": res.documents_parsed,
        "chunks_created": res.chunks_created,
        "vectors_indexed": res.vectors_indexed,
        "elapsed_seconds": round(res.elapsed_seconds, 1),
        "error_count": len(res.errors),
        "errors_head": res.errors[:5],
    }


def main() -> int:
    log_file = setup_logging()
    logger = logging.getLogger("crawl_korean_news")
    logger.info("=" * 70)
    logger.info("Korean News Crawl — %s", datetime.now().isoformat())
    logger.info("=" * 70)
    summary: dict = {
        "started_at": datetime.now().isoformat(),
        "log_file": str(log_file),
    }
    t0 = time.time()

    max_per_feed = int(os.environ.get("QUBI_KOREAN_MAX_ARTICLES", "50"))
    logger.info("max_articles_per_feed=%d", max_per_feed)

    # 1) 크롤링 — Milvus 불필요하므로 서비스 정지 없이 먼저 수행
    try:
        t1 = time.time()
        crawl = asyncio.run(run_crawl(max_per_feed))
        summary["crawl"] = crawl
        summary["crawl_elapsed"] = round(time.time() - t1, 1)
        logger.info("Crawl: total=%d success=%d new_files=%d by_feed=%s",
                    crawl["total_results"], crawl["success"],
                    crawl["new_files"], crawl["by_feed"])
    except Exception as e:
        logger.exception("crawl 실패")
        summary["crawl_error"] = str(e)

    # 2) 인덱싱 대상이 있을 때만 FastAPI 정지 (무의미한 서비스 중단 방지)
    todo_n = len(_news_todo(_news_state()))
    summary["index_todo"] = todo_n
    fastapi_was_running = False
    gen_running = False
    try:
        _g = subprocess.run(["pgrep", "-f", "gen_rag_grounded"],
                            capture_output=True, text=True, timeout=10)
        gen_running = bool(_g.stdout.strip())
    except Exception:
        gen_running = False
    summary["gen_running"] = gen_running

    if todo_n == 0:
        logger.info("신규/변경 뉴스 0건 — 인덱싱·서비스 정지 모두 스킵")
        summary["index"] = {"status": "skipped", "reason": "no new/changed news files",
                            "new_files": 0, "chunks_created": 0, "vectors_indexed": 0}
    elif gen_running:
        logger.info("데이터 축적(gen) 실행 중 — KB 락 경합 방지로 인덱싱 연기 (%d건 대기)", todo_n)
        summary["index"] = {"status": "deferred", "reason": "generation running (milvus lock)",
                            "new_files": todo_n, "chunks_created": 0, "vectors_indexed": 0}
    else:
        logger.info("신규/변경 뉴스 %d건 — FastAPI 정지 후 인덱싱", todo_n)
        fastapi_was_running = stop_fastapi(logger)
        time.sleep(2)
        try:
            t2 = time.time()
            idx = run_index()
            summary["index"] = idx
            summary["index_elapsed"] = round(time.time() - t2, 1)
            logger.info("Index: %s", idx)
        except Exception as e:
            logger.exception("index 실패")
            summary["index_error"] = str(e)
    summary["fastapi_was_running"] = fastapi_was_running

    # 4) FastAPI 재시작
    ok = True
    if fastapi_was_running:
        ok = start_fastapi(logger)
        summary["fastapi_restart_ok"] = ok
    else:
        summary["fastapi_restart_ok"] = "skipped_not_running"

    summary["total_elapsed_seconds"] = round(time.time() - t0, 1)
    summary["finished_at"] = datetime.now().isoformat()

    RESULT_DIR.mkdir(parents=True, exist_ok=True)
    out = RESULT_DIR / f"crawl_korean_news_{datetime.now().strftime('%Y%m%d_%H%M%S')}.json"
    out.write_text(json.dumps(summary, indent=2, ensure_ascii=False, default=str))
    logger.info("요약: %s", out)
    logger.info("DONE in %.1fs", summary["total_elapsed_seconds"])
    if fastapi_was_running and not ok:
        print(
            "FATAL: 한국 뉴스 인덱싱 완료했으나 FastAPI readiness 실패 — "
            "standards Milvus disconnected 가능. 점검 필요.",
            file=sys.stderr,
        )
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
