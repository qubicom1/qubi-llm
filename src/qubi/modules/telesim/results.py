"""시뮬레이션 결과 분석."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any


@dataclass
class SimulationResults:
    """시뮬레이션 결과를 분석하고 시각화하는 클래스.

    원시 데이터를 집계하고, CDF/히트맵 등 다양한 그래프를 생성하며,
    시나리오 간 비교 및 결과 내보내기를 지원한다.

    Attributes:
        raw_data: 시뮬레이션 원시 데이터.
        metrics: 분석할 지표 목록.
    """

    raw_data: dict[str, Any] = field(default_factory=dict)
    metrics: list[str] = field(default_factory=list)

    def aggregate(self, *, method: str = "mean") -> dict[str, float]:
        """시뮬레이션 결과를 집계한다.

        Args:
            method: 집계 방법 (mean/median/percentile).

        Returns:
            지표별 집계 결과.
        """
        ...

    def plot_cdf(self, metric: str, *, save_path: str | Path | None = None) -> Any:
        """지정된 지표의 CDF(누적 분포 함수) 그래프를 생성한다.

        Args:
            metric: 시각화할 지표 이름.
            save_path: 그래프 저장 경로. None이면 화면에 표시.

        Returns:
            matplotlib Figure 객체.
        """
        ...

    def plot_heatmap(self, metric: str, *, save_path: str | Path | None = None) -> Any:
        """지정된 지표의 히트맵을 생성한다.

        셀/영역별 성능 분포를 2차원 히트맵으로 시각화한다.

        Args:
            metric: 시각화할 지표 이름.
            save_path: 그래프 저장 경로. None이면 화면에 표시.

        Returns:
            matplotlib Figure 객체.
        """
        ...

    def compare_scenarios(self, other: SimulationResults, *, metrics: list[str] | None = None) -> dict[str, Any]:
        """두 시나리오의 결과를 비교한다.

        Args:
            other: 비교 대상 시뮬레이션 결과.
            metrics: 비교할 지표 목록. None이면 모든 공통 지표를 비교.

        Returns:
            지표별 비교 결과 (차이, 개선율 등).
        """
        ...

    def export(self, path: str | Path, *, format: str = "csv") -> None:
        """시뮬레이션 결과를 파일로 내보낸다.

        Args:
            path: 출력 파일 경로.
            format: 출력 형식 (csv/json/excel).
        """
        ...
