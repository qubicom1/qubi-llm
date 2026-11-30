"""커버리지 히트맵 모듈.

기지국 측정 데이터를 기반으로 커버리지 히트맵을 생성하고 분석하는 기능을 제공한다.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any

import numpy as np
from numpy.typing import NDArray


class SignalType(StrEnum):
    """측정 신호 유형."""

    RSRP = "rsrp"
    RSRQ = "rsrq"
    SINR = "sinr"


@dataclass
class MeasurementData:
    """측정 데이터를 담는 데이터 클래스."""

    latitude: float
    longitude: float
    value: float
    signal_type: SignalType
    timestamp: str | None = None


@dataclass
class SiteLocation:
    """기지국 위치 정보."""

    site_id: str
    latitude: float
    longitude: float
    antenna_height: float = 0.0
    azimuth: float = 0.0


class CoverageHeatmapGenerator:
    """커버리지 히트맵 생성기.

    측정 데이터와 기지국 위치 정보를 기반으로 커버리지 히트맵을 생성하고,
    지도 오버레이, 커버리지 비율 계산, GeoJSON 내보내기 등의 기능을 제공한다.
    """

    def __init__(
        self,
        measurement_data: list[MeasurementData],
        site_locations: list[SiteLocation],
        resolution_m: float = 50.0,
        signal_type: SignalType = SignalType.RSRP,
    ) -> None:
        """CoverageHeatmapGenerator를 초기화한다.

        Args:
            measurement_data: 측정 데이터 목록.
            site_locations: 기지국 위치 목록.
            resolution_m: 히트맵 해상도 (미터 단위). 기본값은 50m.
            signal_type: 측정 신호 유형 (rsrp/rsrq/sinr).
        """
        ...

    def generate_heatmap(
        self,
        bounds: tuple[float, float, float, float] | None = None,
        interpolation_method: str = "idw",
    ) -> NDArray[np.float64]:
        """커버리지 히트맵을 생성한다.

        측정 데이터를 보간하여 지정된 영역의 히트맵 배열을 반환한다.

        Args:
            bounds: 히트맵 영역 경계 (min_lat, min_lon, max_lat, max_lon).
                None이면 측정 데이터 범위를 자동으로 사용한다.
            interpolation_method: 보간 방법 ('idw', 'kriging', 'nearest').

        Returns:
            2차원 히트맵 배열.
        """
        ...

    def overlay_on_map(
        self,
        heatmap: NDArray[np.float64],
        map_provider: str = "openstreetmap",
        opacity: float = 0.6,
    ) -> Any:
        """히트맵을 지도 위에 오버레이한다.

        Args:
            heatmap: generate_heatmap으로 생성된 히트맵 배열.
            map_provider: 배경 지도 제공자 이름.
            opacity: 오버레이 투명도 (0.0 ~ 1.0).

        Returns:
            지도 오버레이 객체.
        """
        ...

    def calculate_coverage_ratio(
        self,
        heatmap: NDArray[np.float64],
        threshold: float = -100.0,
    ) -> dict[str, float]:
        """커버리지 비율을 계산한다.

        임계값 이상의 신호 세기를 갖는 영역의 비율을 산출한다.

        Args:
            heatmap: generate_heatmap으로 생성된 히트맵 배열.
            threshold: 커버리지 판정 임계값 (dBm 기준). 기본값은 -100.0.

        Returns:
            커버리지 통계 딕셔너리. 키: 'coverage_ratio', 'covered_area_km2',
            'total_area_km2', 'mean_signal', 'median_signal'.
        """
        ...

    def export_geojson(
        self,
        heatmap: NDArray[np.float64],
        output_path: str,
        *,
        include_sites: bool = True,
    ) -> str:
        """히트맵 결과를 GeoJSON 파일로 내보낸다.

        Args:
            heatmap: generate_heatmap으로 생성된 히트맵 배열.
            output_path: 출력 파일 경로.
            include_sites: 기지국 위치를 포함할지 여부.

        Returns:
            생성된 GeoJSON 파일의 경로.
        """
        ...

    def compare_before_after(
        self,
        before_data: list[MeasurementData],
        after_data: list[MeasurementData],
    ) -> dict[str, Any]:
        """전후 커버리지를 비교 분석한다.

        기지국 변경 전후의 측정 데이터를 비교하여 커버리지 개선/악화 영역을 식별한다.

        Args:
            before_data: 변경 전 측정 데이터 목록.
            after_data: 변경 후 측정 데이터 목록.

        Returns:
            비교 결과 딕셔너리. 키: 'improvement_ratio', 'degradation_ratio',
            'before_stats', 'after_stats', 'diff_heatmap'.
        """
        ...
