"""L12 — 완전성 검증 (Completeness Check).

"틀린 내용이 없는가" 외에 "사용자가 알아야 할 핵심 내용이 빠지지 않았는가"를 확인한다.

전략:
  1. RAG 검색 결과(top chunks) 에서 후보 키워드 추출
       - 공식/학습 acronym 레지스트리에 등재된 약어
       - 3GPP/RFC/O-RAN/ITU spec 식별자 (TS 24.301, RFC 8200, O-RAN.WG4 등)
       - 타이머/상수 패턴 (T3513, N310 등)
  2. 빈도가 일정 이상이거나 질문과 의미적으로 가까운 청크에 등장한 키워드를
     "이 주제에서 다뤄야 할 핵심"으로 간주
  3. 답변 본문에 해당 키워드가 등장하는지 substring 매칭 (대소문자 무시)
  4. coverage = 포함 / 핵심 — 0.8 이상 만점, 0.6~0.8 소폭 감점, < 0.6 보충 필요
  5. 사용자 관점 보조 점검:
       - 실무 파라미터(숫자+단위) 존재
       - 구체 spec 섹션 (TS XX.YYY §Z.Z.Z) 존재
     둘 다 없으면 추가 감점

이 검사는 LLM 호출 없이 순수 텍스트 분석 — chat 응답 지연에 영향 거의 없음.
"""

from __future__ import annotations

import logging
import re
from collections import Counter
from dataclasses import dataclass, field
from typing import Any

from .acronym_registry import is_known_acronym

logger = logging.getLogger("qubi.verification.l12")


# 후보 추출 정규식
_ACRONYM_RE = re.compile(r"\b[A-Z][A-Z0-9]{1,7}(?:[-/][A-Z0-9]{1,6}){0,2}\b")
_TIMER_RE = re.compile(r"\b[TNK]\d{2,5}\b")  # T3513, N310, K312 등 타이머/상수
_SPEC_RE = re.compile(
    r"\b(?:TS|TR)\s?\d{2}\.\d{3}|RFC\s?\d{3,5}|O-RAN[.\w-]+|ITU-[TR][.\w-]+",
    re.IGNORECASE,
)
_SECTION_RE = re.compile(
    r"(?:TS|TR)\s?\d{2}\.\d{3}\s*§\s*\d+(?:\.\d+){0,4}",
    re.IGNORECASE,
)
_PARAM_RE = re.compile(
    r"\b\d+(?:\.\d+)?\s*"
    r"(?:ms|us|µs|s|sec|min|hour|시간|분|초|밀리초|"
    r"Hz|kHz|MHz|GHz|"
    r"dBm|dB|dBi|"
    r"Mbps|Gbps|kbps|"
    r"%|%p|회|번|건|RB|PRB|CCE|symbol|slot|frame)\b",
    re.IGNORECASE,
)


@dataclass
class CompletenessReport:
    """L12 결과."""

    passed: bool                                          # coverage >= 0.6 이면 pass
    coverage: float                                       # 0.0 ~ 1.0
    grade_band: str                                       # "full" | "soft_penalty" | "needs_supplement"
    required_keywords: list[str] = field(default_factory=list)
    covered_keywords: list[str] = field(default_factory=list)
    missing_keywords: list[str] = field(default_factory=list)
    practical_params_present: bool = False
    section_refs_present: bool = False
    suggested_followups: list[str] = field(default_factory=list)
    suggested_section_text: str = ""                      # UI 가 답변 하단에 그대로 렌더링
    score: float = 1.0                                    # L5 가중에 들어가는 0~1
    explanation: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": "Completeness Check",
            "passed": self.passed,
            "coverage": round(self.coverage, 3),
            "grade_band": self.grade_band,
            "required_keywords": self.required_keywords,
            "covered_keywords": self.covered_keywords,
            "missing_keywords": self.missing_keywords,
            "practical_params_present": self.practical_params_present,
            "section_refs_present": self.section_refs_present,
            "suggested_followups": self.suggested_followups,
            "suggested_section_text": self.suggested_section_text,
            "score": round(self.score, 3),
            "explanation": self.explanation,
        }


# 핵심 키워드 후보 화이트리스트 — registry 등재된 약어/spec 외에도 명시적으로
# 인정할 패턴(타이머 등)
def _extract_candidates(text: str) -> list[str]:
    cands: list[str] = []

    for m in _TIMER_RE.finditer(text):
        cands.append(m.group(0).upper())

    for m in _SPEC_RE.finditer(text):
        norm = re.sub(r"\s+", " ", m.group(0)).strip().upper()
        cands.append(norm)

    for m in _ACRONYM_RE.finditer(text):
        tok = m.group(0).upper()
        # 노이즈 컷: 1글자, 일반 영단어 형태(TS/TR 같은 spec 헤더는 spec 추출에서 잡음)
        if len(tok) < 2 or tok in ("TS", "TR", "RFC", "L1", "L2", "L3", "L4", "L5",
                                    "L6", "L7", "L8", "L9", "L10", "L11", "L12"):
            continue
        if is_known_acronym(tok):
            cands.append(tok)

    return cands


def _aggregate_required(chunks: list[str], *,
                        min_freq_two: int = 2,
                        max_required: int = 12) -> list[str]:
    """청크 전반에서 빈도가 높은 후보를 핵심 키워드로 채택."""
    counter: Counter[str] = Counter()
    distinct_chunks: list[set[str]] = []
    for ch in chunks:
        if not ch:
            continue
        cands = _extract_candidates(ch)
        counter.update(cands)
        distinct_chunks.append(set(cands))

    # 청크 간 분산 (다른 청크에서 등장한 횟수)
    chunk_distribution: Counter[str] = Counter()
    for s in distinct_chunks:
        for tok in s:
            chunk_distribution[tok] += 1

    # 청크 ≥2 개에 등장하면 강한 신호; 또는 누적 빈도 ≥3
    required: list[tuple[str, int]] = []
    for tok, cnt in counter.most_common():
        chunks_seen = chunk_distribution.get(tok, 0)
        if chunks_seen >= min_freq_two or cnt >= 3:
            required.append((tok, cnt))
        if len(required) >= max_required:
            break

    return [t for t, _ in required]


def _is_present(answer_upper: str, keyword: str) -> bool:
    """답변에 키워드가 등장하는지 — 대소문자 무시 substring + 슬래시 분해 매칭."""
    kw = keyword.upper()
    if kw in answer_upper:
        return True
    # 슬래시로 묶인 약어(PDSCH/PSSCH) 는 한쪽만 나와도 인정
    if "/" in kw:
        for part in kw.split("/"):
            if part and part in answer_upper:
                return True
    # 하이픈 제거 변형 (DM-RS ↔ DMRS)
    compact = kw.replace("-", "")
    if compact != kw and compact in answer_upper:
        return True
    return False


def _make_followup(missing: list[str]) -> tuple[list[str], str]:
    """빠진 키워드를 후속 질문으로 정형화."""
    if not missing:
        return ([], "")
    head = missing[:5]
    followups = [f"{kw}에 대해 자세히 설명해줘" for kw in head]
    body_lines = ["**추가로 알면 좋은 내용**", ""]
    for kw in head:
        body_lines.append(f"- {kw}")
    if len(missing) > 5:
        body_lines.append(f"- 외 {len(missing) - 5}건")
    return followups, "\n".join(body_lines)


def check_completeness(
    *,
    query: str,
    answer: str,
    search_results: list[dict] | None,
    top_chunks: int = 5,
) -> CompletenessReport:
    """L12 메인 함수 — 외부 호출 없이 순수 분석."""
    if not answer or not (search_results or []):
        return CompletenessReport(
            passed=True,
            coverage=1.0,
            grade_band="full",
            score=1.0,
            explanation="검사 생략 (답변 또는 RAG 결과 없음)",
        )

    chunks: list[str] = []
    for r in (search_results or [])[:top_chunks]:
        text = r.get("text") or r.get("content") or r.get("chunk") or ""
        if isinstance(text, str) and text.strip():
            chunks.append(text)

    # 질문 본문도 후보 추출 풀에 포함 — 사용자가 명시한 약어는 핵심
    if query:
        chunks.append(query)

    required = _aggregate_required(chunks)
    if not required:
        return CompletenessReport(
            passed=True,
            coverage=1.0,
            grade_band="full",
            required_keywords=[],
            score=1.0,
            explanation="추출된 핵심 키워드 없음 — 검사 비활성",
        )

    answer_upper = answer.upper()
    covered = [k for k in required if _is_present(answer_upper, k)]
    missing = [k for k in required if k not in covered]
    coverage = len(covered) / len(required)

    practical = bool(_PARAM_RE.search(answer))
    section_refs = bool(_SECTION_RE.search(answer))

    # 점수: coverage 기반 + 실무 파라미터 / 섹션 참조 보조
    if coverage >= 0.8:
        band = "full"
        base = 1.0
    elif coverage >= 0.6:
        band = "soft_penalty"
        base = 0.8
    else:
        band = "needs_supplement"
        base = 0.5

    # 실무 적용 가능성 보조 페널티 (둘 다 부재 시 -0.1)
    aux_penalty = 0.0
    if not practical and not section_refs:
        aux_penalty = 0.1
    elif not practical:
        aux_penalty = 0.05
    score = max(0.0, base - aux_penalty)

    followups, sect_text = _make_followup(missing) if missing else ([], "")

    expl_parts = [
        f"coverage {coverage:.0%} ({len(covered)}/{len(required)})",
        f"band={band}",
    ]
    if not practical:
        expl_parts.append("실무 파라미터 부재")
    if not section_refs:
        expl_parts.append("구체 섹션 부재")
    if missing:
        expl_parts.append(f"missing={missing[:5]}")

    return CompletenessReport(
        passed=coverage >= 0.6,
        coverage=coverage,
        grade_band=band,
        required_keywords=required,
        covered_keywords=covered,
        missing_keywords=missing,
        practical_params_present=practical,
        section_refs_present=section_refs,
        suggested_followups=followups,
        suggested_section_text=sect_text,
        score=round(score, 3),
        explanation=" · ".join(expl_parts),
    )
