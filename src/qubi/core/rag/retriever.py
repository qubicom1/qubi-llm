"""멀티소스 검색기 - 벡터/그래프/키워드 하이브리드 검색.

Milvus(벡터), Neo4j(그래프), Elasticsearch(키워드) 세 소스에서
병렬 검색을 수행하고 결과를 통합한다.
"""

from dataclasses import dataclass, field
from enum import Enum


class RetrievalSource(Enum):
    """검색 소스 유형."""

    VECTOR = "vector"
    GRAPH = "graph"
    KEYWORD = "keyword"


@dataclass
class RetrievedDocument:
    """검색된 문서."""

    content: str
    source: RetrievalSource
    score: float
    metadata: dict = field(default_factory=dict)
    doc_id: str = ""


class HybridRetriever:
    """벡터 + 그래프 + 키워드 하이브리드 검색기."""

    def __init__(
        self,
        milvus_client=None,
        neo4j_client=None,
        elastic_client=None,
    ) -> None:
        """검색기 초기화.

        Args:
            milvus_client: Milvus 벡터 DB 클라이언트.
            neo4j_client: Neo4j 그래프 DB 클라이언트.
            elastic_client: Elasticsearch 클라이언트.
        """
        self._milvus = milvus_client
        self._neo4j = neo4j_client
        self._elastic = elastic_client

    async def retrieve(
        self,
        query: str,
        *,
        top_k: int = 10,
        sources: list[RetrievalSource] | None = None,
    ) -> list[RetrievedDocument]:
        """멀티소스 하이브리드 검색 수행.

        Args:
            query: 검색 질의.
            top_k: 반환할 최대 문서 수.
            sources: 사용할 검색 소스 목록. None이면 전체 소스 사용.

        Returns:
            검색된 문서 목록 (스코어 기준 정렬).
        """
        ...

    async def vector_search(self, query: str, top_k: int = 10) -> list[RetrievedDocument]:
        """Milvus 벡터 유사도 검색.

        Args:
            query: 검색 질의.
            top_k: 반환할 최대 문서 수.

        Returns:
            벡터 검색 결과.
        """
        ...

    async def graph_search(self, query: str, top_k: int = 10) -> list[RetrievedDocument]:
        """Neo4j 그래프 기반 관계형 검색.

        Args:
            query: 검색 질의.
            top_k: 반환할 최대 문서 수.

        Returns:
            그래프 검색 결과.
        """
        ...

    async def keyword_search(self, query: str, top_k: int = 10) -> list[RetrievedDocument]:
        """Elasticsearch 키워드 검색.

        Args:
            query: 검색 질의.
            top_k: 반환할 최대 문서 수.

        Returns:
            키워드 검색 결과.
        """
        ...

    def merge_results(
        self, results: dict[RetrievalSource, list[RetrievedDocument]]
    ) -> list[RetrievedDocument]:
        """멀티소스 검색 결과를 RRF(Reciprocal Rank Fusion)로 통합.

        Args:
            results: 소스별 검색 결과.

        Returns:
            통합 및 정렬된 문서 목록.
        """
        ...
