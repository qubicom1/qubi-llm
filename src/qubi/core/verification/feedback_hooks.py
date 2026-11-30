"""L7 부정 피드백 → 폐쇄 루프 액션 디스패처.

사용자가 negative rating(incorrect/incomplete/hallucination)을 남기면 다음 4가지를 동시에 트리거:

  1) 답변에 사용된 source chunk 들을 `data/chunk_penalties.json` 에 누적
     → `RAGService.hybrid_search` 가 검색 시 페널티 multiplier(0.5^count) 적용
  2) 해당 query 를 `data/enricher_state.json::forced_queries` 에 추가
     → 다음 auto_enricher 사이클이 강제로 우선 처리, regex 로 spec 번호도 추출
  3) 신뢰도 낮은 답변은 `HumanEscalationManager` 큐에 push (admin 검토 대기)
  4) feedback 자체는 이미 `feedback_store` 에 기록됨 — retrain_trigger 가 추후 합류

순환 의존을 피하기 위해 RAGService 인스턴스는 import 시 lazy 로 가져온다.
"""

from __future__ import annotations

import json
import logging
import re
import time
from pathlib import Path
from typing import Any

logger = logging.getLogger("qubi.feedback_hooks")

PROJECT_ROOT = Path(__file__).resolve().parents[4]
PENALTY_PATH = PROJECT_ROOT / "data" / "chunk_penalties.json"
ENRICHER_STATE_PATH = PROJECT_ROOT / "data" / "enricher_state.json"

NEGATIVE_RATINGS = {"incorrect", "incomplete", "hallucination"}

# 페널티 누적 시 1건당 multiplier 0.5 — count=4 이면 0.0625x (실질 검색 제외 수준)
_PENALTY_DECAY = 0.5
_PENALTY_MAX_COUNT = 4
# 페널티 만료 (초): 14일 동안 새 부정 피드백이 없으면 점진 회복 후보로 표시
_PENALTY_TTL_SEC = 14 * 86400


# ----------------------------------------------------------------------
# chunk penalty store (① down-weight)
# ----------------------------------------------------------------------
def _load_penalties() -> dict:
    if not PENALTY_PATH.exists():
        return {"chunks": {}}
    try:
        return json.loads(PENALTY_PATH.read_text(encoding="utf-8"))
    except Exception as e:
        logger.warning("chunk_penalties.json 로드 실패: %s", e)
        return {"chunks": {}}


def _save_penalties(data: dict) -> None:
    PENALTY_PATH.parent.mkdir(parents=True, exist_ok=True)
    PENALTY_PATH.write_text(
        json.dumps(data, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


def get_chunk_penalty_map() -> dict[str, float]:
    """현재 활성 페널티를 chunk_id → multiplier 형태로 반환.

    multiplier = _PENALTY_DECAY ^ min(count, _PENALTY_MAX_COUNT)
    TTL 만료된 페널티는 제외.
    """
    data = _load_penalties()
    now = time.time()
    out: dict[str, float] = {}
    for cid, info in data.get("chunks", {}).items():
        last = float(info.get("last_seen_ts", 0))
        if now - last > _PENALTY_TTL_SEC:
            continue
        count = min(int(info.get("negative_count", 0)), _PENALTY_MAX_COUNT)
        if count <= 0:
            continue
        out[cid] = _PENALTY_DECAY ** count
    return out


def _apply_chunk_penalties(sources: list[dict], feedback_id: str) -> list[str]:
    """source chunk 들의 negative_count 를 +1.

    Returns: penalized chunk_id 목록 (로그용)
    """
    if not sources:
        return []
    data = _load_penalties()
    chunks = data.setdefault("chunks", {})
    penalized: list[str] = []
    now = time.time()
    for s in sources:
        # 다양한 source 포맷 대응 — chunk_id, doc_id+section, id 중 가용한 것 선택
        cid = (
            s.get("chunk_id")
            or s.get("id")
            or (f"{s.get('doc_id','')}::{s.get('section','')}" if s.get("doc_id") else None)
        )
        if not cid:
            continue
        info = chunks.setdefault(cid, {
            "negative_count": 0,
            "last_seen_ts": 0,
            "feedback_ids": [],
            "spec": s.get("spec", ""),
            "section": s.get("section", ""),
        })
        info["negative_count"] = int(info.get("negative_count", 0)) + 1
        info["last_seen_ts"] = now
        fids = info.setdefault("feedback_ids", [])
        if feedback_id not in fids:
            fids.append(feedback_id)
            info["feedback_ids"] = fids[-20:]  # 최근 20개만 유지
        penalized.append(cid)
    _save_penalties(data)
    return penalized


# ----------------------------------------------------------------------
# enricher forced queue (② auto_enricher 강제 추가)
# ----------------------------------------------------------------------
_SPEC_REGEX = re.compile(r"\b(\d{2})\.(\d{3})\b")


def _extract_specs(query: str) -> list[str]:
    """쿼리에서 3GPP spec 번호 추출 (예: '38.211')."""
    return [f"{m.group(1)}.{m.group(2)}" for m in _SPEC_REGEX.finditer(query or "")]


def _load_enricher_state() -> dict:
    if not ENRICHER_STATE_PATH.exists():
        return {"last_run_ts": 0.0, "failed_specs": [], "success_history": [], "forced_queries": []}
    try:
        s = json.loads(ENRICHER_STATE_PATH.read_text(encoding="utf-8"))
    except Exception:
        s = {}
    s.setdefault("last_run_ts", 0.0)
    s.setdefault("failed_specs", [])
    s.setdefault("success_history", [])
    s.setdefault("forced_queries", [])
    return s


def _save_enricher_state(state: dict) -> None:
    ENRICHER_STATE_PATH.parent.mkdir(parents=True, exist_ok=True)
    ENRICHER_STATE_PATH.write_text(
        json.dumps(state, ensure_ascii=False, indent=2, default=str),
        encoding="utf-8",
    )


def _force_enrichment(query: str, feedback_id: str) -> list[str]:
    """query 를 forced_queries 에 누적, 추출한 spec 번호 반환."""
    state = _load_enricher_state()
    forced = state["forced_queries"]
    specs = _extract_specs(query)
    now = time.time()

    # 같은 쿼리가 이미 있으면 count 만 +1 (최근 30개만 유지)
    matched = None
    for fq in forced:
        if fq.get("query") == query:
            matched = fq
            break
    if matched:
        matched["count"] = int(matched.get("count", 1)) + 1
        matched["last_seen_ts"] = now
        fids = matched.setdefault("feedback_ids", [])
        if feedback_id not in fids:
            fids.append(feedback_id)
        # spec 합치기
        existing = set(matched.get("specs_extracted", []))
        existing.update(specs)
        matched["specs_extracted"] = sorted(existing)
    else:
        forced.append({
            "query": query,
            "count": 1,
            "first_seen_ts": now,
            "last_seen_ts": now,
            "feedback_ids": [feedback_id],
            "specs_extracted": specs,
            "consumed": False,
        })
    state["forced_queries"] = forced[-30:]
    _save_enricher_state(state)
    return specs


# ----------------------------------------------------------------------
# escalation push (③ HumanEscalationManager)
# ----------------------------------------------------------------------
def _maybe_escalate(record: Any) -> str | None:
    """negative feedback 을 admin 큐에 push.

    rating 별 우선순위:
      hallucination → CRITICAL
      incorrect     → HIGH
      incomplete    → MEDIUM
    """
    try:
        from .human_escalation import (
            EscalationPriority,
            EscalationReason,
            human_escalation_manager,
        )
    except Exception as e:
        logger.warning("HumanEscalationManager import 실패: %s", e)
        return None

    rating = record.rating
    if rating == "hallucination":
        priority = EscalationPriority.CRITICAL
        reason = EscalationReason.SAFETY_CRITICAL
    elif rating == "incorrect":
        priority = EscalationPriority.HIGH
        reason = EscalationReason.LOW_CONFIDENCE
    else:
        priority = EscalationPriority.MEDIUM
        reason = EscalationReason.SPEC_AMBIGUITY

    # validation 에서 신뢰도 추출 (있으면)
    confidence = 0.0
    val = record.validation or {}
    if isinstance(val, dict):
        confidence = float(val.get("l5_overall", val.get("confidence", 0)) or 0)
        if confidence > 1.5:  # 0~100 스케일로 들어온 경우 0~1로 변환
            confidence = confidence / 100.0

    try:
        req_id = human_escalation_manager.enqueue_from_feedback(
            feedback_id=record.feedback_id,
            query=record.query,
            response=record.answer,
            rating=rating,
            reason_text=record.reason or "",
            priority=priority,
            reason=reason,
            confidence_score=confidence,
            sources=record.sources,
            user=record.user,
        )
        return req_id
    except Exception as e:
        logger.exception("escalation enqueue 실패: %s", e)
        return None


# ----------------------------------------------------------------------
# top-level dispatcher
# ----------------------------------------------------------------------
def on_feedback(record: Any) -> dict:
    """feedback_store.record() 직후 호출되는 엔트리 포인트.

    Returns: 액션 요약 dict (API 응답 디버그/관리자 UI용)
    """
    summary: dict[str, Any] = {
        "rating": record.rating,
        "feedback_id": record.feedback_id,
        "actions_triggered": [],
    }
    if record.rating not in NEGATIVE_RATINGS:
        return summary

    # ① chunk down-weight
    try:
        penalized = _apply_chunk_penalties(record.sources or [], record.feedback_id)
        summary["penalized_chunks"] = penalized
        if penalized:
            summary["actions_triggered"].append("down_weight")
    except Exception as e:
        logger.exception("chunk penalty 적용 실패: %s", e)
        summary["penalty_error"] = str(e)

    # ② force enrichment
    try:
        specs = _force_enrichment(record.query, record.feedback_id)
        summary["forced_specs"] = specs
        summary["actions_triggered"].append("force_enrich")
    except Exception as e:
        logger.exception("forced_queries 적용 실패: %s", e)
        summary["force_enrich_error"] = str(e)

    # ③ human escalation
    try:
        req_id = _maybe_escalate(record)
        if req_id:
            summary["escalation_id"] = req_id
            summary["actions_triggered"].append("escalate")
    except Exception as e:
        logger.exception("escalation 실패: %s", e)
        summary["escalation_error"] = str(e)

    # ④ retrain merge 는 retrain_trigger.check() 시 feedback_store 에서 직접 풀링
    summary["actions_triggered"].append("retrain_pending")

    logger.info(
        "L7 feedback loop closed: rating=%s, actions=%s, fb_id=%s",
        record.rating, summary["actions_triggered"], record.feedback_id,
    )
    return summary
