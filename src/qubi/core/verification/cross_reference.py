"""다중 소스 교차 검증기.

여러 소스 문서 간의 정보 일관성을 확인하여,
상충하는 내용이 있는지 검출한다.
"""

from dataclasses import dataclass, field


@dataclass
class Contradiction:
    """소스 간 모순 정보."""

    claim: str
    source_a: str
    source_b: str
    description: str


@dataclass
class CrossReferenceResult:
    """교차 검증 결과."""

    consistent: bool
    score: float
    contradictions: list[Contradiction] = field(default_factory=list)
    corroborated_claims: list[str] = field(default_factory=list)
    details: dict = field(default_factory=dict)


class CrossReferenceVerifier:
    """다중 소스 교차 검증기."""

    def __init__(self, min_corroboration: int = 2) -> None:
        """교차 검증기 초기화.

        Args:
            min_corroboration: 주장을 검증된 것으로 인정하는 최소 소스 수.
        """
        self._min_corroboration = min_corroboration

    async def verify(
        self,
        response: str,
        sources: list[dict],
    ) -> CrossReferenceResult:
        """응답 내 주장들을 다중 소스로 교차 검증.

        Args:
            response: 검증할 LLM 응답.
            sources: 원본 소스 문서 목록.

        Returns:
            교차 검증 결과.
        """
        ...

    async def extract_claims(self, response: str) -> list[str]:
        """응답에서 검증 가능한 주장을 추출.

        Args:
            response: LLM 응답 텍스트.

        Returns:
            추출된 주장 목록.
        """
        ...

    async def find_contradictions(
        self, claims: list[str], sources: list[dict]
    ) -> list[Contradiction]:
        """주장과 소스 간 모순을 검출.

        Args:
            claims: 검증할 주장 목록.
            sources: 소스 문서 목록.

        Returns:
            검출된 모순 목록.
        """
        ...
