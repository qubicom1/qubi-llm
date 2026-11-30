"""플러그인 베이스 클래스.

모든 Qubi 플러그인이 상속해야 하는 추상 베이스 클래스.
"""

from abc import ABC, abstractmethod


class PluginBase(ABC):
    """플러그인 추상 베이스 클래스."""

    @property
    @abstractmethod
    def name(self) -> str:
        """플러그인 이름."""
        ...

    @property
    @abstractmethod
    def version(self) -> str:
        """플러그인 버전."""
        ...

    @abstractmethod
    def initialize(self, config: dict) -> None:
        """플러그인 초기화.

        Args:
            config: 플러그인 설정.
        """
        ...

    @abstractmethod
    def execute(self, *args, **kwargs) -> dict:
        """플러그인 실행.

        Returns:
            실행 결과.
        """
        ...

    def cleanup(self) -> None:
        """플러그인 정리. 리소스 해제."""
        ...
