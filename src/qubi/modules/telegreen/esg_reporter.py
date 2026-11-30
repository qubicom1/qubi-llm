"""ESG 보고서 생성.

에너지 소비 데이터를 기반으로 탄소 발자국을 산출하고,
ESG 보고서를 생성하는 기능을 제공한다.
"""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class CarbonMetrics:
    """탄소 배출 메트릭.

    에너지 소비로 인한 탄소 배출량 관련 지표를 나타낸다.

    Attributes:
        total_energy_kwh: 총 에너지 소비량 (kWh).
        carbon_emission_kg: 탄소 배출량 (kg CO2e).
        emission_factor: 배출 계수 (kg CO2e/kWh).
        renewable_ratio: 재생에너지 비율 (0.0 ~ 1.0).
        avoided_emission_kg: 절감된 탄소 배출량 (kg CO2e).
    """

    total_energy_kwh: float
    carbon_emission_kg: float
    emission_factor: float = 0.4567
    renewable_ratio: float = 0.0
    avoided_emission_kg: float = 0.0


@dataclass
class ESGReport:
    """ESG 보고서 데이터.

    환경(E), 사회(S), 거버넌스(G) 관련 보고 데이터를 포함한다.

    Attributes:
        report_id: 보고서 고유 식별자.
        reporting_period: 보고 기간 (예: '2026-Q1').
        carbon_metrics: 탄소 배출 메트릭.
        total_sites: 전체 사이트 수.
        energy_saving_kwh: 에너지 절감량 (kWh).
        baseline_emission_kg: 기준선 탄소 배출량 (kg CO2e).
        reduction_ratio: 배출 감소 비율 (0.0 ~ 1.0).
        recommendations: 개선 권고사항 목록.
    """

    report_id: str
    reporting_period: str
    carbon_metrics: CarbonMetrics
    total_sites: int = 0
    energy_saving_kwh: float = 0.0
    baseline_emission_kg: float = 0.0
    reduction_ratio: float = 0.0
    recommendations: list[str] = field(default_factory=list)


@dataclass
class ESGReporter:
    """ESG 보고서 생성기.

    에너지 소비 데이터와 사이트 인벤토리를 기반으로 탄소 발자국을 산출하고,
    기준선 대비 절감 효과를 분석하여 ESG 보고서를 생성한다.

    Attributes:
        energy_data: 사이트별 에너지 소비 데이터 (kWh).
        site_inventory: 사이트 인벤토리 정보.
        reporting_period: 보고 기간 (예: '2026-Q1').
    """

    energy_data: dict[str, float]
    site_inventory: list[dict[str, str | float]]
    reporting_period: str = ""

    def calculate_carbon_footprint(
        self,
        emission_factor: float = 0.4567,
    ) -> CarbonMetrics:
        """탄소 발자국을 산출한다.

        Args:
            emission_factor: 배출 계수 (kg CO2e/kWh).

        Returns:
            탄소 배출 메트릭.
        """
        ...

    def generate_esg_report(
        self,
        report_id: str,
    ) -> ESGReport:
        """ESG 보고서를 생성한다.

        Args:
            report_id: 보고서 고유 식별자.

        Returns:
            생성된 ESG 보고서 데이터.
        """
        ...

    def track_energy_consumption(
        self,
        site_id: str,
        period_days: int = 30,
    ) -> dict[str, float]:
        """사이트별 에너지 소비 추이를 추적한다.

        Args:
            site_id: 대상 사이트 식별자.
            period_days: 추적 기간 (일 단위).

        Returns:
            일별 에너지 소비량 (kWh).
        """
        ...

    def compare_baseline(
        self,
        baseline_data: dict[str, float],
    ) -> dict[str, float]:
        """기준선 대비 에너지 소비 및 배출 변화를 비교한다.

        Args:
            baseline_data: 기준선 에너지 소비 데이터 (kWh).

        Returns:
            항목별 절감 비율 및 절대 변화량.
        """
        ...

    def forecast_emission(
        self,
        forecast_months: int = 12,
    ) -> list[dict[str, float]]:
        """향후 탄소 배출량을 예측한다.

        Args:
            forecast_months: 예측 기간 (월 단위).

        Returns:
            월별 예상 탄소 배출량 목록.
        """
        ...
