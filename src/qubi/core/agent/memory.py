"""에이전트 메모리 - 대화 컨텍스트 및 장기 메모리 관리.

단기(대화 내) 메모리와 장기(세션 간) 메모리를 관리하여
에이전트의 컨텍스트 유지를 지원한다.
"""

from dataclasses import dataclass, field


@dataclass
class MemoryEntry:
    """메모리 엔트리."""

    role: str
    content: str
    timestamp: float = 0.0
    metadata: dict = field(default_factory=dict)


class AgentMemory:
    """에이전트 대화 메모리."""

    def __init__(self, max_history: int = 50) -> None:
        """메모리 초기화.

        Args:
            max_history: 유지할 최대 대화 이력 수.
        """
        self._max_history = max_history
        self._short_term: list[MemoryEntry] = []
        self._long_term: list[MemoryEntry] = []

    def add(self, role: str, content: str) -> None:
        """대화 메시지를 추가.

        Args:
            role: 역할 (user, assistant, system).
            content: 메시지 내용.
        """
        ...

    def get_context(self, max_tokens: int | None = None) -> list[MemoryEntry]:
        """현재 대화 컨텍스트를 반환.

        Args:
            max_tokens: 최대 토큰 수 제한.

        Returns:
            대화 이력.
        """
        ...

    def summarize(self) -> str:
        """대화 이력을 요약.

        Returns:
            대화 요약 텍스트.
        """
        ...

    def clear(self) -> None:
        """단기 메모리를 초기화."""
        ...

    async def persist(self) -> None:
        """장기 메모리를 저장소에 영속화."""
        ...

    async def load(self, session_id: str) -> None:
        """저장소에서 세션 메모리를 로드.

        Args:
            session_id: 세션 ID.
        """
        ...
