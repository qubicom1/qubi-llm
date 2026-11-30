"""플러그인 매니저 - 플러그인 라이프사이클 관리.

플러그인 발견, 로드, 초기화, 활성화/비활성화를 관리한다.
"""


class PluginManager:
    """플러그인 라이프사이클 매니저."""

    def __init__(self, plugin_dir: str = "./plugins") -> None:
        """매니저 초기화.

        Args:
            plugin_dir: 플러그인 디렉토리 경로.
        """
        self._plugin_dir = plugin_dir
        self._plugins: dict[str, object] = {}

    def discover(self) -> list[str]:
        """플러그인 디렉토리에서 사용 가능한 플러그인을 발견.

        Returns:
            발견된 플러그인 이름 목록.
        """
        ...

    def load(self, plugin_name: str) -> None:
        """플러그인을 로드하고 초기화.

        Args:
            plugin_name: 로드할 플러그인 이름.
        """
        ...

    def unload(self, plugin_name: str) -> None:
        """플러그인을 언로드.

        Args:
            plugin_name: 언로드할 플러그인 이름.
        """
        ...

    def get_plugin(self, name: str) -> object:
        """이름으로 로드된 플러그인을 조회.

        Args:
            name: 플러그인 이름.

        Returns:
            플러그인 인스턴스.
        """
        ...

    def list_plugins(self) -> list[dict]:
        """로드된 플러그인 목록과 상태를 반환.

        Returns:
            플러그인 정보 목록.
        """
        ...
