"""BOM(Bill of Materials) 관리.

기지국 설치에 필요한 자재 목록 생성, 비용 산출, 재고 확인 및
대체 자재 추천 기능을 제공하는 모듈입니다.
"""

from __future__ import annotations

from .models import BOMItem


class BOMManager:
    """BOM(Bill of Materials) 관리 클래스.

    설계 사양 기반 자재 목록 생성, 비용 계산, 재고 현황 조회,
    대체 자재 추천 기능을 제공합니다.
    """

    def generate_bom(
        self,
        design_spec: dict[str, str],
        vendor_catalog: dict[str, list[str]],
        quantity: int,
    ) -> list[BOMItem]:
        """BOM(자재 목록)을 생성합니다.

        설계 사양과 벤더 카탈로그를 기반으로 필요한 자재 목록을 자동 생성합니다.

        Args:
            design_spec: 설계 사양 정보.
            vendor_catalog: 벤더별 자재 카탈로그.
            quantity: 기본 수량.

        Returns:
            생성된 BOM 항목 목록.
        """
        ...

    def calculate_cost(
        self,
        design_spec: dict[str, str],
        vendor_catalog: dict[str, list[str]],
        quantity: int,
    ) -> dict[str, float]:
        """자재 비용을 산출합니다.

        BOM 항목별 단가와 수량을 기반으로 총 비용을 계산합니다.

        Args:
            design_spec: 설계 사양 정보.
            vendor_catalog: 벤더별 자재 카탈로그.
            quantity: 수량.

        Returns:
            항목별 비용 및 총 비용을 포함하는 딕셔너리.
        """
        ...

    def check_inventory(
        self,
        design_spec: dict[str, str],
        vendor_catalog: dict[str, list[str]],
        quantity: int,
    ) -> dict[str, bool | int]:
        """재고 현황을 확인합니다.

        필요한 자재의 현재 재고 수량과 가용 여부를 조회합니다.

        Args:
            design_spec: 설계 사양 정보.
            vendor_catalog: 벤더별 자재 카탈로그.
            quantity: 필요 수량.

        Returns:
            자재별 재고 현황을 나타내는 딕셔너리.
        """
        ...

    def suggest_alternatives(
        self,
        design_spec: dict[str, str],
        vendor_catalog: dict[str, list[str]],
        quantity: int,
    ) -> dict[str, list[BOMItem]]:
        """대체 자재를 추천합니다.

        재고 부족 또는 비용 절감을 위해 호환 가능한 대체 자재를 제안합니다.

        Args:
            design_spec: 설계 사양 정보.
            vendor_catalog: 벤더별 자재 카탈로그.
            quantity: 필요 수량.

        Returns:
            원래 자재별 대체 가능 항목 목록을 포함하는 딕셔너리.
        """
        ...
