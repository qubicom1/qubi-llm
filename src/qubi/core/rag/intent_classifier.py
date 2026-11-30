"""의도 분류기 - 사용자 질의의 의도와 도메인을 분류.

통신 도메인 9개 모듈에 대한 의도를 분류하고
적절한 처리 파이프라인으로 라우팅한다.
"""

from dataclasses import dataclass
from enum import Enum


class IntentType(Enum):
    """질의 의도 유형."""

    FACTUAL = "factual"
    CALCULATION = "calculation"
    DESIGN = "design"
    TROUBLESHOOTING = "troubleshooting"
    COMPARISON = "comparison"
    PROCEDURE = "procedure"
    ANALYSIS = "analysis"


@dataclass
class ClassificationResult:
    """의도 분류 결과."""

    intent: IntentType
    domain: str
    confidence: float
    sub_intents: list[str]


class IntentClassifier:
    """통신 도메인 의도 분류기."""

    def __init__(self) -> None:
        """분류기 초기화."""
        self._domain_keywords: dict[str, list[str]] = {}

    def classify(self, query: str) -> ClassificationResult:
        """쿼리 의도를 분류.

        Args:
            query: 사용자 질의.

        Returns:
            분류 결과 (의도, 도메인, 신뢰도).
        """
        ...

    def detect_domain(self, query: str) -> str:
        """쿼리의 통신 도메인을 감지.

        Args:
            query: 사용자 질의.

        Returns:
            도메인 이름 (e.g., 'teledesign', 'teleops').
        """
        ...
