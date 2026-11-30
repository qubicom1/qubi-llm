#!/usr/bin/env python3
"""매일 03:00에 실행되는 자동 품질 개선 사이클.

순서:
  1. 갭 분석 (저신뢰 답변 → 누락 규격/약어)
  2. 자동 enrichment (누락 규격 크롤 + 인덱싱)
     * Milvus 파일 잠금 때문에 FastAPI를 잠시 중단시키지 않는 안전 모드
       → 인덱싱 실패 시 다음 날 재시도
  3. 약어 자동 학습 (unknown_acronyms 검증 후 레지스트리 등록)
  4. 재학습 트리거 검사 (월간 avg < 80% 면 recommend)

crontab 등록 예:
  0 3 * * * python scripts/ops/daily_quality_loop.py
"""

from __future__ import annotations

import json
import logging
import sys
import time
from datetime import datetime
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(PROJECT_ROOT / "src"))


def setup_logging() -> Path:
    log_dir = PROJECT_ROOT / "logs"
    log_dir.mkdir(parents=True, exist_ok=True)
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    log_file = log_dir / f"daily_quality_{ts}.log"
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        handlers=[logging.FileHandler(log_file, encoding="utf-8"),
                  logging.StreamHandler(sys.stdout)],
    )
    return log_file


def main() -> int:
    log_file = setup_logging()
    logger = logging.getLogger("daily_quality")
    logger.info("=" * 70)
    logger.info("Daily Quality Loop — %s", datetime.now().isoformat())
    logger.info("=" * 70)
    t0 = time.time()
    summary: dict = {"log_file": str(log_file), "started_at": datetime.now().isoformat()}

    # 1. 갭 분석
    try:
        from qubi.core.quality.gap_analyzer import analyze
        gaps = analyze()
        summary["gaps"] = {
            "missing_specs": gaps.get("missing_specs", [])[:20],
            "unknown_acronyms": gaps.get("unknown_acronyms", [])[:20],
            "weak_categories": gaps.get("weak_categories", []),
            "low_conf_count": gaps.get("low_conf_count", 0),
        }
        logger.info("[1/4] Gap analysis: %d missing specs, %d unknown acronyms, %d weak categories",
                    len(gaps.get("missing_specs", [])),
                    len(gaps.get("unknown_acronyms", [])),
                    len(gaps.get("weak_categories", [])))
    except Exception as e:
        logger.exception("Gap analysis failed")
        summary["gap_error"] = str(e)

    # 2. 자동 enrichment
    # maintenance_window 에서 호출되는 정상 경로에선 FastAPI 가 미리 중지됨.
    # 수동 실행 등으로 FastAPI 가 살아 있으면 Milvus 잠금 충돌이 발생하므로
    # 시도 자체를 skip 하고 다음 run에 재시도 예약.
    try:
        import socket
        in_use = False
        try:
            s = socket.socket(); s.settimeout(0.5); s.connect(("127.0.0.1", 8888)); s.close()
            in_use = True
        except Exception:
            in_use = False
        if in_use:
            logger.warning("[2/4] FastAPI running on :8888 → enrichment SKIPPED "
                           "(Milvus locked; run will be retried at next maintenance_window)")
            summary["enrichment"] = {
                "skipped": "fastapi_running",
                "retry_scheduled": "next_maintenance",
            }
        else:
            from qubi.core.quality.auto_enricher import enrich
            er = enrich(max_specs=5)
            summary["enrichment"] = {
                "crawled_specs": er.get("crawled_specs", []),
                "retry_specs": er.get("retry_specs", []),
                "indexed_chunks": er.get("indexed_chunks", 0),
                "errors": er.get("errors", [])[:5],
            }
            logger.info("[2/4] Enrichment: crawled=%s, indexed=%d, retried=%d",
                        er.get("crawled_specs"), er.get("indexed_chunks"),
                        len(er.get("retry_specs", [])))
    except Exception as e:
        logger.exception("Enrichment failed")
        summary["enrichment_error"] = str(e)

    # 3. 약어 학습
    try:
        from qubi.core.quality.query_learner import learn
        lr = learn()
        summary["learner"] = {
            "candidates": lr.get("candidates", [])[:10],
            "verified": lr.get("verified_acronyms", [])[:10],
            "added_count": lr.get("added_count", 0),
        }
        logger.info("[3/4] Query learner: +%d new acronyms", lr.get("added_count", 0))
    except Exception as e:
        logger.exception("Query learner failed")
        summary["learner_error"] = str(e)

    # 4. 재학습 트리거 검사 (기본 recommendation-only)
    try:
        from qubi.core.quality.retrain_trigger import check
        rt = check(threshold=80.0)
        summary["retrain"] = {
            "monthly_avg": rt.get("monthly_avg"),
            "threshold": rt.get("threshold"),
            "recommended": rt.get("recommended"),
            "executed": rt.get("executed"),
            "reason": rt.get("reason"),
        }
        logger.info("[4/4] Retrain check: avg=%s, recommended=%s, executed=%s",
                    rt.get("monthly_avg"), rt.get("recommended"), rt.get("executed"))
    except Exception as e:
        logger.exception("Retrain trigger failed")
        summary["retrain_error"] = str(e)

    summary["elapsed_seconds"] = round(time.time() - t0, 1)
    summary["finished_at"] = datetime.now().isoformat()

    out_dir = PROJECT_ROOT / "logs" / "update_results"
    out_dir.mkdir(parents=True, exist_ok=True)
    out_file = out_dir / f"daily_quality_{datetime.now().strftime('%Y%m%d_%H%M%S')}.json"
    out_file.write_text(json.dumps(summary, indent=2, ensure_ascii=False, default=str))
    logger.info("Summary: %s", out_file)
    logger.info("DONE in %.1fs", summary["elapsed_seconds"])
    return 0


if __name__ == "__main__":
    sys.exit(main())
