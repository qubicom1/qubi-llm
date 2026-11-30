"""시뮬레이션 시나리오 관리."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass
class ScenarioManager:
    """시뮬레이션 시나리오를 관리하는 클래스.

    시나리오의 생성, 로드, 검증, 목록 조회 기능을 제공한다.

    Attributes:
        scenario_name: 시나리오 이름.
        config: 시나리오 설정 딕셔너리.
    """

    scenario_name: str = ""
    config: dict[str, Any] = field(default_factory=dict)

    def load_scenario(self, path: str) -> dict[str, Any]:
        """파일에서 시나리오를 로드한다.

        JSON 또는 YAML 형식의 시나리오 설정 파일을 읽어온다.

        Args:
            path: 시나리오 파일 경로.

        Returns:
            로드된 시나리오 설정.
        """
        ...

    def create_scenario(
        self,
        name: str,
        *,
        config: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """새 시나리오를 생성한다.

        Args:
            name: 시나리오 이름.
            config: 시나리오 설정. None이면 기본값 사용.

        Returns:
            생성된 시나리오 정보.
        """
        ...

    def validate_scenario(self, scenario: dict[str, Any] | None = None) -> bool:
        """시나리오 설정의 유효성을 검증한다.

        필수 파라미터 존재 여부, 값 범위, 상호 의존성 등을 확인한다.

        Args:
            scenario: 검증할 시나리오. None이면 현재 로드된 시나리오를 검증.

        Returns:
            유효 여부.
        """
        ...

    def list_scenarios(self, *, directory: str | None = None) -> list[str]:
        """사용 가능한 시나리오 목록을 반환한다.

        Args:
            directory: 시나리오 파일이 저장된 디렉토리. None이면 기본 경로 사용.

        Returns:
            시나리오 이름 목록.
        """
        ...
