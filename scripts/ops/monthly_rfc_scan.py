#!/usr/bin/env python3
"""Qubi-LLM 월간 RFC 전체 스캔 스크립트.

매월 1일 새벽 5시 실행 - IETF RFC 전체 스캔.
전체 RFC 목록을 대상으로 스캔하여 누락/업데이트된 문서를 보충한다.

crontab:
    0 5 1 * * python scripts/ops/monthly_rfc_scan.py

Usage:
    python scripts/ops/monthly_rfc_scan.py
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

# 월간 스캔 시 추가로 수집할 확장 RFC 목록
EXTENDED_RFC_LIST = [
    # 기본 CORE_IETF_RFCS에 추가되는 RFC
    # BGP
    4271, 7606, 8654,
    # OSPF / IS-IS
    2328, 5340, 5308,
    # BFD
    5880, 5881,
    # VXLAN / EVPN
    7348, 7432, 8365,
    # SRv6
    8986, 9252,
    # DetNet (Deterministic Networking)
    8655, 8938, 8939,
    # TSN over DetNet
    9023, 9024,
    # Network Programmability
    8040, 8340, 8342,
    # gRPC / gNMI related
    9110,
    # QUIC extensions
    9000, 9001, 9002, 9221,
    # HTTP/3
    9114, 9204, 9218,
    # Zero Trust Architecture
    9564,
    # Post-Quantum Crypto
    8554,
    # IoT / CoAP
    7252, 8613, 8974,
    # MEC / Edge
    8174,
]


def setup_logging() -> Path:
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    RESULT_DIR.mkdir(parents=True, exist_ok=True)

    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    log_file = LOG_DIR / f"monthly_rfc_scan_{timestamp}.log"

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
    result_file = RESULT_DIR / f"monthly_rfc_{timestamp}.json"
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
    logger.info("Qubi-LLM 월간 RFC 전체 스캔 시작")
    logger.info("=" * 60)

    from qubi.core.data.crawler import CORE_IETF_RFCS
    from qubi.core.data.pipeline import DataPipeline

    config = {
        "data_dir": str(PROJECT_ROOT / "data" / "raw"),
        "milvus_db_path": str(PROJECT_ROOT / "data" / "milvus_qubi.db"),
        "embedding_device": "cuda",
    }

    # 기본 + 확장 RFC 병합 (중복 제거)
    all_rfcs = sorted(set(CORE_IETF_RFCS + EXTENDED_RFC_LIST))
    logger.info("전체 RFC 대상: %d개", len(all_rfcs))

    pipeline = DataPipeline(config=config)

    # RFC 전체 스캔 (IETF만)
    result = pipeline.run_full(
        rfc_numbers=all_rfcs,
        include_3gpp=False,
        include_ietf=True,
        include_itu_r=False,
        include_oran=False,
        include_arxiv=False,
        include_news=False,
        include_vendor_blogs=False,
        recreate_collection=False,
    )

    logger.info("=" * 60)
    logger.info("월간 RFC 스캔 결과:")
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
        "update_type": "monthly_rfc_scan",
        "status": result.status.value,
        "total_rfcs_targeted": len(all_rfcs),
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
        f"[{timestamp}] type=monthly_rfc_scan status={result.status.value} "
        f"rfcs_targeted={len(all_rfcs)} crawled={result.documents_crawled} "
        f"parsed={result.documents_parsed} chunks={result.chunks_created} "
        f"indexed={result.vectors_indexed} errors={len(result.errors)} "
        f"elapsed={result.elapsed_seconds:.1f}s\n"
    )

    sys.exit(0 if result.status.value == "completed" else 1)


if __name__ == "__main__":
    main()
