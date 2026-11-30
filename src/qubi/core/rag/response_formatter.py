"""응답 포맷팅 및 출처 첨부.

LLM 생성 응답을 최종 사용자에게 전달할 형태로 포맷팅하고,
참조한 소스 문서의 출처 정보를 구조화하여 첨부한다.
"""

from dataclasses import dataclass, field
from enum import Enum


class ResponseFormat(Enum):
    """응답 포맷 유형."""

    MARKDOWN = "markdown"
    PLAIN = "plain"
    JSON = "json"
    HTML = "html"


@dataclass
class SourceAttribution:
    """출처 정보."""

    doc_id: str
    title: str
    source: str
    page: int | None = None
    relevance_score: float = 0.0


@dataclass
class FormattedResponse:
    """포맷팅된 최종 응답."""

    content: str
    format: ResponseFormat
    sources: list[SourceAttribution] = field(default_factory=list)
    confidence_grade: str = ""
    metadata: dict = field(default_factory=dict)


class ResponseFormatter:
    """RAG 파이프라인 최종 응답 포맷터."""

    def __init__(
        self,
        default_format: ResponseFormat = ResponseFormat.MARKDOWN,
        include_sources: bool = True,
    ) -> None:
        """포맷터 초기화.

        Args:
            default_format: 기본 응답 포맷.
            include_sources: 출처 정보 포함 여부.
        """
        self._default_format = default_format
        self._include_sources = include_sources

    def format(
        self,
        response: str,
        *,
        sources: list[dict],
        confidence_grade: str = "",
        output_format: ResponseFormat | None = None,
    ) -> FormattedResponse:
        """응답을 최종 형태로 포맷팅.

        Args:
            response: LLM 생성 원본 응답.
            sources: 참조 소스 문서 목록.
            confidence_grade: 신뢰도 등급.
            output_format: 출력 포맷 (None이면 기본 포맷 사용).

        Returns:
            포맷팅된 최종 응답.
        """
        ...

    def build_source_attributions(self, sources: list[dict]) -> list[SourceAttribution]:
        """소스 문서에서 출처 정보를 추출.

        Args:
            sources: 소스 문서 목록.

        Returns:
            출처 정보 목록.
        """
        ...

    def render_markdown(self, response: str, sources: list[SourceAttribution]) -> str:
        """마크다운 형태로 응답 렌더링.

        Args:
            response: LLM 응답 텍스트.
            sources: 출처 정보.

        Returns:
            마크다운 포맷 응답.
        """
        ...
