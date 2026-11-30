"""데이터 모델들 - TeleDesign 모듈에서 사용하는 데이터 클래스 정의."""

from dataclasses import dataclass, field


@dataclass
class SiteConfig:
    """기지국 사이트 설정 정보.

    기지국의 위치, 안테나 구성, 송신 파라미터 등을 포함하는 설정 데이터 클래스.
    """

    site_id: str
    """사이트 고유 식별자."""

    latitude: float
    """위도 (WGS84)."""

    longitude: float
    """경도 (WGS84)."""

    site_name: str = ""
    """사이트 이름."""

    tx_power_dbm: float = 43.0
    """송신 출력 (dBm)."""

    antenna_gain_dbi: float = 18.0
    """안테나 이득 (dBi)."""

    antenna_height_m: float = 30.0
    """안테나 높이 (m)."""

    frequency_mhz: float = 3500.0
    """운용 주파수 (MHz)."""

    bandwidth_mhz: float = 100.0
    """대역폭 (MHz)."""

    azimuth_deg: float = 0.0
    """안테나 방위각 (도)."""

    mechanical_tilt_deg: float = 0.0
    """기계적 하향 틸트 (도)."""

    electrical_tilt_deg: float = 6.0
    """전기적 하향 틸트 (도)."""

    sector_count: int = 3
    """섹터 수."""

    mimo_layers: int = 4
    """MIMO 레이어 수."""

    technology: str = "5G_NR"
    """통신 기술 (예: 5G_NR, LTE)."""


@dataclass
class LinkBudgetResult:
    """링크 버짓 계산 결과.

    상향/하향 링크 버짓 계산의 세부 결과를 포함하는 데이터 클래스.
    """

    direction: str
    """링크 방향 ('uplink' 또는 'downlink')."""

    tx_power_dbm: float
    """송신 출력 (dBm)."""

    tx_antenna_gain_dbi: float
    """송신 안테나 이득 (dBi)."""

    rx_antenna_gain_dbi: float
    """수신 안테나 이득 (dBi)."""

    eirp_dbm: float
    """유효 등방성 복사 전력 (dBm)."""

    cable_loss_db: float = 0.0
    """케이블 손실 (dB)."""

    body_loss_db: float = 0.0
    """인체 손실 (dB)."""

    fade_margin_db: float = 0.0
    """페이딩 마진 (dB)."""

    interference_margin_db: float = 0.0
    """간섭 마진 (dB)."""

    rx_sensitivity_dbm: float = -100.0
    """수신 감도 (dBm)."""

    mapl_db: float = 0.0
    """최대 허용 경로 손실 (dB)."""

    cell_radius_km: float = 0.0
    """셀 반경 (km)."""


@dataclass
class CoverageResult:
    """커버리지 분석 결과.

    커버리지 예측 및 분석의 결과를 포함하는 데이터 클래스.
    """

    total_area_km2: float
    """전체 분석 대상 면적 (km²)."""

    covered_area_km2: float
    """커버리지 확보 면적 (km²)."""

    coverage_ratio: float
    """커버리지 비율 (0.0 ~ 1.0)."""

    rsrp_map: list[list[float]] = field(default_factory=list)
    """RSRP 히트맵 데이터 (dBm 값의 2D 배열)."""

    coverage_holes: list[dict[str, float]] = field(default_factory=list)
    """커버리지 홀 목록 (위치 및 크기 정보)."""

    avg_rsrp_dbm: float = -80.0
    """평균 RSRP (dBm)."""

    min_rsrp_dbm: float = -120.0
    """최소 RSRP (dBm)."""

    target_rsrp_dbm: float = -105.0
    """목표 RSRP 임계값 (dBm)."""

    propagation_model: str = "COST-231"
    """사용된 전파 전파 모델."""


@dataclass
class CapacityResult:
    """용량 계산 결과.

    셀 용량 및 네트워크 차원 분석 결과를 포함하는 데이터 클래스.
    """

    cell_capacity_mbps: float
    """셀 당 최대 용량 (Mbps)."""

    user_throughput_mbps: float
    """사용자 당 평균 처리량 (Mbps)."""

    max_users_per_cell: int
    """셀 당 최대 동시 사용자 수."""

    spectral_efficiency_bps_hz: float = 0.0
    """주파수 효율 (bps/Hz)."""

    required_sites: int = 0
    """필요 기지국 수."""

    bandwidth_mhz: float = 100.0
    """대역폭 (MHz)."""

    load_factor: float = 0.7
    """부하 계수 (0.0 ~ 1.0)."""

    mimo_gain_db: float = 0.0
    """MIMO 이득 (dB)."""

    modulation: str = "256QAM"
    """변조 방식."""


@dataclass
class DesignRequirement:
    """네트워크 설계 요구사항.

    네트워크 설계를 위한 입력 요구사항을 정의하는 데이터 클래스.
    """

    project_name: str
    """프로젝트 이름."""

    target_area_km2: float
    """대상 지역 면적 (km²)."""

    population: int
    """대상 지역 인구 수."""

    target_coverage_ratio: float = 0.95
    """목표 커버리지 비율."""

    target_user_throughput_mbps: float = 100.0
    """목표 사용자 처리량 (Mbps)."""

    technology: str = "5G_NR"
    """적용 기술."""

    frequency_bands_mhz: list[float] = field(default_factory=lambda: [3500.0])
    """사용 가능한 주파수 대역 목록 (MHz)."""

    environment: str = "urban"
    """환경 유형 (urban, suburban, rural)."""

    budget_limit: float | None = None
    """예산 한도 (단위: 백만원)."""

    max_sites: int | None = None
    """최대 기지국 수 제한."""

    existing_sites: list[SiteConfig] = field(default_factory=list)
    """기존 기지국 목록."""

    terrain_data_path: str | None = None
    """지형 데이터 파일 경로."""

    traffic_data_path: str | None = None
    """트래픽 데이터 파일 경로."""
