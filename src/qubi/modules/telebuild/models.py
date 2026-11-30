"""TeleBuild 데이터 모델.

기지국 설치, 커미셔닝, BOM, 체크리스트 관련 데이터 모델을 정의합니다.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum


class InstallationType(Enum):
    """설치 유형."""

    INDOOR = "indoor"
    OUTDOOR = "outdoor"
    ROOFTOP = "rooftop"


class ChecklistType(Enum):
    """체크리스트 유형."""

    PRE_INSTALL = "pre_install"
    INSTALL = "install"
    POST_INSTALL = "post_install"


class WorkOrderStatus(Enum):
    """작업 지시서 상태."""

    DRAFT = "draft"
    APPROVED = "approved"
    IN_PROGRESS = "in_progress"
    COMPLETED = "completed"
    CANCELLED = "cancelled"


@dataclass
class InstallationPlan:
    """기지국 설치 계획 모델.

    설치 현장 정보, 장비 목록, 일정 등을 포함하는 설치 계획을 나타냅니다.
    """

    plan_id: str
    site_id: str
    installation_type: InstallationType
    equipment_list: list[str] = field(default_factory=list)
    scheduled_date: datetime | None = None
    estimated_duration_hours: float | None = None
    site_address: str | None = None
    engineer_ids: list[str] = field(default_factory=list)
    notes: str | None = None
    created_at: datetime = field(default_factory=datetime.now)


@dataclass
class WorkOrder:
    """작업 지시서 모델.

    설치 작업에 대한 상세 지시 사항과 상태를 관리합니다.
    """

    order_id: str
    plan_id: str
    site_id: str
    status: WorkOrderStatus = WorkOrderStatus.DRAFT
    assigned_team: list[str] = field(default_factory=list)
    tasks: list[str] = field(default_factory=list)
    priority: int = 0
    due_date: datetime | None = None
    completed_at: datetime | None = None
    created_at: datetime = field(default_factory=datetime.now)


@dataclass
class BOMItem:
    """BOM(Bill of Materials) 항목 모델.

    자재 목록의 개별 항목 정보를 나타냅니다.
    """

    item_id: str
    name: str
    category: str
    quantity: int = 1
    unit_price: float = 0.0
    vendor: str | None = None
    part_number: str | None = None
    lead_time_days: int | None = None
    in_stock: bool = False
    alternatives: list[str] = field(default_factory=list)


@dataclass
class ChecklistItem:
    """점검 체크리스트 항목 모델.

    체크리스트의 개별 점검 항목과 완료 상태를 관리합니다.
    """

    item_id: str
    checklist_type: ChecklistType
    description: str
    is_completed: bool = False
    completed_by: str | None = None
    completed_at: datetime | None = None
    remarks: str | None = None
    order: int = 0


@dataclass
class CommissioningReport:
    """커미셔닝 보고서 모델.

    기지국 커미셔닝 결과와 테스트 데이터를 포함하는 보고서입니다.
    """

    report_id: str
    site_id: str
    test_results: dict[str, str] = field(default_factory=dict)
    parameters_verified: bool = False
    acceptance_passed: bool = False
    issues: list[str] = field(default_factory=list)
    engineer_id: str | None = None
    report_date: datetime = field(default_factory=datetime.now)
    notes: str | None = None
