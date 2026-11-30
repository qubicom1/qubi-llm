"""용량 계산기 - 셀 용량, 사용자 처리량 및 네트워크 차원 산출.

무선 네트워크의 셀 용량을 계산하고, 사용자 당 처리량을 추정하며,
트래픽 수요에 따른 필요 기지국 수를 산출하는 모듈.
"""

from .models import CapacityResult, DesignRequirement, SiteConfig


class CapacityCalculator:
    """용량 계산기.

    대역폭, MIMO 구성, 변조 방식 등을 기반으로 셀 용량을 계산하고
    네트워크 차원을 분석한다.
    """

    def __init__(
        self,
        bandwidth_mhz: float = 100.0,
        mimo_layers: int = 4,
        modulation: str = "256QAM",
        duplex_mode: str = "TDD",
        tdd_ratio: float = 0.75,
    ) -> None:
        """용량 계산기를 초기화한다.

        Args:
            bandwidth_mhz: 시스템 대역폭 (MHz).
            mimo_layers: MIMO 레이어 수 (예: 2, 4, 8).
            modulation: 최대 변조 방식 (예: 'QPSK', '16QAM', '64QAM', '256QAM').
            duplex_mode: 이중화 방식 ('TDD' 또는 'FDD').
            tdd_ratio: TDD 하향 링크 비율 (0.0 ~ 1.0). FDD 모드에서는 무시됨.
        """
        ...

    def calculate_cell_capacity(
        self,
        load_factor: float = 0.7,
        overhead_ratio: float = 0.14,
        spectral_efficiency_bps_hz: float | None = None,
    ) -> float:
        """셀 용량을 계산한다 (Mbps).

        대역폭, MIMO 구성, 변조 방식, 부하 계수 등을 고려하여
        셀 당 최대 처리량을 산출한다.

        Args:
            load_factor: 셀 부하 계수 (0.0 ~ 1.0). 평균 셀 부하율.
            overhead_ratio: 제어 채널 오버헤드 비율 (0.0 ~ 1.0).
            spectral_efficiency_bps_hz: 주파수 효율 (bps/Hz). None이면 변조 방식에서 자동 계산.

        Returns:
            셀 용량 (Mbps).
        """
        ...

    def calculate_user_throughput(
        self,
        cell_capacity_mbps: float,
        active_users_per_cell: int = 20,
        scheduling_gain: float = 1.0,
        edge_user_ratio: float = 0.3,
    ) -> float:
        """사용자 당 평균 처리량을 계산한다 (Mbps).

        셀 용량과 동시 접속 사용자 수를 기반으로
        사용자 당 기대 처리량을 산출한다.

        Args:
            cell_capacity_mbps: 셀 용량 (Mbps).
            active_users_per_cell: 셀 당 활성 사용자 수.
            scheduling_gain: 스케줄링 이득 계수.
            edge_user_ratio: 셀 경계 사용자 비율 (0.0 ~ 1.0).

        Returns:
            사용자 당 평균 처리량 (Mbps).
        """
        ...

    def estimate_required_sites(
        self,
        total_traffic_gbps: float,
        target_user_throughput_mbps: float = 100.0,
        total_users: int = 10000,
        busy_hour_ratio: float = 0.1,
        overbooking_factor: float = 20.0,
    ) -> int:
        """필요 기지국 수를 추정한다.

        전체 트래픽 수요와 목표 사용자 처리량을 기반으로
        필요한 기지국 사이트 수를 산출한다.

        Args:
            total_traffic_gbps: 전체 트래픽 수요 (Gbps).
            target_user_throughput_mbps: 목표 사용자 처리량 (Mbps).
            total_users: 전체 가입자 수.
            busy_hour_ratio: 최번시 트래픽 집중률 (0.0 ~ 1.0).
            overbooking_factor: 오버부킹 계수.

        Returns:
            필요 기지국 수.
        """
        ...

    def dimension_network(
        self,
        requirements: DesignRequirement,
        existing_sites: list[SiteConfig] | None = None,
    ) -> CapacityResult:
        """네트워크 차원을 산출한다.

        설계 요구사항을 기반으로 전체 네트워크의 용량 차원을 분석하고,
        필요한 리소스(기지국 수, 대역폭 등)를 종합적으로 산출한다.

        Args:
            requirements: 네트워크 설계 요구사항.
            existing_sites: 기존 기지국 목록. None이면 신규 구축으로 간주.

        Returns:
            용량 계산 결과.
        """
        ...
