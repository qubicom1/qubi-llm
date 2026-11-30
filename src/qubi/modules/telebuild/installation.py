"""기지국 설치 가이드.

기지국 설치 계획 생성, 현장 준비 상태 확인, 작업 지시서 관리 등
설치 과정 전반을 지원하는 모듈입니다.
"""

from __future__ import annotations

from .models import (
    InstallationPlan,
    InstallationType,
    WorkOrder,
)


class InstallationGuide:
    """기지국 설치 가이드 클래스.

    기지국 설치에 필요한 계획 수립, 현장 점검, 작업 지시서 생성 및
    설치 검증 기능을 제공합니다.
    """

    def generate_installation_plan(
        self,
        site_config: dict[str, str],
        equipment_list: list[str],
        installation_type: InstallationType,
    ) -> InstallationPlan:
        """설치 계획을 생성합니다.

        현장 구성 정보와 장비 목록을 기반으로 최적의 설치 계획을 수립합니다.

        Args:
            site_config: 현장 구성 정보 (위치, 환경 조건 등).
            equipment_list: 설치할 장비 목록.
            installation_type: 설치 유형 (실내/실외/옥상).

        Returns:
            생성된 설치 계획 객체.
        """
        ...

    def check_site_readiness(
        self,
        site_config: dict[str, str],
        equipment_list: list[str],
        installation_type: InstallationType,
    ) -> dict[str, bool]:
        """현장 준비 상태를 점검합니다.

        설치 현장이 장비 설치에 적합한 상태인지 종합적으로 확인합니다.

        Args:
            site_config: 현장 구성 정보.
            equipment_list: 설치 예정 장비 목록.
            installation_type: 설치 유형 (실내/실외/옥상).

        Returns:
            항목별 준비 상태를 나타내는 딕셔너리.
        """
        ...

    def create_work_order(
        self,
        site_config: dict[str, str],
        equipment_list: list[str],
        installation_type: InstallationType,
    ) -> WorkOrder:
        """작업 지시서를 생성합니다.

        설치 계획에 따라 현장 작업팀에 전달할 작업 지시서를 작성합니다.

        Args:
            site_config: 현장 구성 정보.
            equipment_list: 설치할 장비 목록.
            installation_type: 설치 유형 (실내/실외/옥상).

        Returns:
            생성된 작업 지시서 객체.
        """
        ...

    def validate_installation(
        self,
        site_config: dict[str, str],
        equipment_list: list[str],
        installation_type: InstallationType,
    ) -> dict[str, str | bool]:
        """설치 결과를 검증합니다.

        완료된 설치가 설계 사양과 규정에 부합하는지 확인합니다.

        Args:
            site_config: 현장 구성 정보.
            equipment_list: 설치된 장비 목록.
            installation_type: 설치 유형 (실내/실외/옥상).

        Returns:
            검증 결과를 포함하는 딕셔너리.
        """
        ...
