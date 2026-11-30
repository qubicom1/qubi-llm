"""신뢰도 품질 모니터링 SQLite 저장소.

모든 RAG 대화의 L1~L7 검증 결과를 SQLite에 저장하고
일일/주간/월간 평균, 카테고리별 통계를 집계한다.

스키마:
  quality_log: 각 질의의 전체 validation 결과 (answer_id 기본)
  category_rule: 질의 → 카테고리 매핑 룰 (keyword 기반)
"""

from __future__ import annotations

import json
import logging
import re
import sqlite3
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

logger = logging.getLogger("qubi.quality")

DEFAULT_DB_PATH = Path(__file__).parents[4] / "data" / "quality.db"


# ----------------------------------------------------------------------
# 카테고리 자동 분류 규칙 (keyword-based)
# ----------------------------------------------------------------------
CATEGORY_RULES: list[tuple[str, list[str]]] = [
    ("rach", ["rach", "preamble", "random access", "msg1", "msg2", "msg3", "msgA", "msgB"]),
    ("handover", ["handover", "핸드오버", "ping-pong", "핑퐁", "ho ", "inter-rat", "nr-to-lte", "lte-to-nr"]),
    ("rlf", ["rlf", "radio link failure", "t310", "beam failure", "re-establishment"]),
    ("throughput", ["throughput", "처리량", "피크", "peak", "capacity", "mcs", "bler"]),
    ("interference", ["interference", "간섭", "jam", "noise floor", "pim"]),
    ("rf_calc", ["link budget", "링크 버짓", "링크버짓", "path loss", "경로 손실", "shannon",
                 "capacity", "fspl", "mapl", "cell radius"]),
    ("rrc", ["rrc", "rrc setup", "rrc reconfiguration", "rrc release", "38.331", "36.331"]),
    ("mac_rlc_pdcp", ["mac", "rlc", "pdcp", "sdap", "38.321", "38.322", "38.323"]),
    ("phy", ["pdcch", "pdsch", "pucch", "pusch", "dmrs", "ptrs", "csi-rs", "38.211", "38.212", "38.213", "38.214"]),
    ("5gc", ["5gc", "amf", "smf", "upf", "pcf", "udm", "nrf", "nssf", "23.501", "23.502", "23.503"]),
    ("service_req", ["urllc", "embb", "mmtc", "22.261", "22.186", "22.104"]),
    ("deployment", ["nsa", "sa", "non-standalone", "standalone", "en-dc", "option3"]),
    ("lte", ["lte-advanced", "lte-a", "256qam", "carrier aggregation", "36.211", "36.300"]),
    ("oran", ["o-ran", "near-rt ric", "non-rt ric", "e2", "a1", "o-cu", "o-du", "o-ru"]),
    ("6g", ["6g", "imt-2030", "ris", "isac", "sub-thz", "terahertz", "ai native", "cell-free"]),
    ("ntn", ["ntn", "non-terrestrial", "satellite", "leo", "geo"]),
    ("security", ["security", "auth", "authentication", "aka", "ksi", "33.501", "eap"]),
    ("oam_qos", ["kpi", "kqi", "qos", "slice", "nssai", "28.541", "28.552", "28.554"]),
]


def classify_category(query: str) -> str:
    """질의를 카테고리로 자동 분류."""
    q = (query or "").lower()
    for name, keywords in CATEGORY_RULES:
        for kw in keywords:
            if kw.lower() in q:
                return name
    return "other"


@dataclass
class QualityEntry:
    """저장되는 품질 레코드."""
    answer_id: str
    timestamp: float
    user: str
    session_id: str | None
    query: str
    answer: str
    category: str
    # validation summary
    l1_source_count: int = 0
    l1_fallback: bool = False
    l2_passed: bool = True
    l2_score: float = 1.0
    l2_mismatches: int = 0
    l3_passed: bool = True
    l3_score: float = 1.0
    l3_invalid_specs: int = 0
    l3_unknown_acronyms: int = 0
    l4_passed: bool = True
    l4_score: float = 1.0
    l4_violations: int = 0
    l5_overall: float = 0.0
    l5_grade: str = "F"
    l6_release: str = "unknown"
    root_cause: str = ""
    # raw json for deeper analysis
    validation_json: str = ""
    sources_json: str = ""
    # 생성에 실제 투입된 RAG 컨텍스트 블록(_build_context 출력 verbatim).
    # RAG-내장 학습 데이터의 byte-identical context 원천 (build_dataset_v2 가 그대로 사용).
    context_text: str = ""


class QualityMonitor:
    """SQLite 기반 품질 모니터링."""

    _SCHEMA = """
    CREATE TABLE IF NOT EXISTS quality_log (
        answer_id          TEXT PRIMARY KEY,
        timestamp          REAL NOT NULL,
        user               TEXT NOT NULL,
        session_id         TEXT,
        query              TEXT NOT NULL,
        answer             TEXT NOT NULL,
        category           TEXT NOT NULL,
        l1_source_count    INTEGER DEFAULT 0,
        l1_fallback        INTEGER DEFAULT 0,
        l2_passed          INTEGER DEFAULT 1,
        l2_score           REAL DEFAULT 1.0,
        l2_mismatches      INTEGER DEFAULT 0,
        l3_passed          INTEGER DEFAULT 1,
        l3_score           REAL DEFAULT 1.0,
        l3_invalid_specs   INTEGER DEFAULT 0,
        l3_unknown_acronyms INTEGER DEFAULT 0,
        l4_passed          INTEGER DEFAULT 1,
        l4_score           REAL DEFAULT 1.0,
        l4_violations      INTEGER DEFAULT 0,
        l5_overall         REAL DEFAULT 0.0,
        l5_grade           TEXT DEFAULT 'F',
        l6_release         TEXT DEFAULT 'unknown',
        root_cause         TEXT DEFAULT '',
        validation_json    TEXT,
        sources_json       TEXT,
        context_text       TEXT DEFAULT ''
    );
    CREATE INDEX IF NOT EXISTS idx_q_ts       ON quality_log(timestamp);
    CREATE INDEX IF NOT EXISTS idx_q_grade    ON quality_log(l5_grade);
    CREATE INDEX IF NOT EXISTS idx_q_category ON quality_log(category);
    CREATE INDEX IF NOT EXISTS idx_q_user     ON quality_log(user);
    """

    def __init__(self, db_path: Path | str | None = None) -> None:
        self._db_path = Path(db_path) if db_path else DEFAULT_DB_PATH
        self._db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_schema()

    def _init_schema(self) -> None:
        with sqlite3.connect(self._db_path) as conn:
            conn.executescript(self._SCHEMA)
            # 과거 스키마에서 업그레이드: root_cause 컬럼이 없으면 추가 (후-인덱스 생성)
            cols = {r[1] for r in conn.execute("PRAGMA table_info(quality_log)").fetchall()}
            if "root_cause" not in cols:
                conn.execute("ALTER TABLE quality_log ADD COLUMN root_cause TEXT DEFAULT ''")
            # 과거 스키마 업그레이드: 생성 컨텍스트 verbatim 저장 컬럼 (RAG-내장 학습용)
            if "context_text" not in cols:
                conn.execute("ALTER TABLE quality_log ADD COLUMN context_text TEXT DEFAULT ''")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_q_root ON quality_log(root_cause)")
            conn.commit()

    @staticmethod
    def _derive_root_cause(entry: "QualityEntry") -> str:
        """L1-L4 결과에서 저신뢰 답변의 주된 원인 태그를 유도.

        우선순위(한 답변에 여러 원인이 있을 때 가장 상위 원인을 선택):
          fallback         : L1 fallback=True (소스 없음/부족)
          number_mismatch  : L4 수치/물리 위배 OR L2 수치 불일치
          invalid_spec     : L3 invalid_specs > 0 (규격 번호 존재 안함)
          unknown_acronym  : L3 unknown_acronyms > 0 (미확인 약어)
          low_confidence   : 상기 원인 없이 C/D/F 등급
          ''               : A/B 등급 (정상)
        """
        if entry.l5_grade in ("A", "B"):
            return ""
        if entry.l1_fallback:
            return "fallback"
        if entry.l4_violations > 0 or entry.l2_mismatches > 0:
            return "number_mismatch"
        if entry.l3_invalid_specs > 0:
            return "invalid_spec"
        if entry.l3_unknown_acronyms > 0:
            return "unknown_acronym"
        return "low_confidence"

    # ------------------------------------------------------------------
    # 기록 (매 Q/A마다 호출)
    # ------------------------------------------------------------------
    def record(
        self,
        *,
        user: str,
        query: str,
        answer: str,
        session_id: str | None,
        validation: dict | None,
        sources: list[dict] | None = None,
        context: str = "",
    ) -> str | None:
        """validation 결과를 DB에 저장. answer_id 반환. 실패 시 None.

        context: 생성에 실제 투입된 RAG 컨텍스트 블록(_build_context 출력 verbatim).
                 build_dataset_v2 가 학습 샘플의 [참고 문서]로 그대로 사용 → 티처 프롬프트와
                 byte-identical. fallback(컨텍스트 미투입)이면 빈 문자열.
        """
        if not validation:
            return None
        try:
            e = QualityEntry(
                answer_id=str(uuid.uuid4()),
                timestamp=time.time(),
                user=user,
                session_id=session_id,
                query=query,
                answer=answer,
                category=classify_category(query),
            )
            L1 = validation.get("L1") or {}
            L2 = validation.get("L2") or {}
            L3 = validation.get("L3") or {}
            L4 = validation.get("L4") or {}
            L5 = validation.get("L5") or {}
            L6 = validation.get("L6") or {}

            e.l1_source_count = int(L1.get("source_count", 0) or 0)
            e.l1_fallback = bool(L1.get("fallback", False))
            e.l2_passed = bool(L2.get("passed", True))
            e.l2_score = float(L2.get("score", 1.0) or 1.0)
            e.l2_mismatches = int(L2.get("mismatched_count", 0) or 0)
            e.l3_passed = bool(L3.get("passed", True))
            e.l3_score = float(L3.get("score", 1.0) or 1.0)
            e.l3_invalid_specs = len(L3.get("invalid_specs") or [])
            e.l3_unknown_acronyms = len(L3.get("unknown_acronyms") or [])
            e.l4_passed = bool(L4.get("passed", True))
            e.l4_score = float(L4.get("score", 1.0) or 1.0)
            e.l4_violations = len(L4.get("violations") or [])
            e.l5_overall = float(L5.get("overall", 0.0) or 0.0)
            e.l5_grade = str(L5.get("grade", "F"))
            e.l6_release = str(L6.get("release", "unknown"))
            e.root_cause = self._derive_root_cause(e)
            e.validation_json = json.dumps(validation, ensure_ascii=False, default=str)[:50000]
            e.sources_json = json.dumps(sources or [], ensure_ascii=False, default=str)[:20000]
            # context 는 절단하지 않음 — _build_context 가 이미 5000자 예산으로 캡한 결과라
            # verbatim 보존해야 티처 프롬프트와 byte-identical (절단하면 일치 깨짐).
            e.context_text = context or ""

            with sqlite3.connect(self._db_path) as conn:
                conn.execute(
                    """INSERT INTO quality_log
                       (answer_id, timestamp, user, session_id, query, answer, category,
                        l1_source_count, l1_fallback,
                        l2_passed, l2_score, l2_mismatches,
                        l3_passed, l3_score, l3_invalid_specs, l3_unknown_acronyms,
                        l4_passed, l4_score, l4_violations,
                        l5_overall, l5_grade, l6_release, root_cause,
                        validation_json, sources_json, context_text)
                       VALUES (?, ?, ?, ?, ?, ?, ?,
                               ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                    (
                        e.answer_id, e.timestamp, e.user, e.session_id,
                        e.query, e.answer, e.category,
                        e.l1_source_count, int(e.l1_fallback),
                        int(e.l2_passed), e.l2_score, e.l2_mismatches,
                        int(e.l3_passed), e.l3_score, e.l3_invalid_specs, e.l3_unknown_acronyms,
                        int(e.l4_passed), e.l4_score, e.l4_violations,
                        e.l5_overall, e.l5_grade, e.l6_release, e.root_cause,
                        e.validation_json, e.sources_json, e.context_text,
                    ),
                )
                conn.commit()

            # 저신뢰 답변은 별도 로그로도
            if e.l5_grade in ("C", "D", "F"):
                self._append_low_confidence_log(e)
            return e.answer_id
        except Exception as ex:
            logger.warning("QualityMonitor.record failed: %s", ex)
            return None

    def _append_low_confidence_log(self, e: QualityEntry) -> None:
        log_dir = self._db_path.parent.parent / "logs"
        log_dir.mkdir(parents=True, exist_ok=True)
        log_file = log_dir / "low_confidence.log"
        try:
            with log_file.open("a", encoding="utf-8") as f:
                f.write(json.dumps({
                    "ts": e.timestamp,
                    "id": e.answer_id,
                    "user": e.user,
                    "category": e.category,
                    "grade": e.l5_grade,
                    "overall": e.l5_overall,
                    "query": e.query,
                    "invalid_specs": e.l3_invalid_specs,
                    "unknown_acronyms": e.l3_unknown_acronyms,
                    "l4_violations": e.l4_violations,
                    "fallback": e.l1_fallback,
                }, ensure_ascii=False, default=str) + "\n")
        except Exception as ex:
            logger.warning("low_confidence.log write failed: %s", ex)

    # ------------------------------------------------------------------
    # 집계
    # ------------------------------------------------------------------
    def daily_avg(self, days: int = 7) -> list[dict]:
        """최근 N일간 일일 평균 신뢰도."""
        cutoff = time.time() - days * 86400
        with sqlite3.connect(self._db_path) as conn:
            conn.row_factory = sqlite3.Row
            rows = conn.execute("""
                SELECT date(timestamp, 'unixepoch', 'localtime') AS day,
                       AVG(l5_overall)    AS avg_conf,
                       COUNT(*)           AS count,
                       SUM(CASE WHEN l5_grade IN ('A','B') THEN 1 ELSE 0 END) AS high,
                       SUM(CASE WHEN l5_grade IN ('C','D','F') THEN 1 ELSE 0 END) AS low
                FROM quality_log
                WHERE timestamp >= ?
                GROUP BY day
                ORDER BY day
            """, (cutoff,)).fetchall()
        return [dict(r) for r in rows]

    def category_stats(self, days: int = 30) -> list[dict]:
        """카테고리별 평균 신뢰도 + 샘플 수."""
        cutoff = time.time() - days * 86400
        with sqlite3.connect(self._db_path) as conn:
            conn.row_factory = sqlite3.Row
            rows = conn.execute("""
                SELECT category,
                       AVG(l5_overall) AS avg_conf,
                       MIN(l5_overall) AS min_conf,
                       MAX(l5_overall) AS max_conf,
                       COUNT(*)        AS count,
                       SUM(CASE WHEN l5_grade IN ('C','D','F') THEN 1 ELSE 0 END) AS low_count
                FROM quality_log
                WHERE timestamp >= ?
                GROUP BY category
                ORDER BY avg_conf ASC
            """, (cutoff,)).fetchall()
        return [dict(r) for r in rows]

    def overall_stats(self, days: int = 30) -> dict:
        """전체 요약."""
        cutoff = time.time() - days * 86400
        with sqlite3.connect(self._db_path) as conn:
            row = conn.execute("""
                SELECT COUNT(*)           AS total,
                       AVG(l5_overall)    AS avg_conf,
                       SUM(CASE WHEN l5_grade='A' THEN 1 ELSE 0 END) AS a_count,
                       SUM(CASE WHEN l5_grade='B' THEN 1 ELSE 0 END) AS b_count,
                       SUM(CASE WHEN l5_grade='C' THEN 1 ELSE 0 END) AS c_count,
                       SUM(CASE WHEN l5_grade='D' THEN 1 ELSE 0 END) AS d_count,
                       SUM(CASE WHEN l5_grade='F' THEN 1 ELSE 0 END) AS f_count,
                       SUM(CASE WHEN l1_fallback=1 THEN 1 ELSE 0 END) AS fallback_count
                FROM quality_log
                WHERE timestamp >= ?
            """, (cutoff,)).fetchone()
        return {
            "days": days,
            "total": row[0] or 0,
            "avg_conf": round(row[1] or 0.0, 2),
            "grade_distribution": {
                "A": row[2] or 0, "B": row[3] or 0,
                "C": row[4] or 0, "D": row[5] or 0, "F": row[6] or 0,
            },
            "fallback_count": row[7] or 0,
        }

    def monthly_avg(self) -> float:
        """최근 30일 평균 — 재학습 트리거 판단용."""
        cutoff = time.time() - 30 * 86400
        with sqlite3.connect(self._db_path) as conn:
            row = conn.execute(
                "SELECT AVG(l5_overall), COUNT(*) FROM quality_log WHERE timestamp >= ?",
                (cutoff,),
            ).fetchone()
        return float(row[0] or 0.0)

    def recent_failed_searches(self, days: int = 14, limit: int = 200) -> list[dict]:
        """검색 실패(= L1 fallback) 쿼리 목록.

        `l1_fallback = 1` 인 레코드만 — 등급과 무관. RAG retrieval이 소스를
        충분히 찾지 못한 쿼리이므로 query expansion 학습의 1차 재료.
        """
        cutoff = time.time() - days * 86400
        with sqlite3.connect(self._db_path) as conn:
            conn.row_factory = sqlite3.Row
            rows = conn.execute("""
                SELECT answer_id, timestamp, category, query,
                       l5_grade, l5_overall, l1_source_count, root_cause
                FROM quality_log
                WHERE timestamp >= ? AND l1_fallback = 1
                ORDER BY timestamp DESC
                LIMIT ?
            """, (cutoff, limit)).fetchall()
        return [dict(r) for r in rows]

    def recent_low_conf(self, limit: int = 50) -> list[dict]:
        """최근 저신뢰 답변."""
        with sqlite3.connect(self._db_path) as conn:
            conn.row_factory = sqlite3.Row
            rows = conn.execute("""
                SELECT answer_id, timestamp, user, category, l5_grade, l5_overall,
                       query, l3_invalid_specs, l3_unknown_acronyms, l1_fallback,
                       root_cause
                FROM quality_log
                WHERE l5_grade IN ('C','D','F')
                ORDER BY timestamp DESC
                LIMIT ?
            """, (limit,)).fetchall()
        return [dict(r) for r in rows]

    def backfill_root_causes(self) -> int:
        """과거 레코드의 root_cause를 validation_json에서 재계산해 채움.

        스키마 업그레이드 직후 1회 호출. 이미 채워진 행은 건드리지 않음.
        반환: 업데이트된 행 개수.
        """
        updated = 0
        with sqlite3.connect(self._db_path) as conn:
            conn.row_factory = sqlite3.Row
            rows = conn.execute(
                "SELECT answer_id, validation_json, l5_grade, "
                "l1_fallback, l2_mismatches, l3_invalid_specs, l3_unknown_acronyms, "
                "l4_violations "
                "FROM quality_log WHERE root_cause IS NULL OR root_cause = ''"
            ).fetchall()
            for r in rows:
                e = QualityEntry(
                    answer_id=r["answer_id"], timestamp=0.0,
                    user="", session_id=None, query="", answer="", category="",
                    l1_fallback=bool(r["l1_fallback"]),
                    l2_mismatches=int(r["l2_mismatches"] or 0),
                    l3_invalid_specs=int(r["l3_invalid_specs"] or 0),
                    l3_unknown_acronyms=int(r["l3_unknown_acronyms"] or 0),
                    l4_violations=int(r["l4_violations"] or 0),
                    l5_grade=str(r["l5_grade"] or "F"),
                )
                cause = self._derive_root_cause(e)
                if cause:
                    conn.execute(
                        "UPDATE quality_log SET root_cause=? WHERE answer_id=?",
                        (cause, r["answer_id"]),
                    )
                    updated += 1
            conn.commit()
        return updated

    def root_cause_stats(self, days: int = 30) -> list[dict]:
        """최근 N일간 root_cause 분포 (C/D/F 답변 한정)."""
        cutoff = time.time() - days * 86400
        with sqlite3.connect(self._db_path) as conn:
            conn.row_factory = sqlite3.Row
            rows = conn.execute("""
                SELECT COALESCE(NULLIF(root_cause, ''), 'unknown') AS cause,
                       COUNT(*) AS count,
                       AVG(l5_overall) AS avg_conf
                FROM quality_log
                WHERE timestamp >= ? AND l5_grade IN ('C','D','F')
                GROUP BY cause
                ORDER BY count DESC
            """, (cutoff,)).fetchall()
        return [dict(r) for r in rows]

    def root_cause_by_category(self, days: int = 30) -> list[dict]:
        """카테고리별 root_cause 크로스탭 — 대시보드 약점 분석용."""
        cutoff = time.time() - days * 86400
        with sqlite3.connect(self._db_path) as conn:
            conn.row_factory = sqlite3.Row
            rows = conn.execute("""
                SELECT category,
                       COALESCE(NULLIF(root_cause, ''), 'unknown') AS cause,
                       COUNT(*) AS count
                FROM quality_log
                WHERE timestamp >= ? AND l5_grade IN ('C','D','F')
                GROUP BY category, cause
                ORDER BY category, count DESC
            """, (cutoff,)).fetchall()
        return [dict(r) for r in rows]

    def find_common_gaps(self, limit: int = 30) -> dict[str, list[tuple[str, int]]]:
        """최근 30일 저신뢰 답변에서 공통적으로 나타나는 갭 (unknown specs/acronyms)."""
        from collections import Counter
        cutoff = time.time() - 30 * 86400
        spec_counter: Counter = Counter()
        acr_counter: Counter = Counter()
        category_counter: Counter = Counter()

        with sqlite3.connect(self._db_path) as conn:
            rows = conn.execute("""
                SELECT validation_json, category, l5_grade
                FROM quality_log
                WHERE timestamp >= ? AND l5_grade IN ('C','D','F')
            """, (cutoff,)).fetchall()

        for (vjson, cat, _grade) in rows:
            try:
                v = json.loads(vjson) if vjson else {}
            except Exception:
                continue
            L3 = v.get("L3") or {}
            for s in (L3.get("invalid_specs") or []):
                spec_counter[str(s)] += 1
            for a in (L3.get("unknown_acronyms") or []):
                acr_counter[str(a)] += 1
            category_counter[cat] += 1

        return {
            "missing_specs":     spec_counter.most_common(limit),
            "unknown_acronyms":  acr_counter.most_common(limit),
            "weak_categories":   category_counter.most_common(limit),
        }


# 싱글턴
quality_monitor = QualityMonitor()
