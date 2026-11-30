"""검색 실패 쿼리에서 약어 매핑·spec-topic boost를 자동 학습.

출력:
- `acronym_registry_learned.py` — 저신뢰 답변에서 반복 등장하는 미확인 약어 중
  LLM이 실제 통신 용어로 판정한 것만 자동 등록
- `data/learned_expansions.json` — 쿼리 확장 매핑
- `logs/query_learner.log` — 시도/검증/등록 상세

리팩터 포인트 (2026-04):
- rag_service 싱글턴 의존 제거 (maintenance 모드에서 FastAPI 미기동 상태 대응)
- LLM 검증 레이어 추가 (`_validate_with_llm`) — 코퍼스에 등장한다고 해서
  반드시 정규 약어는 아니므로 LLM에 최종 판정을 위임
"""

from __future__ import annotations

import json
import logging
import re
import time
from collections import Counter, defaultdict
from pathlib import Path

from .quality_monitor import quality_monitor

logger = logging.getLogger("qubi.query_learner")

PROJECT_ROOT = Path(__file__).resolve().parents[4]
LEARNED_PATH = PROJECT_ROOT / "src" / "qubi" / "core" / "verification" / "acronym_registry_learned.py"
LOG_PATH = PROJECT_ROOT / "logs" / "query_learner.log"
LEARNED_EXPANSIONS_PATH = PROJECT_ROOT / "data" / "learned_expansions.json"

VLLM_URL = "http://localhost:8001/v1/chat/completions"
VLLM_MODEL = "data/training/qwen3-32b-telecom-merged-v5"
VLLM_TIMEOUT = 30


# ----------------------------------------------------------------------
# 메인 엔트리
# ----------------------------------------------------------------------
def learn(min_count: int = 3, max_llm_checks: int = 30) -> dict:
    """학습 사이클.

    1. find_common_gaps 로 unknown_acronyms 빈도 수집
    2. 기존 레지스트리 등록분 제외
    3. 각 후보에 대해 LLM 검증 — 실제 통신 약어면 pass
    4. pass 된 약어를 `acronym_registry_learned.py` 에 append
    5. query expansion (`learned_expansions.json`) 도 갱신
    """
    from qubi.core.verification.acronym_registry import KNOWN_3GPP_ACRONYMS

    gaps = quality_monitor.find_common_gaps(limit=200)
    unknown = [(a, c) for a, c in (gaps.get("unknown_acronyms") or []) if c >= min_count]
    unknown = unknown[:max_llm_checks]

    # 이미 등록된 건 제외
    candidates = [(a, c) for a, c in unknown if a.upper() not in KNOWN_3GPP_ACRONYMS]

    # 저신뢰 답변 샘플 수집 (약어별 context)
    rec_low = quality_monitor.recent_low_conf(limit=300)
    # 검색 실패(l1_fallback=1) 쿼리 — 등급 상관없이 소스 부족으로 찍힌 모든 쿼리
    # query expansion 학습의 primary 재료.
    failed_searches = quality_monitor.recent_failed_searches(days=14, limit=300)
    ctx_map = _build_acronym_contexts(candidates, rec_low)

    result = {
        "ts": time.time(),
        "candidates": [a for a, _ in candidates],
        "checked": 0,
        "llm_accepted": [],
        "llm_rejected": [],
        "llm_errors": [],
        "added_count": 0,
        "expansions_added": 0,
    }

    accepted: list[tuple[str, str]] = []  # (acronym, definition)
    for acr, cnt in candidates:
        result["checked"] += 1
        ctx = ctx_map.get(acr.upper()) or []
        try:
            verdict, definition = _validate_with_llm(acr, ctx)
        except Exception as e:
            logger.warning("LLM validate %s: %s", acr, e)
            result["llm_errors"].append({"acronym": acr, "error": str(e)})
            continue
        if verdict:
            accepted.append((acr, definition))
            result["llm_accepted"].append({"acronym": acr, "count": cnt, "definition": definition})
        else:
            result["llm_rejected"].append({"acronym": acr, "count": cnt, "note": definition})

    if accepted:
        _append_to_learned_registry([a for a, _ in accepted])
        result["added_count"] = len(accepted)
        logger.info("Registered %d acronyms via LLM: %s",
                    len(accepted), [a for a, _ in accepted])

    # 쿼리 확장 매핑도 갱신 (검증된 약어 + 정의 + 검색 실패 쿼리 분석)
    result["expansions_added"] = _update_learned_expansions(
        accepted, rec_low, failed_searches
    )
    result["failed_search_count"] = len(failed_searches)

    # 로그
    LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
    with LOG_PATH.open("a", encoding="utf-8") as f:
        f.write(json.dumps(result, ensure_ascii=False, default=str) + "\n")
    return result


# ----------------------------------------------------------------------
# LLM 검증
# ----------------------------------------------------------------------
_LLM_SYSTEM = (
    "You are a strict vocabulary referee for telecom standards. "
    "Given a candidate token and context snippets, decide whether the token is a "
    "legitimate, widely-used acronym in 3GPP / IETF / ITU-R / O-RAN / IEEE standards. "
    "Reject hallucinated, made-up, or ambiguous single-letter tokens. "
    "Respond ONLY in JSON: {\"valid\": true|false, \"definition\": \"<short expansion or empty>\"}."
)


def _validate_with_llm(acronym: str, contexts: list[str]) -> tuple[bool, str]:
    """vLLM에 약어 유효성 판정 요청.

    Returns: (valid, definition_or_reason)
    - valid=True: 정규 통신 약어로 판정 → learned_registry 등록
    - valid=False: 정규 아님 → 스킵
    """
    import urllib.request

    ctx_text = "\n".join(f"- {c[:300]}" for c in contexts[:5]) or "(no context)"
    user = (
        f"Candidate acronym: {acronym}\n\n"
        f"Context excerpts where it appeared:\n{ctx_text}\n\n"
        "Is this a real, widely-used acronym in telecom standards? "
        "Respond in JSON only."
    )
    payload = {
        "model": VLLM_MODEL,
        "messages": [
            {"role": "system", "content": _LLM_SYSTEM},
            {"role": "user", "content": user},
        ],
        "temperature": 0.0,
        "max_tokens": 80,
    }
    req = urllib.request.Request(
        VLLM_URL,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=VLLM_TIMEOUT) as resp:
        raw = resp.read().decode("utf-8")
    data = json.loads(raw)
    content = data["choices"][0]["message"]["content"]
    # JSON 추출 (모델이 앞뒤에 텍스트를 섞을 가능성)
    m = re.search(r"\{[^{}]*\}", content, re.S)
    if not m:
        raise ValueError(f"no JSON in LLM response: {content[:200]}")
    obj = json.loads(m.group(0))
    return bool(obj.get("valid", False)), str(obj.get("definition", ""))


# ----------------------------------------------------------------------
# 컨텍스트 수집
# ----------------------------------------------------------------------
def _build_acronym_contexts(
    candidates: list[tuple[str, int]],
    rec_low: list[dict],
) -> dict[str, list[str]]:
    """저신뢰 답변의 query + 저장된 validation_json 에서 약어가 등장한
    스니펫을 뽑아 컨텍스트로 구성."""
    names = {a.upper() for a, _ in candidates}
    out: dict[str, list[str]] = defaultdict(list)

    for r in rec_low:
        q = r.get("query") or ""
        qu = q.upper()
        for acr in names:
            if acr in qu:
                out[acr].append(f"Q: {q}")

    # quality_log 의 validation_json 에서 답변 본문/소스도 조회
    import sqlite3
    from .quality_monitor import DEFAULT_DB_PATH
    db = DEFAULT_DB_PATH
    if db.exists():
        cutoff = time.time() - 30 * 86400
        try:
            with sqlite3.connect(db) as conn:
                conn.row_factory = sqlite3.Row
                rows = conn.execute(
                    "SELECT answer, validation_json FROM quality_log "
                    "WHERE timestamp >= ? AND l5_grade IN ('C','D','F') "
                    "ORDER BY timestamp DESC LIMIT 500",
                    (cutoff,),
                ).fetchall()
            for row in rows:
                ans = (row["answer"] or "").upper()
                for acr in names:
                    if acr in ans and len(out[acr]) < 5:
                        # 약어 주변 120자 스니펫
                        i = ans.find(acr)
                        s = max(0, i - 80)
                        e = min(len(ans), i + 120)
                        out[acr].append(row["answer"][s:e])
        except Exception as e:
            logger.warning("ctx collect failed: %s", e)

    return out


# ----------------------------------------------------------------------
# 레지스트리 쓰기
# ----------------------------------------------------------------------
def _append_to_learned_registry(acronyms: list[str]) -> None:
    """기존 learned 레지스트리에 append (중복 제거)."""
    existing: set[str] = set()
    if LEARNED_PATH.exists():
        try:
            text = LEARNED_PATH.read_text(encoding="utf-8")
            for m in re.finditer(r"'([A-Za-z0-9/\-+]+)'", text):
                existing.add(m.group(1))
        except Exception:
            pass

    merged = sorted(existing | set(acronyms))
    content = [
        '"""자동 학습된 3GPP 약어 (query_learner 출력). 수동 수정 금지."""',
        "",
        "from __future__ import annotations",
        "",
        "LEARNED_ACRONYMS: frozenset[str] = frozenset({",
    ]
    for i in range(0, len(merged), 10):
        batch = merged[i:i + 10]
        content.append("    " + ", ".join(f"'{a}'" for a in batch) + ",")
    content.append("})")
    content.append("")
    LEARNED_PATH.write_text("\n".join(content), encoding="utf-8")


# ----------------------------------------------------------------------
# Query expansion 매핑 (검색 실패 쿼리 → 확장)
# ----------------------------------------------------------------------
def _update_learned_expansions(
    accepted: list[tuple[str, str]],
    rec_low: list[dict],
    failed_searches: list[dict] | None = None,
) -> int:
    """LLM 통과 약어 + 검색 실패 쿼리 분석을 `learned_expansions.json`에 merge.

    재료:
      (1) accepted — LLM이 정규 약어로 인정한 후보 + 정의
      (2) rec_low — C/D/F 등급 저신뢰 샘플 (한-영 페어 추출용)
      (3) failed_searches — l1_fallback=1 쿼리 (등급 무관; 검색 실패 전용 재료)

    포맷: {"lowercase_key": ["확장어1", ...]}
    rag_service._expand_query() 가 _TERM_EXPANSIONS 와 함께 로드.
    """
    LEARNED_EXPANSIONS_PATH.parent.mkdir(parents=True, exist_ok=True)

    existing: dict[str, list[str]] = {}
    if LEARNED_EXPANSIONS_PATH.exists():
        try:
            existing = json.loads(LEARNED_EXPANSIONS_PATH.read_text(encoding="utf-8"))
        except Exception:
            existing = {}

    added = 0

    def _add(key: str, val: str) -> None:
        nonlocal added
        key = key.lower()
        if key not in existing:
            existing[key] = [val]
            added += 1
        elif val not in existing[key]:
            existing[key].append(val)
            added += 1

    # (1) LLM 통과 약어 — 약어 + 정의(있으면)
    for acr, defn in accepted:
        _add(acr, acr)
        if defn and len(defn) < 60:
            _add(acr, defn)

    # (2+3) 한-영 페어 빈도 집계 — 한국어 일반 단어는 stopword 로 제외,
    # 영어는 ≥3자 약어만(한글자/2자 모호 토큰 배제).
    ko_stop = {
        "만약", "어떻게", "해결책", "수정", "방법", "경우", "부분", "내용",
        "기술적", "조언", "의견", "질문", "답변", "예시", "상황", "현재",
        "지금", "이후", "이전", "모든", "다른", "가장", "매우", "특히",
        "기반", "흐름", "절차",
    }
    # 한국어 조사/어미로 끝나는 복합 토큰 — 단독 명사가 아님
    ko_suffix_bad = ("에", "은", "는", "을", "를", "의", "도", "과", "와",
                     "된", "될", "할", "한", "자", "고", "면", "서")
    en_min_len = 3

    def _ko_tokens(q: str) -> list[str]:
        # 비활성화: 전체쌍 한-영 공출현 학습이 흔한단어->무관 약어 blob garbage 를 양산.
        # (ko_stop/접미사 가드로 부족) 한->영 확장은 _TERM_EXPANSIONS 수동 큐레이션으로 대체.
        return []
        out = []
        for t in re.findall(r"[가-힣]{2,6}", q):
            if t in ko_stop:
                continue
            if t.endswith(ko_suffix_bad) and len(t) >= 3:
                continue
            out.append(t)
        return out

    def _en_tokens(q: str) -> list[str]:
        return [t for t in re.findall(r"[A-Z][A-Z0-9\-]{%d,9}" % (en_min_len - 1), q)]

    pair_counter: Counter = Counter()
    for r in rec_low:
        q = r.get("query") or ""
        for ko in _ko_tokens(q):
            for en in _en_tokens(q):
                pair_counter[(ko, en)] += 1
    for (ko, en), cnt in pair_counter.items():
        if cnt >= 2:
            _add(ko, en)

    # failed_searches — 검색 실패 쿼리 페어도 빈도 ≥2 만 (잡음 억제)
    if failed_searches:
        failed_pair_counter: Counter = Counter()
        for r in failed_searches:
            q = r.get("query") or ""
            for ko in _ko_tokens(q):
                for en in _en_tokens(q):
                    failed_pair_counter[(ko, en)] += 1
        for (ko, en), cnt in failed_pair_counter.items():
            if cnt >= 2:
                _add(ko, en)

        # 영문 약어만 있는 실패 쿼리 — 확장어 자체를 등록 (identity)
        en_counter: Counter = Counter()
        for r in failed_searches:
            for en in _en_tokens(r.get("query") or ""):
                en_counter[en] += 1
        for en, cnt in en_counter.items():
            if cnt >= 2:
                _add(en, en)

    if added:
        LEARNED_EXPANSIONS_PATH.write_text(
            json.dumps(existing, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        logger.info("learned_expansions updated: +%d entries (total %d, failed_searches=%d)",
                    added, len(existing), len(failed_searches or []))
    return added
