#!/usr/bin/env python3
"""6G 핵심 5대 키워드 집중 크롤 → 500편 확보 → RAG 인덱싱.

사용자 지정 키워드: 6G, RIS, Sub-THz, ISAC, IMT-2030
각 100편씩 arXiv API로 수집 (중복 제거 후 합집합), Milvus 재인덱싱.

FastAPI 가 실행 중이면 Milvus 파일 잠금 충돌 → 호출측에서 먼저 중지 필요.

Usage:
    python scripts/data/crawl_arxiv_focused.py [--target N]
"""
from __future__ import annotations

import argparse
import asyncio
import json
import logging
import sys
import time
from datetime import datetime
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(PROJECT_ROOT / "src"))

LOG_DIR = PROJECT_ROOT / "logs"
LOG_DIR.mkdir(parents=True, exist_ok=True)


# 5대 키워드 전용 쿼리 — 각 쿼리당 100편, 2024~2026 최신
FOCUSED_QUERIES_6G = [
    # 6G 일반
    '(cat:cs.NI OR cat:cs.IT OR cat:eess.SP) AND (ti:"6G" OR abs:"6G wireless") '
    'AND submittedDate:[202401010000 TO 202612312359]',
    # RIS / IRS
    '(cat:cs.NI OR cat:cs.IT OR cat:eess.SP) AND '
    '(ti:"reconfigurable intelligent surface" OR ti:"intelligent reflecting surface" '
    'OR abs:"RIS" OR abs:"IRS") '
    'AND submittedDate:[202401010000 TO 202612312359]',
    # Sub-THz / Terahertz
    '(cat:cs.NI OR cat:cs.IT OR cat:eess.SP) AND '
    '(ti:"sub-terahertz" OR ti:"sub-THz" OR ti:"terahertz" OR abs:"THz communication") '
    'AND submittedDate:[202401010000 TO 202612312359]',
    # ISAC
    '(cat:cs.NI OR cat:cs.IT OR cat:eess.SP) AND '
    '(ti:"integrated sensing and communication" OR ti:"ISAC" '
    'OR abs:"joint sensing and communication") '
    'AND submittedDate:[202401010000 TO 202612312359]',
    # IMT-2030
    '(cat:cs.NI OR cat:cs.IT OR cat:eess.SP) AND '
    '(ti:"IMT-2030" OR abs:"IMT-2030" OR abs:"IMT 2030") '
    'AND submittedDate:[202001010000 TO 202612312359]',
]


def _setup_logging() -> Path:
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    log_file = LOG_DIR / f"crawl_6g_focused_{ts}.log"
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        handlers=[logging.FileHandler(log_file, encoding="utf-8"),
                  logging.StreamHandler(sys.stdout)],
    )
    return log_file


def _count_pdfs(dir_: Path) -> int:
    return sum(1 for _ in dir_.rglob("*.pdf")) if dir_.exists() else 0


async def _crawl(per_query: int) -> dict:
    from qubi.core.data.crawler import DocumentCrawler

    arxiv_dir = PROJECT_ROOT / "data" / "raw" / "arxiv"
    before = _count_pdfs(arxiv_dir)

    crawler = DocumentCrawler(output_dir=str(PROJECT_ROOT / "data" / "raw"))
    try:
        results = await crawler.crawl_arxiv(
            queries=FOCUSED_QUERIES_6G,
            max_results_per_query=per_query,
            incremental=True,
        )
    finally:
        if hasattr(crawler, "_http_client") and crawler._http_client is not None:
            await crawler._http_client.aclose()

    after = _count_pdfs(arxiv_dir)
    success = sum(1 for r in results if r.success)
    return {
        "queries": len(FOCUSED_QUERIES_6G),
        "per_query": per_query,
        "results": len(results),
        "success": success,
        "pdfs_before": before,
        "pdfs_after": after,
        "new_pdfs": after - before,
    }


def _index(source_dir: Path, doc_type: str) -> dict:
    from qubi.core.data.pipeline import DataPipeline
    pipeline = DataPipeline()
    res = pipeline.run_local(str(source_dir), doc_type=doc_type)
    return {
        "status": res.status.value,
        "documents_parsed": res.documents_parsed,
        "chunks_created": res.chunks_created,
        "vectors_indexed": res.vectors_indexed,
        "elapsed_seconds": res.elapsed_seconds,
        "error_count": len(res.errors),
        "errors_head": res.errors[:3],
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--target", type=int, default=500,
                        help="목표 신규 논문 수 (기본 500)")
    parser.add_argument("--per-query", type=int, default=100,
                        help="쿼리당 최대 결과 수 (기본 100)")
    parser.add_argument("--skip-crawl", action="store_true",
                        help="크롤 건너뛰고 인덱싱만")
    args = parser.parse_args()

    log_file = _setup_logging()
    log = logging.getLogger("crawl_arxiv_focused")
    log.info("=== 6G 5대 키워드 집중 크롤 시작 (target=%d) ===", args.target)
    log.info("로그: %s", log_file)

    summary: dict = {
        "started": datetime.now().isoformat(),
        "log_file": str(log_file),
        "target": args.target,
        "keywords": ["6G", "RIS", "Sub-THz", "ISAC", "IMT-2030"],
    }

    # ── 1. arXiv 크롤 ────────────────────────────────────────────
    if not args.skip_crawl:
        t0 = time.time()
        try:
            crawl = asyncio.run(_crawl(args.per_query))
            log.info("크롤 결과: %s", crawl)
            summary["crawl"] = crawl
        except Exception as e:
            log.exception("크롤 실패")
            summary["crawl_error"] = str(e)
        summary["crawl_elapsed"] = round(time.time() - t0, 1)
    else:
        log.info("크롤 스킵 (--skip-crawl)")

    # ── 2. arXiv 재인덱싱 (전체) ──────────────────────────────────
    t1 = time.time()
    try:
        idx = _index(PROJECT_ROOT / "data" / "raw" / "arxiv", "arxiv")
        log.info("arXiv 인덱싱: %s", idx)
        summary["index_arxiv"] = idx
    except Exception as e:
        log.exception("arXiv 인덱싱 실패")
        summary["index_arxiv_error"] = str(e)
    summary["index_arxiv_elapsed"] = round(time.time() - t1, 1)

    summary["finished"] = datetime.now().isoformat()
    result_file = LOG_DIR / "crawl_6g_focused_latest.json"
    result_file.write_text(json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8")
    log.info("요약: %s", result_file)
    log.info("=== 완료 ===")
    return 0


if __name__ == "__main__":
    sys.exit(main())
