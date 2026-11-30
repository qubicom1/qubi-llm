"""에이전트 플래너 - 복잡한 질의를 하위 작업으로 분해.

복잡한 통신 질의를 분석하여 실행 계획을 수립하고,
필요한 도구와 도메인 에이전트를 식별한다.
"""

from dataclasses import dataclass, field


@dataclass
class PlanStep:
    """실행 계획 단계."""

    step_id: int
    action: str
    tool: str | None = None
    domain: str | None = None
    depends_on: list[int] = field(default_factory=list)
    status: str = "pending"


@dataclass
class ExecutionPlan:
    """실행 계획."""

    query: str
    steps: list[PlanStep] = field(default_factory=list)
    estimated_complexity: str = ""


class AgentPlanner:
    """에이전트 실행 계획 수립기."""

    def __init__(self) -> None:
        self._llm_engine = None

    async def create_plan(self, query: str) -> ExecutionPlan:
        """질의를 분석하여 실행 계획을 수립.

        Args:
            query: 사용자 질의.

        Returns:
            실행 계획.
        """
        ...

    async def decompose_query(self, query: str) -> list[str]:
        """복합 질의를 단순 하위 질의로 분해.

        Args:
            query: 분해할 질의.

        Returns:
            하위 질의 목록.
        """
        ...

    def identify_tools(self, plan: ExecutionPlan) -> list[str]:
        """실행 계획에 필요한 도구를 식별.

        Args:
            plan: 실행 계획.

        Returns:
            필요한 도구 이름 목록.
        """
        ...
