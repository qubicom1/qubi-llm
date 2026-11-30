"""응답 포매팅 유틸리티.

LLM 응답에 출처 첨부, 마크다운 포맷팅, 표 생성 등을 수행한다.
"""

from dataclasses import dataclass


@dataclass
class FormattedResponse:
    """포맷팅된 응답."""

    content: str
    sources_section: str
    confidence_badge: str
    full_response: str


class ResponseFormatter:
    """LLM 응답 포매터."""

    def format(
        self,
        answer: str,
        *,
        sources: list[dict] | None = None,
        confidence: float = 0.0,
        include_sources: bool = True,
    ) -> FormattedResponse:
        """응답을 포맷팅.

        Args:
            answer: LLM 생성 응답.
            sources: 출처 정보.
            confidence: 신뢰도 점수.
            include_sources: 출처 섹션 포함 여부.

        Returns:
            포맷팅된 응답.
        """
        ...

    def format_table(self, headers: list[str], rows: list[list]) -> str:
        """마크다운 표를 생성.

        Args:
            headers: 컬럼 헤더.
            rows: 테이블 행 데이터.

        Returns:
            마크다운 표 문자열.
        """
        ...

    def format_sources(self, sources: list[dict]) -> str:
        """출처 섹션을 포맷팅.

        Args:
            sources: 출처 정보 목록.

        Returns:
            포맷팅된 출처 섹션.
        """
        ...
