"""쿼리 확장기 - 동의어, 약어 확장 및 HyDE.

통신 도메인 약어 사전과 HyDE(Hypothetical Document Embeddings)를
활용하여 검색 재현율을 향상시킨다.
"""

from dataclasses import dataclass, field


@dataclass
class ExpandedQuery:
    """확장된 쿼리."""

    original: str
    expanded_terms: list[str] = field(default_factory=list)
    hypothetical_doc: str = ""
    synonyms: list[str] = field(default_factory=list)


class QueryExpander:
    """통신 도메인 특화 쿼리 확장기."""

    def __init__(self, abbreviation_dict: dict[str, str] | None = None) -> None:
        """확장기 초기화.

        Args:
            abbreviation_dict: 통신 약어 사전 (e.g., {'MIMO': 'Multiple-Input Multiple-Output'}).
        """
        self._abbreviation_dict = abbreviation_dict or {}

    def expand(self, query: str) -> ExpandedQuery:
        """쿼리를 확장.

        약어 확장, 동의어 추가, HyDE 가설 문서 생성을 수행.

        Args:
            query: 원본 사용자 쿼리.

        Returns:
            확장된 쿼리 객체.
        """
        ...

    def expand_abbreviations(self, query: str) -> str:
        """통신 약어를 풀어서 확장.

        Args:
            query: 약어가 포함된 쿼리.

        Returns:
            약어가 확장된 쿼리.
        """
        ...

    async def generate_hypothetical_document(self, query: str) -> str:
        """HyDE - 쿼리에 대한 가설 문서를 생성.

        Args:
            query: 사용자 쿼리.

        Returns:
            LLM이 생성한 가설 문서.
        """
        ...
