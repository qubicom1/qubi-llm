#!/usr/bin/env python3
"""서비스 요구사항 / LTE-A / 약어 사전 등 핵심 3GPP 규격 보강 크롤링.

타겟 스펙:
  - TS 22.261: 5G 서비스 요구사항
  - TS 22.278: 서비스 접근성 요구사항
  - TS 22.186: V2X 요구사항
  - TS 22.104: Cyber-Physical Control Applications 요구사항
  - TS 22.011: 서비스 접근성
  - TR 38.913: NR 시나리오 및 요구사항
  - TR 38.912: NR 연구
  - TS 36.300: E-UTRA 및 E-UTRAN 전체 설명 (LTE-Advanced 포함)
  - TR 21.905: Vocabulary (공식 약어 사전)

크롤링만 수행 (인덱싱은 별도 스크립트에서).

Usage:
    python scripts/data/crawl_3gpp_specs.py
"""

from __future__ import annotations

import logging
import sys
from datetime import datetime
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(PROJECT_ROOT / "src"))

TARGET_SPECS: set[str] = {
    # 5G 서비스 요구사항
    "22.261", "22.278", "22.186", "22.104", "22.011",
    # NR 시나리오/요구사항
    "38.913", "38.912",
    # LTE-Advanced 총괄
    "36.300",
    # 공식 약어 사전
    "21.905",
    # Release 변경 이력
    "21.201", "21.202",
    # 네트워크 관리 / QoS (Series 28)
    "28.532",    # Generic management services
    "28.534",    # Management services for network slicing
    "28.801",    # Study on management and orchestration of network slicing
    "28.541",    # 5G NRM (Network Resource Model)
    "28.552",    # Performance measurements for 5G networks
    "28.554",    # 5G end to end KPIs
}

# 릴리즈 15~18 모두 포함
TARGET_RELEASES: list[int] = [15, 16, 17, 18]


def setup_logging() -> Path:
    log_dir = PROJECT_ROOT / "logs"
    log_dir.mkdir(parents=True, exist_ok=True)
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    log_file = log_dir / f"crawl_augment_{ts}.log"
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        handlers=[
            logging.FileHandler(log_file, encoding="utf-8"),
            logging.StreamHandler(sys.stdout),
        ],
    )
    return log_file


def main() -> int:
    log_file = setup_logging()
    logger = logging.getLogger("crawl_augment")
    logger.info("=" * 60)
    logger.info("3GPP 보강 크롤링 시작")
    logger.info("  Target specs: %s", sorted(TARGET_SPECS))
    logger.info("  Releases:     %s", TARGET_RELEASES)
    logger.info("=" * 60)

    from qubi.core.data.crawler import DocumentCrawler

    data_dir = PROJECT_ROOT / "data" / "raw"
    crawler = DocumentCrawler(output_dir=str(data_dir))

    try:
        results = crawler.crawl_3gpp_ftp(
            specs=TARGET_SPECS,
            releases=TARGET_RELEASES,
            incremental=True,
        )
    except Exception as e:
        logger.exception("크롤링 실패")
        return 1

    success = sum(1 for r in results if r.success)
    failed = sum(1 for r in results if not r.success)

    logger.info("=" * 60)
    logger.info("크롤링 완료: %d 성공, %d 실패", success, failed)
    logger.info("  로그: %s", log_file)
    for r in results:
        if r.success and r.file_path:
            logger.info("  OK  %s (%d B)", Path(r.file_path).name, r.size_bytes)
        elif r.error:
            logger.warning("  ERR %s: %s", r.url, r.error[:120])
    logger.info("=" * 60)
    return 0 if success > 0 else 1


if __name__ == "__main__":
    sys.exit(main())
