#!/usr/bin/env python3
"""일일 개선 델타 보고.

대상 지표:
  - Milvus row_count (RAG 코퍼스 크기)
  - KNOWN_3GPP_ACRONYMS 카운트 (약어 커버리지)
  - learned_expansions.json 엔트리 수
  - quality_monitor 에서 최근 7일 평균 L5 점수 / 등급 분포
  - 최근 1일 저신뢰 답변 수

출력:
  - logs/improvement_history.jsonl (한 줄 per day)
  - logs/improvement_report_latest.json (최근 실행 상세)
  - 전일 대비 델타 계산

crontab: maintenance_window 마지막 단계에서 호출됨.
"""
from __future__ import annotations

import json
import logging
import sys
import time
from datetime import datetime, timedelta
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(PROJECT_ROOT / "src"))

HISTORY_PATH = PROJECT_ROOT / "logs" / "improvement_history.jsonl"
LATEST_PATH = PROJECT_ROOT / "logs" / "improvement_report_latest.json"
LEARNED_EXP_PATH = PROJECT_ROOT / "data" / "learned_expansions.json"

logger = logging.getLogger("improvement_report")


def get_milvus_count() -> int:
    try:
        from qubi.core.db.milvus_client import MilvusClient, MilvusConfig
        mc = MilvusClient(config=MilvusConfig(
            collection_name="qubi_3gpp_docs",
            db_path=str(PROJECT_ROOT / "data" / "milvus_qubi.db"),
            dimension=1024,
        ))
        mc.connect()
        stats = mc.get_collection_stats()
        mc.close()
        return int(stats.get("row_count", -1))
    except Exception as e:
        logger.warning("Milvus count failed: %s", e)
        return -1


def get_acronym_counts() -> dict:
    try:
        from qubi.core.verification.acronym_registry import (
            KNOWN_3GPP_ACRONYMS, _BASE_ACRONYMS, _OFFICIAL_UPPER,
            _LEARNED_UPPER, _IETF_UPPER, _ORAN_UPPER,
        )
        return {
            "total": len(KNOWN_3GPP_ACRONYMS),
            "base_curated": len(_BASE_ACRONYMS),
            "tr21905_official": len(_OFFICIAL_UPPER),
            "learned": len(_LEARNED_UPPER),
            "ietf_harvest": len(_IETF_UPPER),
            "oran_harvest": len(_ORAN_UPPER),
        }
    except Exception as e:
        logger.warning("acronym count failed: %s", e)
        return {"total": -1}


def get_learned_expansions_count() -> int:
    if not LEARNED_EXP_PATH.exists():
        return 0
    try:
        data = json.loads(LEARNED_EXP_PATH.read_text(encoding="utf-8"))
        return len(data)
    except Exception:
        return -1


def get_quality_stats(days: int = 7) -> dict:
    """최근 N일 avg L5 + 등급 분포 + low_conf 카운트 (SQLite 직접 쿼리).

    quality_monitor.overall_stats(days=...) 는 고정 30/90 등 옵션만 받으므로
    custom window 를 위해 SQLite 를 직접 조회.
    """
    try:
        import sqlite3
        db = PROJECT_ROOT / "data" / "quality.db"
        if not db.exists():
            return {"error": "no quality.db"}
        conn = sqlite3.connect(str(db))
        cur = conn.cursor()
        since = time.time() - days * 86400
        cur.execute(
            "SELECT COUNT(*), AVG(l5_overall), SUM(CASE WHEN l1_fallback=1 THEN 1 ELSE 0 END) "
            "FROM quality_log WHERE timestamp >= ?",
            (since,),
        )
        row = cur.fetchone()
        total = row[0] or 0
        avg = row[1] or 0.0
        fb = row[2] or 0
        cur.execute(
            "SELECT l5_grade, COUNT(*) FROM quality_log WHERE timestamp >= ? GROUP BY l5_grade",
            (since,),
        )
        grade_dist = {g: c for g, c in cur.fetchall()}
        conn.close()
        return {
            "window_days": days,
            "total_answers": total,
            "avg_l5": round(avg, 1),
            "grade_dist": grade_dist,
            "fallback_rate": round(fb / total, 3) if total else 0.0,
        }
    except Exception as e:
        logger.warning("quality stats failed: %s", e)
        return {"error": str(e)}


def load_prev_snapshot() -> dict:
    if not HISTORY_PATH.exists():
        return {}
    last = {}
    try:
        with HISTORY_PATH.open("r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if line:
                    try:
                        last = json.loads(line)
                    except Exception:
                        pass
    except Exception:
        pass
    return last


def compute_delta(curr: dict, prev: dict) -> dict:
    def d(a, b) -> int | float | None:
        try:
            return round(a - b, 2) if isinstance(a, (int, float)) and isinstance(b, (int, float)) else None
        except Exception:
            return None

    acr_c = curr.get("acronyms", {})
    acr_p = prev.get("acronyms", {})
    q_c = curr.get("quality", {})
    q_p = prev.get("quality", {})
    return {
        "milvus_row_count": d(curr.get("milvus_row_count", 0), prev.get("milvus_row_count", 0)),
        "acronyms_total": d(acr_c.get("total", 0), acr_p.get("total", 0)),
        "acronyms_learned": d(acr_c.get("learned", 0), acr_p.get("learned", 0)),
        "learned_expansions": d(curr.get("learned_expansions", 0), prev.get("learned_expansions", 0)),
        "avg_l5": d(q_c.get("avg_l5", 0), q_p.get("avg_l5", 0)),
        "fallback_rate": d(q_c.get("fallback_rate", 0), q_p.get("fallback_rate", 0)),
        "total_answers": d(q_c.get("total_answers", 0), q_p.get("total_answers", 0)),
    }


def main() -> int:
    PROJECT_ROOT.joinpath("logs").mkdir(exist_ok=True)
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        handlers=[
            logging.FileHandler(PROJECT_ROOT / "logs" / "improvement_report.log", encoding="utf-8"),
            logging.StreamHandler(sys.stdout),
        ],
    )
    t0 = time.time()
    logger.info("=== Improvement Report ===")

    curr = {
        "timestamp": time.time(),
        "date": datetime.now().strftime("%Y-%m-%d"),
        "milvus_row_count": get_milvus_count(),
        "acronyms": get_acronym_counts(),
        "learned_expansions": get_learned_expansions_count(),
        "quality": get_quality_stats(days=7),
    }

    prev = load_prev_snapshot()
    curr["delta_vs_prev"] = compute_delta(curr, prev)

    # append 히스토리
    HISTORY_PATH.parent.mkdir(exist_ok=True)
    with HISTORY_PATH.open("a", encoding="utf-8") as f:
        f.write(json.dumps(curr, ensure_ascii=False, default=str) + "\n")
    # latest
    LATEST_PATH.write_text(json.dumps(curr, ensure_ascii=False, indent=2, default=str))

    logger.info("Milvus: %s rows", curr["milvus_row_count"])
    logger.info("Acronyms: %s (delta %s)", curr["acronyms"].get("total"),
                curr["delta_vs_prev"].get("acronyms_total"))
    logger.info("Learned expansions: %s (delta %s)", curr["learned_expansions"],
                curr["delta_vs_prev"].get("learned_expansions"))
    logger.info("Quality (7d): avg_L5=%s, fallback=%s, total=%s",
                curr["quality"].get("avg_l5"),
                curr["quality"].get("fallback_rate"),
                curr["quality"].get("total_answers"))
    logger.info("Delta vs prev: %s", curr["delta_vs_prev"])
    logger.info("DONE in %.1fs", time.time() - t0)
    return 0


if __name__ == "__main__":
    sys.exit(main())
