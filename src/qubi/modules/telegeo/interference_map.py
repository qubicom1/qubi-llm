"""간섭 맵 모듈.

셀 간 간섭을 분석하고 시각화하여 간섭 완화 방안을 제안하는 기능을 제공한다.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

import numpy as np
from numpy.typing import NDArray


@dataclass
class CellData:
    """셀 데이터를 담는 데이터 클래스."""

    cell_id: str
    site_id: str
    latitude: float
    longitude: float
    azimuth: float
    frequency_mhz: float
    bandwidth_mhz: float
    tx_power_dbm: float


@dataclass
class MeasurementReport:
    """측정 보고서 데이터."""

    report_id: str
    serving_cell_id: str
    neighbor_cells: list[dict[str, Any]] = field(default_factory=list)
    latitude: float = 0.0
    longitude: float = 0.0
    rsrp: float = 0.0
    rsrq: float = 0.0
    sinr: float = 0.0


@dataclass
class FrequencyPlan:
    """주파수 계획 정보."""

    band: str
    center_frequency_mhz: float
    bandwidth_mhz: float
    pci_assignments: dict[str, int] = field(default_factory=dict)


class InterferenceMapGenerator:
    """간섭 맵 생성기.

    셀 데이터, 측정 보고서, 주파수 계획을 기반으로 간섭 맵을 생성하고,
    간섭 핫스팟 식별, C2I 계산, 간섭 완화 방안 제안 등의 기능을 제공한다.
    """

    def __init__(
        self,
        cell_data: list[CellData],
        measurement_reports: list[MeasurementReport],
        frequency_plan: FrequencyPlan,
    ) -> None:
        """InterferenceMapGenerator를 초기화한다.

        Args:
            cell_data: 셀 데이터 목록.
            measurement_reports: 측정 보고서 목록.
            frequency_plan: 주파수 계획 정보.
        """
        ...

    def generate_interference_map(
        self,
        bounds: tuple[float, float, float, float] | None = None,
        resolution_m: float = 50.0,
    ) -> NDArray[np.float64]:
        """간섭 맵을 생성한다.

        측정 보고서를 기반으로 셀 간 간섭 수준을 나타내는 히트맵을 생성한다.

        Args:
            bounds: 맵 영역 경계 (min_lat, min_lon, max_lat, max_lon).
                None이면 셀 데이터 범위를 자동으로 사용한다.
            resolution_m: 맵 해상도 (미터 단위). 기본값은 50m.

        Returns:
            2차원 간섭 맵 배열.
        """
        ...

    def identify_hotspots(
        self,
        interference_map: NDArray[np.float64],
        threshold_db: float = -6.0,
        min_cluster_size: int = 5,
    ) -> list[dict[str, Any]]:
        """간섭 핫스팟을 식별한다.

        간섭 맵에서 임계값을 초과하는 영역을 클러스터링하여 핫스팟을 식별한다.

        Args:
            interference_map: generate_interference_map으로 생성된 간섭 맵 배열.
            threshold_db: 간섭 판정 임계값 (dB). 기본값은 -6.0.
            min_cluster_size: 최소 클러스터 크기 (픽셀 수).

        Returns:
            핫스팟 목록. 각 항목은 'center_lat', 'center_lon', 'area_km2',
            'mean_interference_db', 'affected_cells' 키를 포함한다.
        """
        ...

    def calculate_c2i(
        self,
        serving_cell_id: str,
        interfering_cell_id: str,
    ) -> dict[str, float]:
        """C2I (Carrier-to-Interference) 비율을 계산한다.

        서빙 셀과 간섭 셀 간의 C2I 값을 산출한다.

        Args:
            serving_cell_id: 서빙 셀 ID.
            interfering_cell_id: 간섭 셀 ID.

        Returns:
            C2I 통계 딕셔너리. 키: 'mean_c2i_db', 'median_c2i_db',
            'percentile_5_db', 'sample_count'.
        """
        ...

    def suggest_mitigation(
        self,
        hotspots: list[dict[str, Any]],
    ) -> list[dict[str, Any]]:
        """간섭 완화 방안을 제안한다.

        식별된 핫스팟을 분석하여 간섭 완화를 위한 최적화 방안을 제안한다.

        Args:
            hotspots: identify_hotspots로 식별된 핫스팟 목록.

        Returns:
            완화 방안 목록. 각 항목은 'hotspot_index', 'mitigation_type',
            'description', 'expected_improvement_db', 'priority' 키를 포함한다.
        """
        ...

    def export(
        self,
        interference_map: NDArray[np.float64],
        output_path: str,
        format: str = "geojson",
    ) -> str:
        """간섭 맵을 파일로 내보낸다.

        Args:
            interference_map: generate_interference_map으로 생성된 간섭 맵 배열.
            output_path: 출력 파일 경로.
            format: 출력 형식 ('geojson', 'csv', 'kml').

        Returns:
            생성된 파일의 경로.
        """
        ...
