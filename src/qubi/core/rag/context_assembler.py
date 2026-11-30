"""컨텍스트 조합 및 압축기.

재순위된 문서들을 LLM 입력에 적합한 형태로 조합하고,
토큰 한도 내에서 최대한 정보를 보존하도록 압축한다.
"""

from dataclasses import dataclass, field


@dataclass
class AssembledContext:
    """조합된 컨텍스트."""

    text: str
    token_count: int
    doc_ids: list[str] = field(default_factory=list)
    compression_ratio: float = 1.0
    metadata: dict = field(default_factory=dict)


class ContextAssembler:
    """재순위된 문서를 LLM 컨텍스트로 조합 및 압축."""

    def __init__(
        self,
        max_context_tokens: int = 4096,
        overlap_strategy: str = "merge",
    ) -> None:
        """컨텍스트 조합기 초기화.

        Args:
            max_context_tokens: 최대 컨텍스트 토큰 수.
            overlap_strategy: 중복 처리 전략 ('merge', 'deduplicate', 'prioritize').
        """
        self._max_context_tokens = max_context_tokens
        self._overlap_strategy = overlap_strategy

    def assemble(
        self,
        documents: list[dict],
        *,
        query: str,
        domain: str | None = None,
    ) -> AssembledContext:
        """문서들을 하나의 컨텍스트로 조합.

        Args:
            documents: 재순위된 문서 목록.
            query: 원본 사용자 질의.
            domain: 통신 도메인 힌트.

        Returns:
            조합된 컨텍스트.
        """
        ...

    def compress(self, context: str, *, target_tokens: int) -> str:
        """컨텍스트를 목표 토큰 수 이내로 압축.

        Args:
            context: 원본 컨텍스트 텍스트.
            target_tokens: 목표 토큰 수.

        Returns:
            압축된 컨텍스트 텍스트.
        """
        ...

    def deduplicate(self, documents: list[dict]) -> list[dict]:
        """중복 문서 및 중복 구간을 제거.

        Args:
            documents: 문서 목록.

        Returns:
            중복 제거된 문서 목록.
        """
        ...
