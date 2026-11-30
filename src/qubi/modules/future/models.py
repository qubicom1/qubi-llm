"""데이터 모델들 - Future 모듈에서 사용하는 데이터 클래스 정의."""

from dataclasses import dataclass, field


@dataclass
class SatelliteConfig:
    """위성 통신 설정 정보.

    위성 궤도, 주파수 대역, 위성군 구성 등을 포함하는 설정 데이터 클래스.
    """

    orbit_type: str = "LEO"
    """궤도 유형 ('LEO', 'MEO', 'GEO')."""

    orbit_altitude_km: float = 550.0
    """궤도 고도 (km)."""

    frequency_band: str = "Ka"
    """주파수 대역 ('L', 'S', 'Ka', 'Ku')."""

    constellation_size: int = 1
    """위성군 내 위성 수."""

    ground_station: str = ""
    """지상국 이름 또는 식별자."""

    inclination_deg: float = 53.0
    """궤도 경사각 (도)."""

    min_elevation_deg: float = 25.0
    """최소 앙각 (도)."""

    bandwidth_mhz: float = 250.0
    """대역폭 (MHz)."""

    tx_power_dbm: float = 30.0
    """위성 송신 출력 (dBm)."""

    antenna_gain_dbi: float = 35.0
    """위성 안테나 이득 (dBi)."""


@dataclass
class UAMScenario:
    """UAM 통신 시나리오 정보.

    도심 항공 모빌리티(UAM) 비행 경로, 고도 범위, 주파수 등을 정의하는 데이터 클래스.
    """

    flight_corridor: str = ""
    """비행 회랑 식별자 또는 경로 정보."""

    altitude_range: tuple[float, float] = (300.0, 600.0)
    """고도 범위 (최소, 최대) (m)."""

    frequency: float = 5800.0
    """운용 주파수 (MHz)."""

    uam_type: str = "eVTOL"
    """UAM 기체 유형 ('eVTOL', 'multirotor', 'fixed_wing')."""

    vertiport_locations: list[tuple[float, float]] = field(default_factory=list)
    """버티포트 위치 목록 (위도, 경도)."""

    max_speed_kmh: float = 200.0
    """최대 비행 속도 (km/h)."""

    c2_link_type: str = "LTE"
    """C2(Command and Control) 링크 유형."""

    required_reliability: float = 0.99999
    """요구 신뢰도."""


@dataclass
class SixGScenario:
    """6G 기술 시나리오 정보.

    6G 핵심 기술 파라미터 및 시나리오를 정의하는 데이터 클래스.
    """

    frequency_thz: float = 0.3
    """운용 주파수 (THz)."""

    ris_config: dict[str, float] = field(default_factory=dict)
    """RIS(재구성 가능 지능형 표면) 설정 파라미터."""

    scenario: str = "indoor"
    """시나리오 유형 ('indoor', 'outdoor', 'urban', 'rural')."""

    bandwidth_ghz: float = 10.0
    """대역폭 (GHz)."""

    mimo_elements: int = 1024
    """MIMO 안테나 소자 수."""

    target_data_rate_tbps: float = 1.0
    """목표 데이터 전송률 (Tbps)."""

    ai_model_type: str = "reinforcement_learning"
    """AI 네이티브 네트워크에 적용할 AI 모델 유형."""

    sensing_resolution_cm: float = 1.0
    """센싱 해상도 (cm)."""


@dataclass
class HolographicRequirement:
    """홀로그래픽 통신 요구사항.

    홀로그래픽 디스플레이 및 통신에 필요한 품질 요구사항을 정의하는 데이터 클래스.
    """

    resolution: str = "8K"
    """해상도 ('4K', '8K', '16K')."""

    frame_rate: int = 60
    """프레임 레이트 (fps)."""

    fov_degrees: float = 120.0
    """시야각 (도)."""

    codec: str = "H.266"
    """코덱 유형 ('H.265', 'H.266', 'AV1')."""

    color_depth_bit: int = 10
    """색상 깊이 (bit)."""

    latency_budget_ms: float = 10.0
    """지연 예산 (ms)."""

    compression_ratio: float = 200.0
    """압축률."""

    view_count: int = 1
    """동시 뷰 수 (다시점 홀로그래픽의 경우)."""
