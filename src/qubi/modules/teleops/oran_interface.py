"""O-RAN 인터페이스 모듈.

O-RAN(Open Radio Access Network) 아키텍처의 RIC(RAN Intelligent Controller)와
통신하여 xApp 배포, A1 정책 전송, E2 인디케이션 수신,
rApp 관리 기능을 제공한다.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any


class RICType(Enum):
    """RIC 유형을 정의하는 열거형."""

    NEAR_RT = "near_rt"
    NON_RT = "non_rt"


class XAppStatus(Enum):
    """xApp 상태를 정의하는 열거형."""

    DEPLOYING = "deploying"
    RUNNING = "running"
    STOPPED = "stopped"
    FAILED = "failed"


@dataclass
class RICConnection:
    """RIC 연결 정보를 나타내는 데이터 클래스.

    Attributes:
        ric_id: RIC 고유 식별자.
        ric_type: RIC 유형 (Near-RT 또는 Non-RT).
        endpoint: RIC 엔드포인트 URL.
        connected: 연결 상태.
        metadata: 추가 연결 메타데이터.
    """

    ric_id: str
    ric_type: RICType
    endpoint: str
    connected: bool = False
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass
class A1PolicyResult:
    """A1 정책 전송 결과를 나타내는 데이터 클래스.

    Attributes:
        policy_id: 정책 고유 식별자.
        policy_type_id: 정책 유형 식별자.
        status: 정책 적용 상태.
        feedback: RIC로부터 받은 피드백.
    """

    policy_id: str
    policy_type_id: str
    status: str
    feedback: dict[str, Any] = field(default_factory=dict)


@dataclass
class E2Indication:
    """E2 인디케이션 메시지를 나타내는 데이터 클래스.

    Attributes:
        indication_type: 인디케이션 유형 (REPORT 또는 INSERT).
        ran_function_id: RAN 기능 식별자.
        action_id: 동작 식별자.
        payload: 인디케이션 페이로드 데이터.
    """

    indication_type: str
    ran_function_id: int
    action_id: int
    payload: dict[str, Any] = field(default_factory=dict)


class ORANInterface:
    """O-RAN 인터페이스 클래스.

    O-RAN 아키텍처의 Near-RT RIC 및 Non-RT RIC와 연동하여
    xApp/rApp 배포, A1 정책 관리, E2 인디케이션 수신 등
    O-RAN 표준 인터페이스 기능을 제공한다.
    """

    def connect_ric(
        self,
        ric_endpoint: str,
        ric_type: RICType = RICType.NEAR_RT,
    ) -> RICConnection:
        """RIC에 연결한다.

        Args:
            ric_endpoint: RIC 엔드포인트 URL.
            ric_type: 연결할 RIC 유형 (Near-RT 또는 Non-RT).

        Returns:
            RIC 연결 정보 객체.
        """
        ...

    def deploy_xapp(
        self,
        xapp_descriptor: dict[str, Any],
        ric_endpoint: str,
    ) -> dict[str, Any]:
        """Near-RT RIC에 xApp을 배포한다.

        Args:
            xapp_descriptor: xApp 배포 디스크립터 (이름, 버전, 이미지, 설정 등).
            ric_endpoint: 대상 RIC 엔드포인트 URL.

        Returns:
            배포 결과 (xApp ID, 상태, 엔드포인트 등).
        """
        ...

    def send_a1_policy(
        self,
        policy: dict[str, Any],
        ric_endpoint: str,
    ) -> A1PolicyResult:
        """A1 인터페이스를 통해 정책을 전송한다.

        Args:
            policy: A1 정책 데이터 (정책 유형 ID, 정책 본문 등).
            ric_endpoint: 대상 RIC 엔드포인트 URL.

        Returns:
            정책 전송 결과.
        """
        ...

    def receive_e2_indication(
        self,
        ric_endpoint: str,
        ran_function_id: int | None = None,
    ) -> list[E2Indication]:
        """E2 인터페이스를 통해 인디케이션 메시지를 수신한다.

        Args:
            ric_endpoint: 대상 RIC 엔드포인트 URL.
            ran_function_id: 필터링할 RAN 기능 ID (None이면 전체 수신).

        Returns:
            수신된 E2 인디케이션 메시지 리스트.
        """
        ...

    def manage_rapp(
        self,
        xapp_descriptor: dict[str, Any],
        ric_endpoint: str,
        action: str = "deploy",
    ) -> dict[str, Any]:
        """Non-RT RIC에서 rApp을 관리한다.

        Args:
            xapp_descriptor: rApp 디스크립터 (이름, 버전, 설정 등).
            ric_endpoint: Non-RT RIC 엔드포인트 URL.
            action: 수행할 동작 ("deploy", "update", "stop", "remove").

        Returns:
            rApp 관리 작업 결과 (rApp ID, 상태 등).
        """
        ...
