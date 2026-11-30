"""L6 3GPP Release 버전 감지기.

답변과 RAG 소스에서 명시적 "Rel-17", "Release 16", "R15" 표기를 추출하고,
없을 경우 소스 spec 번호와 도입 시기로부터 가장 가능성 높은 릴리즈를 추정한다.
"""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass, field


@dataclass
class ReleaseInfo:
    """3GPP Release 정보."""

    release: str                # 예: "Rel-17", "unknown"
    confidence: float           # 0.0 ~ 1.0
    explicit: bool              # 텍스트에 명시되어 있었는지
    candidates: list[str] = field(default_factory=list)
    explanation: str = ""


# 명시적 릴리즈 언급 패턴
_RELEASE_PATTERNS = [
    # (?<!\w) / (?!\d) 로 좌/우 경계 대체 — Unicode \b가 한국어와 오동작하는 문제 회피
    re.compile(r"(?<![A-Za-z])Rel(?:ease)?[-\s]?(\d{2})(?!\d)", re.IGNORECASE),
    re.compile(r"(?<![A-Za-z])R(\d{2})(?!\d)"),
]

# spec 번호별 주요 도입 릴리즈 (대표치)
# — 38.xxx(NR)은 Rel-15부터 시작, 후속 릴리즈에서 기능 확장
# — 36.xxx(LTE)은 Rel-8부터 시작
# — 23.501/502(5GC)은 Rel-15부터
# 최신 릴리즈 우선 가중
_SPEC_TO_RELEASE: dict[str, str] = {
    # NR 기본 — Rel-15 도입, 현재 Rel-18이 주류
    "38.211": "Rel-17",
    "38.212": "Rel-17",
    "38.213": "Rel-17",
    "38.214": "Rel-17",
    "38.215": "Rel-17",
    "38.300": "Rel-17",
    "38.321": "Rel-17",
    "38.331": "Rel-17",
    # 5GC
    "23.501": "Rel-17",
    "23.502": "Rel-17",
    "23.503": "Rel-17",
    "24.501": "Rel-17",
    "29.500": "Rel-17",
    "33.501": "Rel-17",
    # LTE — Rel-8 초도입, 최신 업데이트 Rel-17
    "36.211": "Rel-16",
    "36.212": "Rel-16",
    "36.213": "Rel-16",
    "36.300": "Rel-16",
    "36.331": "Rel-16",
}


class ReleaseDetector:
    """3GPP Release 버전 감지기."""

    def detect_explicit(self, text: str) -> list[str]:
        """텍스트에서 명시적 Rel-XX 표기를 추출."""
        if not text:
            return []
        found: list[str] = []
        for pattern in _RELEASE_PATTERNS:
            for m in pattern.finditer(text):
                num = m.group(1)
                found.append(f"Rel-{num}")
        return found

    # 시리즈 기반 기본 릴리즈 (2026 현재 기준 주류)
    # 38.xxx (NR) → Rel-17 (Rel-18 일부 기능도 배포 중)
    # 36.xxx (LTE) → Rel-16 (LTE는 유지 모드)
    # 23.5xx / 24.5xx / 29.5xx (5GC) → Rel-17
    # 22.xxx (Service) → Rel-17
    # 28.xxx (OAM) → Rel-17
    # 기타 시리즈 → Rel-17 (안전한 기본값)
    _SERIES_DEFAULT: dict[str, str] = {
        "38": "Rel-17",
        "36": "Rel-16",
        "37": "Rel-17",   # Multi-RAT
        "23": "Rel-17",   # Architecture
        "24": "Rel-17",   # NAS
        "29": "Rel-17",   # CN protocols
        "28": "Rel-17",   # OAM
        "22": "Rel-17",   # Service
        "21": "Rel-17",   # Vocabulary
        "33": "Rel-17",   # Security
        "32": "Rel-17",   # Charging / OAM
        "25": "Rel-15",   # UTRA (legacy)
        "26": "Rel-17",   # Codecs
        "27": "Rel-17",   # Terminals
    }

    def infer_from_specs(self, sources: list[dict], answer: str = "") -> list[str]:
        """소스 spec + 답변 텍스트에서 TS/TR 번호를 추출해 릴리즈를 추정.

        추정 순서:
          1. 정확 매칭 (`_SPEC_TO_RELEASE`)
          2. 시리즈 기본값 (`_SERIES_DEFAULT`)
        """
        candidates: list[str] = []

        def _collect_from_text(text: str) -> None:
            for m in re.finditer(r"(?<![0-9A-Za-z.])(\d{2})\.(\d{3})(?:-\d)?", text):
                series, full = m.group(1), f"{m.group(1)}.{m.group(2)}"
                if full in _SPEC_TO_RELEASE:
                    candidates.append(_SPEC_TO_RELEASE[full])
                elif series in self._SERIES_DEFAULT:
                    candidates.append(self._SERIES_DEFAULT[series])

        for src in sources or []:
            _collect_from_text(str(src.get("spec", "")))
            _collect_from_text(str(src.get("title", "")))
        if answer:
            _collect_from_text(answer)

        return candidates

    def detect(self, answer: str, sources: list[dict] | None = None) -> ReleaseInfo:
        """답변 + 소스로부터 릴리즈 버전 감지. 추정 불가 시 감점 없음 (confidence=0, release="unknown")."""
        explicit_releases = self.detect_explicit(answer)
        for src in sources or []:
            content = str(src.get("content", "")) + " " + str(src.get("title", ""))
            explicit_releases.extend(self.detect_explicit(content))

        if explicit_releases:
            counter = Counter(explicit_releases)
            release, count = counter.most_common(1)[0]
            confidence = min(1.0, count / max(len(explicit_releases), 1))
            return ReleaseInfo(
                release=release,
                confidence=round(confidence, 2),
                explicit=True,
                candidates=sorted(set(explicit_releases)),
                explanation=f"답변·소스에서 {count}회 언급됨",
            )

        inferred = self.infer_from_specs(sources or [], answer=answer)
        if inferred:
            counter = Counter(inferred)
            release, count = counter.most_common(1)[0]
            confidence = round(count / len(inferred) * 0.7, 2)  # 추정 상한 0.7
            return ReleaseInfo(
                release=release,
                confidence=confidence,
                explicit=False,
                candidates=sorted(set(inferred)),
                explanation=f"시리즈/spec 번호로 추정 ({count}/{len(inferred)})",
            )

        # 추정 불가 — 중립 (L5에 반영 안 됨, 감점 없음)
        return ReleaseInfo(
            release="unknown",
            confidence=0.0,
            explicit=False,
            candidates=[],
            explanation="릴리즈 정보 확인 불가 (감점 없음)",
        )
