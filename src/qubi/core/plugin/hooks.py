"""플러그인 훅 시스템.

파이프라인의 각 단계에 플러그인이 개입할 수 있는 훅 포인트를 정의한다.
"""

from enum import Enum
from typing import Callable


class HookPoint(Enum):
    """훅 포인트."""

    PRE_QUERY = "pre_query"
    POST_RETRIEVAL = "post_retrieval"
    PRE_GENERATION = "pre_generation"
    POST_GENERATION = "post_generation"
    PRE_VERIFICATION = "pre_verification"
    POST_VERIFICATION = "post_verification"


class HookRegistry:
    """훅 등록 및 실행 관리."""

    def __init__(self) -> None:
        self._hooks: dict[HookPoint, list[Callable]] = {hp: [] for hp in HookPoint}

    def register(self, hook_point: HookPoint, callback: Callable) -> None:
        """훅 포인트에 콜백을 등록.

        Args:
            hook_point: 훅 포인트.
            callback: 실행할 콜백 함수.
        """
        ...

    def unregister(self, hook_point: HookPoint, callback: Callable) -> None:
        """콜백 등록 해제.

        Args:
            hook_point: 훅 포인트.
            callback: 해제할 콜백 함수.
        """
        ...

    async def execute(self, hook_point: HookPoint, context: dict) -> dict:
        """특정 훅 포인트의 모든 콜백을 순차 실행.

        Args:
            hook_point: 실행할 훅 포인트.
            context: 콜백에 전달할 컨텍스트.

        Returns:
            수정된 컨텍스트.
        """
        ...
