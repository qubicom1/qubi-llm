"""시스템 레벨 시뮬레이션."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass
class SystemLevelSimulator:
    """시스템 레벨 시뮬레이션을 수행하는 클래스.

    다수의 셀과 사용자를 배치하고 시스템 전체 성능을 평가한다.

    Attributes:
        num_cells: 시뮬레이션에 포함할 셀 수.
        num_users: 시뮬레이션에 포함할 사용자 수.
        duration_ms: 시뮬레이션 지속 시간 (ms).
        scheduler_type: 스케줄러 종류 (RoundRobin/ProportionalFair/MaxCQI).
    """

    num_cells: int
    num_users: int
    duration_ms: float
    scheduler_type: str = "ProportionalFair"

    def setup_scenario(self, *, cell_radius: float = 500.0, carrier_frequency_mhz: float = 2100.0) -> None:
        """시뮬레이션 시나리오를 설정한다.

        셀 배치, 사용자 분포, 채널 모델 등을 초기화한다.

        Args:
            cell_radius: 셀 반경 (m).
            carrier_frequency_mhz: 반송파 주파수 (MHz).
        """
        ...

    def run_simulation(self) -> dict[str, Any]:
        """시뮬레이션을 실행한다.

        설정된 시나리오에 따라 시스템 레벨 시뮬레이션을 수행한다.

        Returns:
            시뮬레이션 결과를 담은 딕셔너리.
        """
        ...

    def collect_statistics(self) -> dict[str, Any]:
        """시뮬레이션 통계를 수집한다.

        처리량, 지연, 공정성 지수 등 주요 KPI를 집계한다.

        Returns:
            통계 데이터를 담은 딕셔너리.
        """
        ...

    def generate_report(self, *, output_path: str | None = None) -> str:
        """시뮬레이션 결과 보고서를 생성한다.

        Args:
            output_path: 보고서 저장 경로. None이면 문자열로 반환.

        Returns:
            보고서 내용 문자열.
        """
        ...
