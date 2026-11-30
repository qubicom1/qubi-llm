"""L5 신뢰도 점수 산출기.

각 검증 레이어 점수, RAG 소스 수, 평균 relevance, 답변 일관성을
가중 평균하여 0~100 스케일의 Confidence Score와 A/B/C/D 등급을 산출.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field

# Hard Gate — 치명적 오류가 Soft Score(가중평균)에 묻히지 않게 등급 상한을 강제.
# 감점만으로는 다른 점수가 높으면 등급이 안 떨어지는 문제 → 등급 cap 으로 차단.
# 오직 하향만(절대 상향 안 함) = 보수적. grade 는 표시/에스컬레이션용이라 답변 거절엔 영향 없음.
# QUBI_L5_HARDGATE=0 으로 비활성.
_HARDGATE_ENABLED = os.environ.get("QUBI_L5_HARDGATE", "1") != "0"
_GRADE_ORDER = ["F", "D", "C", "B", "A"]        # 낮음 → 높음
_GRADE_CEIL = {"F": 39.9, "D": 54.9, "C": 69.9, "B": 84.9}   # 각 cap 의 overall 상한


def _cap_grade(grade: str, cap: str) -> str:
    """grade 를 cap 이하로 제한 (더 낮은 쪽 반환)."""
    try:
        return grade if _GRADE_ORDER.index(grade) <= _GRADE_ORDER.index(cap) else cap
    except ValueError:
        return grade


@dataclass
class ConfidenceScore:
    """신뢰도 점수."""

    overall: float           # 0.0 ~ 100.0
    grade: str               # A / B / C / D / F
    layer_scores: dict[str, float] = field(default_factory=dict)
    components: dict[str, float] = field(default_factory=dict)
    explanation: str = ""


# 기본 가중치 — 합산 1.0 (캘리브레이션)
# 이전(v1): source_count 0.15, avg_relevance 0.25, l2 0.20, l3 0.20, l4 0.15, consistency 0.05
# 문제: avg_relevance/source_count가 실제 답변 품질 대비 과대평가 → L5 전반 저평가
# 조정: 답변-내재 품질(L2/L3/L4/consistency) 가중치↑, retrieval-dependent(source_count/avg_rel) 가중치↓
_DEFAULT_WEIGHTS = {
    "source_count":   0.10,  # ↓ retrieval top_k에 의존적 (정보 가치 낮음)
    "avg_relevance":  0.15,  # ↓ RRF 점수가 구조적으로 낮아 페널티 편향
    "l2_numerical":   0.20,  # = L2 수치 검증
    "l3_spec":        0.25,  # ↑ 답변 품질의 강력한 시그널
    "l4_physics":     0.15,  # = L4 물리 법칙
    "consistency":    0.15,  # ↑ 답변 완결성 (길이/포맷) — 실제 품질과 상관 높음
}


class ConfidenceScorer:
    """종합 신뢰도 점수 산출기."""

    def __init__(
        self,
        weights: dict[str, float] | None = None,
        escalation_threshold: float = 0.5,
    ) -> None:
        self._weights = weights or dict(_DEFAULT_WEIGHTS)
        self._escalation_threshold = escalation_threshold

    # ------------------------------------------------------------------
    def calculate(
        self,
        *,
        sources: list[dict],
        l2_score: float = 1.0,
        l3_score: float = 1.0,
        l4_score: float = 1.0,
        fallback: bool = False,
        answer_length: int = 0,
        l9_supported_ratio: float | None = None,
        l2_real_mismatch_count: int = 0,
        l10_invalid_count: int = 0,
        l12_completeness_score: float | None = None,
        l12_grade_band: str | None = None,
        l9_critical_unsupported: int = 0,
    ) -> ConfidenceScore:
        """신뢰도 점수 산출.

        Args:
            sources: RAG 소스 리스트 (각 dict에 'relevance_score' 포함).
            l2_score: L2 수치 검증 점수 (0~1).
            l3_score: L3 규격 검증 점수 (0~1).
            l4_score: L4 물리 검증 점수 (0~1).
            fallback: RAG fallback 활성화 여부 — True면 감점.
            answer_length: 답변 글자 수 (너무 짧으면 감점).
            l9_supported_ratio: L9 fact-check supported 비율 (0~1) — 가산점.
            l2_real_mismatch_count: 진짜 수치 mismatch 개수 (감점).
            l10_invalid_count: 외부 검증에서 invalid (404) 인 spec 개수 (감점).

        Returns:
            ConfidenceScore (overall은 0~100).
        """
        # 1) 소스 수 점수 (0~1) — 5개 이상이면 만점
        src_count = len(sources) if sources else 0
        source_count_score = min(src_count / 5.0, 1.0)

        # 2) 평균 relevance (0~1) — RRF fused_score는 이론상 최대 ~0.033 (RRF k=60 가중합)
        # spec_boost 1.8× 포함 실제 관측 max ~0.06. 이를 0~1 범위로 재정규화.
        # 캘리브레이션: 0.05 → 0.025 로 완화 (저평가 보정)
        _RRF_MAX_OBSERVED = 0.025
        if sources:
            raw = [max(0.0, s.get("relevance_score", 0.0)) for s in sources]
            scaled = [min(1.0, r / _RRF_MAX_OBSERVED) for r in raw]
            avg_rel = sum(scaled) / len(scaled)
        else:
            avg_rel = 0.0

        # 3) 답변 일관성 — 50자 미만이면 감점, 100자 이상은 만점
        if answer_length <= 0:
            consistency = 0.0
        elif answer_length < 50:
            consistency = 0.3
        elif answer_length < 100:
            consistency = 0.7
        else:
            consistency = 1.0

        components = {
            "source_count":  source_count_score,
            "avg_relevance": avg_rel,
            "l2_numerical":  max(0.0, min(1.0, l2_score)),
            "l3_spec":       max(0.0, min(1.0, l3_score)),
            "l4_physics":    max(0.0, min(1.0, l4_score)),
            "consistency":   consistency,
        }

        weighted = sum(components[k] * self._weights.get(k, 0.0) for k in components)

        # fallback 모드면 감점 (20% 감소)
        if fallback:
            weighted *= 0.8

        overall = round(weighted * 100.0, 1)

        # L9 가산점 — supported_ratio 가 높을수록 신뢰도 보너스
        # ratio 0.9+ → +5점, 0.8 → +3, 0.7 → +1, 그 미만은 가산 없음
        l9_bonus = 0.0
        if l9_supported_ratio is not None:
            r = max(0.0, min(1.0, l9_supported_ratio))
            if r >= 0.9:
                l9_bonus = 5.0
            elif r >= 0.8:
                l9_bonus = 3.0
            elif r >= 0.7:
                l9_bonus = 1.0
            overall = min(100.0, overall + l9_bonus)

        # 진짜 오류만 감점 (미확인은 무감점):
        #   - L2 수치 mismatch: 1건당 -3점 (cap -10)
        #   - L10 외부 미존재 spec (404 확인): 1건당 -5점 (cap -15)
        # L3 unknown_acronyms 와 L9 unverified 는 감점 없음 — "근거 없음"이지 "오류"가 아님
        l2_penalty = min(10.0, max(0, l2_real_mismatch_count) * 3.0)
        l10_penalty = min(15.0, max(0, l10_invalid_count) * 5.0)

        # L12 — completeness band 기반 감점/유지 (가산은 없음, 만점 유지가 만점)
        # full(>=0.8): -0, soft_penalty(0.6~0.8): -3, needs_supplement(<0.6): -8
        l12_penalty = 0.0
        if l12_grade_band == "soft_penalty":
            l12_penalty = 3.0
        elif l12_grade_band == "needs_supplement":
            l12_penalty = 8.0
        elif l12_completeness_score is not None and l12_grade_band is None:
            # band 가 없으면 score 만으로 추정
            s = max(0.0, min(1.0, float(l12_completeness_score)))
            if s < 0.6:
                l12_penalty = 8.0
            elif s < 0.8:
                l12_penalty = 3.0

        overall = max(0.0, overall - l2_penalty - l10_penalty - l12_penalty)
        overall = round(overall, 1)

        # 60점 최소 보장 룰 (추가):
        # RAG 소스 ≥4개 확보 + L2/L3/L4 모두 통과(≥0.8) + fallback 아님 → overall ≥ 60
        # → 검색 품질이 낮아 avg_relevance가 작게 나와도 정상 답변에 과한 감점 방지
        floor_applied = False
        if (
            src_count >= 4
            and components["l2_numerical"] >= 0.8
            and components["l3_spec"]      >= 0.8
            and components["l4_physics"]   >= 0.8
            and not fallback
        ):
            if overall < 60.0:
                overall = 60.0
                floor_applied = True

        grade = self.assign_grade(overall)

        # 설명 생성
        expl_parts = [
            f"소스 {src_count}개",
            f"평균 relevance {avg_rel:.2f}",
            f"L2={components['l2_numerical']:.2f}",
            f"L3={components['l3_spec']:.2f}",
            f"L4={components['l4_physics']:.2f}",
        ]
        if fallback:
            expl_parts.append("fallback (-20%)")
        if floor_applied:
            expl_parts.append("60점 최소보장 적용")
        if l9_supported_ratio is not None:
            expl_parts.append(f"L9 ratio {l9_supported_ratio:.2f}"
                              + (f" (+{l9_bonus:.0f})" if l9_bonus > 0 else ""))
        if l2_penalty > 0:
            expl_parts.append(f"L2 mismatch {l2_real_mismatch_count}건 (-{l2_penalty:.0f})")
        if l10_penalty > 0:
            expl_parts.append(f"L10 invalid {l10_invalid_count}건 (-{l10_penalty:.0f})")
        if l12_penalty > 0:
            expl_parts.append(f"L12 {l12_grade_band or 'low'} (-{l12_penalty:.0f})")
        elif l12_completeness_score is not None:
            expl_parts.append(f"L12 cov {l12_completeness_score:.2f}")

        # ── Hard Gate — 치명 오류 시 등급 상한 강제(하향만) ──
        # 우선순위: 근거부족(F) > 물리위반/수치모순/spec미존재(D) > 출처없음(C)
        if _HARDGATE_ENABLED:
            cap = None
            reason = ""
            if l9_supported_ratio is not None and l9_supported_ratio < 0.5:
                cap, reason = "F", "supported_ratio<0.5"
            elif l4_score <= 0.2:
                cap, reason = "D", "물리위반"
            elif l2_real_mismatch_count > 0:
                cap, reason = "D", f"수치모순{l2_real_mismatch_count}"
            elif l9_critical_unsupported > 0:
                cap, reason = "D", f"핵심주장미확인{l9_critical_unsupported}"
            elif l10_invalid_count > 0:
                cap, reason = "D", f"spec미존재{l10_invalid_count}"
            elif src_count == 0 and not fallback:
                cap, reason = "C", "출처없음"
            if cap is not None:
                capped = _cap_grade(grade, cap)
                if capped != grade:
                    grade = capped
                    ceil = _GRADE_CEIL.get(cap)
                    if ceil is not None and overall > ceil:
                        overall = ceil
                    expl_parts.append(f"⚠️HardGate {reason}→≤{cap}")

        explanation = " · ".join(expl_parts)

        return ConfidenceScore(
            overall=overall,
            grade=grade,
            layer_scores={
                "L2": components["l2_numerical"],
                "L3": components["l3_spec"],
                "L4": components["l4_physics"],
            },
            components=components,
            explanation=explanation,
        )

    # ------------------------------------------------------------------
    def assign_grade(self, score: float) -> str:
        """0~100 점수를 A/B/C/D/F 등급으로 변환."""
        if score >= 85.0:
            return "A"
        if score >= 70.0:
            return "B"
        if score >= 55.0:
            return "C"
        if score >= 40.0:
            return "D"
        return "F"

    def should_escalate(self, score: float) -> bool:
        """신뢰도가 임계값 미만이면 에스컬레이션 권고."""
        return (score / 100.0) < self._escalation_threshold
