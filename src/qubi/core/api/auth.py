"""JWT 인증/인가 모듈.

토큰 발급, 검증, FastAPI 의존성 주입을 제공한다.
"""

import hashlib
import hmac
import os
import time
from dataclasses import dataclass

import jwt
from fastapi import Depends, HTTPException, WebSocket, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

# 설정
SECRET_KEY = os.getenv("API_SECRET_KEY", "")
if not SECRET_KEY:
    raise RuntimeError("API_SECRET_KEY 환경변수가 필요합니다 (JWT 서명 키).")
ALGORITHM = "HS256"
ACCESS_TOKEN_EXPIRE_SECONDS = 3600 * 24  # 24시간

security = HTTPBearer(auto_error=False)


@dataclass
class User:
    """인증된 사용자."""
    user_id: str
    username: str
    role: str


# 사용자 목록은 QUBI_USERS_FILE(JSON)에서 읽는다. 비밀번호는 sha256 hex 로만 저장한다:
#   {"admin": {"password_sha256": "<hex>", "role": "admin", "user_id": "u-001"}, ...}
def _load_users() -> dict[str, dict]:
    path = os.getenv("QUBI_USERS_FILE", "")
    if not path or not os.path.exists(path):
        return {}
    import json
    with open(path, encoding="utf-8") as f:
        return json.load(f)


USERS_DB: dict[str, dict] = _load_users()


def create_access_token(username: str, role: str, user_id: str) -> str:
    """JWT 액세스 토큰 생성.

    Args:
        username: 사용자명.
        role: 사용자 역할.
        user_id: 사용자 ID.

    Returns:
        인코딩된 JWT 토큰.
    """
    now = time.time()
    payload = {
        "sub": username,
        "role": role,
        "uid": user_id,
        "iat": int(now),
        "exp": int(now) + ACCESS_TOKEN_EXPIRE_SECONDS,
    }
    return jwt.encode(payload, SECRET_KEY, algorithm=ALGORITHM)


def verify_token(token: str) -> User:
    """JWT 토큰 검증.

    Args:
        token: JWT 토큰 문자열.

    Returns:
        검증된 사용자 정보.

    Raises:
        HTTPException: 토큰이 유효하지 않을 때.
    """
    try:
        payload = jwt.decode(token, SECRET_KEY, algorithms=[ALGORITHM])
        return User(
            user_id=payload["uid"],
            username=payload["sub"],
            role=payload["role"],
        )
    except jwt.ExpiredSignatureError:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="토큰이 만료되었습니다",
        )
    except jwt.InvalidTokenError:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="유효하지 않은 토큰입니다",
        )


def authenticate_user(username: str, password: str) -> User | None:
    """사용자 인증.

    Args:
        username: 사용자명.
        password: 비밀번호.

    Returns:
        인증된 사용자 또는 None.
    """
    user_data = USERS_DB.get(username)
    if user_data and hmac.compare_digest(
        user_data.get("password_sha256", ""), hashlib.sha256(password.encode()).hexdigest()
    ):
        return User(
            user_id=user_data["user_id"],
            username=username,
            role=user_data["role"],
        )
    return None


async def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(security),
) -> User:
    """현재 인증된 사용자를 반환하는 FastAPI 의존성.

    Args:
        credentials: HTTP Bearer 토큰.

    Returns:
        인증된 사용자.

    Raises:
        HTTPException: 인증 실패 시.
    """
    if credentials is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="인증 토큰이 필요합니다",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return verify_token(credentials.credentials)


async def get_optional_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(security),
) -> User | None:
    """선택적 인증 (토큰 없어도 허용).

    Args:
        credentials: HTTP Bearer 토큰 (선택).

    Returns:
        인증된 사용자 또는 None.
    """
    if credentials is None:
        return None
    try:
        return verify_token(credentials.credentials)
    except HTTPException:
        return None


def authenticate_websocket(token: str) -> User:
    """WebSocket 연결 시 토큰 검증.

    Args:
        token: JWT 토큰.

    Returns:
        검증된 사용자.

    Raises:
        ValueError: 토큰이 유효하지 않을 때.
    """
    try:
        payload = jwt.decode(token, SECRET_KEY, algorithms=[ALGORITHM])
        return User(
            user_id=payload["uid"],
            username=payload["sub"],
            role=payload["role"],
        )
    except jwt.InvalidTokenError as e:
        raise ValueError(f"Invalid token: {e}")
