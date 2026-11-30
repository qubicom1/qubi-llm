"""L11 — 답변 후처리 필터 (Output Sanitizer).

3가지 패턴 검증 후 자동 수정 또는 [미확인] 태그 추가:

  ① **Phantom API/함수명**: `CamelCase()` / `snake_case()` 같은 코드 식별자 패턴이
     RAG 컨텍스트나 답변에 인용된 spec 본문 어디에도 없으면 미확인 표시.
  ② **수식 방향 모순**: 같은 매개변수에 대해 "높이면 X 증가"와 "높이면 X 감소"
     같은 상반된 주장이 같은 답변에 등장하면 경고.
  ③ **존재하지 않는 spec 섹션**: spec 번호는 유효하지만 §<section> 이 비현실적
     (예: TS 38.211 §99.99 같은) 또는 형식 어긋난 경우.

설계:
- 답변 텍스트와 search_results 만으로 동작 — 외부 호출 없음 (빠름).
- in-place 수정하지 않고 (text, warnings, suggested_replacements) 튜플 반환.
- rag_service 가 적용 여부 결정 (auto-fix or just annotate).
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

# ----------------------------------------------------------------------
# 정규식
# ----------------------------------------------------------------------
# 코드 식별자: CamelCase 또는 snake_case + 괄호. 한글 단어 안에서 매칭 방지.
_API_RE = re.compile(
    r"(?<![\w가-힣])"
    r"(?P<name>"
    r"(?:[A-Z][a-zA-Z0-9]*){2,}"     # CamelCase (≥ 2 segments)
    r"|[a-z][a-z0-9]*(?:_[a-z0-9]+){2,}"  # snake_case (≥ 3 underscored parts — strict)
    r")"
    r"\s*\("                              # 괄호 직접 뒤 (함수 호출 패턴)
    r"(?![가-힣])"
)

# 수식/방향 표현 — 수식 객체 + 방향 동사 + 결과 객체
# 패턴: "X(을/를) (높/낮)이면 Y(이/가) (증가/감소)"
_DIRECTION_RE = re.compile(
    r"(?P<subj>[가-힣A-Za-z0-9_/-]{2,30})"
    r"(?:을|를|이|가)?\s*"
    r"(?P<dir1>높이?|낮추?|증가|감소|키우?|줄이?|올리?|내리?)"
    r"(?:면|시|도?\b|면서)?\s*"
    r"(?P<obj>[가-힣A-Za-z0-9_/-]{2,30})"
    r"(?:이|가)?\s*"
    r"(?P<dir2>증가|감소|상승|하락|커짐|작아짐|많아짐|적어짐|향상|저하)"
)

# 3GPP spec + section: "TS 38.211 §6.3.3" / "[TS 38.300 §16.3.1]" 등
_SPEC_SECTION_RE = re.compile(
    r"\b(?:3GPP\s+)?(?P<kind>TS|TR)\s?(?P<spec>\d{2}\.\d{3})"
    r"(?:\s*[,;])?\s*"
    r"(?:§|sec(?:tion)?\.?\s*|항\s*|조\s*)\s*"
    r"(?P<section>[\d\.]+)",
    re.IGNORECASE,
)

# section 정상 범위 — 1자리 ~ 5단계 (예: 6.3.3.2.1)
_VALID_SECTION_RE = re.compile(r"^\d{1,2}(?:\.\d{1,2}){0,4}$")

# 정상화·표시용
_PHANTOM_TAG = "[미확인]"


@dataclass
class FilterReport:
    fixed_text: str
    warnings: list[dict] = field(default_factory=list)
    phantom_apis: list[str] = field(default_factory=list)
    direction_contradictions: list[dict] = field(default_factory=list)
    invalid_sections: list[dict] = field(default_factory=list)


# ----------------------------------------------------------------------
# ① Phantom API/함수명 검출
# ----------------------------------------------------------------------
# 일반적으로 RAG 인덱스에 자주 등장하는 안전 식별자 — false-positive 방지
_SAFE_API_NAMES: frozenset[str] = frozenset({
    # 통신 표준 절차
    "RACH", "PRACH", "PDCCH", "PUCCH",  # 약어들 (보통 대문자만 — _API_RE 가 안 잡음)
    # Python/SDK 자주 쓰는 메서드 (개발 답변에서 정상)
    "json", "loads", "dumps", "load",
    "open", "read", "write", "close",
    "compile", "search", "match", "findall",
    "format", "encode", "decode", "split", "join",
    # 통신 SDK
    "init_lte_modem", "init_5g_radio",  # 예시 — 실제 SDK 자체는 추가
    # SQL/JS
    "select", "insert", "update", "delete",
    "fetch", "post", "get", "put", "patch",
})


def _detect_phantom_apis(answer: str, search_corpus: str) -> list[str]:
    """답변에서 코드 호출 패턴 추출, RAG 코퍼스에 없으면 phantom.

    search_corpus = search_results 의 모든 content 합친 큰 텍스트.
    """
    found: list[str] = []
    seen: set[str] = set()
    for m in _API_RE.finditer(answer):
        name = m.group("name")
        if name in seen or name in _SAFE_API_NAMES:
            continue
        seen.add(name)
        # RAG 코퍼스에 동일 식별자가 있으면 정상
        # 단순 substring (대소문자 구분) — 코드 식별자는 정확 일치가 안전
        if name in search_corpus:
            continue
        # 답변 내부의 다른 위치에서 풀이된 경우도 정상 (한글 풀이 인접)
        # 예: "RegCallback() 함수는 등록 콜백을 의미합니다"
        snippet_idx = answer.find(name)
        ctx_after = answer[snippet_idx + len(name) + 1: snippet_idx + len(name) + 60]
        if "는 " in ctx_after or "라는 " in ctx_after or "인 " in ctx_after:
            # 정의 문구 인접 — Phantom 경고 보류
            pass
        found.append(name)
    return found


# ----------------------------------------------------------------------
# ② 수식 방향 모순
# ----------------------------------------------------------------------
# 정상 방향 매핑 — 한쪽 방향이 결과 동사와 매칭되어야 일관
_INCREASE_VERBS = {"높이", "올리", "키우", "증가"}
_DECREASE_VERBS = {"낮추", "내리", "줄이", "감소"}
_RESULT_INCREASE = {"증가", "상승", "커짐", "많아짐", "향상"}
_RESULT_DECREASE = {"감소", "하락", "작아짐", "적어짐", "저하"}


def _classify_direction(verb: str) -> str:
    """동사 → 'inc' / 'dec' / 'unknown'.

    `verb` 는 정규식이 캡처한 어간(예: '높이', '낮추', '증가') — 활용 어미는 외부에서 처리.
    각 사전과 양방향 prefix 매칭 (사전 어휘가 verb 의 prefix이거나 그 반대).
    """
    v = verb.strip()
    for src, label in [
        (_INCREASE_VERBS, "inc"), (_RESULT_INCREASE, "inc"),
        (_DECREASE_VERBS, "dec"), (_RESULT_DECREASE, "dec"),
    ]:
        for w in src:
            if v.startswith(w) or w.startswith(v):
                return label
    return "unknown"


def _normalize_subject(s: str) -> str:
    """한국어 조사 (을/를/이/가/은/는) 제거."""
    s = s.strip()
    for suffix in ("을", "를", "이", "가", "은", "는"):
        if s.endswith(suffix):
            s = s[:-1]
            break
    return s


def _detect_direction_contradictions(answer: str) -> list[dict]:
    """동일 (subj, obj) 쌍에 대해 '↑→↑' 와 '↑→↓' 같은 상반 주장 검출."""
    triples: dict[tuple[str, str], list[tuple[str, str]]] = {}
    for m in _DIRECTION_RE.finditer(answer):
        subj = _normalize_subject(m.group("subj"))
        obj = _normalize_subject(m.group("obj"))
        d1 = _classify_direction(m.group("dir1"))
        d2 = _classify_direction(m.group("dir2"))
        if d1 == "unknown" or d2 == "unknown":
            continue
        if len(subj) < 2 or len(obj) < 2 or subj == obj:
            continue
        triples.setdefault((subj, obj), []).append((d1, d2))

    out: list[dict] = []
    for (subj, obj), claims in triples.items():
        if len(claims) < 2:
            continue
        # claims 의 (d1→d2) 매핑 일관성: d1=inc,d2=inc 와 d1=inc,d2=dec 가 공존하면 모순
        signs: set[tuple[str, str]] = set(claims)
        if len(signs) > 1:
            out.append({
                "subject": subj,
                "object": obj,
                "claims": list(signs),
            })
    return out


# ----------------------------------------------------------------------
# ③ 존재하지 않는 spec 섹션
# ----------------------------------------------------------------------
def _detect_invalid_sections(answer: str) -> list[dict]:
    """spec 번호 + section 형식 검증 (실재 존재 여부는 외부 — L10 담당).

    패턴 자체가 형식 어긋난 것만 감지.
    """
    out: list[dict] = []
    for m in _SPEC_SECTION_RE.finditer(answer):
        section = m.group("section")
        if not _VALID_SECTION_RE.match(section):
            out.append({
                "spec": f"{m.group('kind').upper()} {m.group('spec')}",
                "section_raw": section,
                "issue": "section 형식 비정상 (예: 99.99, 1.2.3.4.5.6 등)",
            })
            continue
        # 99.99 처럼 매우 큰 번호도 의심 — top section ≤ 30 가정 (3GPP 통상)
        try:
            top = int(section.split(".")[0])
            if top > 30:
                out.append({
                    "spec": f"{m.group('kind').upper()} {m.group('spec')}",
                    "section_raw": section,
                    "issue": f"top-level section {top} 이 비현실적 (3GPP 통상 ≤ 30)",
                })
        except ValueError:
            pass
    return out


# ----------------------------------------------------------------------
# 메인
# ----------------------------------------------------------------------
def filter_output(
    answer: str,
    search_results: list[dict] | None = None,
    *,
    auto_fix: bool = True,
) -> FilterReport:
    """답변 후처리 — 3 가지 검증 + auto-fix 옵션.

    Args:
        answer: LLM 답변 (citation remap 후가 권장).
        search_results: RAG 검색 결과 list[dict{content, ...}].
        auto_fix: True 면 phantom API 옆에 [미확인] 태그 자동 삽입.

    Returns:
        FilterReport
    """
    if not answer:
        return FilterReport(fixed_text=answer or "")

    sr = search_results or []
    corpus = "\n".join(r.get("content", "") for r in sr)

    phantoms = _detect_phantom_apis(answer, corpus)
    contradictions = _detect_direction_contradictions(answer)
    invalid_sections = _detect_invalid_sections(answer)

    fixed = answer
    if auto_fix:
        # phantom API 옆에 [미확인] 태그 삽입 — 첫 등장 위치만
        for name in phantoms:
            tagged = f"{name} {_PHANTOM_TAG}"
            # 이미 [미확인] 태그가 같이 있는 경우 skip
            if f"{name} {_PHANTOM_TAG}" in fixed or f"{name}{_PHANTOM_TAG}" in fixed:
                continue
            # 첫 등장만 치환 (replace count=1)
            fixed = fixed.replace(name, tagged, 1)

        # invalid section 도 [미확인] 태그
        for inv in invalid_sections:
            spec_full = f"{inv['spec']} §{inv['section_raw']}"
            if spec_full in fixed:
                fixed = fixed.replace(spec_full, f"{spec_full} {_PHANTOM_TAG}", 1)

    warnings = []
    if phantoms:
        warnings.append({
            "type": "phantom_api",
            "count": len(phantoms),
            "names": phantoms[:10],
        })
    if contradictions:
        warnings.append({
            "type": "direction_contradiction",
            "count": len(contradictions),
            "items": contradictions[:5],
        })
    if invalid_sections:
        warnings.append({
            "type": "invalid_section",
            "count": len(invalid_sections),
            "items": invalid_sections[:5],
        })

    return FilterReport(
        fixed_text=fixed,
        warnings=warnings,
        phantom_apis=phantoms,
        direction_contradictions=contradictions,
        invalid_sections=invalid_sections,
    )
