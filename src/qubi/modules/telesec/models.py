"""데이터 모델 모듈.

TeleSec 모듈 전반에서 사용되는 데이터 클래스를 정의한다.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from typing import Any


class SeverityLevel(Enum):
    """위협 심각도 수준."""

    CRITICAL = "critical"
    HIGH = "high"
    MEDIUM = "medium"
    LOW = "low"
    INFO = "info"


class ComplianceStatus(Enum):
    """규정 준수 상태."""

    COMPLIANT = "compliant"
    NON_COMPLIANT = "non_compliant"
    PARTIAL = "partial"
    UNKNOWN = "unknown"


@dataclass
class SecurityAuditResult:
    """보안 감사 결과를 나타내는 데이터 클래스.

    Attributes:
        audit_id: 감사 고유 식별자.
        timestamp: 감사 수행 시각.
        target: 감사 대상 시스템 또는 구성 요소.
        findings: 발견된 보안 문제 목록.
        severity: 전체 심각도 수준.
        compliance_status: 규정 준수 상태.
        recommendations: 개선 권고 사항 목록.
        metadata: 추가 메타데이터.
    """

    audit_id: str
    timestamp: datetime
    target: str
    findings: list[dict[str, Any]] = field(default_factory=list)
    severity: SeverityLevel = SeverityLevel.INFO
    compliance_status: ComplianceStatus = ComplianceStatus.UNKNOWN
    recommendations: list[str] = field(default_factory=list)
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass
class ThreatAssessment:
    """위협 평가 결과를 나타내는 데이터 클래스.

    Attributes:
        assessment_id: 평가 고유 식별자.
        timestamp: 평가 수행 시각.
        threat_type: 위협 유형 (예: fake_base_station, imsi_catcher).
        detected: 위협 탐지 여부.
        severity: 위협 심각도 수준.
        confidence: 탐지 신뢰도 (0.0 ~ 1.0).
        indicators: 위협 지표 목록.
        mitigation_steps: 완화 조치 목록.
        metadata: 추가 메타데이터.
    """

    assessment_id: str
    timestamp: datetime
    threat_type: str
    detected: bool = False
    severity: SeverityLevel = SeverityLevel.INFO
    confidence: float = 0.0
    indicators: list[dict[str, Any]] = field(default_factory=list)
    mitigation_steps: list[str] = field(default_factory=list)
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass
class CryptoAssessment:
    """암호화 평가 결과를 나타내는 데이터 클래스.

    Attributes:
        assessment_id: 평가 고유 식별자.
        timestamp: 평가 수행 시각.
        algorithm: 평가 대상 알고리즘 이름.
        key_length: 키 길이 (비트 단위).
        strength_rating: 보안 강도 등급 (0.0 ~ 1.0).
        quantum_safe: 양자 내성 여부.
        vulnerabilities: 발견된 취약점 목록.
        recommendations: 개선 권고 사항 목록.
        metadata: 추가 메타데이터.
    """

    assessment_id: str
    timestamp: datetime
    algorithm: str
    key_length: int = 0
    strength_rating: float = 0.0
    quantum_safe: bool = False
    vulnerabilities: list[dict[str, Any]] = field(default_factory=list)
    recommendations: list[str] = field(default_factory=list)
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass
class SliceSecurityReport:
    """네트워크 슬라이스 보안 보고서를 나타내는 데이터 클래스.

    Attributes:
        report_id: 보고서 고유 식별자.
        timestamp: 보고서 생성 시각.
        slice_id: 대상 슬라이스 식별자.
        isolation_level: 격리 수준 등급 (0.0 ~ 1.0).
        sla_compliant: SLA 준수 여부.
        threats_detected: 탐지된 위협 목록.
        configuration_issues: 설정 문제 목록.
        recommendations: 개선 권고 사항 목록.
        metadata: 추가 메타데이터.
    """

    report_id: str
    timestamp: datetime
    slice_id: str
    isolation_level: float = 0.0
    sla_compliant: bool = True
    threats_detected: list[ThreatAssessment] = field(default_factory=list)
    configuration_issues: list[dict[str, Any]] = field(default_factory=list)
    recommendations: list[str] = field(default_factory=list)
    metadata: dict[str, Any] = field(default_factory=dict)
