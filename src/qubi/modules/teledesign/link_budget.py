"""링크 버짓 계산기 - 상향/하향 링크 버짓 및 셀 반경 계산.

무선 통신 시스템의 링크 버짓을 계산하여 최대 허용 경로 손실(MAPL)과
셀 반경을 산출하는 모듈.
"""

from .models import LinkBudgetResult, SiteConfig


class LinkBudgetCalculator:
    """링크 버짓 계산기.

    송신/수신 파라미터를 기반으로 상향 및 하향 링크 버짓을 계산하고,
    최대 허용 경로 손실(MAPL)과 셀 반경을 산출한다.
    """

    def __init__(
        self,
        site_config: SiteConfig,
        propagation_model: str = "COST-231",
        environment: str = "urban",
    ) -> None:
        """링크 버짓 계산기를 초기화한다.

        Args:
            site_config: 기지국 사이트 설정 정보.
            propagation_model: 전파 전파 모델 (예: 'COST-231', 'Okumura-Hata', '3GPP-38.901').
            environment: 환경 유형 ('urban', 'suburban', 'rural').
        """
        ...

    def calculate_uplink(
        self,
        ue_tx_power_dbm: float = 23.0,
        ue_antenna_gain_dbi: float = 0.0,
        ue_body_loss_db: float = 3.0,
        bs_rx_noise_figure_db: float = 2.5,
        bs_rx_antenna_gain_dbi: float = 18.0,
        fade_margin_db: float = 8.0,
        interference_margin_db: float = 3.0,
        cable_loss_db: float = 2.0,
    ) -> LinkBudgetResult:
        """상향 링크(UE -> 기지국) 버짓을 계산한다.

        단말에서 기지국 방향의 링크 버짓을 계산하여 상향 MAPL과
        관련 파라미터를 산출한다.

        Args:
            ue_tx_power_dbm: 단말 송신 출력 (dBm).
            ue_antenna_gain_dbi: 단말 안테나 이득 (dBi).
            ue_body_loss_db: 인체 손실 (dB).
            bs_rx_noise_figure_db: 기지국 수신 잡음 지수 (dB).
            bs_rx_antenna_gain_dbi: 기지국 수신 안테나 이득 (dBi).
            fade_margin_db: 페이딩 마진 (dB).
            interference_margin_db: 간섭 마진 (dB).
            cable_loss_db: 케이블 손실 (dB).

        Returns:
            상향 링크 버짓 계산 결과.
        """
        ...

    def calculate_downlink(
        self,
        bs_tx_power_dbm: float = 43.0,
        bs_antenna_gain_dbi: float = 18.0,
        bs_cable_loss_db: float = 2.0,
        ue_rx_noise_figure_db: float = 7.0,
        ue_antenna_gain_dbi: float = 0.0,
        ue_body_loss_db: float = 3.0,
        fade_margin_db: float = 8.0,
        interference_margin_db: float = 6.0,
    ) -> LinkBudgetResult:
        """하향 링크(기지국 -> UE) 버짓을 계산한다.

        기지국에서 단말 방향의 링크 버짓을 계산하여 하향 MAPL과
        관련 파라미터를 산출한다.

        Args:
            bs_tx_power_dbm: 기지국 송신 출력 (dBm).
            bs_antenna_gain_dbi: 기지국 안테나 이득 (dBi).
            bs_cable_loss_db: 기지국 케이블 손실 (dB).
            ue_rx_noise_figure_db: 단말 수신 잡음 지수 (dB).
            ue_antenna_gain_dbi: 단말 안테나 이득 (dBi).
            ue_body_loss_db: 인체 손실 (dB).
            fade_margin_db: 페이딩 마진 (dB).
            interference_margin_db: 간섭 마진 (dB).

        Returns:
            하향 링크 버짓 계산 결과.
        """
        ...

    def calculate_mapl(
        self,
        tx_power_dbm: float,
        tx_antenna_gain_dbi: float,
        rx_antenna_gain_dbi: float,
        rx_sensitivity_dbm: float,
        cable_loss_db: float = 2.0,
        body_loss_db: float = 3.0,
        fade_margin_db: float = 8.0,
        interference_margin_db: float = 3.0,
        penetration_loss_db: float = 0.0,
    ) -> float:
        """최대 허용 경로 손실(MAPL)을 계산한다.

        송수신 파라미터를 기반으로 링크에서 허용할 수 있는
        최대 경로 손실 값을 산출한다.

        Args:
            tx_power_dbm: 송신 출력 (dBm).
            tx_antenna_gain_dbi: 송신 안테나 이득 (dBi).
            rx_antenna_gain_dbi: 수신 안테나 이득 (dBi).
            rx_sensitivity_dbm: 수신 감도 (dBm).
            cable_loss_db: 케이블 손실 (dB).
            body_loss_db: 인체 손실 (dB).
            fade_margin_db: 페이딩 마진 (dB).
            interference_margin_db: 간섭 마진 (dB).
            penetration_loss_db: 건물 침투 손실 (dB).

        Returns:
            최대 허용 경로 손실 (dB).
        """
        ...

    def get_cell_radius(
        self,
        mapl_db: float,
        frequency_mhz: float,
        bs_height_m: float = 30.0,
        ue_height_m: float = 1.5,
    ) -> float:
        """MAPL로부터 셀 반경을 계산한다.

        전파 전파 모델을 적용하여 최대 허용 경로 손실에 대응하는
        셀 반경(km)을 역산한다.

        Args:
            mapl_db: 최대 허용 경로 손실 (dB).
            frequency_mhz: 운용 주파수 (MHz).
            bs_height_m: 기지국 안테나 높이 (m).
            ue_height_m: 단말 높이 (m).

        Returns:
            셀 반경 (km).
        """
        ...
