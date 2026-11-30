#!/usr/bin/env python3
"""Qubi-LLM 주간 규격 전체 스캔 스크립트.

매주 월요일 새벽 4시 실행 - 3GPP/O-RAN/ITU 규격 전체 스캔.
incremental=False로 전체 스캔하여 누락된 문서를 보충한다.

crontab:
    0 4 * * 1 python scripts/ops/weekly_spec_scan.py

Usage:
    python scripts/ops/weekly_spec_scan.py
"""

from __future__ import annotations

import asyncio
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
    log_file = LOG_DIR / f"weekly_spec_scan_{timestamp}.log"

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        handlers=[
            logging.FileHandler(log_file, encoding="utf-8"),
            logging.StreamHandler(sys.stdout),
        ],
    )
    return log_file


def save_result(result_data: dict, log_file: Path) -> Path:
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    result_file = RESULT_DIR / f"weekly_spec_{timestamp}.json"
    result_data["log_file"] = str(log_file)
    result_file.write_text(json.dumps(result_data, indent=2, ensure_ascii=False))

    latest_file = RESULT_DIR / "latest.json"
    latest_file.write_text(json.dumps(result_data, indent=2, ensure_ascii=False))
    return result_file


def update_history(summary_line: str) -> None:
    summary_file = LOG_DIR / "update_history.log"
    with open(summary_file, "a", encoding="utf-8") as f:
        f.write(summary_line)


def main() -> None:
    log_file = setup_logging()
    logger = logging.getLogger(__name__)

    logger.info("=" * 60)
    logger.info("Qubi-LLM 주간 규격 전체 스캔 시작")
    logger.info("대상: 3GPP (Release 15~18), O-RAN, ITU-R IMT-2030")
    logger.info("=" * 60)

    from qubi.core.data.pipeline import DataPipeline

    config = {
        "data_dir": str(PROJECT_ROOT / "data" / "raw"),
        "milvus_db_path": str(PROJECT_ROOT / "data" / "milvus_qubi.db"),
        "embedding_device": "cuda",
    }

    pipeline = DataPipeline(config=config)

    # 3GPP + O-RAN + ITU-R 전체 스캔 (나머지 소스 제외)
    result = pipeline.run_full(
        include_3gpp=True,
        include_ietf=False,  # 주간 스캔에서 RFC 제외 (월간에서 처리)
        include_itu_r=True,
        include_oran=True,
        include_arxiv=False,
        include_news=False,
        include_vendor_blogs=False,
        recreate_collection=False,
    )

    logger.info("=" * 60)
    logger.info("주간 규격 스캔 결과:")
    logger.info("  상태: %s", result.status.value)
    logger.info("  크롤링: %d 문서", result.documents_crawled)
    logger.info("  파싱: %d 문서", result.documents_parsed)
    logger.info("  청킹: %d 청크", result.chunks_created)
    logger.info("  인덱싱: %d 벡터", result.vectors_indexed)
    logger.info("  오류: %d건", len(result.errors))
    logger.info("  소요시간: %.1f초", result.elapsed_seconds)
    logger.info("=" * 60)

    result_data = {
        "timestamp": datetime.now().isoformat(),
        "update_type": "weekly_spec_scan",
        "status": result.status.value,
        "documents_crawled": result.documents_crawled,
        "documents_parsed": result.documents_parsed,
        "chunks_created": result.chunks_created,
        "vectors_indexed": result.vectors_indexed,
        "error_count": len(result.errors),
        "errors": result.errors[:50],
        "elapsed_seconds": result.elapsed_seconds,
    }

    result_file = save_result(result_data, log_file)
    logger.info("결과 저장: %s", result_file)

    timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    update_history(
        f"[{timestamp}] type=weekly_spec_scan status={result.status.value} "
        f"crawled={result.documents_crawled} parsed={result.documents_parsed} "
        f"chunks={result.chunks_created} indexed={result.vectors_indexed} "
        f"errors={len(result.errors)} elapsed={result.elapsed_seconds:.1f}s\n"
    )

    sys.exit(0 if result.status.value == "completed" else 1)


if __name__ == "__main__":
    main()
