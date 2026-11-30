"""전문가 에스컬레이션 관리자.

저신뢰도 응답이나 부정 피드백을 받은 답변을 전문가 검토 큐(SQLite)에 push.
관리자는 `/api/v1/admin/escalations` 로 대기 큐 조회·해소 가능.
"""

from __future__ import annotations

import json
import logging
import sqlite3
import time
import uuid
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path

logger = logging.getLogger("qubi.escalation")


class EscalationPriority(Enum):
    """에스컬레이션 우선순위."""

    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    CRITICAL = "critical"


class EscalationReason(Enum):
    """에스컬레이션 사유."""

    LOW_CONFIDENCE = "low_confidence"
    CONTRADICTORY_SOURCES = "contradictory_sources"
    SAFETY_CRITICAL = "safety_critical"
    SPEC_AMBIGUITY = "spec_ambiguity"
    NUMERICAL_UNCERTAINTY = "numerical_uncertainty"


class EscalationStatus(Enum):
    PENDING = "pending"
    IN_REVIEW = "in_review"
    RESOLVED = "resolved"
    DISMISSED = "dismissed"


@dataclass
class EscalationRequest:
    """에스컬레이션 요청."""

    request_id: str
    query: str
    response: str
    reason: EscalationReason
    priority: EscalationPriority
    confidence_score: float
    flagged_claims: list[str] = field(default_factory=list)
    context: dict = field(default_factory=dict)
    status: EscalationStatus = EscalationStatus.PENDING
    created_at: float = field(default_factory=time.time)
    feedback_id: str | None = None
    user: str | None = None


@dataclass
class EscalationResponse:
    """전문가 검토 결과."""

    request_id: str
    approved: bool
    corrected_response: str | None = None
    expert_notes: str = ""
    reviewed_by: str = ""


DEFAULT_DB_PATH = Path(__file__).resolve().parents[4] / "data" / "escalations.db"


class HumanEscalationManager:
    """저신뢰도 응답의 전문가 에스컬레이션 관리 (SQLite 큐)."""

    _SCHEMA = """
    CREATE TABLE IF NOT EXISTS escalations (
        request_id        TEXT PRIMARY KEY,
        created_at        REAL NOT NULL,
        query             TEXT NOT NULL,
        response          TEXT NOT NULL,
        reason            TEXT NOT NULL,
        priority          TEXT NOT NULL,
        confidence_score  REAL NOT NULL,
        flagged_claims    TEXT,
        context           TEXT,
        status            TEXT NOT NULL DEFAULT 'pending',
        feedback_id       TEXT,
        user              TEXT,
        resolved_at       REAL,
        resolved_by       TEXT,
        approved          INTEGER,
        corrected_response TEXT,
        expert_notes      TEXT
    );
    CREATE INDEX IF NOT EXISTS idx_esc_status   ON escalations(status);
    CREATE INDEX IF NOT EXISTS idx_esc_priority ON escalations(priority);
    CREATE INDEX IF NOT EXISTS idx_esc_created  ON escalations(created_at);
    CREATE INDEX IF NOT EXISTS idx_esc_feedback ON escalations(feedback_id);
    """

    def __init__(
        self,
        confidence_threshold: float = 0.7,
        auto_escalate_domains: list[str] | None = None,
        db_path: Path | str | None = None,
    ) -> None:
        self._confidence_threshold = confidence_threshold
        self._auto_escalate_domains = auto_escalate_domains or []
        self._db_path = Path(db_path) if db_path else DEFAULT_DB_PATH
        self._db_path.parent.mkdir(parents=True, exist_ok=True)
        with sqlite3.connect(self._db_path) as conn:
            conn.executescript(self._SCHEMA)
            conn.commit()

    # ------------------------------------------------------------------
    def should_escalate(
        self,
        confidence_score: float,
        *,
        domain: str | None = None,
        has_contradictions: bool = False,
    ) -> bool:
        if has_contradictions:
            return True
        if domain and domain in self._auto_escalate_domains:
            return True
        return confidence_score < self._confidence_threshold

    def determine_priority(
        self,
        confidence_score: float,
        reason: EscalationReason,
    ) -> EscalationPriority:
        if reason == EscalationReason.SAFETY_CRITICAL:
            return EscalationPriority.CRITICAL
        if reason in (EscalationReason.CONTRADICTORY_SOURCES,
                      EscalationReason.NUMERICAL_UNCERTAINTY):
            return EscalationPriority.HIGH
        if confidence_score < 0.3:
            return EscalationPriority.HIGH
        if confidence_score < 0.5:
            return EscalationPriority.MEDIUM
        return EscalationPriority.LOW

    # ------------------------------------------------------------------
    def _persist(self, req: EscalationRequest) -> None:
        with sqlite3.connect(self._db_path) as conn:
            conn.execute(
                """INSERT OR REPLACE INTO escalations (
                    request_id, created_at, query, response, reason, priority,
                    confidence_score, flagged_claims, context, status,
                    feedback_id, user
                ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""",
                (
                    req.request_id, req.created_at, req.query, req.response,
                    req.reason.value, req.priority.value, req.confidence_score,
                    json.dumps(req.flagged_claims, ensure_ascii=False),
                    json.dumps(req.context, ensure_ascii=False),
                    req.status.value, req.feedback_id, req.user,
                ),
            )
            conn.commit()

    async def create_request(
        self,
        *,
        query: str,
        response: str,
        reason: EscalationReason,
        confidence_score: float,
        flagged_claims: list[str] | None = None,
    ) -> EscalationRequest:
        priority = self.determine_priority(confidence_score, reason)
        req = EscalationRequest(
            request_id=str(uuid.uuid4()),
            query=query,
            response=response,
            reason=reason,
            priority=priority,
            confidence_score=confidence_score,
            flagged_claims=flagged_claims or [],
        )
        self._persist(req)
        return req

    def enqueue_from_validation(
        self,
        *,
        query: str,
        answer: str,
        validation: dict,
        user: str | None = None,
        session_id: str | None = None,
    ) -> str | None:
        """A 등급 미만 답변을 자동으로 검토 큐에 push (L7 자동 트리거).

        같은 query 가 24h 내 이미 큐에 있으면 skip — admin 큐 폭주 방지.
        반환: 새로 만든 request_id 또는 (skip 시) None.
        """
        if not validation:
            return None
        l5 = validation.get("L5") or {}
        grade = (l5.get("grade") or "").upper()
        overall = float(l5.get("overall", 0) or 0)
        if grade == "A":
            return None
        if not grade:
            return None  # 검증 실패 — escalate 결정 보류

        # rate-limit: 같은 query 가 24h 내에 이미 pending 이면 skip
        cutoff = time.time() - 24 * 3600
        with sqlite3.connect(self._db_path) as conn:
            row = conn.execute(
                """SELECT request_id FROM escalations
                   WHERE query = ? AND created_at >= ?
                     AND status IN ('pending','in_review')
                   LIMIT 1""",
                (query, cutoff),
            ).fetchone()
        if row:
            return None

        # 등급/L8~L10 결과로 reason 결정
        l8 = validation.get("L8") or {}
        l9 = validation.get("L9") or {}
        l10 = validation.get("L10") or {}

        if l10 and not l10.get("passed", True) and l10.get("invalid"):
            reason = EscalationReason.SPEC_AMBIGUITY
        elif l8 and not l8.get("passed", True):
            reason = EscalationReason.CONTRADICTORY_SOURCES
        elif l9 and not l9.get("passed", True):
            reason = EscalationReason.LOW_CONFIDENCE
        elif (validation.get("L2") or {}).get("mismatched_count", 0) > 0:
            reason = EscalationReason.NUMERICAL_UNCERTAINTY
        else:
            reason = EscalationReason.LOW_CONFIDENCE

        # 등급 → priority
        if grade == "F":
            priority = EscalationPriority.CRITICAL
        elif grade == "D":
            priority = EscalationPriority.HIGH
        elif grade == "C":
            priority = EscalationPriority.MEDIUM
        else:  # B
            priority = EscalationPriority.LOW

        flagged: list[str] = []
        if l10.get("invalid"):
            flagged.append(f"외부 미존재 spec: {', '.join(l10['invalid'][:5])}")
        if l9.get("unverified_sentences"):
            flagged.append(
                f"미확인 문장 {len(l9['unverified_sentences'])}건"
            )
        if l8.get("numerical_contradictions"):
            flagged.append(
                f"교차검증 수치 모순 {len(l8['numerical_contradictions'])}건"
            )

        req = EscalationRequest(
            request_id=str(uuid.uuid4()),
            query=query,
            response=answer,
            reason=reason,
            priority=priority,
            confidence_score=overall / 100.0,
            flagged_claims=flagged,
            context={
                "trigger": "auto_low_grade",
                "grade": grade,
                "overall": overall,
                "session_id": session_id,
                "L8_passed": l8.get("passed"),
                "L9_passed": l9.get("passed"),
                "L10_passed": l10.get("passed"),
            },
            user=user,
        )
        self._persist(req)
        logger.info(
            "Auto-escalation: grade=%s overall=%.1f priority=%s reason=%s req=%s",
            grade, overall, priority.value, reason.value, req.request_id,
        )
        return req.request_id

    def enqueue_from_feedback(
        self,
        *,
        feedback_id: str,
        query: str,
        response: str,
        rating: str,
        reason_text: str,
        priority: EscalationPriority,
        reason: EscalationReason,
        confidence_score: float,
        sources: list[dict] | None = None,
        user: str | None = None,
    ) -> str:
        """L7 negative feedback → 큐에 push (sync, 중복 시 우선순위 격상)."""
        # 같은 feedback_id 가 이미 있으면 skip
        with sqlite3.connect(self._db_path) as conn:
            row = conn.execute(
                "SELECT request_id FROM escalations WHERE feedback_id = ?",
                (feedback_id,),
            ).fetchone()
        if row:
            return row[0]

        req = EscalationRequest(
            request_id=str(uuid.uuid4()),
            query=query,
            response=response,
            reason=reason,
            priority=priority,
            confidence_score=confidence_score,
            flagged_claims=[reason_text] if reason_text else [],
            context={
                "rating": rating,
                "sources": sources or [],
                "trigger": "user_feedback",
            },
            feedback_id=feedback_id,
            user=user,
        )
        self._persist(req)
        logger.info(
            "Escalation queued: %s (priority=%s, reason=%s, fb=%s)",
            req.request_id, priority.value, reason.value, feedback_id,
        )
        return req.request_id

    # ------------------------------------------------------------------
    async def get_pending_requests(self) -> list[EscalationRequest]:
        return self.list_pending()

    def list_pending(self, limit: int = 200) -> list[EscalationRequest]:
        with sqlite3.connect(self._db_path) as conn:
            conn.row_factory = sqlite3.Row
            rows = conn.execute(
                """SELECT * FROM escalations
                   WHERE status IN ('pending','in_review')
                   ORDER BY
                     CASE priority
                       WHEN 'critical' THEN 0
                       WHEN 'high'     THEN 1
                       WHEN 'medium'   THEN 2
                       WHEN 'low'      THEN 3
                     END,
                     created_at ASC
                   LIMIT ?""",
                (limit,),
            ).fetchall()
        return [self._row_to_req(r) for r in rows]

    def list_all(self, limit: int = 200, status: str | None = None) -> list[dict]:
        with sqlite3.connect(self._db_path) as conn:
            conn.row_factory = sqlite3.Row
            if status:
                rows = conn.execute(
                    "SELECT * FROM escalations WHERE status = ? "
                    "ORDER BY created_at DESC LIMIT ?",
                    (status, limit),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM escalations ORDER BY created_at DESC LIMIT ?",
                    (limit,),
                ).fetchall()
        return [self._row_to_dict(r) for r in rows]

    def stats(self) -> dict:
        with sqlite3.connect(self._db_path) as conn:
            total = conn.execute("SELECT COUNT(*) FROM escalations").fetchone()[0]
            by_status = dict(conn.execute(
                "SELECT status, COUNT(*) FROM escalations GROUP BY status"
            ).fetchall())
            by_priority_pending = dict(conn.execute(
                "SELECT priority, COUNT(*) FROM escalations "
                "WHERE status='pending' GROUP BY priority"
            ).fetchall())
        return {
            "total": total,
            "by_status": by_status,
            "by_priority_pending": by_priority_pending,
        }

    def resolve(
        self,
        request_id: str,
        *,
        approved: bool,
        corrected_response: str | None = None,
        expert_notes: str = "",
        reviewed_by: str = "",
        dismiss: bool = False,
    ) -> bool:
        new_status = (
            EscalationStatus.DISMISSED.value if dismiss
            else EscalationStatus.RESOLVED.value
        )
        with sqlite3.connect(self._db_path) as conn:
            cur = conn.execute(
                """UPDATE escalations SET
                     status = ?,
                     resolved_at = ?,
                     resolved_by = ?,
                     approved = ?,
                     corrected_response = ?,
                     expert_notes = ?
                   WHERE request_id = ?""",
                (
                    new_status, time.time(), reviewed_by,
                    1 if approved else 0,
                    corrected_response, expert_notes, request_id,
                ),
            )
            conn.commit()
            return cur.rowcount > 0

    def get_resolved_with_corrections(
        self, since_ts: float = 0.0, limit: int = 1000,
    ) -> list[dict]:
        """retrain_trigger 가 corrected example 합류 시 사용."""
        with sqlite3.connect(self._db_path) as conn:
            conn.row_factory = sqlite3.Row
            rows = conn.execute(
                """SELECT * FROM escalations
                   WHERE status = 'resolved'
                     AND corrected_response IS NOT NULL
                     AND corrected_response != ''
                     AND resolved_at >= ?
                   ORDER BY resolved_at DESC LIMIT ?""",
                (since_ts, limit),
            ).fetchall()
        return [self._row_to_dict(r) for r in rows]

    # ------------------------------------------------------------------
    def _row_to_req(self, row: sqlite3.Row) -> EscalationRequest:
        return EscalationRequest(
            request_id=row["request_id"],
            query=row["query"],
            response=row["response"],
            reason=EscalationReason(row["reason"]),
            priority=EscalationPriority(row["priority"]),
            confidence_score=row["confidence_score"],
            flagged_claims=json.loads(row["flagged_claims"] or "[]"),
            context=json.loads(row["context"] or "{}"),
            status=EscalationStatus(row["status"]),
            created_at=row["created_at"],
            feedback_id=row["feedback_id"],
            user=row["user"],
        )

    def _row_to_dict(self, row: sqlite3.Row) -> dict:
        return {
            "request_id": row["request_id"],
            "created_at": row["created_at"],
            "query": row["query"],
            "response": row["response"],
            "reason": row["reason"],
            "priority": row["priority"],
            "confidence_score": row["confidence_score"],
            "flagged_claims": json.loads(row["flagged_claims"] or "[]"),
            "context": json.loads(row["context"] or "{}"),
            "status": row["status"],
            "feedback_id": row["feedback_id"],
            "user": row["user"],
            "resolved_at": row["resolved_at"],
            "resolved_by": row["resolved_by"],
            "approved": row["approved"],
            "corrected_response": row["corrected_response"],
            "expert_notes": row["expert_notes"],
        }


# 싱글턴 (API에서 공유)
human_escalation_manager = HumanEscalationManager()
