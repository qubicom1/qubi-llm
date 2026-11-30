"""Qubi-LLM 패키지.

모듈이 처음 import 될 때 프로젝트 루트의 .env 를 자동 로드한다.
이미 설정된 환경변수는 덮어쓰지 않으며(override=False), .env 가 없거나
python-dotenv 가 미설치인 경우 조용히 통과한다.
"""

from __future__ import annotations

__version__ = "0.1.0"


def _load_env() -> None:
    try:
        from dotenv import find_dotenv, load_dotenv
    except ImportError:
        return
    # usecwd=True 와 일반 탐색을 모두 시도해 다양한 실행 위치(서버/CLI/스크립트/cron)
    # 에서 동일하게 .env 를 찾을 수 있게 한다.
    path = find_dotenv(usecwd=True) or find_dotenv()
    if path:
        load_dotenv(path, override=False)


_load_env()
del _load_env
