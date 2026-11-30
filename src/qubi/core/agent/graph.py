"""LangGraph 기반 에이전트 그래프.

통신 도메인 전문 에이전트들의 실행 흐름을 LangGraph로
오케스트레이션한다. 조건부 분기, 루프, 병렬 실행을 지원.
"""

from dataclasses import dataclass, field
from enum import Enum


class AgentState(Enum):
    """에이전트 상태."""

    IDLE = "idle"
    PLANNING = "planning"
    EXECUTING = "executing"
    WAITING = "waiting"
    COMPLETED = "completed"
    ERROR = "error"


@dataclass
class GraphState:
    """그래프 실행 상태."""

    query: str
    intent: str = ""
    plan: list[str] = field(default_factory=list)
    results: list[dict] = field(default_factory=list)
    current_step: int = 0
    final_answer: str = ""
    agent_state: AgentState = AgentState.IDLE


class AgentGraph:
    """LangGraph 기반 에이전트 실행 그래프."""

    def __init__(self) -> None:
        self._graph = None
        self._nodes: dict[str, object] = {}

    def build_graph(self) -> None:
        """에이전트 그래프를 구성.

        노드: 플래너, 도메인 에이전트, 검증기, 포매터
        엣지: 조건부 라우팅
        """
        ...

    async def execute(self, query: str, *, domain: str | None = None) -> GraphState:
        """그래프를 실행하여 쿼리를 처리.

        Args:
            query: 사용자 질의.
            domain: 통신 도메인 힌트.

        Returns:
            그래프 실행 최종 상태.
        """
        ...

    def add_node(self, name: str, handler: object) -> None:
        """그래프에 노드를 추가.

        Args:
            name: 노드 이름.
            handler: 노드 핸들러 (함수 또는 에이전트).
        """
        ...

    def add_edge(self, from_node: str, to_node: str, *, condition: object = None) -> None:
        """노드 간 엣지를 추가.

        Args:
            from_node: 시작 노드.
            to_node: 대상 노드.
            condition: 조건부 라우팅 함수.
        """
        ...
