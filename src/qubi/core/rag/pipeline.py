"""RAG 8단계 파이프라인 오케스트레이터.

1. Query Understanding → 2. Query Expansion → 3. Retrieval
→ 4. Reranking → 5. Context Assembly → 6. Generation
→ 7. Verification → 8. Response Formatting
"""

from dataclasses import dataclass, field
from enum import Enum


class PipelineStage(Enum):
    """RAG 파이프라인 단계."""

    QUERY_UNDERSTANDING = "query_understanding"
    QUERY_EXPANSION = "query_expansion"
    RETRIEVAL = "retrieval"
    RERANKING = "reranking"
    CONTEXT_ASSEMBLY = "context_assembly"
    GENERATION = "generation"
    VERIFICATION = "verification"
    RESPONSE_FORMATTING = "response_formatting"


@dataclass
class RAGContext:
    """RAG 파이프라인 실행 컨텍스트."""

    query: str
    intent: str = ""
    expanded_queries: list[str] = field(default_factory=list)
    retrieved_docs: list[dict] = field(default_factory=list)
    reranked_docs: list[dict] = field(default_factory=list)
    assembled_context: str = ""
    generated_response: str = ""
    verification_result: dict = field(default_factory=dict)
    final_response: str = ""
    sources: list[dict] = field(default_factory=list)
    confidence_score: float = 0.0


class RAGPipeline:
    """8단계 RAG 파이프라인 오케스트레이터."""

    def __init__(self, config: dict | None = None) -> None:
        """파이프라인 초기화.

        Args:
            config: 파이프라인 설정.
        """
        self._config = config or {}
        self._stages: list[PipelineStage] = list(PipelineStage)

    async def execute(self, query: str, *, domain: str | None = None) -> RAGContext:
        """전체 RAG 파이프라인을 실행.

        Args:
            query: 사용자 질의.
            domain: 통신 도메인 힌트.

        Returns:
            파이프라인 실행 결과 컨텍스트.
        """
        ...

    async def execute_stage(self, stage: PipelineStage, context: RAGContext) -> RAGContext:
        """개별 파이프라인 단계를 실행.

        Args:
            stage: 실행할 단계.
            context: 현재 파이프라인 컨텍스트.

        Returns:
            업데이트된 컨텍스트.
        """
        ...

    def get_pipeline_metrics(self) -> dict:
        """파이프라인 실행 메트릭을 반환."""
        ...
