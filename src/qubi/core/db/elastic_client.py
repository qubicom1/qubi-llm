"""Elasticsearch 클라이언트.

전문 검색, 형태소 분석, 한국어/영어 멀티링귀얼 검색을 지원한다.
"""

from dataclasses import dataclass


@dataclass
class ElasticConfig:
    """Elasticsearch 연결 설정."""

    host: str = "localhost"
    port: int = 9200
    index_name: str = "qubi_docs"


class ElasticClient:
    """Elasticsearch 클라이언트."""

    def __init__(self, config: ElasticConfig | None = None) -> None:
        self._config = config or ElasticConfig()
        self._client = None

    async def connect(self) -> None:
        """Elasticsearch에 연결."""
        ...

    async def create_index(self, name: str, mappings: dict) -> None:
        """인덱스 생성.

        Args:
            name: 인덱스 이름.
            mappings: 인덱스 매핑.
        """
        ...

    async def index_document(self, doc: dict, *, doc_id: str | None = None) -> str:
        """문서를 인덱싱.

        Args:
            doc: 인덱싱할 문서.
            doc_id: 문서 ID. None이면 자동 생성.

        Returns:
            문서 ID.
        """
        ...

    async def search(self, query: str, *, top_k: int = 10) -> list[dict]:
        """전문 검색.

        Args:
            query: 검색 쿼리.
            top_k: 최대 결과 수.

        Returns:
            검색 결과.
        """
        ...

    async def bulk_index(self, documents: list[dict]) -> int:
        """대량 인덱싱.

        Args:
            documents: 인덱싱할 문서 목록.

        Returns:
            인덱싱된 문서 수.
        """
        ...

    async def close(self) -> None:
        """연결 종료."""
        ...
