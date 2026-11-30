"""고객 경험 분석.

통신 서비스 이용자의 체감 품질(QoE) 및 만족도를 분석합니다.
"""

from __future__ import annotations

from typing import Any, Sequence

from qubi.modules.teleanalytics.models import CustomerSegment


class CustomerExperienceAnalyzer:
    """고객 경험 분석기.

    사용자 데이터, 서비스 지표, 위치 정보를 기반으로 QoE 분석,
    만족도 점수 산출, 불만 요인 식별, 사용자 세그먼트 분류를 수행합니다.
    """

    def __init__(
        self,
        service_metrics: dict[str, Any] | None = None,
        location_data: Sequence[dict[str, Any]] | None = None,
    ) -> None:
        """CustomerExperienceAnalyzer를 초기화합니다.

        Args:
            service_metrics: 서비스 품질 지표 딕셔너리. None이면 기본값을 사용합니다.
            location_data: 위치 기반 데이터 시퀀스. None이면 위치 분석을 생략합니다.
        """
        ...

    def analyze_qoe(
        self,
        user_data: Sequence[dict[str, Any]],
        service_metrics: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """체감 품질(QoE)을 분석합니다.

        사용자 데이터와 서비스 지표를 기반으로 체감 품질을 종합적으로 분석합니다.

        Args:
            user_data: 사용자 이용 데이터 시퀀스.
            service_metrics: 서비스 품질 지표. None이면 인스턴스 기본값을 사용합니다.

        Returns:
            QoE 분석 결과를 담은 딕셔너리.
        """
        ...

    def calculate_satisfaction_score(
        self,
        user_data: Sequence[dict[str, Any]],
        service_metrics: dict[str, Any] | None = None,
        location_data: Sequence[dict[str, Any]] | None = None,
    ) -> float:
        """고객 만족도 점수를 산출합니다.

        사용자 데이터, 서비스 지표, 위치 정보를 종합하여
        0.0(매우 불만족)에서 1.0(매우 만족) 사이의 점수를 산출합니다.

        Args:
            user_data: 사용자 이용 데이터 시퀀스.
            service_metrics: 서비스 품질 지표. None이면 인스턴스 기본값을 사용합니다.
            location_data: 위치 기반 데이터. None이면 위치 분석을 생략합니다.

        Returns:
            만족도 점수 (0.0 ~ 1.0).
        """
        ...

    def identify_pain_points(
        self,
        user_data: Sequence[dict[str, Any]],
        service_metrics: dict[str, Any] | None = None,
        location_data: Sequence[dict[str, Any]] | None = None,
    ) -> list[dict[str, Any]]:
        """고객 불만 요인을 식별합니다.

        사용자 데이터를 분석하여 서비스 품질 저하의 주요 원인과
        고객 불만 요인을 식별합니다.

        Args:
            user_data: 사용자 이용 데이터 시퀀스.
            service_metrics: 서비스 품질 지표. None이면 인스턴스 기본값을 사용합니다.
            location_data: 위치 기반 데이터. None이면 위치 분석을 생략합니다.

        Returns:
            식별된 불만 요인 목록.
        """
        ...

    def segment_users(
        self,
        user_data: Sequence[dict[str, Any]],
        n_segments: int = 5,
        location_data: Sequence[dict[str, Any]] | None = None,
    ) -> list[CustomerSegment]:
        """사용자를 세그먼트로 분류합니다.

        사용자 이용 패턴, 만족도, 위치 등을 기반으로 유사한 특성을 가진
        사용자 그룹으로 분류합니다.

        Args:
            user_data: 사용자 이용 데이터 시퀀스.
            n_segments: 분류할 세그먼트 수. 기본값은 5.
            location_data: 위치 기반 데이터. None이면 위치 분석을 생략합니다.

        Returns:
            분류된 고객 세그먼트 목록.
        """
        ...
