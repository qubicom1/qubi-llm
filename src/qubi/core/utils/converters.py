"""단위 변환 유틸리티.

통신 분야에서 자주 사용하는 단위 변환 함수들을 제공한다.
"""

import math


class UnitConverter:
    """통신 단위 변환기."""

    @staticmethod
    def dbm_to_watts(dbm: float) -> float:
        """dBm을 Watts로 변환.

        Args:
            dbm: 전력 (dBm).

        Returns:
            전력 (Watts).
        """
        ...

    @staticmethod
    def watts_to_dbm(watts: float) -> float:
        """Watts를 dBm으로 변환.

        Args:
            watts: 전력 (Watts).

        Returns:
            전력 (dBm).
        """
        ...

    @staticmethod
    def linear_to_db(value: float) -> float:
        """선형 값을 dB로 변환.

        Args:
            value: 선형 값.

        Returns:
            dB 값.
        """
        ...

    @staticmethod
    def db_to_linear(db: float) -> float:
        """dB를 선형 값으로 변환.

        Args:
            db: dB 값.

        Returns:
            선형 값.
        """
        ...

    @staticmethod
    def mhz_to_ghz(mhz: float) -> float:
        """MHz를 GHz로 변환."""
        ...

    @staticmethod
    def ghz_to_mhz(ghz: float) -> float:
        """GHz를 MHz로 변환."""
        ...

    @staticmethod
    def mbps_to_gbps(mbps: float) -> float:
        """Mbps를 Gbps로 변환."""
        ...
