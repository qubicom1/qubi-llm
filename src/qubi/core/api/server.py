"""FastAPI 메인 서버.

Qubi-LLM REST API 및 WebSocket 엔드포인트를 제공하는 메인 애플리케이션 서버.
포트 8000에서 구동, vLLM(8001)과 연동.
"""

import logging
import os
from contextlib import asynccontextmanager

# .env 로드는 다른 모듈 import 전에 수행 — 환경변수 의존하는 설정 객체가
# import 시점에 값을 읽기 때문이다.
try:
    from dotenv import find_dotenv, load_dotenv

    _dotenv_path = find_dotenv(usecwd=True) or find_dotenv()
    if _dotenv_path:
        load_dotenv(_dotenv_path, override=False)
except ImportError:
    pass

from fastapi import FastAPI

from .middleware import setup_middleware
from .rag_service import rag_service
from .routes import router
from .websocket import ws_router

# 로깅 설정
log_level = os.getenv("LOG_LEVEL", "INFO")
logging.basicConfig(
    level=getattr(logging, log_level),
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
logger = logging.getLogger("qubi.server")


@asynccontextmanager
async def lifespan(app: FastAPI):
    """애플리케이션 라이프사이클 관리.

    시작 시: RAG 서비스 초기화 (임베딩 모델, Milvus, BM25).
    종료 시: 리소스 정리.
    """
    logger.info("=" * 50)
    logger.info("Qubi-LLM API 서버 시작")
    logger.info("=" * 50)

    # Startup: RAG 서비스 초기화
    await rag_service.initialize()
    logger.info("RAG 서비스 준비 완료")

    # 자동 3GPP 수집 스케줄러 시작 (환경변수로 비활성화 가능)
    # NOTE: FastAPI 프로세스가 Milvus Lite 파일 잠금을 쥐고 있으므로, 기본적으로
    # 파이프라인은 내부에서 skip_if_api_running=True 로 건너뜀.
    # 실제 크롤 실행은 별도 프로세스(`scripts/run_auto_spec_scheduler.py`) 권장.
    if os.getenv("QUBI_DISABLE_AUTO_SPEC", "0") != "1":
        try:
            from ..data.auto_spec_scheduler import auto_spec_scheduler
            auto_spec_scheduler.start()
            logger.info("AutoSpecScheduler 시작됨 (스케줄만 등록, 실제 run은 skip 처리)")
        except Exception as e:
            logger.warning("AutoSpecScheduler start failed: %s", e)

    yield

    # Shutdown: 리소스 정리
    try:
        from ..data.auto_spec_scheduler import auto_spec_scheduler
        auto_spec_scheduler.stop()
    except Exception:
        pass
    await rag_service.shutdown()
    logger.info("Qubi-LLM API 서버 종료")


def create_app() -> FastAPI:
    """애플리케이션 팩토리.

    Returns:
        구성된 FastAPI 인스턴스.
    """
    application = FastAPI(
        title="Qubi-LLM API",
        version="0.1.0",
        description="Qubi-LLM API — 통신 표준 RAG 질의응답 · 검증 레이어 · 관리 기능. 계정은 QUBI_USERS_FILE 로 설정.",
        lifespan=lifespan,
        docs_url="/docs",
        redoc_url="/redoc",
        openapi_tags=[
            {"name": "인증", "description": "JWT 토큰 발급 및 인증"},
            {"name": "대화", "description": "RAG 기반 대화 (3GPP 규격)"},
            {"name": "검색", "description": "규격 문서 하이브리드 검색"},
            {"name": "RF 계산", "description": "링크 버짓 / 경로손실 계산"},
            {"name": "시스템", "description": "헬스체크 및 시스템 상태"},
        ],
    )

    # 미들웨어 등록
    setup_middleware(application)

    # 라우터 등록
    application.include_router(router)
    application.include_router(ws_router)

    return application


# 기본 앱 인스턴스 (uvicorn에서 직접 참조)
app = create_app()
