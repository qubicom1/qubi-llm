"""모델 라우터 - 질의 특성에 따라 최적 모델을 선택.

질의 복잡도, 도메인, 토큰 예산 등을 고려하여
적절한 LLM 모델과 파라미터를 라우팅한다.
"""

from dataclasses import dataclass
from enum import Enum


class TaskComplexity(Enum):
    """질의 복잡도 수준."""

    SIMPLE = "simple"
    MODERATE = "moderate"
    COMPLEX = "complex"
    EXPERT = "expert"


@dataclass
class RoutingDecision:
    """라우팅 결정 결과."""

    model: str
    max_tokens: int
    temperature: float
    complexity: TaskComplexity
    reasoning: str


class ModelRouter:
    """질의 특성에 따라 최적 모델과 파라미터를 선택하는 라우터."""

    def __init__(self, available_models: list[str] | None = None) -> None:
        """라우터 초기화.

        Args:
            available_models: 사용 가능한 모델 목록.
        """
        self._available_models = available_models or []

    def route(self, query: str, *, domain: str | None = None) -> RoutingDecision:
        """질의를 분석하여 최적 모델 및 파라미터를 결정.

        Args:
            query: 사용자 질의.
            domain: 통신 도메인 힌트 (e.g., 'rf_design', 'network_ops').

        Returns:
            라우팅 결정 결과.
        """
        ...

    def classify_complexity(self, query: str) -> TaskComplexity:
        """질의 복잡도를 분류.

        Args:
            query: 사용자 질의.

        Returns:
            복잡도 수준.
        """
        ...

    def register_model(self, model_id: str, capabilities: dict) -> None:
        """새 모델을 라우터에 등록.

        Args:
            model_id: 모델 식별자.
            capabilities: 모델 능력 메타데이터.
        """
        ...
