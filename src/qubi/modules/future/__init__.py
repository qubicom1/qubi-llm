"""Future 모듈 - 차세대 통신 기술 분석.

위성 통신(NTN), UAM 통신, 6G 기술, 홀로그래픽 통신 등
미래 통신 기술 분석 기능을 제공하는 모듈.
"""

from .holographic import HolographicAnalyzer
from .models import (
    HolographicRequirement,
    SatelliteConfig,
    SixGScenario,
    UAMScenario,
)
from .satellite import SatelliteAnalyzer
from .sixg import SixGAnalyzer
from .uam import UAMCommunicationAnalyzer

__all__ = [
    "HolographicAnalyzer",
    "HolographicRequirement",
    "SatelliteAnalyzer",
    "SatelliteConfig",
    "SixGAnalyzer",
    "SixGScenario",
    "UAMCommunicationAnalyzer",
    "UAMScenario",
]
