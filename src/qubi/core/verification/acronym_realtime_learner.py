"""실시간 약어 자동 학습.

답변에 미확인 약어가 등장하면 즉시 LLM 으로 정의 검증 → 유효하면 즉각
`acronym_registry_learned.LEARNED_ACRONYMS` 파일에 append (cron 대기 없이).

설계 메모:
- 모듈 reload 비용 회피 → 디스크 파일에 append + 메모리 set 도 즉시 업데이트.
- 동시성: 파일 lock 으로 동시 쓰기 방지 (락 실패 시 skip).
- 안전장치: 일일 추가 cap 50 — 폭주 방지.
- LLM 검증 결과 'fact' 응답만 등록.
"""

from __future__ import annotations

import datetime
import fcntl
import json
import logging
import re
import time
from pathlib import Path

import httpx

logger = logging.getLogger("qubi.acronym_realtime")

PROJECT_ROOT = Path(__file__).resolve().parents[4]
REGISTRY_FILE = Path(__file__).parent / "acronym_registry_learned.py"
LOG_FILE = PROJECT_ROOT / "logs" / "acronym_realtime.log"
DAILY_CAP_FILE = PROJECT_ROOT / "data" / "acronym_realtime_daily.json"

VLLM_URL = "http://localhost:8001/v1/chat/completions"
VLLM_MODEL = "data/training/qwen3-32b-telecom-merged-v5"

DAILY_CAP = 50
LLM_TIMEOUT = 12

SYSTEM_PROMPT = (
    "당신은 통신/3GPP/IETF/ITU/O-RAN 도메인 전문가입니다. "
    "사용자가 약어와 그 등장 맥락 1문장을 제시하면, "
    "이 약어가 통신 표준 또는 일반 통신 공학에 실재하는지 평가하세요.\n"
    "출력 규칙: 첫 줄에 다음 중 하나만 답:\n"
    "  - VALID: <한 줄 정의 (영어 풀이)>\n"
    "  - INVALID\n"
    "  - UNKNOWN\n"
    "다른 설명 추가 금지. 추측 금지 — 100% 확실한 표준 약어만 VALID."
)

_VALID_RE = re.compile(r"^VALID\s*[:：-]\s*(?P<def>.+)$", re.IGNORECASE)
_INVALID_RE = re.compile(r"^INVALID\b", re.IGNORECASE)


def _load_daily_state() -> dict:
    if not DAILY_CAP_FILE.exists():
        return {"date": datetime.date.today().isoformat(), "count": 0, "added": []}
    try:
        s = json.loads(DAILY_CAP_FILE.read_text(encoding="utf-8"))
        if s.get("date") != datetime.date.today().isoformat():
            return {"date": datetime.date.today().isoformat(), "count": 0, "added": []}
        return s
    except Exception:
        return {"date": datetime.date.today().isoformat(), "count": 0, "added": []}


def _save_daily_state(state: dict) -> None:
    DAILY_CAP_FILE.parent.mkdir(parents=True, exist_ok=True)
    DAILY_CAP_FILE.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")


def _read_registry_set() -> set[str]:
    """registry 파일에서 현재 약어 집합을 읽어옴 (모듈 cache 우회)."""
    try:
        text = REGISTRY_FILE.read_text(encoding="utf-8")
    except Exception:
        return set()
    # frozenset({'X', 'Y'}) 패턴에서 quoted strings 추출
    out: set[str] = set()
    in_set = False
    for line in text.splitlines():
        if "frozenset({" in line:
            in_set = True
        if in_set:
            for m in re.finditer(r"['\"]([A-Za-z][A-Za-z0-9\-_/]+)['\"]", line):
                out.add(m.group(1))
            if "})" in line:
                break
    return out


def _append_to_registry(acronym: str) -> bool:
    """registry 파일을 read-modify-write 하여 약어 추가. 중복은 skip.

    파일 lock 으로 동시 쓰기 방지.
    """
    try:
        with REGISTRY_FILE.open("r+", encoding="utf-8") as f:
            try:
                fcntl.flock(f.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError:
                logger.warning("registry lock 실패 — skip %s", acronym)
                return False

            text = f.read()
            # 이미 존재 시 skip
            if f"'{acronym}'" in text or f'"{acronym}"' in text:
                fcntl.flock(f.fileno(), fcntl.LOCK_UN)
                return False

            # frozenset({...}) 닫는 위치 직전에 추가
            new_text = re.sub(
                r"(LEARNED_ACRONYMS:\s*frozenset\[str\]\s*=\s*frozenset\(\{)([^}]*)(\}\))",
                lambda m: m.group(1) + m.group(2).rstrip().rstrip(",") +
                          (f", '{acronym}'" if m.group(2).strip() else f"'{acronym}'") + m.group(3),
                text, count=1,
            )
            if new_text == text:
                fcntl.flock(f.fileno(), fcntl.LOCK_UN)
                return False
            f.seek(0)
            f.write(new_text)
            f.truncate()
            fcntl.flock(f.fileno(), fcntl.LOCK_UN)
        return True
    except Exception as e:
        logger.warning("registry 쓰기 실패: %s", e)
        return False


def _llm_validate(acronym: str, context: str) -> tuple[str, str]:
    """vLLM 호출 → ('valid'|'invalid'|'unknown', definition)."""
    try:
        with httpx.Client(timeout=LLM_TIMEOUT) as c:
            r = c.post(
                VLLM_URL,
                json={
                    "model": VLLM_MODEL,
                    "messages": [
                        {"role": "system", "content": SYSTEM_PROMPT},
                        {"role": "user", "content": f"약어: {acronym}\n맥락: {context[:300]}"},
                    ],
                    "max_tokens": 64,
                    "temperature": 0.0,
                },
            )
        if r.status_code != 200:
            return "unknown", ""
        txt = (r.json()["choices"][0]["message"]["content"] or "").strip()
        first_line = txt.splitlines()[0] if txt else ""
        m = _VALID_RE.match(first_line)
        if m:
            return "valid", m.group("def").strip()[:200]
        if _INVALID_RE.match(first_line):
            return "invalid", ""
        return "unknown", ""
    except Exception as e:
        logger.warning("LLM acronym validate 실패: %s", e)
        return "unknown", ""


def _append_log(entry: dict) -> None:
    LOG_FILE.parent.mkdir(parents=True, exist_ok=True)
    with LOG_FILE.open("a", encoding="utf-8") as f:
        f.write(json.dumps(entry, ensure_ascii=False, default=str) + "\n")


# 메모리 캐시 — 짧은 시간 동안 같은 약어 재검증 방지
_CACHE: dict[str, tuple[float, str]] = {}
_CACHE_TTL = 3600  # 1h


def harvest_unknowns(unknown_samples: list[dict]) -> dict:
    """미확인 약어 샘플을 즉시 LLM 검증 후 등록.

    Args:
        unknown_samples: list[{acronym, context}] — L3 가 채집한 미확인 약어 + 맥락.

    Returns:
        {processed, valid, invalid, unknown, capped, added_now}
    """
    state = _load_daily_state()
    summary = {"processed": 0, "valid": 0, "invalid": 0,
               "unknown": 0, "capped": 0, "added": []}

    if not unknown_samples:
        return summary

    existing = _read_registry_set()
    now = time.time()
    seen_in_call: set[str] = set()

    for s in unknown_samples:
        acr = (s.get("acronym") or "").strip()
        ctx = s.get("context") or ""
        if not acr or len(acr) > 20:
            continue
        if acr in seen_in_call:
            continue
        seen_in_call.add(acr)
        if acr in existing:
            continue

        # cache hit
        cached = _CACHE.get(acr)
        if cached and (now - cached[0]) < _CACHE_TTL:
            verdict = cached[1]
        else:
            if state["count"] >= DAILY_CAP:
                summary["capped"] += 1
                continue
            verdict, definition = _llm_validate(acr, ctx)
            _CACHE[acr] = (now, verdict)
            summary["processed"] += 1
            _append_log({
                "ts": time.time(), "acronym": acr,
                "verdict": verdict, "definition": definition[:120],
                "context": ctx[:120],
            })

            if verdict == "valid":
                if _append_to_registry(acr):
                    state["count"] += 1
                    state.setdefault("added", []).append({
                        "acr": acr, "def": definition[:80], "ts": time.time(),
                    })
                    summary["added"].append(acr)

        summary[verdict if verdict in ("valid", "invalid", "unknown") else "unknown"] += 1

    _save_daily_state(state)
    return summary
