"""원문 소스 검증기 - 응답 내 주장과 원본 문서의 일치 여부를 검증."""

from dataclasses import dataclass


@dataclass
class ClaimVerification:
    """개별 주장 검증 결과."""

    claim: str
    supported: bool
    source_doc_id: str | None
    evidence: str | None
    confidence: float


class SourceVerifier:
    """응답 내 주장을 원본 소스와 대조 검증."""

    def extract_claims(self, response: str) -> list[str]:
        """응답에서 검증 가능한 주장을 추출.

        Args:
            response: LLM 응답 텍스트.

        Returns:
            추출된 주장 목록.
        """
        ...

    def verify_claim(self, claim: str, sources: list[dict]) -> ClaimVerification:
        """개별 주장을 소스 문서와 대조 검증.

        Args:
            claim: 검증할 주장.
            sources: 원본 소스 문서.

        Returns:
            주장 검증 결과.
        """
        ...

    def verify_all(self, response: str, sources: list[dict]) -> list[ClaimVerification]:
        """응답 내 모든 주장을 일괄 검증.

        Args:
            response: LLM 응답.
            sources: 원본 소스 문서.

        Returns:
            전체 주장 검증 결과.
        """
        ...
