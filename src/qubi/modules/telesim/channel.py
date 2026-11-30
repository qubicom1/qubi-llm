"""채널 모델."""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import Any

import numpy as np
from numpy.typing import NDArray


class ChannelType(Enum):
    """채널 유형 열거형."""

    AWGN = "AWGN"
    RAYLEIGH = "Rayleigh"
    RICIAN = "Rician"


@dataclass
class ChannelModel:
    """무선 채널을 모델링하는 클래스.

    AWGN, Rayleigh, Rician 등 다양한 채널 모델을 지원한다.

    Attributes:
        channel_type: 채널 종류 (AWGN/Rayleigh/Rician).
        bandwidth: 채널 대역폭 (Hz).
        num_antennas: 안테나 수.
    """

    channel_type: ChannelType
    bandwidth: float
    num_antennas: int = 1

    def generate_channel(self, *, num_samples: int = 1000) -> NDArray[np.complex128]:
        """채널 계수를 생성한다.

        설정된 채널 유형에 따라 채널 응답을 생성한다.

        Args:
            num_samples: 생성할 채널 샘플 수.

        Returns:
            복소수 채널 계수 배열.
        """
        ...

    def apply_fading(self, signal: NDArray[np.complex128]) -> NDArray[np.complex128]:
        """신호에 페이딩 효과를 적용한다.

        Args:
            signal: 입력 신호 배열.

        Returns:
            페이딩이 적용된 신호 배열.
        """
        ...

    def calculate_sinr(self, signal_power: float, interference_power: float, noise_power: float) -> float:
        """SINR(Signal-to-Interference-plus-Noise Ratio)을 계산한다.

        Args:
            signal_power: 수신 신호 전력 (W).
            interference_power: 간섭 전력 (W).
            noise_power: 잡음 전력 (W).

        Returns:
            SINR (dB).
        """
        ...

    def calculate_ber(self, snr_db: float, modulation: str = "QPSK") -> float:
        """BER(Bit Error Rate)을 계산한다.

        Args:
            snr_db: 신호 대 잡음비 (dB).
            modulation: 변조 방식 (BPSK/QPSK/16QAM/64QAM).

        Returns:
            비트 오류율.
        """
        ...
