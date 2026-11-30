"""L8 — Cross-Validation (답변 일관성).

같은 질문을 2번 생성하여 답변이 의미적으로 일치하는지 측정.
불일치 시 할루시네이션 의심 플래그.

비교 차원:
  1) 의미 유사도 — BGE-M3 임베딩 코사인 (0~1)
  2) 수치 일관성 — 두 답변에 등장하는 동일 unit 의 수치가 같은지
  3) 규격 인용 일관성 — TS/TR 번호 집합이 충분히 겹치는지

비용: vLLM 호출 1회 추가 — chat() 가 두 호출을 asyncio.gather 로 동시 발행하므로
대기시간은 max(주답변, 검증답변) ≈ 단일 호출과 거의 동일 (vLLM batching).
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field

logger = logging.getLogger("qubi.cross_validator")

# 임계값 — 이 미만이면 불일치로 표시
SIMILARITY_THRESHOLD = 0.75
SPEC_OVERLAP_THRESHOLD = 0.5  # 인용 spec 집합 Jaccard 유사도

# 의미 유사도가 매우 높으면 (≥ HIGH_SIM_OVERRIDE), 인용 표기 차이는 무시하고 통과.
# 두 답변이 다른 표기 방식(예: 1차 [TS 38.300], 2차 [출처 1])을 쓰더라도 의미가 같으면 false-positive 방지.
HIGH_SIM_OVERRIDE = 0.9

# 두 번째 답변 생성 시 사용할 temperature (1차와 다르게 → 진짜 일관성 테스트)
SECOND_TEMPERATURE_DEFAULT = 0.4

# 답변에서 수치+단위를 추출 (L2 검증기와 유사하지만 자체 정의 — 의존 최소화)
_NUM_UNIT_RE = re.compile(
    r"(?P<value>-?\d+(?:[.,]\d+)?)\s*"
    r"(?P<unit>dBm?|dBi|MHz|GHz|kHz|Hz|ms|μs|us|ns|kbps|Mbps|Gbps|"
    r"바이트|byte|bit|개|μs|%|kg|m)\b",
    re.IGNORECASE,
)

# 답변에서 spec 번호 추출 (3GPP TS/TR + RFC + ITU + O-RAN)
_SPEC_RE = re.compile(
    r"\b(?:TS|TR)?\s?(\d{2}\.\d{3})\b|"
    r"\bRFC\s?(\d{3,5})\b|"
    r"\bITU-[RT]\s?[A-Z]\.\d+\b|"
    r"\bO-RAN\.WG\d+(?:\.[A-Za-z0-9._-]+)?",
    re.IGNORECASE,
)

# `[출처 N]` / `[출처 N: ...]` / `[출처 1, 2]` placeholder 추출 — search_results 로 spec 매핑
_CITATION_PLACEHOLDER_RE = re.compile(
    r"\[\s*출처\s*"
    r"(?P<nums>\d+(?:\s*[,，]\s*(?:출처\s*)?\d+)*)"
    r"(?P<extra>\s*:[^\]]*)?"
    r"\s*\]"
)


@dataclass
class CrossValidationReport:
    passed: bool
    similarity: float                      # 0~1 (BGE-M3 cosine)
    spec_jaccard: float                    # 0~1
    numerical_contradictions: list[dict] = field(default_factory=list)
    second_answer_preview: str = ""
    threshold: float = SIMILARITY_THRESHOLD
    error: str = ""


def _normalize(text: str) -> str:
    return (text or "").strip().lower()


def _normalize_spec(raw: str) -> str:
    """spec 토큰을 비교용 정규형으로. 공백/접두사(TS/TR/3GPP) 제거, 핵심 번호만 보존.

    예:
      "TS 38.300"      → "38.300"
      "3GPP TS 38.300" → "38.300"
      "TR21.917"       → "21.917"
      "RFC 8200"       → "RFC8200"
      "O-RAN.WG3.E2AP" → "O-RAN.WG3.E2AP"
      "ITU-R F.1234"   → "ITU-RF.1234"
    """
    s = raw.upper().replace(" ", "")
    # 3GPP / TS / TR 접두사 제거 — 표기 차이 흡수
    s = re.sub(r"^3GPP", "", s)
    s = re.sub(r"^(TS|TR)", "", s)
    return s


def _extract_specs(text: str, search_results: list[dict] | None = None) -> set[str]:
    """답변에서 spec 번호 추출. `[출처 N]` placeholder 도 search_results 로 해석.

    표기 차이(`[TS 38.300]` vs `[출처 1]` ↔ search_results[0]={spec:"TS 38.300"})
    를 흡수하여 정규화된 spec 집합 반환 → Jaccard 비교 시 false-positive 제거.
    """
    if not text:
        return set()
    out: set[str] = set()

    # 1) 직접 표기 (TS/TR/RFC/ITU/O-RAN)
    for m in _SPEC_RE.finditer(text):
        out.add(_normalize_spec(m.group(0)))

    # 2) [출처 N] placeholder → search_results 로 spec 해석
    if search_results:
        for m in _CITATION_PLACEHOLDER_RE.finditer(text):
            nums_str = m.group("nums")
            for ns in re.split(r"[,，]", nums_str):
                ns = re.sub(r"\D", "", ns)
                if not ns:
                    continue
                idx = int(ns) - 1
                if 0 <= idx < len(search_results):
                    spec = (search_results[idx].get("spec") or "").strip()
                    if spec and spec.lower() not in ("(unspecified)", "unspecified"):
                        out.add(_normalize_spec(spec))
    return out


def _jaccard(a: set, b: set) -> float:
    if not a and not b:
        return 1.0
    union = a | b
    if not union:
        return 1.0
    return len(a & b) / len(union)


def _extract_numbers(text: str) -> dict[str, list[float]]:
    """unit → [values] 맵을 반환 (정규화된 단위로 묶음)."""
    out: dict[str, list[float]] = {}
    for m in _NUM_UNIT_RE.finditer(text or ""):
        try:
            v = float(m.group("value").replace(",", "."))
        except Exception:
            continue
        unit = m.group("unit").lower()
        # 단위 정규화
        unit = {"db": "db", "dbm": "dbm", "dbi": "dbi"}.get(unit, unit)
        out.setdefault(unit, []).append(v)
    return out


def _find_numerical_contradictions(a: str, b: str) -> list[dict]:
    """동일 단위에서 두 답변이 다른 값을 주장하면 모순으로 표시.

    각 단위별로 두 답변에 동시에 등장하는 값 집합을 비교.
    완전 disjoint(공통 값 0개) 이면 contradiction.
    """
    na, nb = _extract_numbers(a), _extract_numbers(b)
    out: list[dict] = []
    for unit in set(na.keys()) & set(nb.keys()):
        va, vb = set(na[unit]), set(nb[unit])
        if not (va & vb):
            out.append({
                "unit": unit,
                "first_values": sorted(va),
                "second_values": sorted(vb),
            })
    return out


def cosine(a, b) -> float:
    """numpy 안전 코사인 (정규화된 임베딩 가정)."""
    import numpy as np
    if a is None or b is None:
        return 0.0
    a = np.asarray(a, dtype="float32")
    b = np.asarray(b, dtype="float32")
    na = np.linalg.norm(a) or 1e-9
    nb = np.linalg.norm(b) or 1e-9
    return float((a @ b) / (na * nb))


def compare(
    *,
    first: str,
    second: str,
    embed_model=None,
    similarity_threshold: float = SIMILARITY_THRESHOLD,
    search_results: list[dict] | None = None,
) -> CrossValidationReport:
    """두 답변을 비교하여 일관성 보고서를 반환.

    embed_model 이 None 이면 의미 유사도는 0.0 으로 표시되고 기타 지표만 사용.
    search_results 가 주어지면 두 답변의 [출처 N] placeholder 를 실제 spec 으로
    해석하여 표기 차이로 인한 false-positive 를 제거.
    """
    if not first or not second:
        return CrossValidationReport(
            passed=False, similarity=0.0, spec_jaccard=0.0,
            second_answer_preview=(second or "")[:200],
            error="empty answer(s)",
        )

    # 1) 의미 유사도
    similarity = 0.0
    if embed_model is not None:
        try:
            embs = embed_model.encode(
                [first, second],
                normalize_embeddings=True,
                show_progress_bar=False,
            )
            similarity = cosine(embs[0], embs[1])
        except Exception as e:
            logger.warning("BGE-M3 cross-sim 실패: %s", e)

    # 2) spec Jaccard — [출처 N] placeholder 도 search_results 로 해석하여 정규화
    spec_jaccard = _jaccard(
        _extract_specs(first, search_results),
        _extract_specs(second, search_results),
    )

    # 3) 수치 모순
    contradictions = _find_numerical_contradictions(first, second)

    # 종합 판정
    # — high-sim override: 유사도 ≥ 0.9 면 두 답변이 의미적으로 거의 동일.
    #   인용 표기 방식(TS vs 출처 N)이 달라도 통과 처리하여 false-positive 방지.
    #   단 수치 모순은 여전히 fail 사유로 유지 (안전 장치).
    if similarity >= HIGH_SIM_OVERRIDE and not contradictions:
        passed = True
    else:
        passed = (
            similarity >= similarity_threshold
            and spec_jaccard >= SPEC_OVERLAP_THRESHOLD
            and not contradictions
        )

    return CrossValidationReport(
        passed=passed,
        similarity=round(similarity, 4),
        spec_jaccard=round(spec_jaccard, 4),
        numerical_contradictions=contradictions,
        second_answer_preview=second[:200],
        threshold=similarity_threshold,
    )
