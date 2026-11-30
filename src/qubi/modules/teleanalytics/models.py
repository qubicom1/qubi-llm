"""데이터 모델 정의.

TeleAnalytics 모듈에서 사용하는 핵심 데이터 모델을 정의합니다.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum


class AnomalyType(Enum):
    """이상 유형을 나타내는 열거형."""

    SPIKE = "spike"
    DROP = "drop"
    TREND_CHANGE = "trend_change"
    SEASONAL_DEVIATION = "seasonal_deviation"


class SeverityLevel(Enum):
    """심각도 수준을 나타내는 열거형."""

    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    CRITICAL = "critical"


@dataclass
class KPIMetric:
    """KPI 측정 지표를 나타내는 데이터 모델.

    Attributes:
        name: KPI 지표 이름.
        value: 현재 측정 값.
        unit: 측정 단위.
        timestamp: 측정 시각.
        cell_id: 셀 식별자.
        threshold_lower: 하한 임계값.
        threshold_upper: 상한 임계값.
        metadata: 추가 메타데이터.
    """

    name: str
    value: float
    unit: str
    timestamp: datetime
    cell_id: str | None = None
    threshold_lower: float | None = None
    threshold_upper: float | None = None
    metadata: dict[str, object] = field(default_factory=dict)


@dataclass
class AnomalyRecord:
    """이상 탐지 결과를 나타내는 데이터 모델.

    Attributes:
        anomaly_id: 이상 항목 고유 식별자.
        anomaly_type: 이상 유형.
        severity: 심각도 수준.
        score: 이상 점수 (0.0 ~ 1.0).
        detected_at: 탐지 시각.
        metric: 관련 KPI 지표.
        description: 이상 항목에 대한 설명.
        is_acknowledged: 확인 여부.
    """

    anomaly_id: str
    anomaly_type: AnomalyType
    severity: SeverityLevel
    score: float
    detected_at: datetime
    metric: KPIMetric
    description: str = ""
    is_acknowledged: bool = False


@dataclass
class BenchmarkResult:
    """벤치마크 비교 결과를 나타내는 데이터 모델.

    Attributes:
        benchmark_id: 벤치마크 결과 고유 식별자.
        vendor: 벤더 이름.
        technology: 기술 유형 (예: 4G, 5G).
        metric_name: 비교 대상 지표 이름.
        score: 벤치마크 점수.
        rank: 순위.
        comparison_group_size: 비교 그룹 크기.
        evaluated_at: 평가 시각.
        details: 상세 결과 데이터.
    """

    benchmark_id: str
    vendor: str
    technology: str
    metric_name: str
    score: float
    rank: int
    comparison_group_size: int
    evaluated_at: datetime
    details: dict[str, object] = field(default_factory=dict)


@dataclass
class CustomerSegment:
    """고객 세그먼트를 나타내는 데이터 모델.

    Attributes:
        segment_id: 세그먼트 고유 식별자.
        name: 세그먼트 이름.
        user_count: 세그먼트에 속한 사용자 수.
        avg_satisfaction_score: 평균 만족도 점수.
        avg_qoe_score: 평균 QoE 점수.
        primary_pain_points: 주요 불만 사항 목록.
        characteristics: 세그먼트 특성 데이터.
    """

    segment_id: str
    name: str
    user_count: int
    avg_satisfaction_score: float
    avg_qoe_score: float
    primary_pain_points: list[str] = field(default_factory=list)
    characteristics: dict[str, object] = field(default_factory=dict)
