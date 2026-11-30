#!/usr/bin/env python3
"""Qubi-LLM 일일 증분 업데이트 스크립트.

매일 새벽 3시 실행 - 전체 소스 크롤링 + 증분 업데이트.
대상: 3GPP, IETF, ITU-R, O-RAN, arXiv, 뉴스, 벤더 블로그

crontab:
    0 3 * * * python scripts/ops/daily_update.py

Usage:
    python scripts/ops/daily_update.py
"""

from __future__ import annotations

import json
import logging
import sys
from datetime import datetime
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(PROJECT_ROOT / "src"))

LOG_DIR = PROJECT_ROOT / "logs"
RESULT_DIR = LOG_DIR / "update_results"


def setup_logging() -> Path:
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    RESULT_DIR.mkdir(parents=True, exist_ok=True)

    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    log_file = LOG_DIR / f"daily_update_{timestamp}.log"

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        handlers=[
            logging.FileHandler(log_file, encoding="utf-8"),
            logging.StreamHandler(sys.stdout),
        ],
    )
    return log_file


def save_result(result, log_file: Path, update_type: str) -> Path:
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    result_file = RESULT_DIR / f"{update_type}_{timestamp}.json"

    summary = {
        "timestamp": datetime.now().isoformat(),
        "update_type": update_type,
        "status": result.status.value,
        "documents_crawled": result.documents_crawled,
        "documents_parsed": result.documents_parsed,
        "chunks_created": result.chunks_created,
        "vectors_indexed": result.vectors_indexed,
        "error_count": len(result.errors),
        "errors": result.errors[:50],
        "elapsed_seconds": result.elapsed_seconds,
        "log_file": str(log_file),
    }

    result_file.write_text(json.dumps(summary, indent=2, ensure_ascii=False))

    latest_file = RESULT_DIR / "latest.json"
    latest_file.write_text(json.dumps(summary, indent=2, ensure_ascii=False))

    return result_file


def update_history(result, update_type: str) -> None:
    summary_file = LOG_DIR / "update_history.log"
    timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    line = (
        f"[{timestamp}] type={update_type} status={result.status.value} "
        f"crawled={result.documents_crawled} parsed={result.documents_parsed} "
        f"chunks={result.chunks_created} indexed={result.vectors_indexed} "
        f"errors={len(result.errors)} elapsed={result.elapsed_seconds:.1f}s\n"
    )
    with open(summary_file, "a", encoding="utf-8") as f:
        f.write(line)


def main() -> None:
    log_file = setup_logging()
    logger = logging.getLogger(__name__)

    logger.info("=" * 60)
    logger.info("Qubi-LLM 일일 증분 업데이트 시작 (전체 소스)")
    logger.info("=" * 60)

    from qubi.core.data.pipeline import DataPipeline

    config = {
        "data_dir": str(PROJECT_ROOT / "data" / "raw"),
        "milvus_db_path": str(PROJECT_ROOT / "data" / "milvus_qubi.db"),
        "embedding_device": "cuda",
    }

    pipeline = DataPipeline(config=config)

    # 전체 소스 증분 업데이트
    # NOTE: ITU-R 은 공식 URL이 불안정(404 다수)으로 매일 돌리면 retry 루프에 장시간 체류.
    # 주간 스캔(weekly_spec_scan.py)에서만 수행하고 매일은 건너뜀. 월간 RFC 스캔과 동일 원칙.
    result = pipeline.run_incremental(
        include_3gpp=True,
        include_ietf=True,
        include_itu_r=False,   # ← 주간/월간 스캔에 위임
        include_oran=True,
        include_arxiv=True,
        include_news=True,
        include_vendor_blogs=True,
    )

    logger.info("=" * 60)
    logger.info("일일 증분 업데이트 결과:")
    logger.info("  상태: %s", result.status.value)
    logger.info("  크롤링: %d 문서", result.documents_crawled)
    logger.info("  파싱: %d 문서", result.documents_parsed)
    logger.info("  청킹: %d 청크", result.chunks_created)
    logger.info("  인덱싱: %d 벡터", result.vectors_indexed)
    logger.info("  오류: %d건", len(result.errors))
    logger.info("  소요시간: %.1f초", result.elapsed_seconds)
    logger.info("=" * 60)

    result_file = save_result(result, log_file, "daily")
    logger.info("결과 저장: %s", result_file)
    update_history(result, "daily")

    sys.exit(0 if result.status.value == "completed" else 1)


if __name__ == "__main__":
    main()
