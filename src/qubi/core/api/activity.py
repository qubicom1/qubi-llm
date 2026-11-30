"""사용자 트래픽 활동 추적 (자가학습 백오프용).

자가학습 루프는 실사용자 챗과 같은 API 파이프라인(단일 uvicorn worker)을 공유한다.
사용자가 활성일 때 자가학습이 양보(백오프)할 수 있도록 '최근 사용자 활동' 신호를 제공.

- enter_user_request()/exit_user_request(): 비-자가학습 chat/search 요청 전후 (미들웨어).
- snapshot(): GET /api/v1/activity 가 반환. busy 판정은 QUIET_WINDOW_S 기준.

단일 프로세스(asyncio 이벤트 루프) 가정 — 단순 정수/실수 갱신이라 락 불필요.
벽시계 점프 영향을 피하려 monotonic 시계 사용.
"""

from __future__ import annotations

import os
import time

# 마지막 사용자 활동 이후 이 시간(초)이 지나야 'quiet' 로 간주.
# 일반 챗 1건이 ~25-30s 걸리므로, in-flight 요청도 덮도록 그보다 약간 크게.
QUIET_WINDOW_S = float(os.getenv("QUBI_USER_QUIET_WINDOW_S", "30"))

_last_user_activity: float = -1.0e9  # 초기엔 '아주 오래전' → idle
_active_user_requests: int = 0


def mark_user_activity() -> None:
    global _last_user_activity
    _last_user_activity = time.monotonic()


def enter_user_request() -> None:
    global _active_user_requests
    _active_user_requests += 1
    mark_user_activity()


def exit_user_request() -> None:
    global _active_user_requests
    if _active_user_requests > 0:
        _active_user_requests -= 1
    mark_user_activity()


def snapshot() -> dict:
    age = time.monotonic() - _last_user_activity
    busy = (_active_user_requests > 0) or (age < QUIET_WINDOW_S)
    return {
        "active_user_requests": _active_user_requests,
        "last_user_activity_age_s": round(age, 1),
        "quiet_window_s": QUIET_WINDOW_S,
        "busy": busy,
    }
