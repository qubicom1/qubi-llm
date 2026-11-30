"""TimescaleDB 시계열 DB 클라이언트.

KPI 시계열 데이터, 네트워크 성능 메트릭, 이상 감지 데이터를
저장하고 시계열 쿼리를 수행한다.
"""

import os
from dataclasses import dataclass
from datetime import datetime


@dataclass
class TimescaleConfig:
    """TimescaleDB 연결 설정."""

    host: str = "localhost"
    port: int = 5432
    database: str = "qubi"
    user: str = "qubi"
    password: str = os.environ.get("TIMESCALE_PASSWORD", "")


class TimescaleClient:
    """TimescaleDB 시계열 DB 클라이언트."""

    def __init__(self, config: TimescaleConfig | None = None) -> None:
        self._config = config or TimescaleConfig()
        self._pool = None

    async def connect(self) -> None:
        """커넥션 풀 초기화."""
        ...

    async def insert_metrics(self, table: str, records: list[dict]) -> int:
        """시계열 메트릭 데이터 삽입.

        Args:
            table: 하이퍼테이블 이름.
            records: 삽입할 레코드 목록 (timestamp 포함).

        Returns:
            삽입된 레코드 수.
        """
        ...

    async def query_range(
        self,
        table: str,
        start: datetime,
        end: datetime,
        *,
        columns: list[str] | None = None,
        filters: dict | None = None,
    ) -> list[dict]:
        """시간 범위 쿼리.

        Args:
            table: 테이블 이름.
            start: 시작 시각.
            end: 종료 시각.
            columns: 조회할 컬럼.
            filters: 필터 조건.

        Returns:
            쿼리 결과.
        """
        ...

    async def aggregate(
        self,
        table: str,
        start: datetime,
        end: datetime,
        *,
        interval: str = "1 hour",
        agg_func: str = "avg",
        column: str = "value",
    ) -> list[dict]:
        """시계열 집계 쿼리.

        Args:
            table: 테이블 이름.
            start: 시작 시각.
            end: 종료 시각.
            interval: 집계 간격 (e.g., '1 hour', '1 day').
            agg_func: 집계 함수 (avg, sum, max, min, count).
            column: 집계 대상 컬럼.

        Returns:
            집계 결과.
        """
        ...

    async def close(self) -> None:
        """커넥션 풀 종료."""
        ...
