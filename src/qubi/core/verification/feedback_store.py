"""L7 사용자 피드백 저장소.

사용자가 웹 UI에서 틀린 답변을 신고하면 SQLite DB에 저장한다.
(TimescaleDB 클라이언트는 스텁이므로 로컬 SQLite로 즉시 동작 가능.)
"""

from __future__ import annotations

import json
import sqlite3
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path


@dataclass
class FeedbackRecord:
    """피드백 레코드."""

    feedback_id: str
    timestamp: float
    user: str
    session_id: str | None
    message_id: str | None
    query: str
    answer: str
    rating: str                     # "incorrect" | "incomplete" | "hallucination" | "good"
    reason: str = ""
    sources: list[dict] = field(default_factory=list)
    validation: dict = field(default_factory=dict)


DEFAULT_DB_PATH = Path(__file__).parents[4] / "data" / "feedback.db"


class FeedbackStore:
    """SQLite 기반 피드백 저장소."""

    _SCHEMA = """
    CREATE TABLE IF NOT EXISTS feedback (
        feedback_id TEXT PRIMARY KEY,
        timestamp   REAL NOT NULL,
        user        TEXT NOT NULL,
        session_id  TEXT,
        message_id  TEXT,
        query       TEXT NOT NULL,
        answer      TEXT NOT NULL,
        rating      TEXT NOT NULL,
        reason      TEXT,
        sources     TEXT,
        validation  TEXT
    );
    CREATE INDEX IF NOT EXISTS idx_feedback_ts ON feedback(timestamp);
    CREATE INDEX IF NOT EXISTS idx_feedback_rating ON feedback(rating);
    CREATE INDEX IF NOT EXISTS idx_feedback_user ON feedback(user);
    """

    def __init__(self, db_path: Path | str | None = None) -> None:
        self._db_path = Path(db_path) if db_path else DEFAULT_DB_PATH
        self._db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_schema()

    def _init_schema(self) -> None:
        with sqlite3.connect(self._db_path) as conn:
            conn.executescript(self._SCHEMA)
            conn.commit()

    # ------------------------------------------------------------------
    def record(
        self,
        *,
        user: str,
        query: str,
        answer: str,
        rating: str,
        session_id: str | None = None,
        message_id: str | None = None,
        reason: str = "",
        sources: list[dict] | None = None,
        validation: dict | None = None,
    ) -> FeedbackRecord:
        """피드백을 DB에 저장."""
        if rating not in {"incorrect", "incomplete", "hallucination", "good"}:
            raise ValueError(f"Invalid rating '{rating}'")

        fb = FeedbackRecord(
            feedback_id=str(uuid.uuid4()),
            timestamp=time.time(),
            user=user,
            session_id=session_id,
            message_id=message_id,
            query=query,
            answer=answer,
            rating=rating,
            reason=reason,
            sources=sources or [],
            validation=validation or {},
        )

        with sqlite3.connect(self._db_path) as conn:
            conn.execute(
                """INSERT INTO feedback
                   (feedback_id, timestamp, user, session_id, message_id,
                    query, answer, rating, reason, sources, validation)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    fb.feedback_id, fb.timestamp, fb.user, fb.session_id,
                    fb.message_id, fb.query, fb.answer, fb.rating, fb.reason,
                    json.dumps(fb.sources, ensure_ascii=False),
                    json.dumps(fb.validation, ensure_ascii=False),
                ),
            )
            conn.commit()

        # L7 폐쇄 루프 — negative rating 이면 down-weight + force-enrich + escalate
        try:
            from .feedback_hooks import on_feedback
            self._last_hook_summary = on_feedback(fb)
        except Exception as e:
            import logging
            logging.getLogger("qubi.feedback_store").warning(
                "feedback hook 실행 실패 (저장은 성공): %s", e,
            )
            self._last_hook_summary = {"hook_error": str(e)}

        return fb

    def query_negative(self, since_ts: float = 0.0, limit: int = 1000) -> list[FeedbackRecord]:
        """retrain_trigger 가 negative example 합류 시 사용."""
        with sqlite3.connect(self._db_path) as conn:
            conn.row_factory = sqlite3.Row
            rows = conn.execute(
                """SELECT * FROM feedback
                   WHERE rating IN ('incorrect','incomplete','hallucination')
                     AND timestamp >= ?
                   ORDER BY timestamp DESC LIMIT ?""",
                (since_ts, limit),
            ).fetchall()
        return [
            FeedbackRecord(
                feedback_id=row["feedback_id"],
                timestamp=row["timestamp"],
                user=row["user"],
                session_id=row["session_id"],
                message_id=row["message_id"],
                query=row["query"],
                answer=row["answer"],
                rating=row["rating"],
                reason=row["reason"] or "",
                sources=json.loads(row["sources"] or "[]"),
                validation=json.loads(row["validation"] or "{}"),
            )
            for row in rows
        ]

    # ------------------------------------------------------------------
    def list_recent(self, limit: int = 50, rating: str | None = None) -> list[FeedbackRecord]:
        """최근 피드백 조회."""
        query = "SELECT * FROM feedback"
        params: tuple = ()
        if rating:
            query += " WHERE rating = ?"
            params = (rating,)
        query += " ORDER BY timestamp DESC LIMIT ?"
        params = (*params, limit)

        with sqlite3.connect(self._db_path) as conn:
            conn.row_factory = sqlite3.Row
            rows = conn.execute(query, params).fetchall()

        return [
            FeedbackRecord(
                feedback_id=row["feedback_id"],
                timestamp=row["timestamp"],
                user=row["user"],
                session_id=row["session_id"],
                message_id=row["message_id"],
                query=row["query"],
                answer=row["answer"],
                rating=row["rating"],
                reason=row["reason"] or "",
                sources=json.loads(row["sources"] or "[]"),
                validation=json.loads(row["validation"] or "{}"),
            )
            for row in rows
        ]

    def stats(self) -> dict:
        """간단한 집계 통계."""
        with sqlite3.connect(self._db_path) as conn:
            total = conn.execute("SELECT COUNT(*) FROM feedback").fetchone()[0]
            by_rating = dict(conn.execute(
                "SELECT rating, COUNT(*) FROM feedback GROUP BY rating"
            ).fetchall())
        return {"total": total, "by_rating": by_rating}


# 싱글턴 (API에서 공유)
feedback_store = FeedbackStore()
