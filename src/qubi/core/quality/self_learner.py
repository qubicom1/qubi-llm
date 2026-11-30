"""자가 학습 메인 루프.

매일 cron 으로 호출 → 45문제 생성 → API 호출 → 검증 → 원인 분석 →
개선 액션 → 재테스트 → improvement_history 기록.

설계 원칙:
- 외부 의존: API (localhost:8888), Milvus, vLLM. 모두 정상 동작 가정.
- 안전장치: 일일 45문제 cap, source=self_learning 태그, A등급만 retrain pool 추가.
- 멱등성: 같은 날 재실행해도 중복 question_id 로 dedup (sha256 of date+question).
- 시간 예산: 1차 패스를 CONCURRENCY(기본 8)개씩 병렬 질의 → vLLM batching 으로
  순차 대비 대폭 단축. 재테스트(C-F)는 소수 경로라 순차 유지.
"""

from __future__ import annotations

import concurrent.futures
import datetime
import hashlib
import json
import logging
import os
import random
import time
import urllib.parse
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

import httpx

from .question_generator import QuestionTemplate, generate_questions

logger = logging.getLogger("qubi.self_learner")

PROJECT_ROOT = Path(__file__).resolve().parents[4]
HISTORY_PATH = PROJECT_ROOT / "data" / "improvement_history.jsonl"
SELF_LEARN_LOG = PROJECT_ROOT / "logs" / "self_learning_report.md"
# 상시 배치는 일일 리포트를 덮지 않도록 별도 파일에 최신 배치 스냅샷 기록.
SELF_LEARN_BATCH_LOG = PROJECT_ROOT / "logs" / "self_learning_batch_report.md"
RETRAIN_POOL = PROJECT_ROOT / "data" / "training" / "auto_improvement" / "self_learning_pool.jsonl"

API_BASE = "http://localhost:8888/api/v1"
DEFAULT_USER = os.environ.get("QUBI_API_USER", "")
DEFAULT_PASSWORD = os.environ.get("QUBI_API_PASSWORD", "")

# 안전장치
DAILY_QUESTION_CAP = 45
# 동시성 하에서 per-request 지연이 올라가므로(N=4 에서 ~50-60s 관측) 여유를 둠.
PER_QUESTION_TIMEOUT_S = 120
SOURCE_TAG = "self_learning"

# 병렬 처리: 1차 답변을 동시에 N개씩 API 에 던져 총 시간 단축.
# ※ 병목은 vLLM 생성이 아니라 서버측 RAG/검증 파이프라인(단일 uvicorn worker, GIL/락)이라
#   GPU 는 이 구간 거의 idle. 클라이언트 동시성을 올려도 per-request 지연이 같이 올라간다.
#   측정상 throughput 피크는 N=4(0.074 req/s)지만, 서버에 동시성 가드가 없어서 자가학습이
#   도는 동안 실사용자 챗 응답이 같이 느려진다(N=4 경합 시 사용자 체감 26s→73s 측정).
#   → 사용자 경합 영향을 줄이려고 기본값을 2 로 보수적 설정(속도 이득 +15%, 경합 시 사용자
#   영향 26s→~44s 로 완화). cron 은 새벽 01:00 라 실사용자와 거의 안 겹치지만 안전 우선.
#   N=5+ 는 지연이 90s 타임아웃에 근접해 대량 실패(F등급 오염) 위험 — 올리지 말 것.
# run_one 은 파일 쓰기·공유 상태가 없어 스레드 세이프; httpx.Client 도 스레드 세이프.
CONCURRENCY = max(1, int(os.environ.get("SELF_LEARN_CONCURRENCY", "2")))

# 트래픽 인지 백오프: 실사용자 챗이 활성이면 자가학습이 새 질문 디스패치를 멈추고 양보.
# 서버 GET /activity 의 busy 플래그를 폴링. 신호를 못 읽으면 fail-open(진행) — 학습이
# 영구 정지하지 않도록. 자가학습 요청은 X-Self-Learning 헤더로 태깅돼 '사용자 활동'에서 제외.
ACTIVITY_URL = "http://localhost:8888/api/v1/activity"
SELF_LEARN_HEADERS = {"X-Self-Learning": "1"}
BACKOFF_ENABLED = os.environ.get("SELF_LEARN_BACKOFF", "1") != "0"
BACKOFF_POLL_S = float(os.environ.get("SELF_LEARN_POLL_S", "3"))

# 상시 배치(run_batch) 1회당 질문 수. 짧게 끝나 cron 간격 안에 안전히 완료되도록 소량.
SELF_LEARN_BATCH_SIZE = max(1, int(os.environ.get("SELF_LEARN_BATCH_SIZE", "12")))

# 등급 분류
GRADE_VALUES = {"A": 5, "B": 4, "C": 3, "D": 2, "F": 1, "": 0}


@dataclass
class QAResult:
    question_id: str
    question: str
    category: str
    difficulty: str
    answer: str
    grade: str
    overall: float
    root_cause: str
    fallback: bool
    L8_passed: bool | None = None
    L9_passed: bool | None = None
    L10_passed: bool | None = None
    elapsed_s: float = 0.0
    error: str = ""
    # 생성 당시 검색 컨텍스트(청크 본문 포함). include_context 응답에서 채워짐 (audit/citation용).
    sources: list[dict] = field(default_factory=list)
    # 생성에 실제 투입된 컨텍스트 블록(_build_context 출력 verbatim). 학습 [참고 문서] 원천.
    context: str = ""


@dataclass
class ImprovementRecord:
    question_id: str
    question: str
    category: str
    difficulty: str
    before_grade: str
    before_overall: float
    after_grade: str = ""
    after_overall: float = 0.0
    grade_delta: int = 0
    overall_delta: float = 0.0
    root_cause: str = ""
    actions_taken: list[str] = field(default_factory=list)
    timestamp: float = field(default_factory=time.time)


# ----------------------------------------------------------------------
# API 클라이언트
# ----------------------------------------------------------------------
def _login(client: httpx.Client) -> str:
    r = client.post(f"{API_BASE}/auth/token",
                    json={"username": DEFAULT_USER, "password": DEFAULT_PASSWORD},
                    timeout=10)
    r.raise_for_status()
    return r.json()["access_token"]


def _ask(client: httpx.Client, token: str, question: str) -> dict:
    # route_hint="theory" — self_learning 45문제는 모두 통신 이론(3GPP/O-RAN) 영역이므로
    # 회사 NAS 컬렉션(1.64M chunks) 검색을 명시적으로 차단.
    # 자동 라우터도 동일 결과를 내지만, 명시 hint로 보호막을 한 겹 더.
    r = client.post(
        f"{API_BASE}/chat",
        headers={"Authorization": f"Bearer {token}", **SELF_LEARN_HEADERS},
        json={"message": question, "max_tokens": 1024,
              "session_id": f"self_learning_{int(time.time())}",
              "route_hint": "theory",
              # RAG-내장: 응답 sources 에 검색 청크 본문(content)을 받아 retrain pool 에
              # 함께 저장 → 생성 데이터가 RAG-bundled 학습에 바로 쓰이도록.
              "include_context": True},
        timeout=PER_QUESTION_TIMEOUT_S,
    )
    r.raise_for_status()
    return r.json()


def _wait_for_quiet(client: httpx.Client) -> None:
    """실사용자 챗이 활성이면 가라앉을 때까지 대기 (자가학습 양보).

    /activity 의 busy 가 False 가 될 때까지 BACKOFF_POLL_S 간격으로 폴링.
    엔드포인트 조회 실패 시 즉시 반환(fail-open) — 신호 부재로 학습이 멈추지 않도록.
    """
    if not BACKOFF_ENABLED:
        return
    waited = 0.0
    while True:
        try:
            # 5s 타임아웃: 챗의 짧은 동기 구간에 이벤트루프가 잠깐 바빠도 견디게.
            r = client.get(ACTIVITY_URL, headers=SELF_LEARN_HEADERS, timeout=5)
            busy = bool(r.json().get("busy", False))
        except Exception:
            return  # 신호를 못 읽으면 막지 않는다
        if not busy:
            if waited > 0:
                logger.info("사용자 활동 종료 — 자가학습 재개 (대기 %.0fs)", waited)
            return
        if waited == 0.0:
            logger.info("사용자 활동 감지 — 자가학습 백오프(대기)")
        time.sleep(BACKOFF_POLL_S)
        waited += BACKOFF_POLL_S


def _throttled_run_one(client: httpx.Client, token: str, q: QuestionTemplate,
                       date: datetime.date) -> QAResult:
    """run_one 호출 전 사용자 트래픽에 양보. 워커 스레드에서 실행."""
    _wait_for_quiet(client)
    return run_one(client, token, q, date)


# ----------------------------------------------------------------------
# 단일 Q&A 실행 + 검증 추출
# ----------------------------------------------------------------------
def _qid(date: datetime.date, question: str) -> str:
    return hashlib.sha256(f"{date.isoformat()}|{question}".encode()).hexdigest()[:16]


def run_one(client: httpx.Client, token: str, q: QuestionTemplate, date: datetime.date) -> QAResult:
    qid = _qid(date, q.text)
    t0 = time.time()
    try:
        resp = _ask(client, token, q.text)
        v = resp.get("validation") or {}
        l5 = v.get("L5", {}) or {}
        l1 = v.get("L1", {}) or {}
        # quality_monitor 가 root_cause 를 자동 derive 하지만 stream 답변에서 동일 로직 재현
        rc = _derive_root_cause(v)
        return QAResult(
            question_id=qid, question=q.text,
            category=q.category, difficulty=q.difficulty,
            answer=resp.get("answer", ""),
            grade=l5.get("grade", "F") or "F",
            overall=float(l5.get("overall", 0) or 0),
            root_cause=rc,
            fallback=bool(l1.get("fallback", False)),
            L8_passed=(v.get("L8") or {}).get("passed"),
            L9_passed=(v.get("L9") or {}).get("passed"),
            L10_passed=(v.get("L10") or {}).get("passed"),
            elapsed_s=round(time.time() - t0, 1),
            sources=resp.get("sources") or [],
            context=resp.get("context") or "",
        )
    except Exception as e:
        logger.warning("질의 실패: %s | %s", q.text[:60], e)
        return QAResult(
            question_id=qid, question=q.text,
            category=q.category, difficulty=q.difficulty,
            answer="", grade="F", overall=0.0,
            root_cause="error", fallback=False,
            elapsed_s=round(time.time() - t0, 1),
            error=str(e)[:120],
        )


def _derive_root_cause(validation: dict) -> str:
    """validation dict 에서 root cause 추출 (quality_monitor 와 일치)."""
    if not validation:
        return "low_confidence"
    grade = (validation.get("L5") or {}).get("grade", "")
    if grade in ("A", "B"):
        return ""
    if (validation.get("L1") or {}).get("fallback"):
        return "fallback"
    l4 = (validation.get("L4") or {})
    l2 = (validation.get("L2") or {})
    if (len(l4.get("violations", [])) > 0
            or l2.get("mismatched_count", 0) > 0):
        return "number_mismatch"
    l3 = (validation.get("L3") or {})
    if len(l3.get("invalid_specs", []) or []) > 0:
        return "invalid_spec"
    if len(l3.get("unknown_acronyms", []) or []) > 0:
        return "unknown_acronym"
    return "low_confidence"


# ----------------------------------------------------------------------
# 개선 액션 디스패처
# ----------------------------------------------------------------------
def trigger_improvement(result: QAResult) -> list[str]:
    """root_cause 별로 개선 액션 트리거. actions 리스트 반환 (감사 로그용).

    실제 액션 (크롤·인덱싱·약어 등록) 은 다른 모듈로 위임 — 즉시 실행 가능한
    것은 큐잉만 하고 무거운 작업은 별도 cron 에 맡김 (forced_queries, learned).
    """
    actions: list[str] = []
    rc = result.root_cause

    if rc == "fallback":
        # auto_enricher 의 forced_queries 에 이 질문 추가 → 다음 enrichment cycle 처리
        try:
            from ..verification.feedback_hooks import _force_enrichment
            _force_enrichment(result.question, feedback_id=f"self_{result.question_id}")
            actions.append("force_enrich(forced_queries)")
        except Exception as e:
            logger.warning("forced_queries 추가 실패: %s", e)
            actions.append(f"force_enrich_failed:{e!s}")

    elif rc == "unknown_acronym":
        # query_learner 가 미확인 약어 자동 harvest — 여기선 큐잉만
        try:
            _append_learn_target(result, "unknown_acronym")
            actions.append("queue_acronym_harvest")
        except Exception as e:
            actions.append(f"acronym_queue_failed:{e!s}")

    elif rc == "invalid_spec":
        try:
            from ..verification.feedback_hooks import _force_enrichment
            # 답변에 등장한 잘못된 spec 번호를 forced 큐로 (정확한 spec 인덱싱 트리거)
            _force_enrichment(result.question, feedback_id=f"self_{result.question_id}")
            actions.append("force_enrich(invalid_spec_topic)")
        except Exception as e:
            actions.append(f"invalid_spec_queue_failed:{e!s}")

    elif rc == "number_mismatch":
        # 수치 mismatch 는 source 자체에 정확한 값이 있어야 fix 가능.
        # forced_queries 로 다음 enrichment 가 spec 의 정확한 섹션을 다시 가져오게.
        try:
            from ..verification.feedback_hooks import _force_enrichment
            _force_enrichment(result.question, feedback_id=f"self_{result.question_id}")
            actions.append("force_enrich(number_mismatch)")
        except Exception as e:
            actions.append(f"number_mismatch_queue_failed:{e!s}")

    elif rc == "low_confidence":
        actions.append("noop_low_conf")

    # B 등급 답변은 LLM 으로 개선 버전 생성 → 재학습 pool 후보 (구체 생성은
    # retrain_trigger 가 인간 검토 후 진행).
    if result.grade == "B":
        try:
            _append_retrain_candidate(result, status="b_grade_pending_review")
            actions.append("retrain_candidate_pool(B)")
        except Exception as e:
            actions.append(f"retrain_candidate_failed:{e!s}")

    # A 등급은 즉시 retrain pool (품질 보장 — user 요구)
    if result.grade == "A":
        try:
            _append_retrain_candidate(result, status="a_grade_auto_added")
            actions.append("retrain_pool_added(A)")
        except Exception as e:
            actions.append(f"retrain_a_failed:{e!s}")

    return actions


def _append_learn_target(result: QAResult, kind: str) -> None:
    """약어/spec 학습 target 큐."""
    target_path = PROJECT_ROOT / "data" / "self_learning_targets.jsonl"
    target_path.parent.mkdir(parents=True, exist_ok=True)
    with target_path.open("a", encoding="utf-8") as f:
        f.write(json.dumps({
            "ts": time.time(), "kind": kind,
            "question": result.question, "category": result.category,
            "answer": result.answer[:1000],
        }, ensure_ascii=False) + "\n")


def _append_retrain_candidate(result: QAResult, status: str) -> None:
    """A/B 등급 답변을 retrain 데이터셋 pool 로 추가.

    RAG-내장: 생성에 실제 투입된 컨텍스트 블록(result.context = _build_context 출력 verbatim)을
    함께 저장한다. build_dataset_v2 가 이 context 를 학습 [참고 문서]로 그대로 사용 → 티처
    프롬프트와 byte-identical. 컨텍스트가 비면(fallback/검색 0건) mode=closed.
    sources 는 audit/citation 메타로 함께 보존(학습 컨텍스트 원천은 어디까지나 context).
    """
    ctx = result.context or ""
    mode = "rag" if ctx.strip() else "closed"
    ctx_sources = [s for s in (result.sources or []) if (s.get("content") or "").strip()]
    RETRAIN_POOL.parent.mkdir(parents=True, exist_ok=True)
    with RETRAIN_POOL.open("a", encoding="utf-8") as f:
        f.write(json.dumps({
            "source": SOURCE_TAG,
            "status": status,
            "question_id": result.question_id,
            "question": result.question,
            "answer": result.answer,
            "category": result.category,
            "difficulty": result.difficulty,
            "grade": result.grade,
            "overall": result.overall,
            "mode": mode,
            "context": ctx,
            "sources": ctx_sources,
            "ts": time.time(),
        }, ensure_ascii=False) + "\n")


# ----------------------------------------------------------------------
# 메인 루프
# ----------------------------------------------------------------------
def _append_history(record: ImprovementRecord) -> None:
    HISTORY_PATH.parent.mkdir(parents=True, exist_ok=True)
    with HISTORY_PATH.open("a", encoding="utf-8") as f:
        f.write(json.dumps(asdict(record), ensure_ascii=False, default=str) + "\n")


def run_daily(target_date: datetime.date | None = None) -> dict:
    """매일 01:00 cron 실행 — 날짜 시드 45문제 풀패스. 일일 리포트 기록."""
    target_date = target_date or datetime.date.today()
    questions = generate_questions(target_date)
    if len(questions) > DAILY_QUESTION_CAP:
        logger.warning("질문 %d개 > cap %d, 잘라냄", len(questions), DAILY_QUESTION_CAP)
        questions = questions[:DAILY_QUESTION_CAP]
    return _run_questions(questions, target_date, report_path=SELF_LEARN_LOG)


def run_batch(seed: int | None = None) -> dict:
    """상시 cron 배치 — 매번 다른 seed 로 SELF_LEARN_BATCH_SIZE 개 varied 질문.

    날짜 시드 고정이면 같은 질문만 반복하므로, seed 를 바꿔(미지정 시 시간 기반)
    풀에서 매 배치 다른 조합을 뽑는다. 일일 리포트는 안 건드리고 배치 리포트에 기록.
    """
    if seed is None:
        seed = int(time.time() * 1000) & 0x7FFFFFFF
    qs = generate_questions(seed=seed)
    rng = random.Random(seed)
    rng.shuffle(qs)
    qs = qs[:SELF_LEARN_BATCH_SIZE]
    logger.info("Self-Learning 배치: %d 질문 (seed=%d)", len(qs), seed)
    return _run_questions(qs, datetime.date.today(), report_path=SELF_LEARN_BATCH_LOG)


def _run_questions(questions: list[QuestionTemplate], target_date: datetime.date,
                   report_path: Path) -> dict:
    """질문 리스트를 1차 패스(병렬+백오프) → C-F 개선/재테스트 → 리포트.

    run_daily/run_batch 공용 코어. history·retrain pool 은 항상 append.
    """
    logger.info("Self-Learning 시작: %d 질문, date=%s", len(questions), target_date)
    summary: dict[str, Any] = {
        "date": target_date.isoformat(),
        "total_questions": len(questions),
        "started_at": time.time(),
        "results": [],
        "improvements": [],
        "by_grade": {"A": 0, "B": 0, "C": 0, "D": 0, "F": 0},
        "by_root_cause": {},
        "by_category": {},
    }

    with httpx.Client() as client:
        token = _login(client)

        # 1) 1차 답변 + 검증 (병렬 — CONCURRENCY 개씩 동시 질의)
        logger.info("1차 패스 병렬 실행: concurrency=%d", CONCURRENCY)
        first_pass: list[QAResult] = [None] * len(questions)  # 질문 순서 보존
        completed = 0
        with concurrent.futures.ThreadPoolExecutor(max_workers=CONCURRENCY) as ex:
            future_to_idx = {
                ex.submit(_throttled_run_one, client, token, q, target_date): idx
                for idx, q in enumerate(questions)
            }
            for fut in concurrent.futures.as_completed(future_to_idx):
                idx = future_to_idx[fut]
                first_pass[idx] = fut.result()
                completed += 1
                if completed % 10 == 0:
                    logger.info("진행: %d/%d", completed, len(questions))

        # 집계는 메인 스레드에서 순차 처리 (dict 갱신 레이스 방지, 순서 보존)
        for result in first_pass:
            summary["by_grade"][result.grade] = summary["by_grade"].get(result.grade, 0) + 1
            if result.root_cause:
                summary["by_root_cause"][result.root_cause] = \
                    summary["by_root_cause"].get(result.root_cause, 0) + 1
            cat_stats = summary["by_category"].setdefault(result.category, {})
            cat_stats[result.grade] = cat_stats.get(result.grade, 0) + 1

        # 2) C 이하 답변에 대해 개선 액션 + 재테스트
        retest_targets = [r for r in first_pass if r.grade in ("C", "D", "F")]
        logger.info("개선 대상 (C-F): %d건", len(retest_targets))

        for r in retest_targets:
            actions = trigger_improvement(r)
            # 재테스트 — 단, fallback 트리거된 enrichment 는 cron 시간 이후에야 효과
            # 여기서는 같은 답변이 또 나올 가능성 높음 → 효과 측정만 기록
            time.sleep(0.5)
            _wait_for_quiet(client)  # 재테스트도 사용자 트래픽에 양보
            try:
                retest_resp = _ask(client, token, r.question)
                v2 = retest_resp.get("validation") or {}
                l5_2 = v2.get("L5", {}) or {}
                after_grade = l5_2.get("grade", r.grade) or r.grade
                after_overall = float(l5_2.get("overall", 0) or 0)
            except Exception as e:
                after_grade, after_overall = r.grade, r.overall
                actions.append(f"retest_failed:{e!s}")

            grade_delta = GRADE_VALUES.get(after_grade, 0) - GRADE_VALUES.get(r.grade, 0)
            rec = ImprovementRecord(
                question_id=r.question_id,
                question=r.question, category=r.category, difficulty=r.difficulty,
                before_grade=r.grade, before_overall=r.overall,
                after_grade=after_grade, after_overall=after_overall,
                grade_delta=grade_delta,
                overall_delta=round(after_overall - r.overall, 2),
                root_cause=r.root_cause,
                actions_taken=actions,
            )
            _append_history(rec)
            summary["improvements"].append(asdict(rec))

        # A/B 등급도 retrain candidate 처리는 trigger_improvement 에서 일관 처리
        for r in first_pass:
            if r.grade in ("A", "B") and r.error == "":
                trigger_improvement(r)

        summary["results"] = [asdict(r) for r in first_pass]

    summary["finished_at"] = time.time()
    summary["elapsed_s"] = round(summary["finished_at"] - summary["started_at"], 1)
    summary["avg_overall"] = round(
        sum(r.overall for r in first_pass) / max(1, len(first_pass)), 2,
    )
    summary["a_b_ratio"] = round(
        (summary["by_grade"]["A"] + summary["by_grade"]["B"]) / max(1, len(first_pass)) * 100, 1,
    )
    _write_report(summary, path=report_path)
    logger.info("Self-Learning 완료: avg=%s, A/B=%s%%, elapsed=%ss",
               summary["avg_overall"], summary["a_b_ratio"], summary["elapsed_s"])
    return summary


# ----------------------------------------------------------------------
# Markdown 리포트
# ----------------------------------------------------------------------
def _write_report(summary: dict, path: Path = SELF_LEARN_LOG) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    bg = summary["by_grade"]
    bcc = summary.get("by_root_cause", {})
    lines = [
        f"# Self-Learning Report — {summary['date']}",
        "",
        f"- 총 질문: **{summary['total_questions']}**",
        f"- 평균 신뢰도: **{summary.get('avg_overall', 0):.1f} / 100**",
        f"- A+B 비율: **{summary.get('a_b_ratio', 0):.1f}%**",
        f"- 총 소요: {summary.get('elapsed_s', 0):.1f}s",
        "",
        "## 등급 분포",
        "| Grade | Count |",
        "|-------|-------|",
        *[f"| {g} | {bg.get(g, 0)} |" for g in ["A", "B", "C", "D", "F"]],
        "",
        "## Root Cause 분포 (C 이하만)",
        "| Cause | Count |",
        "|-------|-------|",
    ]
    for cause, cnt in sorted(bcc.items(), key=lambda x: -x[1]):
        lines.append(f"| {cause} | {cnt} |")
    lines.extend(["", "## 카테고리별 등급"])
    lines.append("| Category | A | B | C | D | F |")
    lines.append("|----------|---|---|---|---|---|")
    for cat, gs in summary["by_category"].items():
        lines.append(
            f"| {cat} | {gs.get('A', 0)} | {gs.get('B', 0)} | {gs.get('C', 0)} | {gs.get('D', 0)} | {gs.get('F', 0)} |"
        )
    lines.extend(["", "## 개선 시도 (C 이하 → 재테스트)"])
    if summary["improvements"]:
        lines.append("| Q | Cause | Before | After | Δ grade | Actions |")
        lines.append("|---|-------|--------|-------|---------|---------|")
        for imp in summary["improvements"][:20]:
            actions = ", ".join(imp.get("actions_taken", []))[:80]
            lines.append(
                f"| {imp['question'][:50]}... | {imp['root_cause']} | "
                f"{imp['before_grade']}({imp['before_overall']:.0f}) | "
                f"{imp['after_grade']}({imp['after_overall']:.0f}) | "
                f"{imp['grade_delta']:+d} | {actions} |"
            )
    else:
        lines.append("- 개선 대상 없음 (모든 답변 A/B 등급).")
    lines.append("")
    lines.append(f"_Generated: {datetime.datetime.now().isoformat(timespec='seconds')}_")
    path.write_text("\n".join(lines), encoding="utf-8")
