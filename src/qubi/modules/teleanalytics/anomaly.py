"""이상 탐지.

통신 네트워크 시계열 데이터에서 이상 항목을 탐지하고 분류합니다.
"""

from __future__ import annotations

from typing import Any, Sequence

from qubi.modules.teleanalytics.models import AnomalyRecord, AnomalyType, SeverityLevel


class AnomalyDetector:
    """통신 네트워크 이상 탐지기.

    시계열 데이터에서 이상 항목을 탐지하고, 유형 분류, 이상 점수 산출,
    미래 이상 예측을 수행합니다.
    """

    def __init__(
        self,
        sensitivity: float = 0.8,
        model_type: str = "isolation_forest",
    ) -> None:
        """AnomalyDetector를 초기화합니다.

        Args:
            sensitivity: 탐지 민감도 (0.0 ~ 1.0). 높을수록 더 많은 이상을 탐지합니다.
            model_type: 사용할 이상 탐지 모델 유형
                (예: 'isolation_forest', 'autoencoder', 'statistical').
        """
        ...

    def detect_anomalies(
        self,
        time_series_data: Sequence[dict[str, Any]],
        sensitivity: float | None = None,
    ) -> list[AnomalyRecord]:
        """시계열 데이터에서 이상 항목을 탐지합니다.

        주어진 시계열 데이터를 분석하여 이상으로 판별되는 항목들을 반환합니다.

        Args:
            time_series_data: 시계열 데이터 시퀀스. 각 항목은 timestamp와 value를 포함합니다.
            sensitivity: 탐지 민감도. None이면 인스턴스 기본값을 사용합니다.

        Returns:
            탐지된 이상 항목 목록.
        """
        ...

    def classify_anomaly(
        self,
        time_series_data: Sequence[dict[str, Any]],
        anomaly_index: int,
    ) -> AnomalyType:
        """탐지된 이상 항목의 유형을 분류합니다.

        이상 항목의 패턴을 분석하여 급등, 급락, 추세 변화, 계절성 이탈 등으로 분류합니다.

        Args:
            time_series_data: 시계열 데이터 시퀀스.
            anomaly_index: 분류할 이상 항목의 인덱스.

        Returns:
            분류된 이상 유형.
        """
        ...

    def calculate_anomaly_score(
        self,
        time_series_data: Sequence[dict[str, Any]],
        anomaly_index: int,
        model_type: str | None = None,
    ) -> float:
        """이상 점수를 계산합니다.

        주어진 데이터 포인트의 이상 정도를 0.0(정상)에서 1.0(확실한 이상)
        사이의 점수로 산출합니다.

        Args:
            time_series_data: 시계열 데이터 시퀀스.
            anomaly_index: 점수를 계산할 데이터 포인트의 인덱스.
            model_type: 사용할 모델 유형. None이면 인스턴스 기본값을 사용합니다.

        Returns:
            이상 점수 (0.0 ~ 1.0).
        """
        ...

    def predict_future_anomalies(
        self,
        time_series_data: Sequence[dict[str, Any]],
        prediction_horizon: int = 24,
        model_type: str | None = None,
    ) -> list[dict[str, Any]]:
        """미래 이상 항목을 예측합니다.

        과거 시계열 데이터를 기반으로 향후 발생할 수 있는 이상 항목을 예측합니다.

        Args:
            time_series_data: 과거 시계열 데이터 시퀀스.
            prediction_horizon: 예측할 미래 시간 단위 수. 기본값은 24.
            model_type: 사용할 예측 모델 유형. None이면 인스턴스 기본값을 사용합니다.

        Returns:
            예측된 이상 항목 정보 목록.
        """
        ...
