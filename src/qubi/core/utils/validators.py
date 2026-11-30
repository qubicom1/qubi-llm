"""입력 검증 유틸리티.

사용자 입력, 설정값, 통신 파라미터의 유효성을 검증한다.
"""


class InputValidator:
    """입력 검증기."""

    @staticmethod
    def validate_frequency(value: float, unit: str = "MHz") -> bool:
        """주파수 값 유효성 검증.

        Args:
            value: 주파수 값.
            unit: 주파수 단위.

        Returns:
            유효 여부.
        """
        ...

    @staticmethod
    def validate_power(value: float, unit: str = "dBm") -> bool:
        """전력 값 유효성 검증.

        Args:
            value: 전력 값.
            unit: 전력 단위.

        Returns:
            유효 여부.
        """
        ...

    @staticmethod
    def validate_coordinates(lat: float, lon: float) -> bool:
        """GPS 좌표 유효성 검증.

        Args:
            lat: 위도.
            lon: 경도.

        Returns:
            유효 여부.
        """
        ...

    @staticmethod
    def sanitize_query(query: str) -> str:
        """사용자 쿼리를 안전하게 정제.

        Args:
            query: 원본 쿼리.

        Returns:
            정제된 쿼리.
        """
        ...
