"""플러그인 레지스트리 - 플러그인 메타데이터 및 의존성 관리."""


class PluginRegistry:
    """플러그인 메타데이터 및 의존성 레지스트리."""

    def __init__(self) -> None:
        self._registry: dict[str, dict] = {}

    def register(self, name: str, metadata: dict) -> None:
        """플러그인 메타데이터를 레지스트리에 등록.

        Args:
            name: 플러그인 이름.
            metadata: 플러그인 메타데이터 (버전, 의존성 등).
        """
        ...

    def unregister(self, name: str) -> None:
        """플러그인을 레지스트리에서 제거.

        Args:
            name: 플러그인 이름.
        """
        ...

    def resolve_dependencies(self, name: str) -> list[str]:
        """플러그인 의존성을 해석하여 로드 순서를 결정.

        Args:
            name: 플러그인 이름.

        Returns:
            의존성 순서대로 정렬된 플러그인 이름 목록.
        """
        ...

    def list_all(self) -> list[dict]:
        """등록된 모든 플러그인 메타데이터를 반환.

        Returns:
            플러그인 메타데이터 목록.
        """
        ...
