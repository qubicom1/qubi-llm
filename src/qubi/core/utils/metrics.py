"""Prometheus 메트릭 유틸리티.

API 요청 수, 지연 시간, LLM 토큰 사용량 등을 추적한다.
"""

from prometheus_client import Counter, Histogram, Gauge


# 메트릭 정의
REQUEST_COUNT = Counter(
    "qubi_requests_total",
    "Total API requests",
    ["method", "endpoint", "status"],
)

REQUEST_LATENCY = Histogram(
    "qubi_request_latency_seconds",
    "Request latency in seconds",
    ["endpoint"],
)

LLM_TOKENS_USED = Counter(
    "qubi_llm_tokens_total",
    "Total LLM tokens used",
    ["type"],  # prompt, completion
)

ACTIVE_CONNECTIONS = Gauge(
    "qubi_active_ws_connections",
    "Active WebSocket connections",
)

RAG_PIPELINE_LATENCY = Histogram(
    "qubi_rag_pipeline_latency_seconds",
    "RAG pipeline stage latency",
    ["stage"],
)


class MetricsCollector:
    """메트릭 수집기."""

    def record_request(self, method: str, endpoint: str, status: int, latency: float) -> None:
        """API 요청 메트릭을 기록.

        Args:
            method: HTTP 메서드.
            endpoint: 엔드포인트.
            status: 상태 코드.
            latency: 응답 시간(초).
        """
        ...

    def record_llm_usage(self, prompt_tokens: int, completion_tokens: int) -> None:
        """LLM 토큰 사용량을 기록.

        Args:
            prompt_tokens: 프롬프트 토큰 수.
            completion_tokens: 완성 토큰 수.
        """
        ...

    def record_rag_stage(self, stage: str, latency: float) -> None:
        """RAG 파이프라인 단계별 지연을 기록.

        Args:
            stage: 파이프라인 단계 이름.
            latency: 처리 시간(초).
        """
        ...
