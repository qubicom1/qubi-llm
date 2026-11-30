"""Redis 클라이언트.

캐싱, 세션 관리, 실시간 메시징(Pub/Sub)을 담당한다.
LLM 응답 캐시, RAG 결과 캐시 등에 활용.
"""

from dataclasses import dataclass


@dataclass
class RedisConfig:
    """Redis 연결 설정."""

    url: str = "redis://localhost:6379/0"
    max_connections: int = 20


class RedisClient:
    """Redis 캐시 및 메시징 클라이언트."""

    def __init__(self, config: RedisConfig | None = None) -> None:
        self._config = config or RedisConfig()
        self._client = None

    async def connect(self) -> None:
        """Redis에 연결."""
        ...

    async def get(self, key: str) -> str | None:
        """캐시에서 값을 조회.

        Args:
            key: 캐시 키.

        Returns:
            캐시된 값 또는 None.
        """
        ...

    async def set(self, key: str, value: str, *, ttl: int | None = None) -> None:
        """캐시에 값을 저장.

        Args:
            key: 캐시 키.
            value: 저장할 값.
            ttl: TTL(초). None이면 만료 없음.
        """
        ...

    async def get_cached_response(self, query_hash: str) -> dict | None:
        """쿼리 해시로 캐시된 LLM 응답을 조회.

        Args:
            query_hash: 쿼리 해시.

        Returns:
            캐시된 응답 또는 None.
        """
        ...

    async def cache_response(self, query_hash: str, response: dict, ttl: int = 3600) -> None:
        """LLM 응답을 캐시에 저장.

        Args:
            query_hash: 쿼리 해시.
            response: 캐시할 응답.
            ttl: 캐시 TTL(초).
        """
        ...

    async def close(self) -> None:
        """연결 종료."""
        ...
