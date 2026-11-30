"""좌표계 변환 유틸리티 모듈.

WGS84, UTM, TM 등 다양한 좌표계 간의 변환 기능과 거리/방위각 계산 기능을
제공한다.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Final


# 주요 측지 기준계 상수
WGS84_A: Final[float] = 6_378_137.0  # 장반경 (m)
WGS84_F: Final[float] = 1 / 298.257223563  # 편평률


@dataclass(frozen=True)
class UTMCoordinate:
    """UTM 좌표를 담는 불변 데이터 클래스."""

    easting: float
    northing: float
    zone_number: int
    zone_letter: str


@dataclass(frozen=True)
class TMCoordinate:
    """TM (Transverse Mercator) 좌표를 담는 불변 데이터 클래스."""

    x: float
    y: float
    central_meridian: float


@dataclass(frozen=True)
class WGS84Coordinate:
    """WGS84 좌표를 담는 불변 데이터 클래스."""

    latitude: float
    longitude: float
    altitude: float = 0.0


class CoordinateConverter:
    """좌표계 변환 유틸리티.

    WGS84, UTM, TM 좌표계 간의 변환과 두 지점 간 거리 및 방위각 계산을
    제공하는 정적 메서드 모음 클래스이다.
    """

    @staticmethod
    def wgs84_to_utm(
        lat: float,
        lon: float,
        zone: int | None = None,
        datum: str = "WGS84",
    ) -> UTMCoordinate:
        """WGS84 좌표를 UTM 좌표로 변환한다.

        Args:
            lat: 위도 (도 단위, -90 ~ 90).
            lon: 경도 (도 단위, -180 ~ 180).
            zone: UTM 존 번호. None이면 경도에서 자동 결정한다.
            datum: 측지 기준계. 기본값은 'WGS84'.

        Returns:
            변환된 UTM 좌표.

        Raises:
            ValueError: 위도 또는 경도가 유효 범위를 벗어난 경우.
        """
        ...

    @staticmethod
    def utm_to_wgs84(
        easting: float,
        northing: float,
        zone: int,
        northern_hemisphere: bool = True,
        datum: str = "WGS84",
    ) -> WGS84Coordinate:
        """UTM 좌표를 WGS84 좌표로 변환한다.

        Args:
            easting: UTM Easting 값 (미터).
            northing: UTM Northing 값 (미터).
            zone: UTM 존 번호 (1 ~ 60).
            northern_hemisphere: 북반구 여부. 기본값은 True.
            datum: 측지 기준계. 기본값은 'WGS84'.

        Returns:
            변환된 WGS84 좌표.

        Raises:
            ValueError: 존 번호가 유효 범위를 벗어난 경우.
        """
        ...

    @staticmethod
    def wgs84_to_tm(
        lat: float,
        lon: float,
        central_meridian: float = 127.0,
        datum: str = "WGS84",
    ) -> TMCoordinate:
        """WGS84 좌표를 TM (Transverse Mercator) 좌표로 변환한다.

        한국 중부원점(127도)을 기본 중앙자오선으로 사용한다.

        Args:
            lat: 위도 (도 단위).
            lon: 경도 (도 단위).
            central_meridian: 중앙자오선 경도. 기본값은 127.0 (한국 중부원점).
            datum: 측지 기준계. 기본값은 'WGS84'.

        Returns:
            변환된 TM 좌표.
        """
        ...

    @staticmethod
    def calculate_distance(
        lat1: float,
        lon1: float,
        lat2: float,
        lon2: float,
        method: str = "vincenty",
    ) -> float:
        """두 WGS84 좌표 간의 거리를 계산한다.

        Vincenty 공식(기본값) 또는 Haversine 공식을 사용하여
        타원체 위의 측지선 거리를 산출한다.

        Args:
            lat1: 첫 번째 지점 위도 (도 단위).
            lon1: 첫 번째 지점 경도 (도 단위).
            lat2: 두 번째 지점 위도 (도 단위).
            lon2: 두 번째 지점 경도 (도 단위).
            method: 거리 계산 방법 ('vincenty' 또는 'haversine').

        Returns:
            두 지점 간 거리 (미터 단위).

        Raises:
            ValueError: 지원하지 않는 계산 방법을 지정한 경우.
        """
        ...

    @staticmethod
    def calculate_bearing(
        lat1: float,
        lon1: float,
        lat2: float,
        lon2: float,
    ) -> float:
        """두 WGS84 좌표 간의 방위각을 계산한다.

        첫 번째 지점에서 두 번째 지점을 바라보는 초기 방위각(initial bearing)을
        계산한다.

        Args:
            lat1: 출발 지점 위도 (도 단위).
            lon1: 출발 지점 경도 (도 단위).
            lat2: 도착 지점 위도 (도 단위).
            lon2: 도착 지점 경도 (도 단위).

        Returns:
            방위각 (도 단위, 0 ~ 360). 북쪽이 0도, 시계 방향으로 증가.
        """
        ...
