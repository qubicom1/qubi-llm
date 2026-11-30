"""주파수 계획기 - 주파수 할당, 간섭 분석 및 PCI 최적화.

주파수 자원을 효율적으로 할당하고, 셀 간 간섭을 분석하며,
PCI(Physical Cell Identity) 계획을 최적화하는 모듈.
"""

from .models import SiteConfig


class FrequencyPlanner:
    """주파수 계획기.

    사용 가능한 주파수 대역과 셀 목록을 기반으로 주파수 할당 계획을 수립하고,
    간섭을 최소화하며 주파수 효율을 극대화한다.
    """

    def __init__(
        self,
        available_bands: list[dict[str, float]],
        cell_list: list[SiteConfig],
        reuse_factor: int = 1,
    ) -> None:
        """주파수 계획기를 초기화한다.

        Args:
            available_bands: 사용 가능한 주파수 대역 목록. 각 항목은
                {'center_freq_mhz', 'bandwidth_mhz', 'band_name'} 키를 포함.
            cell_list: 주파수를 할당할 셀(기지국) 목록.
            reuse_factor: 주파수 재사용 계수 (1, 3, 7 등).
        """
        ...

    def plan_frequency_allocation(
        self,
        strategy: str = "auto",
        min_separation_mhz: float = 0.0,
        max_bandwidth_per_cell_mhz: float | None = None,
    ) -> dict[str, dict[str, float]]:
        """주파수 할당 계획을 수립한다.

        각 셀에 대해 간섭을 최소화하는 최적의 주파수를 할당한다.
        전략에 따라 고정 배분 또는 동적 배분을 수행한다.

        Args:
            strategy: 할당 전략 ('auto', 'fixed', 'dynamic', 'fractional').
            min_separation_mhz: 인접 셀 간 최소 주파수 이격 (MHz).
            max_bandwidth_per_cell_mhz: 셀 당 최대 할당 대역폭 (MHz).
                None이면 제한 없음.

        Returns:
            셀별 주파수 할당 결과. 키는 site_id, 값은
            {'center_freq_mhz', 'bandwidth_mhz', 'band_name'} 딕셔너리.
        """
        ...

    def calculate_interference(
        self,
        victim_site_id: str,
        interferer_site_ids: list[str] | None = None,
        frequency_mhz: float | None = None,
        propagation_model: str = "COST-231",
    ) -> dict[str, float]:
        """간섭을 계산한다.

        특정 셀에 대한 인접 셀로부터의 간섭 수준을 계산한다.
        C/I(Carrier-to-Interference) 비율 및 SINR을 산출한다.

        Args:
            victim_site_id: 간섭 피해 셀의 site_id.
            interferer_site_ids: 간섭원 셀 ID 목록. None이면 모든 인접 셀 대상.
            frequency_mhz: 분석 주파수 (MHz). None이면 해당 셀의 운용 주파수 사용.
            propagation_model: 전파 전파 모델.

        Returns:
            간섭 분석 결과. {'c_i_ratio_db', 'sinr_db', 'total_interference_dbm',
            'dominant_interferer'} 키를 포함.
        """
        ...

    def optimize_pci_plan(
        self,
        pci_range: tuple[int, int] = (0, 503),
        min_pci_distance: int = 1,
        neighbor_threshold_km: float = 3.0,
    ) -> dict[str, int]:
        """PCI(Physical Cell Identity) 계획을 최적화한다.

        인접 셀 간 PCI 충돌 및 혼동을 최소화하는 최적의
        PCI 할당 계획을 생성한다.

        Args:
            pci_range: 사용 가능한 PCI 범위 (시작, 끝).
            min_pci_distance: 인접 셀 간 최소 PCI 거리.
            neighbor_threshold_km: 인접 셀 판정 거리 임계값 (km).

        Returns:
            셀별 PCI 할당 결과. 키는 site_id, 값은 PCI 번호.
        """
        ...

    def check_spectrum_efficiency(
        self,
        allocation: dict[str, dict[str, float]] | None = None,
        traffic_demand_mbps: dict[str, float] | None = None,
    ) -> dict[str, float]:
        """주파수 효율을 점검한다.

        현재 주파수 할당의 효율성을 분석하고, 개선 가능 영역을 식별한다.
        전체 및 셀별 주파수 사용률, bps/Hz/cell 등의 지표를 산출한다.

        Args:
            allocation: 주파수 할당 현황. None이면 현재 할당을 사용.
            traffic_demand_mbps: 셀별 트래픽 수요 (Mbps). None이면 균등 분포 가정.

        Returns:
            효율 분석 결과. {'avg_spectral_efficiency_bps_hz',
            'total_utilization_ratio', 'underutilized_cells',
            'overloaded_cells'} 키를 포함.
        """
        ...
