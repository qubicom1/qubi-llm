"""통신 약어 사전 관리.

3GPP, ITU, GSMA 등의 통신 약어를 관리하고
쿼리 확장 및 문서 인덱싱에 활용한다.
"""


class AbbreviationDictionary:
    """통신 약어 사전."""

    def __init__(self) -> None:
        """사전 초기화. 기본 약어 세트 로드."""
        self._dict: dict[str, str] = {}
        self._reverse_dict: dict[str, list[str]] = {}

    def load(self, source: str) -> None:
        """약어 사전을 파일 또는 DB에서 로드.

        Args:
            source: 사전 파일 경로 또는 DB URI.
        """
        ...

    def lookup(self, abbreviation: str) -> str | None:
        """약어의 전체 명칭을 조회.

        Args:
            abbreviation: 조회할 약어 (e.g., 'MIMO').

        Returns:
            전체 명칭 또는 None.
        """
        ...

    def reverse_lookup(self, full_name: str) -> list[str]:
        """전체 명칭으로 약어를 역조회.

        Args:
            full_name: 전체 명칭.

        Returns:
            매칭되는 약어 목록.
        """
        ...

    def add(self, abbreviation: str, full_name: str) -> None:
        """약어를 사전에 추가.

        Args:
            abbreviation: 약어.
            full_name: 전체 명칭.
        """
        ...
