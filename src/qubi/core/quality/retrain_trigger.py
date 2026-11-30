"""월간 평균 신뢰도 < 임계치 시 QLoRA 재학습 트리거.

기본 동작은 "추천 로그"만 남기고 실제 학습은 실행 안 함.
환경 변수 `QUBI_AUTO_RETRAIN=1` 이 설정된 경우에만 실제 QLoRA 스크립트 실행.

추천 외에, C등급 이하 답변의 (개선된) 학습 데이터셋도 자동 수집한다.
"""

from __future__ import annotations

import json
import logging
import os
import subprocess
import time
from pathlib import Path

from .quality_monitor import quality_monitor

logger = logging.getLogger("qubi.retrain_trigger")

PROJECT_ROOT = Path(__file__).resolve().parents[4]
RECOMMEND_LOG = PROJECT_ROOT / "logs" / "retrain_recommendations.log"
TRAINING_DATA_DIR = PROJECT_ROOT / "data" / "training" / "auto_improvement"


def check(threshold: float = 80.0) -> dict:
    """월간 평균 신뢰도 확인 후 필요 시 트리거."""
    avg = quality_monitor.monthly_avg()
    overall = quality_monitor.overall_stats(days=30)
    result = {
        "monthly_avg": round(avg, 2),
        "threshold": threshold,
        "total_samples": overall.get("total", 0),
        "recommended": False,
        "executed": False,
        "reason": "",
    }

    # 최소 샘플 수 (20건 미만이면 통계 신뢰도 낮음)
    if overall.get("total", 0) < 20:
        result["reason"] = f"insufficient samples ({overall.get('total', 0)} < 20)"
        _append_log(result)
        return result

    if avg >= threshold:
        result["reason"] = f"avg {avg:.2f} >= {threshold} (no retrain needed)"
        _append_log(result)
        return result

    # 추천
    result["recommended"] = True
    result["reason"] = f"avg {avg:.2f} < {threshold} — retrain recommended"

    # 학습 데이터 자동 수집 (C/D/F 답변을 개선 대상 페어로)
    dataset_path = _collect_improvement_dataset()
    result["dataset_path"] = str(dataset_path) if dataset_path else None

    # 자동 실행 플래그 확인
    auto = os.environ.get("QUBI_AUTO_RETRAIN", "0") == "1"
    result["auto_retrain_enabled"] = auto

    if auto:
        try:
            executed = _execute_qlora()
            result["executed"] = executed
        except Exception as e:
            logger.exception("Retrain execution failed")
            result["reason"] += f" | execution error: {e}"
    else:
        result["reason"] += " (set QUBI_AUTO_RETRAIN=1 to actually execute)"

    _append_log(result)
    return result


def _collect_improvement_dataset() -> Path | None:
    """학습 후보 데이터셋 JSONL 생성. 3가지 소스 합류:

      1) C/D/F 등급 답변 (quality_log) — `source=low_conf`, `label=needs_review`
      2) 사용자 부정 피드백 (feedback_store) — `source=user_feedback`,
         `label=negative` (rating: incorrect/incomplete/hallucination)
      3) 전문가 정정 답변 (human_escalation, resolved+corrected_response) —
         `source=expert_correction`, `label=positive` (corrected_answer 포함)
         → SFT 페어 (query, corrected_answer) 로 직접 사용 가능.
    """
    TRAINING_DATA_DIR.mkdir(parents=True, exist_ok=True)
    ts = time.strftime("%Y%m%d_%H%M%S")
    out = TRAINING_DATA_DIR / f"improvement_{ts}.jsonl"

    rows: list[dict] = []

    # 1) low-confidence (quality_log) ----------------------------------
    for r in quality_monitor.recent_low_conf(limit=500) or []:
        rows.append({
            "source": "low_conf",
            "label": "needs_review",
            "query": r.get("query", ""),
            "bad_answer": r.get("answer", ""),
            "corrected_answer": None,
            "grade": r.get("l5_grade", ""),
            "overall": r.get("l5_overall", 0),
            "category": r.get("category", ""),
            "timestamp": r.get("timestamp", 0),
            "note": "needs human-reviewed improved answer before training",
        })

    # 2) negative user feedback ----------------------------------------
    try:
        from ..verification.feedback_store import feedback_store
        # 최근 30일 negative 만 — quality_monitor 의 30일 범위와 정렬
        since = time.time() - 30 * 86400
        for fb in feedback_store.query_negative(since_ts=since, limit=1000):
            rows.append({
                "source": "user_feedback",
                "label": "negative",
                "query": fb.query,
                "bad_answer": fb.answer,
                "corrected_answer": None,
                "rating": fb.rating,
                "reason": fb.reason,
                "feedback_id": fb.feedback_id,
                "user": fb.user,
                "timestamp": fb.timestamp,
                "note": f"user reported as {fb.rating}",
            })
    except Exception as e:
        logger.warning("feedback_store 합류 실패: %s", e)

    # 3) expert-corrected escalations ----------------------------------
    try:
        from ..verification.human_escalation import human_escalation_manager
        since = time.time() - 90 * 86400  # 정정 답변은 더 길게 90일
        for esc in human_escalation_manager.get_resolved_with_corrections(
            since_ts=since, limit=1000,
        ):
            rows.append({
                "source": "expert_correction",
                "label": "positive",
                "query": esc.get("query", ""),
                "bad_answer": esc.get("response", ""),
                "corrected_answer": esc.get("corrected_response", ""),
                "expert_notes": esc.get("expert_notes", ""),
                "reviewed_by": esc.get("resolved_by", ""),
                "feedback_id": esc.get("feedback_id"),
                "request_id": esc.get("request_id"),
                "timestamp": esc.get("resolved_at", 0),
                "note": "ready-to-train SFT pair (query → corrected_answer)",
            })
    except Exception as e:
        logger.warning("escalation 합류 실패: %s", e)

    if not rows:
        return None

    with out.open("w", encoding="utf-8") as f:
        for row in rows:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")
    logger.info(
        "Collected %d samples (low_conf=%d, neg_fb=%d, expert=%d) → %s",
        len(rows),
        sum(1 for r in rows if r["source"] == "low_conf"),
        sum(1 for r in rows if r["source"] == "user_feedback"),
        sum(1 for r in rows if r["source"] == "expert_correction"),
        out,
    )
    return out


def _execute_qlora() -> bool:
    """QLoRA 학습 스크립트 실행 (플래그가 켜진 경우에만)."""
    script = PROJECT_ROOT / "scripts" / "train_qlora_v3.py"
    if not script.exists():
        logger.warning("QLoRA training script not found: %s", script)
        return False
    try:
        subprocess.Popen(
            ["python3", str(script)],
            cwd=str(PROJECT_ROOT),
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        logger.info("QLoRA training launched (background)")
        return True
    except Exception as e:
        logger.exception("subprocess launch failed")
        return False


def _append_log(result: dict) -> None:
    RECOMMEND_LOG.parent.mkdir(parents=True, exist_ok=True)
    with RECOMMEND_LOG.open("a", encoding="utf-8") as f:
        f.write(json.dumps({"ts": time.time(), **result},
                           ensure_ascii=False, default=str) + "\n")
