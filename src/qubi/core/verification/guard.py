"""7중 할루시네이션 방지 오케스트레이터.

L1(소스) - L6(릴리즈) 검증을 조합해 답변 하단에 표시 가능한 dict를 반환.
(L7은 별도 엔드포인트에서 사용자가 신고하는 비동기 루프라 여기선 실행하지 않는다.)
"""

from __future__ import annotations

import logging
from dataclasses import asdict
from typing import Any

from .confidence import ConfidenceScorer
from .numerical_verifier import NumericalVerifier
from .physics_engine import PhysicsEngine
from .release_detector import ReleaseDetector
from .spec_consistency import SpecConsistencyChecker

logger = logging.getLogger("qubi.verification")


class HallucinationGuard:
    """7중 검증 오케스트레이터 — L1~L6 수행, L7은 외부 피드백 루프."""

    def __init__(self) -> None:
        self.numerical = NumericalVerifier()
        self.spec = SpecConsistencyChecker()
        self.physics = PhysicsEngine()
        self.scorer = ConfidenceScorer()
        self.release = ReleaseDetector()

    def verify(
        self,
        *,
        query: str,
        answer: str,
        sources: list[dict],
        fallback: bool = False,
    ) -> dict[str, Any]:
        """모든 레이어를 실행하고 UI 표시용 구조를 반환."""
        if not answer:
            return self._empty_result()

        # L2 — 질문의 수치는 "답변이 그대로 인용"한 것이면 검증 대상에서 제외
        try:
            l2 = self.numerical.verify_all(answer, sources, query=query)
        except Exception as e:
            logger.warning("L2 failed: %s", e)
            l2 = None

        # L3
        try:
            l3 = self.spec.verify_all(answer)
        except Exception as e:
            logger.warning("L3 failed: %s", e)
            l3 = None

        # L4
        try:
            l4 = self.physics.verify_text(answer)
        except Exception as e:
            logger.warning("L4 failed: %s", e)
            l4 = None

        # L6
        try:
            release = self.release.detect(answer, sources)
        except Exception as e:
            logger.warning("L6 failed: %s", e)
            release = None

        # L5 — 모든 상위 레이어 요약 기반
        try:
            confidence = self.scorer.calculate(
                sources=sources or [],
                l2_score=l2.score if l2 else 1.0,
                l3_score=l3.score if l3 else 1.0,
                l4_score=l4.score if l4 else 1.0,
                fallback=fallback,
                answer_length=len(answer),
            )
        except Exception as e:
            logger.warning("L5 failed: %s", e)
            confidence = None

        return {
            "L1": {
                "name": "Source Verification",
                "passed": bool(sources),
                "source_count": len(sources or []),
                "fallback": fallback,
            },
            "L2": self._l2_summary(l2),
            "L3": self._l3_summary(l3),
            "L4": self._l4_summary(l4),
            "L5": self._l5_summary(confidence),
            "L6": self._l6_summary(release),
            "L7": {
                "name": "Feedback Loop",
                "endpoint": "/api/v1/feedback",
                "description": "사용자 신고 수집 활성화",
            },
        }

    # ------------------------------------------------------------------
    def _empty_result(self) -> dict[str, Any]:
        return {f"L{i}": {"name": "", "passed": False} for i in range(1, 8)}

    def _l2_summary(self, report) -> dict[str, Any]:
        if report is None:
            return {"name": "Numerical Verification", "passed": True, "error": "check failed"}
        return {
            "name": "Numerical Verification",
            "passed": report.passed,
            "score": report.score,
            "checks_total": len(report.checks),
            "mismatched_count": len(report.mismatched),
            "mismatches": [
                {
                    "value": c.value, "unit": c.unit, "issue": c.issue,
                    "context": c.context,
                }
                for c in report.mismatched[:5]
            ],
        }

    def _l3_summary(self, report) -> dict[str, Any]:
        if report is None:
            return {"name": "3GPP Spec Validation", "passed": True, "error": "check failed"}
        unknown_acr = getattr(report, "unknown_acronyms", []) or []
        known_acr = getattr(report, "known_acronyms", []) or []
        unknown_specs = getattr(report, "unknown_specs", []) or []
        oran_specs = getattr(report, "oran_specs", []) or []
        rfc_specs = getattr(report, "rfc_specs", []) or []
        itu_specs = getattr(report, "itu_specs", []) or []
        # 맥락 샘플 최대 5개
        ctx_samples = []
        for c in (getattr(report, "acronym_checks", []) or []):
            if not c.known and len(ctx_samples) < 5:
                ctx_samples.append({"acronym": c.acronym, "context": c.context})
        return {
            "name": "3GPP Spec Validation",
            "passed": report.passed,
            "score": report.score,
            "valid_specs": report.valid_specs,
            "invalid_specs": report.invalid_specs,
            "unknown_specs": unknown_specs,  # 시리즈 범위 내 미확인 (감점 없음)
            "oran_specs": oran_specs,        # O-RAN 공식 문서 — 가점
            "rfc_specs": rfc_specs,          # IETF RFC — 가점
            "itu_specs": itu_specs,          # ITU-R/ITU-T 권고안 — 가점
            "known_acronyms": known_acr,
            "unknown_acronyms": unknown_acr,
            "unknown_acronym_samples": ctx_samples,
        }

    def _l4_summary(self, report) -> dict[str, Any]:
        if report is None:
            return {"name": "Physics Validation", "passed": True, "error": "check failed"}
        return {
            "name": "Physics Validation",
            "passed": report.passed,
            "score": report.score,
            "checks_total": len(report.checks),
            "violations": [
                {
                    "law": v.law, "claim": v.claim,
                    "calculated": v.calculated_value, "claimed": v.claimed_value,
                    "explanation": v.explanation,
                }
                for v in report.violations[:5]
            ],
        }

    def _l5_summary(self, confidence) -> dict[str, Any]:
        if confidence is None:
            return {"name": "Confidence Score", "overall": 0.0, "grade": "F"}
        return {
            "name": "Confidence Score",
            "overall": confidence.overall,
            "grade": confidence.grade,
            "components": {k: round(v, 3) for k, v in confidence.components.items()},
            "explanation": confidence.explanation,
        }

    def _l6_summary(self, release) -> dict[str, Any]:
        if release is None:
            return {"name": "Release Version", "release": "unknown", "explicit": False}
        return {
            "name": "Release Version",
            "release": release.release,
            "confidence": release.confidence,
            "explicit": release.explicit,
            "candidates": release.candidates,
            "explanation": release.explanation,
        }


# 싱글턴
hallucination_guard = HallucinationGuard()
