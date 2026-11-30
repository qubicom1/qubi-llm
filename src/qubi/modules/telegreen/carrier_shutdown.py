"""캐리어 셧다운.

트래픽 수요에 따라 캐리어를 동적으로 셧다운/활성화하여
에너지 소비를 최적화하는 컨트롤러를 제공한다.
"""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class CarrierShutdownController:
    """캐리어 셧다운 컨트롤러.

    캐리어 사용률을 평가하고, 저부하 캐리어를 셧다운하여
    에너지를 절감하며, 셧다운 스케줄을 계획한다.

    Attributes:
        carrier_list: 관리 대상 캐리어 목록 및 구성 정보.
        traffic_data: 캐리어별 트래픽 데이터.
        capacity_threshold: 용량 임계값 (0.0 ~ 1.0).
    """

    carrier_list: list[dict[str, str | float]]
    traffic_data: dict[str, list[float]]
    capacity_threshold: float = 0.3

    def evaluate_carrier_usage(
        self,
        carrier_id: str,
        period_hours: int = 24,
    ) -> dict[str, float]:
        """캐리어 사용률을 평가한다.

        Args:
            carrier_id: 평가 대상 캐리어 식별자.
            period_hours: 평가 기간 (시간 단위).

        Returns:
            사용률 통계 (평균, 피크, 최저 등).
        """
        ...

    def shutdown_carrier(
        self,
        carrier_id: str,
        graceful: bool = True,
    ) -> bool:
        """캐리어를 셧다운한다.

        Args:
            carrier_id: 셧다운 대상 캐리어 식별자.
            graceful: 점진적 셧다운 여부 (사용자 핸드오버 후 종료).

        Returns:
            셧다운 성공 여부.
        """
        ...

    def activate_carrier(
        self,
        carrier_id: str,
    ) -> bool:
        """셧다운된 캐리어를 재활성화한다.

        Args:
            carrier_id: 활성화 대상 캐리어 식별자.

        Returns:
            활성화 성공 여부.
        """
        ...

    def plan_shutdown_schedule(
        self,
        schedule_days: int = 7,
    ) -> list[dict[str, str | int]]:
        """캐리어 셧다운 스케줄을 계획한다.

        Args:
            schedule_days: 스케줄 계획 기간 (일 단위).

        Returns:
            캐리어별 셧다운 시간대 계획 목록.
        """
        ...

    def estimate_saving(
        self,
        carrier_ids: list[str],
        period_hours: int = 24,
    ) -> dict[str, float]:
        """캐리어 셧다운에 따른 에너지 절감량을 추정한다.

        Args:
            carrier_ids: 절감 추정 대상 캐리어 ID 목록.
            period_hours: 추정 기간 (시간 단위).

        Returns:
            캐리어별 예상 에너지 절감량 (kWh).
        """
        ...
