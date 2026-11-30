"""WebSocket 스트리밍 엔드포인트.

실시간 RAG 대화 스트리밍을 지원하는 WebSocket 서버.
"""

import json
import logging

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from .auth import authenticate_websocket
from .rag_service import rag_service

logger = logging.getLogger("qubi.websocket")

ws_router = APIRouter()


class ConnectionManager:
    """WebSocket 연결 관리자."""

    def __init__(self) -> None:
        self._active: list[WebSocket] = []

    async def connect(self, websocket: WebSocket) -> None:
        await websocket.accept()
        self._active.append(websocket)
        logger.info(f"WebSocket 연결: {len(self._active)}개 활성")

    def disconnect(self, websocket: WebSocket) -> None:
        if websocket in self._active:
            self._active.remove(websocket)
        logger.info(f"WebSocket 해제: {len(self._active)}개 활성")

    @property
    def active_count(self) -> int:
        return len(self._active)


manager = ConnectionManager()


@ws_router.websocket("/ws/v1/stream")
async def stream_websocket(websocket: WebSocket) -> None:
    """RAG 스트리밍 WebSocket 엔드포인트.

    연결 프로토콜:
    1. 클라이언트가 첫 메시지로 인증 토큰 전송:
       {"type": "auth", "token": "JWT_TOKEN"}

    2. 인증 성공 후 질의:
       {"type": "query", "data": {"message": str, "session_id": str|null, "top_k": int}}

    3. 서버 응답:
       {"type": "auth_ok", "data": {"username": str}}
       {"type": "sources", "data": [...]}
       {"type": "token", "data": {"text": str}}
       {"type": "done", "data": {"session_id": str}}
       {"type": "error", "data": {"message": str}}
    """
    await manager.connect(websocket)
    user = None

    try:
        while True:
            raw = await websocket.receive_text()
            try:
                msg = json.loads(raw)
            except json.JSONDecodeError:
                await websocket.send_json({
                    "type": "error",
                    "data": {"message": "잘못된 JSON 형식"},
                })
                continue

            msg_type = msg.get("type", "")

            # 인증
            if msg_type == "auth":
                token = msg.get("token", "")
                try:
                    user = authenticate_websocket(token)
                    await websocket.send_json({
                        "type": "auth_ok",
                        "data": {"username": user.username, "role": user.role},
                    })
                    logger.info(f"WebSocket 인증: {user.username}")
                except ValueError as e:
                    await websocket.send_json({
                        "type": "error",
                        "data": {"message": f"인증 실패: {e}"},
                    })
                continue

            # 인증 확인
            if user is None:
                await websocket.send_json({
                    "type": "error",
                    "data": {"message": "먼저 인증이 필요합니다"},
                })
                continue

            # 질의 처리
            if msg_type == "query":
                data = msg.get("data", {})
                message = data.get("message", "")
                if not message:
                    await websocket.send_json({
                        "type": "error",
                        "data": {"message": "메시지가 비어 있습니다"},
                    })
                    continue

                session_id = data.get("session_id")
                top_k = data.get("top_k", 5)
                max_tokens = data.get("max_tokens", 2048)
                temperature = data.get("temperature", 0.3)

                logger.info(f"[WS:{user.username}] Query: {message[:80]}")

                try:
                    async for chunk in rag_service.chat_stream(
                        message=message,
                        session_id=session_id,
                        max_tokens=max_tokens,
                        temperature=temperature,
                        top_k=top_k,
                    ):
                        await websocket.send_json(chunk)
                except Exception as e:
                    logger.error(f"WebSocket 스트리밍 오류: {e}")
                    await websocket.send_json({
                        "type": "error",
                        "data": {"message": str(e)},
                    })
            else:
                await websocket.send_json({
                    "type": "error",
                    "data": {"message": f"알 수 없는 메시지 타입: {msg_type}"},
                })

    except WebSocketDisconnect:
        manager.disconnect(websocket)
        if user:
            logger.info(f"WebSocket 연결 해제: {user.username}")
    except Exception as e:
        manager.disconnect(websocket)
        logger.error(f"WebSocket 오류: {e}")
