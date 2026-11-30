"""전파 전파 모델."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass
class PropagationModel:
    """전파 전파 손실을 계산하는 모델.

    다양한 전파 환경(자유공간, 도심, 실내 등)에 대한
    경로 손실 모델을 제공한다.

    Attributes:
        frequency_mhz: 주파수 (MHz).
        distance_m: 송수신기 간 거리 (m).
        height_tx: 송신 안테나 높이 (m).
        height_rx: 수신 안테나 높이 (m).
        environment: 전파 환경 (urban/suburban/rural).
    """

    frequency_mhz: float
    distance_m: float
    height_tx: float
    height_rx: float
    environment: str = "urban"

    def free_space_loss(self) -> float:
        """자유 공간 경로 손실(FSPL)을 계산한다.

        Returns:
            경로 손실 (dB).
        """
        ...

    def okumura_hata(self) -> float:
        """Okumura-Hata 경로 손실 모델을 적용한다.

        150~1500 MHz 대역의 도시/교외/농촌 환경에 적합하다.

        Returns:
            경로 손실 (dB).
        """
        ...

    def cost231(self) -> float:
        """COST-231 Hata 모델을 적용한다.

        1500~2000 MHz 대역 확장 모델이다.

        Returns:
            경로 손실 (dB).
        """
        ...

    def uma_los(self) -> float:
        """3GPP UMa LOS(Line-of-Sight) 경로 손실 모델을 적용한다.

        도심 매크로셀 가시선 환경에 적합하다.

        Returns:
            경로 손실 (dB).
        """
        ...

    def umi_nlos(self) -> float:
        """3GPP UMi NLOS(Non-Line-of-Sight) 경로 손실 모델을 적용한다.

        도심 마이크로셀 비가시선 환경에 적합하다.

        Returns:
            경로 손실 (dB).
        """
        ...

    def indoor_model(self) -> float:
        """실내 전파 손실 모델을 적용한다.

        건물 내부의 벽, 바닥 등을 고려한 감쇠를 계산한다.

        Returns:
            경로 손실 (dB).
        """
        ...
