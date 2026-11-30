#!/usr/bin/env python3
"""Knowledge Distillation 데이터 생성 러너.

scripts/distill/gen_distill.py [--per-category N] [--workers W] [--categories cat1,cat2]
                            [--min-grade A|B] [--dry-run]

동작:
1. distillation_generator 로 20 카테고리 × N 질문 생성
2. /api/v1/chat 에 동시 W 요청으로 질의 → validation(L1~L11) 추출
3. L5 grade ∈ {A, B} 이고 L11 critical 경고 없는 답변만 채택
4. data/distillation/<category>.jsonl 에 append (resumable)
5. data/distillation/progress.json 에 진행 상태 저장
6. 10 질문마다 진행률 로그

재시작 안전: <category>.jsonl 의 question_id 를 읽어 이미 처리된 항목 skip.
"""
from __future__ import annotations

import argparse
import json
import logging
import os
import queue
import signal
import sys
import threading
import time
from dataclasses import asdict
from datetime import datetime
from pathlib import Path

# 프로젝트 src 경로 추가
PROJECT_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(PROJECT_ROOT / "src"))

import httpx  # noqa: E402

from qubi.core.quality.distillation_generator import (  # noqa: E402
    CATEGORIES,
    DQuestion,
    generate_for_category,
)

# ----------------------------------------------------------------------
OUT_DIR = PROJECT_ROOT / "data" / "distillation"
LOG_DIR = PROJECT_ROOT / "logs"
PROGRESS_FILE = OUT_DIR / "progress.json"
SUMMARY_FILE = OUT_DIR / "summary.json"
KB_PREFILTER_CACHE = OUT_DIR / "kb_prefilter_cache.jsonl"
# 검증 탈락 레코드 — 매 실행 시작 시 truncate(summary/progress 와 동일하게 per-run).
# 다음 날 "왜 떨어졌나"를 사유/등급/fallback/prefilter 점수로 정확 집계하기 위함.
REJECTED_FILE = OUT_DIR / "rejected.jsonl"

API_BASE = "http://localhost:8888/api/v1"
DEFAULT_USER = os.environ.get("QUBI_API_USER", "")
DEFAULT_PASSWORD = os.environ.get("QUBI_API_PASSWORD", "")

# 신뢰된 내부 배치임을 알리는 헤더 — 서버의 RateLimitMiddleware(120rpm)를 면제받는다.
# .env 의 API_INTERNAL_TOKEN 과 동일해야 한다. 미설정 시 빈 dict(=면제 없음).
_INTERNAL_TOKEN = os.environ.get("API_INTERNAL_TOKEN", "").strip()
INTERNAL_HEADERS: dict = {"X-Internal-Token": _INTERNAL_TOKEN} if _INTERNAL_TOKEN else {}
REQUEST_TIMEOUT_S = 2400  # chat 한 번 최대 40분 (L1~L11 풀 검증, 콜드 캐시 시 30~35분 관측됨)

CRITICAL_L11_WARNINGS = ("phantom_api", "formula_direction", "invalid_section")

# /api/v1/search 의 max(fused_score) 가 이 값 미만이면 RAG 가 답변 못함 (L1 fallback).
# 서버의 RAG_RELEVANCE_THRESHOLD 와 동일. 실측: 채택 답변의 min score 0.0140,
# fallback 답변의 max score 0.0139 — 완전 분리 가능.
KB_PREFILTER_THRESHOLD_DEFAULT = 0.014

logger = logging.getLogger("qubi.distillation")


# ----------------------------------------------------------------------
# 로깅 / 출력 디렉토리
# ----------------------------------------------------------------------
def setup_logging() -> Path:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    log_file = LOG_DIR / f"distillation_{ts}.log"
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(message)s",
        handlers=[
            logging.FileHandler(log_file, encoding="utf-8"),
            logging.StreamHandler(sys.stdout),
        ],
        force=True,
    )
    return log_file


# ----------------------------------------------------------------------
# 재개를 위한 이미 처리된 qid 로드
# ----------------------------------------------------------------------
def load_processed_qids(category: str) -> set[str]:
    """카테고리 jsonl 에서 이미 적재된 question_id 를 추출 (재시작 안전)."""
    path = OUT_DIR / f"{category}.jsonl"
    if not path.exists():
        return set()
    qids: set[str] = set()
    try:
        with path.open("r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    row = json.loads(line)
                except Exception:
                    continue
                qid = row.get("question_id")
                if qid:
                    qids.add(qid)
    except Exception as e:
        logger.warning("처리된 qid 로드 실패 (%s): %s", category, e)
    return qids


# ----------------------------------------------------------------------
# API 클라이언트
# ----------------------------------------------------------------------
def login(client: httpx.Client, attempts: int = 5) -> str:
    """JWT 토큰 발급. 서버 부하 시 재시도. timeout 30s."""
    last_err: Exception | None = None
    for i in range(attempts):
        try:
            r = client.post(
                f"{API_BASE}/auth/token",
                json={"username": DEFAULT_USER, "password": DEFAULT_PASSWORD},
                headers={**INTERNAL_HEADERS},
                timeout=30,
            )
            r.raise_for_status()
            return r.json()["access_token"]
        except Exception as e:
            last_err = e
            time.sleep(2 + i * 2)  # 2,4,6,8,10s 백오프
    raise RuntimeError(f"login failed after {attempts} attempts: {last_err}")


# 메인 스레드가 한 번 발급한 토큰을 공유 — 워커가 동시 로그인해 서버 과부하 유발하는 문제 회피.
_shared_token: dict[str, str] = {"token": ""}
_token_lock = threading.Lock()


def get_shared_token(client: httpx.Client) -> str:
    with _token_lock:
        if not _shared_token["token"]:
            _shared_token["token"] = login(client)
        return _shared_token["token"]


def refresh_shared_token(client: httpx.Client) -> str:
    """401 발생 시 토큰 갱신 (워커 간 공유). 락 안에서 한 번만 갱신."""
    with _token_lock:
        _shared_token["token"] = ""  # 비우고 다시 로그인
        _shared_token["token"] = login(client)
        return _shared_token["token"]


def ask(client: httpx.Client, token: str, question: str, *, fast_validation: bool = True) -> dict:
    r = client.post(
        f"{API_BASE}/chat",
        headers={"Authorization": f"Bearer {token}", **INTERNAL_HEADERS},
        json={
            "message": question,
            "max_tokens": 1024,
            "temperature": 0.1,
            "top_k": 6,
            "fast_validation": fast_validation,
        },
        timeout=REQUEST_TIMEOUT_S,
    )
    r.raise_for_status()
    return r.json()


# ----------------------------------------------------------------------
# 11중 검증 통과 판단
# ----------------------------------------------------------------------
def is_passing(validation: dict | None, min_grade: str = "B") -> tuple[bool, str]:
    """L1~L11 통과 여부 판단.

    채택 기준:
    - L5 grade ∈ allowed_grades (기본 {A, B})
    - L1 fallback != True
    - L11 critical 경고 없음 (phantom_api / formula_direction / invalid_section)

    L8/L9/L10 은 부재 가능 — 있으면 passed=False 시 채점 페널티만 부여, 자동 탈락은 아님.
    """
    if not validation:
        return False, "no_validation"
    allowed = {"A"} if min_grade == "A" else {"A", "B"}
    l5 = validation.get("L5") or {}
    grade = (l5.get("grade") or "").strip().upper()
    if grade not in allowed:
        return False, f"grade={grade or 'F'}"
    l1 = validation.get("L1") or {}
    if l1.get("fallback"):
        return False, "fallback"
    l11 = validation.get("L11") or {}
    warns = l11.get("warnings") or []
    if isinstance(warns, list):
        for w in warns:
            tag = (w if isinstance(w, str) else (w.get("type") or w.get("kind") or "")).lower()
            if any(crit in tag for crit in CRITICAL_L11_WARNINGS):
                return False, f"L11:{tag}"
    return True, f"grade={grade}"


# ----------------------------------------------------------------------
# 결과 레코드 구성
# ----------------------------------------------------------------------
def build_record(q: DQuestion, resp: dict) -> dict:
    v = resp.get("validation") or {}
    l5 = v.get("L5") or {}
    return {
        "question_id": q.qid,
        "category": q.category,
        "difficulty": q.difficulty,
        "question": q.text,
        "answer": resp.get("answer") or "",
        "grade": (l5.get("grade") or "").upper(),
        "overall": float(l5.get("overall") or 0.0),
        "sources": [
            {
                "collection": s.get("collection", ""),
                "spec": s.get("spec", ""),
                "section": s.get("section", ""),
                "score": s.get("relevance_score", 0.0),
            }
            for s in (resp.get("sources") or [])
        ],
        "validation_summary": {
            "L1_fallback": (v.get("L1") or {}).get("fallback"),
            "L5_grade": l5.get("grade"),
            "L5_overall": l5.get("overall"),
            "L8_passed": (v.get("L8") or {}).get("passed"),
            "L9_passed": (v.get("L9") or {}).get("passed"),
            "L10_passed": (v.get("L10") or {}).get("passed"),
            "L11_warnings": (v.get("L11") or {}).get("warnings", []),
        },
        "elapsed_seconds": resp.get("elapsed_seconds"),
        "generated_at": datetime.now().isoformat(timespec="seconds"),
    }


# ----------------------------------------------------------------------
# 카테고리 file lock — 동시 워커가 같은 파일에 쓸 때 race 방지
# ----------------------------------------------------------------------
_file_locks: dict[str, threading.Lock] = {}
_file_locks_master = threading.Lock()


def _lock_for(category: str) -> threading.Lock:
    with _file_locks_master:
        lk = _file_locks.get(category)
        if lk is None:
            lk = threading.Lock()
            _file_locks[category] = lk
        return lk


def write_record(record: dict) -> None:
    path = OUT_DIR / f"{record['category']}.jsonl"
    lk = _lock_for(record["category"])
    with lk:
        with path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(record, ensure_ascii=False) + "\n")


# 탈락 레코드 전용 lock (카테고리 무관 단일 파일)
_rejected_lock = threading.Lock()


def init_rejected_file() -> None:
    """실행 시작 시 탈락 파일을 비운다(per-run). summary/progress 와 동일 정책."""
    try:
        with _rejected_lock:
            REJECTED_FILE.write_text("", encoding="utf-8")
    except Exception as e:
        logger.warning("rejected.jsonl 초기화 실패: %s", e)


def write_rejected(record: dict) -> None:
    """검증 탈락 1건을 rejected.jsonl 에 append (qid+reason+grade+fallback+prefilter_score)."""
    try:
        with _rejected_lock:
            with REJECTED_FILE.open("a", encoding="utf-8") as f:
                f.write(json.dumps(record, ensure_ascii=False) + "\n")
    except Exception as e:
        logger.warning("rejected.jsonl 기록 실패 [%s]: %s", record.get("question_id"), e)


def build_rejected(q: "DQuestion", resp: dict | None, reason: str,
                   prefilter_score: float | None) -> dict:
    """탈락 레코드 구성. resp 가 None(예외 발생)이면 검증 필드는 비운다."""
    v = (resp or {}).get("validation") or {}
    l5 = v.get("L5") or {}
    l1 = v.get("L1") or {}
    l11 = v.get("L11") or {}
    return {
        "question_id": q.qid,
        "category": q.category,
        "difficulty": q.difficulty,
        "question": q.text,
        "reason": reason,                              # grade=C / fallback / L11:<tag> / no_validation / error:<...>
        "grade": (l5.get("grade") or "").upper() or None,
        "l5_overall": l5.get("overall"),
        "fallback": l1.get("fallback"),
        "l11_warnings": l11.get("warnings", []),
        "prefilter_score": prefilter_score,            # KB pre-filter 통과 점수 (경계선 여부 진단용)
        "rejected_at": datetime.now().isoformat(timespec="seconds"),
    }


# ----------------------------------------------------------------------
# KB Pre-filter — RAG 검색으로 답변 가능 여부 사전 확인 (L1 fallback 차단)
# ----------------------------------------------------------------------
def _load_prefilter_cache() -> dict[str, float]:
    """qid → max_score 캐시. 재실행 시 중복 임베딩 회피."""
    cache: dict[str, float] = {}
    if not KB_PREFILTER_CACHE.exists():
        return cache
    try:
        with KB_PREFILTER_CACHE.open("r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    row = json.loads(line)
                    qid = row.get("qid")
                    if qid:
                        cache[qid] = float(row.get("max_score") or 0.0)
                except Exception:
                    continue
    except Exception as e:
        logger.warning("prefilter 캐시 로드 실패: %s", e)
    return cache


def _append_prefilter_cache(rows: list[tuple[str, float]]) -> None:
    if not rows:
        return
    try:
        with KB_PREFILTER_CACHE.open("a", encoding="utf-8") as f:
            for qid, ms in rows:
                f.write(json.dumps({"qid": qid, "max_score": ms}) + "\n")
    except Exception as e:
        logger.warning("prefilter 캐시 저장 실패: %s", e)


def _search_max_score(client: httpx.Client, token: str, query: str, top_k: int) -> float:
    """POST /api/v1/search → top_k 결과의 max(fused_score) 반환."""
    r = client.post(
        f"{API_BASE}/search",
        headers={"Authorization": f"Bearer {token}", **INTERNAL_HEADERS},
        json={"query": query, "top_k": top_k},
        timeout=60,
    )
    r.raise_for_status()
    results = r.json().get("results") or []
    return max((float(x.get("fused_score") or 0.0) for x in results), default=0.0)


class _RateLimiter:
    """초당 요청 수(rps) 상한을 거는 스레드 안전 간이 토큰버킷.

    여러 워커가 동시에 acquire() 해도 요청 *시작* 간격을 최소 1/rps 로 벌려
    전체 처리량을 rps 이하로 묶는다(응답은 겹쳐도 무방). rps<=0 이면 무제한.
    """

    def __init__(self, rps: float) -> None:
        self._min_interval = 1.0 / rps if rps and rps > 0 else 0.0
        self._lock = threading.Lock()
        self._next_at = 0.0

    def acquire(self) -> None:
        if self._min_interval <= 0:
            return
        with self._lock:
            now = time.monotonic()
            wait = self._next_at - now
            if wait > 0:
                time.sleep(wait)
                now = self._next_at
            self._next_at = now + self._min_interval


def kb_prefilter(
    questions: list["DQuestion"],
    *,
    threshold: float,
    top_k: int,
    workers: int,
    rps: float = 10.0,
) -> tuple[list["DQuestion"], list["DQuestion"]]:
    """RAG 검색 점수 기반 사전 필터.

    각 질문에 대해 /api/v1/search 호출 → top_k 결과의 max(fused_score) 가 threshold
    미만이면 drop. 캐시(KB_PREFILTER_CACHE)로 재실행 안전.

    Returns: (kept, dropped) 질문 리스트.
    """
    from concurrent.futures import ThreadPoolExecutor, as_completed

    cache = _load_prefilter_cache()
    if cache:
        logger.info("prefilter 캐시 로드: %d qid", len(cache))

    to_query = [q for q in questions if q.qid not in cache]
    logger.info(
        "KB pre-filter: 전체 %d, 캐시 적중 %d, 신규 임베딩 %d (threshold=%.4f, top_k=%d, workers=%d, rps<=%.1f)",
        len(questions), len(questions) - len(to_query), len(to_query),
        threshold, top_k, workers, rps,
    )

    if to_query:
        # /search 는 BGE-M3 임베딩만 사용 (vLLM 호출 없음). 동시 워커로 지연을 가리되,
        # 요청 시작은 rate limiter 로 초당 rps 이하로 묶어 서버 prefilter 부하를 제한.
        # 새 token 발급 (메인 토큰과 분리해 401 시 distillation 본 작업과 간섭 없음)
        limiter = _RateLimiter(rps)
        with httpx.Client(http2=False, timeout=120) as client:
            token = login(client)

            t0 = time.time()
            new_rows: list[tuple[str, float]] = []
            errors = 0
            done = 0

            def _score_one(q):
                try:
                    limiter.acquire()  # 초당 rps 이하로 요청 시작 간격 확보
                    return q.qid, _search_max_score(client, token, q.text, top_k)
                except Exception as e:
                    return q.qid, ("ERR", str(e)[:120])

            with ThreadPoolExecutor(max_workers=workers) as ex:
                futs = [ex.submit(_score_one, q) for q in to_query]
                for fut in as_completed(futs):
                    if _stop_event.is_set():
                        break
                    qid, val = fut.result()
                    done += 1
                    if isinstance(val, tuple) and val[0] == "ERR":
                        errors += 1
                        # 일시적 오류(서버 재시작 등) 가능 → 캐시 안 함, drop 처리만.
                        # 다음 런에서 자동 재시도된다.
                        cache[qid] = 0.0
                    else:
                        cache[qid] = float(val)
                        new_rows.append((qid, float(val)))
                    if done % 500 == 0:
                        # 주기적 flush — 중단 안전
                        _append_prefilter_cache(new_rows)
                        new_rows = []
                        rate = done / max(time.time() - t0, 1e-6)
                        eta = (len(to_query) - done) / max(rate, 1e-6)
                        logger.info(
                            "prefilter %d/%d (%.1f%%) — %.1f q/s, ETA %s, 에러 %d",
                            done, len(to_query), 100 * done / len(to_query),
                            rate, _fmt_eta(eta), errors,
                        )
            _append_prefilter_cache(new_rows)
            elapsed = time.time() - t0
            logger.info(
                "prefilter 완료 — %d 건 임베딩, %.1fs, %.1f q/s, 에러 %d",
                done, elapsed, done / max(elapsed, 1e-6), errors,
            )

    kept: list["DQuestion"] = []
    dropped: list["DQuestion"] = []
    by_cat_kept: dict[str, int] = {}
    by_cat_total: dict[str, int] = {}
    for q in questions:
        by_cat_total[q.category] = by_cat_total.get(q.category, 0) + 1
        if cache.get(q.qid, 0.0) >= threshold:
            kept.append(q)
            by_cat_kept[q.category] = by_cat_kept.get(q.category, 0) + 1
        else:
            dropped.append(q)

    logger.info("=== KB pre-filter 결과 ===")
    logger.info(
        "총 %d → 채택 %d (%.1f%%) / drop %d (%.1f%%)",
        len(questions), len(kept), 100 * len(kept) / max(len(questions), 1),
        len(dropped), 100 * len(dropped) / max(len(questions), 1),
    )
    for cat in sorted(by_cat_total):
        tot = by_cat_total[cat]
        kp = by_cat_kept.get(cat, 0)
        logger.info(
            "  %-25s %5d → %5d 채택 (%5.1f%%)",
            cat, tot, kp, 100 * kp / max(tot, 1),
        )
    return kept, dropped


# ----------------------------------------------------------------------
# 진행률 관리
# ----------------------------------------------------------------------
class Progress:
    def __init__(self, total: int) -> None:
        self.total = total
        self.lock = threading.Lock()
        self.processed = 0
        self.passed = 0
        self.failed = 0
        self.errors = 0
        self.by_category: dict[str, dict[str, int]] = {}
        self.t0 = time.time()

    def tick(self, category: str, *, passed: bool, error: bool = False) -> None:
        with self.lock:
            self.processed += 1
            cat = self.by_category.setdefault(category, {"processed": 0, "passed": 0, "errors": 0})
            cat["processed"] += 1
            if error:
                self.errors += 1
                cat["errors"] += 1
            elif passed:
                self.passed += 1
                cat["passed"] += 1
            else:
                self.failed += 1
            if self.processed % 10 == 0 or self.processed == self.total:
                elapsed = time.time() - self.t0
                rate = self.processed / max(elapsed, 1e-6)
                eta = (self.total - self.processed) / max(rate, 1e-6)
                logger.info(
                    "진행 %d/%d (%.1f%%) — 채택 %d, 탈락 %d, 오류 %d — %.1f q/s, ETA %s",
                    self.processed, self.total, 100 * self.processed / self.total,
                    self.passed, self.failed, self.errors,
                    rate, _fmt_eta(eta),
                )
            # 진행 상태 파일 (resume / 모니터링용)
            if self.processed % 50 == 0 or self.processed == self.total:
                self._save()

    def _save(self) -> None:
        try:
            with PROGRESS_FILE.open("w", encoding="utf-8") as f:
                json.dump({
                    "total": self.total,
                    "processed": self.processed,
                    "passed": self.passed,
                    "failed": self.failed,
                    "errors": self.errors,
                    "by_category": self.by_category,
                    "elapsed_seconds": round(time.time() - self.t0, 1),
                    "updated_at": datetime.now().isoformat(timespec="seconds"),
                }, f, ensure_ascii=False, indent=2)
        except Exception as e:
            logger.warning("progress.json 저장 실패: %s", e)

    def save_summary(self) -> None:
        elapsed = time.time() - self.t0
        with SUMMARY_FILE.open("w", encoding="utf-8") as f:
            json.dump({
                "total": self.total,
                "processed": self.processed,
                "passed": self.passed,
                "failed": self.failed,
                "errors": self.errors,
                "pass_rate": self.passed / max(self.processed, 1),
                "by_category": self.by_category,
                "elapsed_seconds": round(elapsed, 1),
                "finished_at": datetime.now().isoformat(timespec="seconds"),
            }, f, ensure_ascii=False, indent=2)


def _fmt_eta(seconds: float) -> str:
    if seconds < 60:
        return f"{seconds:.0f}s"
    if seconds < 3600:
        return f"{seconds/60:.1f}m"
    if seconds < 86400:
        return f"{seconds/3600:.1f}h"
    return f"{seconds/86400:.1f}d"


# ----------------------------------------------------------------------
# 워커 스레드
# ----------------------------------------------------------------------
_stop_event = threading.Event()


def _wait_for_server_back(client: httpx.Client, worker_id: int) -> None:
    """FastAPI 가 다시 받기 시작할 때까지 대기. 매일 03:00 maintenance_window /
    06:00 korean_news 때 서버가 ~10분간 정지하므로 그동안 큐를 소진하지 않도록 정지.

    중요: 끊긴 client 의 connection pool 이 stale 해 재연결이 안 되는 케이스가 있어
    매 poll 마다 새 httpx.Client 로 health 를 확인한다.
    """
    # 가벼운 /health 는 RAG 미준비 상태에서도 200 → 너무 일찍 재개될 수 있다.
    # 작업 재개는 RAG 가 실제로 떠야 의미 있으므로 readiness 게이트(/health/ready)를 본다.
    health_url = f"{API_BASE.replace('/api/v1', '')}/api/v1/health/ready"
    backoff = 10
    while not _stop_event.is_set():
        try:
            with httpx.Client(http2=False, timeout=10) as probe:
                r = probe.get(health_url)
                if r.status_code == 200:
                    logger.info("worker %d: 서버 복귀 감지 — 작업 재개", worker_id)
                    return
        except Exception:
            pass
        time.sleep(backoff)
        backoff = min(backoff + 10, 60)  # 10s → 60s 까지 증가


def worker_loop(
    worker_id: int,
    q: queue.Queue,
    progress: Progress,
    min_grade: str,
    dry_run: bool,
    fast_validation: bool = True,
    prefilter_scores: dict[str, float] | None = None,
) -> None:
    prefilter_scores = prefilter_scores or {}
    client = httpx.Client(http2=False, timeout=REQUEST_TIMEOUT_S)
    try:
        # 메인 스레드에서 발급해 둔 공유 토큰 사용 (모든 워커가 동시 로그인하지 않도록)
        try:
            token = get_shared_token(client)
        except Exception as e:
            logger.error("worker %d: 초기 토큰 획득 실패 — 종료: %s", worker_id, e)
            return
        while not _stop_event.is_set():
            try:
                dq: DQuestion = q.get(timeout=1.0)
            except queue.Empty:
                if _stop_event.is_set():
                    break
                continue
            try:
                if dry_run:
                    record = {
                        "question_id": dq.qid,
                        "category": dq.category,
                        "difficulty": dq.difficulty,
                        "question": dq.text,
                        "answer": "[DRY_RUN]",
                        "grade": "A",
                        "overall": 0.95,
                        "sources": [],
                        "validation_summary": {},
                        "elapsed_seconds": 0.0,
                        "generated_at": datetime.now().isoformat(timespec="seconds"),
                    }
                    write_record(record)
                    progress.tick(dq.category, passed=True)
                else:
                    resp = ask(client, token, dq.text, fast_validation=fast_validation)
                    ok, reason = is_passing(resp.get("validation"), min_grade=min_grade)
                    if ok:
                        write_record(build_record(dq, resp))
                        progress.tick(dq.category, passed=True)
                    else:
                        progress.tick(dq.category, passed=False)
                        write_rejected(build_rejected(
                            dq, resp, reason, prefilter_scores.get(dq.qid)))
                        logger.debug("탈락 [%s] qid=%s: %s", dq.category, dq.qid, reason)
            except httpx.HTTPStatusError as e:
                status_code = e.response.status_code if e.response is not None else None
                # 429 레이트리밋 → 백오프 후 큐로 반환(유실 방지). 진행 카운터 증가 안 함.
                # (정상 동작 시엔 X-Internal-Token 면제로 429 가 발생하지 않음 — 안전망)
                if status_code == 429:
                    logger.warning("worker %d: 429 레이트리밋 — 5s 후 재시도 큐로 반환 [%s]",
                                   worker_id, dq.qid)
                    time.sleep(5)
                    try:
                        q.put(dq)
                    except Exception:
                        pass
                    continue
                # 401 인증 만료 → 공유 토큰 갱신
                if status_code == 401:
                    try:
                        token = refresh_shared_token(client)
                        logger.info("worker %d 토큰 재발급", worker_id)
                    except Exception as e2:
                        logger.warning("worker %d 토큰 재발급 실패: %s", worker_id, e2)
                progress.tick(dq.category, passed=False, error=True)
                write_rejected(build_rejected(
                    dq, None, f"error:http_{status_code}", prefilter_scores.get(dq.qid)))
                logger.warning("HTTP 오류 [%s]: %s", dq.qid, e)
            except (httpx.ConnectError, httpx.RemoteProtocolError) as e:
                # 서버 다운 (maintenance window 등) — 큐 소진 방지: 질문을 다시 큐에 넣고
                # 서버 복귀 대기. 진행 카운터는 증가시키지 않음.
                logger.warning("worker %d: 서버 연결 실패 — 작업 재시도 큐로 반환: %s",
                               worker_id, str(e)[:120])
                try:
                    q.put(dq)  # 다시 처리하도록 반환
                except Exception:
                    pass
                _wait_for_server_back(client, worker_id)
                # 끊겼던 client 의 connection pool 이 stale 할 수 있으니 교체
                try:
                    client.close()
                except Exception:
                    pass
                client = httpx.Client(http2=False, timeout=REQUEST_TIMEOUT_S)
                # 서버 돌아오면 토큰도 다시 발급
                try:
                    token = refresh_shared_token(client)
                except Exception as e2:
                    logger.warning("worker %d 토큰 재발급 실패: %s", worker_id, e2)
            except Exception as e:
                progress.tick(dq.category, passed=False, error=True)
                write_rejected(build_rejected(
                    dq, None, f"error:{type(e).__name__}", prefilter_scores.get(dq.qid)))
                logger.warning("질의 오류 [%s]: %s", dq.qid, str(e)[:200])
            finally:
                q.task_done()
    finally:
        client.close()


# ----------------------------------------------------------------------
# 메인
# ----------------------------------------------------------------------
def _handle_signal(signum, frame) -> None:  # noqa: ANN001
    logger.info("시그널 %s 수신 → 종료 요청 (진행 중 큐는 비울 때까지 대기)", signum)
    _stop_event.set()


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--per-category", type=int, default=2500, help="카테고리당 질문 수 (default 2500)")
    parser.add_argument("--workers", type=int, default=5, help="동시 워커 (default 5 — vLLM continuous batching 활용)")
    parser.add_argument("--full-validation", action="store_true", help="L1~L11 풀 검증 (느림). 기본은 fast_validation=True 로 L1·L3·L5 만 적용.")
    parser.add_argument("--categories", type=str, default="", help="콤마 구분 카테고리 화이트리스트 (없으면 전체)")
    parser.add_argument("--min-grade", choices=("A", "B"), default="B", help="최소 등급 (default B → A·B 채택)")
    parser.add_argument("--dry-run", action="store_true", help="API 호출 없이 질문만 생성")
    parser.add_argument("--limit", type=int, default=0, help="총 처리 상한 (디버그용, 0=무제한)")
    parser.add_argument("--no-kb-prefilter", dest="kb_prefilter", action="store_false",
                        help="RAG 사전 필터 비활성 (모든 질문 그대로 큐 투입)")
    parser.add_argument("--kb-threshold", type=float, default=KB_PREFILTER_THRESHOLD_DEFAULT,
                        help=f"prefilter 임계값 (default {KB_PREFILTER_THRESHOLD_DEFAULT}, "
                             "서버 RAG_RELEVANCE_THRESHOLD 와 동일)")
    parser.add_argument("--kb-top-k", type=int, default=3, help="prefilter 검색 top_k (default 3)")
    parser.add_argument("--kb-prefilter-workers", type=int, default=8,
                        help="prefilter 동시 워커 (default 8, BGE-M3 임베딩만이라 5~10이 적당)")
    parser.add_argument("--kb-prefilter-rps", type=float, default=10.0,
                        help="prefilter 초당 요청 상한 (default 10, 0=무제한). 워커가 많아도 이 값으로 부하를 묶는다.")
    parser.set_defaults(kb_prefilter=True)
    args = parser.parse_args()

    log_file = setup_logging()
    logger.info("로그 파일: %s", log_file)
    logger.info("출력 디렉토리: %s", OUT_DIR)

    cats: list[str] = CATEGORIES if not args.categories else [c.strip() for c in args.categories.split(",") if c.strip()]
    bad = [c for c in cats if c not in CATEGORIES]
    if bad:
        logger.error("알 수 없는 카테고리: %s", bad)
        return 2

    logger.info("카테고리 %d 개 × %d 질문 = %d (제외 후)",
                len(cats), args.per_category, len(cats) * args.per_category)

    # 질문 생성 + 이미 처리된 qid skip
    work: list[DQuestion] = []
    for cat in cats:
        qs = generate_for_category(cat, args.per_category)
        already = load_processed_qids(cat)
        if already:
            qs = [q for q in qs if q.qid not in already]
            logger.info("  %s: 기존 %d 건 skip, 남은 %d", cat, len(already), len(qs))
        work.extend(qs)

    if args.limit > 0:
        work = work[:args.limit]

    if not work:
        logger.info("처리할 질문이 없습니다 (모두 완료된 상태).")
        return 0

    # 시그널 핸들러 (prefilter 도중에도 동작하도록 먼저 등록)
    signal.signal(signal.SIGTERM, _handle_signal)
    signal.signal(signal.SIGINT, _handle_signal)

    # 메인 스레드에서 미리 한 번 로그인 — 워커들이 동시 로그인해 서버 과부하를
    # 일으키는 것을 방지. 실패하면 즉시 종료.
    if not args.dry_run:
        try:
            with httpx.Client(http2=False, timeout=REQUEST_TIMEOUT_S) as c:
                get_shared_token(c)
            logger.info("초기 인증 토큰 발급 완료")
        except Exception as e:
            logger.error("초기 인증 실패 — 종료: %s", e)
            return 3

    # KB pre-filter: RAG 검색 점수 기반 사전 차단. dry-run 모드에선 비활성.
    if args.kb_prefilter and not args.dry_run:
        kept, dropped = kb_prefilter(
            work,
            threshold=args.kb_threshold,
            top_k=args.kb_top_k,
            workers=args.kb_prefilter_workers,
            rps=args.kb_prefilter_rps,
        )
        if _stop_event.is_set():
            logger.info("prefilter 중단 시그널 감지 → 종료")
            return 0
        work = kept

    if not work:
        logger.info("prefilter 후 남은 질문이 없습니다 — 종료.")
        return 0

    logger.info("처리 대상: %d 질문 (워커 %d, min_grade=%s)",
                len(work), args.workers, args.min_grade)

    # prefilter 점수 맵 — 탈락 레코드에 통과 점수를 함께 남겨 "경계선 여부"를 진단.
    prefilter_scores = _load_prefilter_cache() if not args.dry_run else {}

    # 탈락 파일 초기화 (per-run). dry-run 은 탈락이 없으므로 건드리지 않음.
    if not args.dry_run:
        init_rejected_file()

    # 큐 + 워커
    q: queue.Queue[DQuestion] = queue.Queue(maxsize=args.workers * 4)
    progress = Progress(total=len(work))

    fast_validation = not args.full_validation
    logger.info("검증 모드: %s", "fast (L1·L3·L5)" if fast_validation else "full (L1~L11)")

    threads: list[threading.Thread] = []
    for i in range(args.workers):
        t = threading.Thread(
            target=worker_loop,
            args=(i, q, progress, args.min_grade, args.dry_run, fast_validation,
                  prefilter_scores),
            name=f"distill-{i}", daemon=True,
        )
        t.start()
        threads.append(t)

    # 큐 채우기 (블로킹)
    for dq in work:
        if _stop_event.is_set():
            break
        q.put(dq)

    q.join()
    _stop_event.set()
    for t in threads:
        t.join(timeout=5)

    progress.save_summary()
    logger.info("완료 — 채택 %d / 처리 %d (%.1f%%), 오류 %d",
                progress.passed, progress.processed,
                100 * progress.passed / max(progress.processed, 1),
                progress.errors)
    logger.info("출력: %s/*.jsonl", OUT_DIR)
    logger.info("요약: %s", SUMMARY_FILE)
    return 0


if __name__ == "__main__":
    sys.exit(main())
