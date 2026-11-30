"""에이전트 도구 - LangGraph 에이전트가 사용하는 통신 도메인 도구.

계산 도구, DB 조회 도구, 외부 API 호출 도구 등을 정의한다.
"""

from dataclasses import dataclass


@dataclass
class ToolResult:
    """도구 실행 결과."""

    tool_name: str
    success: bool
    output: str
    data: dict | None = None


class ToolRegistry:
    """에이전트 도구 레지스트리."""

    def __init__(self) -> None:
        self._tools: dict[str, object] = {}

    def register(self, name: str, tool: object) -> None:
        """도구를 레지스트리에 등록.

        Args:
            name: 도구 이름.
            tool: 도구 구현체.
        """
        ...

    def get_tool(self, name: str) -> object:
        """이름으로 도구를 조회.

        Args:
            name: 도구 이름.

        Returns:
            도구 인스턴스.
        """
        ...

    async def execute_tool(self, name: str, **kwargs) -> ToolResult:
        """도구를 실행.

        Args:
            name: 도구 이름.
            **kwargs: 도구 파라미터.

        Returns:
            도구 실행 결과.
        """
        ...

    def list_tools(self) -> list[dict]:
        """사용 가능한 도구 목록을 반환.

        Returns:
            도구 정보 목록 (이름, 설명, 파라미터).
        """
        ...
