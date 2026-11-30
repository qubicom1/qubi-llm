"""API 미들웨어.

요청 로깅, CORS, Rate Limiting 설정.
"""

import logging
import time
import os

from fastapi import FastAPI, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from starlette.middleware.base import BaseHTTPMiddleware

from . import activity as activity_state

logger = logging.getLogger("qubi.middleware")

# 파이프라인-무거운(RAG/검증) 엔드포인트. 자가학습 백오프는 이 경합만 신경 쓰면 된다.
_HEAVY_SUFFIXES = ("/chat", "/search")


class RequestLoggingMiddleware(BaseHTTPMiddleware):
    """요청/응답 로깅 미들웨어."""

    async def dispatch(self, request: Request, call_next) -> Response:
        start = time.time()
        method = request.method
        path = request.url.path

        response = await call_next(request)

        elapsed_ms = (time.time() - start) * 1000
        logger.info(
            f"{method} {path} -> {response.status_code} ({elapsed_ms:.0f}ms)"
        )
        response.headers["X-Process-Time-Ms"] = f"{elapsed_ms:.0f}"
        return response


class UserActivityMiddleware(BaseHTTPMiddleware):
    """실사용자 chat/search 트래픽을 기록 → 자가학습 백오프 신호.

    자가학습 자신의 요청(X-Self-Learning) 과 신뢰된 내부 배치(X-Internal-Token) 는
    '사용자 활동' 으로 치지 않는다. 그래야 자가학습이 사람한테만 양보한다.
    """

    def __init__(self, app, *, internal_token: str | None = None) -> None:
        super().__init__(app)
        self._internal_token = internal_token or None

    async def dispatch(self, request: Request, call_next) -> Response:
        path = request.url.path
        is_heavy = path.endswith(_HEAVY_SUFFIXES)
        is_self_learning = request.headers.get("X-Self-Learning") == "1"
        is_internal = bool(self._internal_token) and \
            request.headers.get("X-Internal-Token") == self._internal_token

        if not (is_heavy and not is_self_learning and not is_internal):
            return await call_next(request)

        activity_state.enter_user_request()
        try:
            return await call_next(request)
        finally:
            activity_state.exit_user_request()


class RateLimitMiddleware(BaseHTTPMiddleware):
    """간단한 인메모리 Rate Limiting 미들웨어."""

    def __init__(self, app, *, requests_per_minute: int = 120,
                 internal_token: str | None = None) -> None:
        super().__init__(app)
        self._rpm = requests_per_minute
        self._internal_token = internal_token or None
        self._requests: dict[str, list[float]] = {}

    async def dispatch(self, request: Request, call_next) -> Response:
        # 헬스체크(liveness /health, readiness /health/ready)는 제외
        if request.url.path.endswith("/health") or "/health/ready" in request.url.path:
            return await call_next(request)

        # 신뢰된 내부 배치(distillation 등)는 공유 토큰으로 레이트리밋 면제.
        if self._internal_token and \
                request.headers.get("X-Internal-Token") == self._internal_token:
            return await call_next(request)

        client_ip = request.client.host if request.client else "unknown"
        now = time.time()

        # 1분 이내 요청만 유지
        reqs = self._requests.get(client_ip, [])
        reqs = [t for t in reqs if now - t < 60]
        reqs.append(now)
        self._requests[client_ip] = reqs

        if len(reqs) > self._rpm:
            return Response(
                content='{"detail": "요청 한도 초과 (Rate Limit Exceeded)"}',
                status_code=429,
                media_type="application/json",
            )

        return await call_next(request)


def setup_middleware(app: FastAPI) -> None:
    """애플리케이션에 미들웨어를 등록.

    Args:
        app: FastAPI 앱.
    """
    # CORS
    cors_origins_str = os.getenv(
        "API_CORS_ORIGINS",
        '["http://localhost:3000","http://localhost:3030","http://localhost:8080","http://localhost:5173"]',
    )
    try:
        import json
        cors_origins = json.loads(cors_origins_str)
    except Exception:
        cors_origins = ["*"]

    app.add_middleware(
        CORSMiddleware,
        allow_origins=cors_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
        expose_headers=["X-Process-Time-Ms"],
    )

    # 요청 로깅
    app.add_middleware(RequestLoggingMiddleware)

    internal_token = os.getenv("API_INTERNAL_TOKEN") or None

    # 사용자 활동 추적 (자가학습 백오프 신호)
    app.add_middleware(UserActivityMiddleware, internal_token=internal_token)

    # Rate Limiting (신뢰된 내부 배치는 API_INTERNAL_TOKEN 헤더로 면제)
    rpm = int(os.getenv("API_RATE_LIMIT_RPM", "120"))
    app.add_middleware(
        RateLimitMiddleware,
        requests_per_minute=rpm,
        internal_token=internal_token,
    )
