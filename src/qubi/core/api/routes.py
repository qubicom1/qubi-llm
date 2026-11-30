"""API 라우트 정의.

RESTful 엔드포인트: 대화, 검색, RF 계산, 인증, 헬스체크.
"""

import logging
import time

from fastapi import APIRouter, Depends, File, HTTPException, Request, Response, UploadFile, status
from fastapi.responses import FileResponse, StreamingResponse

from .auth import (
    User,
    authenticate_user,
    create_access_token,
    get_current_user,
    get_optional_user,
    ACCESS_TOKEN_EXPIRE_SECONDS,
)
from .conversation_store import conversation_store
from .image_store import get_image, save_image
from .models import (
    ChatRequest,
    ChatResponse,
    ConversationCreateRequest,
    ConversationDetailResponse,
    ConversationListResponse,
    ConversationMoveRequest,
    ConversationRenameRequest,
    ConversationSummary,
    FeedbackRequest,
    FeedbackResponse,
    FeedbackStatsResponse,
    HealthResponse,
    ImageUploadResponse,
    LinkBudgetRequest,
    LinkBudgetResponse,
    ProjectCreateRequest,
    ProjectListResponse,
    ProjectSummary,
    ProjectUpdateRequest,
    RelatedRequest,
    RelatedResponse,
    SearchRequest,
    SearchResponse,
    SearchResult,
    SourceReference,
    StoredMessageOut,
    TokenRequest,
    TokenResponse,
)
from .rag_service import rag_service
from .related_qa import generate_related_questions
from .rf_calculator import calculate_link_budget, calculate_path_loss_result

logger = logging.getLogger("qubi.api")

router = APIRouter(prefix="/api/v1")


# ============================================================
# Auth
# ============================================================

@router.post(
    "/auth/token",
    response_model=TokenResponse,
    tags=["인증"],
    summary="JWT 토큰 발급",
    description="사용자명/비밀번호로 JWT 액세스 토큰을 발급합니다.\n\n"
                "JSON body, form-data 모두 지원합니다.\n\n"
                "개발용 계정: admin/admin123, engineer/eng123, viewer/view123",
)
async def login(request: Request) -> TokenResponse:
    content_type = request.headers.get("content-type", "")
    body: dict = {}
    if "application/json" in content_type:
        body = await request.json()
    else:
        # form-data 또는 Content-Type 없는 경우: form 파싱 → JSON 폴백
        try:
            raw = (await request.body()).decode()
            if raw.lstrip().startswith("{"):
                import json as _json
                body = _json.loads(raw)
            else:
                form = await request.form()
                body = dict(form)
        except Exception:
            form = await request.form()
            body = dict(form)

    username = str(body.get("username", ""))
    password = str(body.get("password", ""))

    if not username or not password:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="username과 password가 필요합니다",
        )

    user = authenticate_user(username, password)
    if not user:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="잘못된 사용자명 또는 비밀번호",
        )
    token = create_access_token(user.username, user.role, user.user_id)
    return TokenResponse(
        access_token=token,
        expires_in=ACCESS_TOKEN_EXPIRE_SECONDS,
    )


# ============================================================
# Chat
# ============================================================

@router.post(
    "/chat",
    response_model=ChatResponse,
    tags=["대화"],
    summary="RAG 기반 대화",
    description="3GPP 규격 문서 기반 RAG 대화. 세션 관리를 통해 멀티턴 대화를 지원합니다.\n\n"
                "`stream: true`로 설정하면 SSE 스트리밍 응답을 반환합니다.",
)
async def chat(
    request: ChatRequest,
    user: User = Depends(get_current_user),
):
    logger.info(f"[{user.username}] Chat: {request.message[:80]}")

    # 프로젝트 컨텍스트 (있으면 시스템 프롬프트/규격 필터를 RAG 에 전달)
    project_ctx = _resolve_project(user.username, request)

    # 대화 히스토리 컨테이너 보장
    conv_id = _ensure_conversation(
        user.username, request.conversation_id, request.message,
        project_id=(project_ctx["project_id"] if project_ctx else None),
    )

    # 이미지 분석 컨텍스트 (있으면 사용자 메시지 앞에 [첨부 이미지] 메타 추가)
    effective_message, image_path = _apply_image_context(request.message, request.image_id)

    # 사용자 메시지 영구 저장
    try:
        conversation_store.add_message(
            conversation_id=conv_id,
            role="user",
            content=request.message,
            image_path=image_path,
            user=user.username,
        )
    except Exception as e:
        logger.warning("user 메시지 영구 저장 실패: %s", e)

    # 스트리밍 요청
    if request.stream:
        return await _chat_stream(request, user, conv_id, effective_message, project_ctx)

    history = [{"role": m.role, "content": m.content} for m in request.history]

    result = await rag_service.chat(
        message=effective_message,
        session_id=request.session_id,
        history=history,
        max_tokens=request.max_tokens,
        temperature=request.temperature,
        top_k=request.top_k,
        detailed=request.detailed,
        project_system_prompt=(project_ctx["system_prompt"] if project_ctx else ""),
        project_spec_filter=(project_ctx["spec_filter"] if project_ctx else ""),
        fast_validation=request.fast_validation,
        route_hint=request.route_hint,
        include_context=request.include_context,
    )

    # assistant 메시지 영구 저장 — 실패해도 응답은 반환 (사용자 경험 보호)
    try:
        conversation_store.add_message(
            conversation_id=conv_id,
            role="assistant",
            content=result["answer"],
            sources=result.get("sources") or [],
            validation=result.get("validation"),
            user=user.username,
        )
    except Exception as e:
        logger.warning("assistant 메시지 영구 저장 실패: %s", e)

    return ChatResponse(
        answer=result["answer"],
        session_id=result["session_id"],
        sources=[SourceReference(**s) for s in result["sources"]],
        usage=result["usage"],
        elapsed_seconds=result["elapsed_seconds"],
        fallback=result.get("fallback", False),
        validation=result.get("validation"),
        routing=result.get("routing"),
        related_questions=result.get("related_questions") or [],
        context=result.get("context", ""),
    )


async def _chat_stream(
    request: ChatRequest,
    user: User,
    conv_id: str,
    effective_message: str,
    project_ctx: dict | None = None,
) -> StreamingResponse:
    """SSE 스트리밍 응답."""
    import json

    history = [{"role": m.role, "content": m.content} for m in request.history]

    async def event_generator():
        full_text = ""
        sources: list[dict] = []
        validation: dict | None = None
        related_qs: list[str] = []
        # 클라이언트가 conversation_id 를 알 수 있도록 첫 이벤트로 전달
        yield (
            "data: "
            + json.dumps({"type": "conversation", "data": {"conversation_id": conv_id}}, ensure_ascii=False)
            + "\n\n"
        )
        async for chunk in rag_service.chat_stream(
            message=effective_message,
            session_id=request.session_id,
            history=history,
            max_tokens=request.max_tokens,
            temperature=request.temperature,
            top_k=request.top_k,
            detailed=request.detailed,
            project_system_prompt=(project_ctx["system_prompt"] if project_ctx else ""),
            project_spec_filter=(project_ctx["spec_filter"] if project_ctx else ""),
            route_hint=request.route_hint,
        ):
            ctype = chunk.get("type")
            if ctype == "token":
                full_text += chunk.get("data", {}).get("text", "")
            elif ctype == "answer_final":
                full_text = chunk.get("data", {}).get("text", full_text)
            elif ctype == "sources":
                sources = chunk.get("data", []) or []
            elif ctype == "validation":
                validation = chunk.get("data") or None
            elif ctype == "related":
                related_qs = chunk.get("data", {}).get("questions", []) or []
            yield f"data: {json.dumps(chunk, ensure_ascii=False)}\n\n"

        # 완료 후 assistant 메시지 영구 저장 (연관 질문은 validation 안에 같이 저장)
        try:
            persist_validation = dict(validation or {})
            if related_qs:
                persist_validation["_related_questions"] = related_qs
            conversation_store.add_message(
                conversation_id=conv_id,
                role="assistant",
                content=full_text or "",
                sources=sources,
                validation=persist_validation if persist_validation else None,
                user=user.username,
            )
        except Exception as e:
            logger.warning("conversation persist 실패: %s", e)

        yield "data: [DONE]\n\n"

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


def _ensure_conversation(
    user_name: str,
    conv_id: str | None,
    first_message: str,
    *,
    project_id: str | None = None,
) -> str:
    """대화 ID 가 없거나 잘못된 경우 새로 만들고, 첫 메시지로 자동 제목 생성."""
    if conv_id:
        existing = conversation_store.get_conversation(conv_id, user_name)
        if existing:
            return conv_id
    title = first_message.strip().splitlines()[0][:60] or "새 대화"
    return conversation_store.create_conversation(
        user=user_name, title=title, project_id=project_id,
    ).conversation_id


def _resolve_project(user_name: str, request: ChatRequest) -> dict | None:
    """ChatRequest 의 project_id 또는 conversation 의 project_id 로부터 프로젝트 컨텍스트 조회."""
    pid = request.project_id
    # 명시되지 않았다면 conversation 에 묶인 project_id 사용
    if not pid and request.conversation_id:
        existing = conversation_store.get_conversation(request.conversation_id, user_name)
        if existing and existing.project_id:
            pid = existing.project_id
    if not pid:
        return None
    p = conversation_store.get_project(pid, user_name)
    if not p:
        return None
    return {
        "project_id": p.project_id,
        "name": p.name,
        "system_prompt": p.system_prompt or "",
        "spec_filter": p.spec_filter or "",
    }


def _apply_image_context(message: str, image_id: str | None) -> tuple[str, str | None]:
    """첨부 이미지가 있으면 LLM 입력에 메타데이터를 prefix 로 붙인다."""
    if not image_id:
        return message, None
    img = get_image(image_id)
    if not img:
        return message, None
    prefix = (
        "[첨부된 이미지 정보]\n"
        f"{img.description}\n"
        "---\n"
        "위 이미지에 대한 사용자 질문:\n"
    )
    return prefix + message, str(img.path)


# ============================================================
# Projects (UI 사이드바 — 대화 분류 폴더)
# ============================================================

def _project_to_summary(p) -> ProjectSummary:
    return ProjectSummary(
        project_id=p.project_id,
        name=p.name,
        description=p.description,
        icon=p.icon,
        color=p.color,
        system_prompt=p.system_prompt,
        spec_filter=p.spec_filter,
        created_at=p.created_at,
        updated_at=p.updated_at,
        conversation_count=p.conversation_count,
    )


@router.get(
    "/projects",
    response_model=ProjectListResponse,
    tags=["대화"],
    summary="내 프로젝트 목록",
)
async def list_projects(user: User = Depends(get_current_user)) -> ProjectListResponse:
    items = conversation_store.list_projects(user.username)
    return ProjectListResponse(projects=[_project_to_summary(p) for p in items])


@router.post(
    "/projects",
    response_model=ProjectSummary,
    tags=["대화"],
    summary="프로젝트 생성",
)
async def create_project(
    body: ProjectCreateRequest,
    user: User = Depends(get_current_user),
) -> ProjectSummary:
    p = conversation_store.create_project(
        user=user.username,
        name=body.name,
        description=body.description or "",
        icon=body.icon or "📁",
        color=body.color or "#6366f1",
        system_prompt=body.system_prompt or "",
        spec_filter=body.spec_filter or "",
    )
    return _project_to_summary(p)


@router.get(
    "/projects/{project_id}",
    response_model=ProjectSummary,
    tags=["대화"],
    summary="프로젝트 상세",
)
async def get_project(
    project_id: str,
    user: User = Depends(get_current_user),
) -> ProjectSummary:
    p = conversation_store.get_project(project_id, user.username)
    if not p:
        raise HTTPException(status_code=404, detail="project not found")
    return _project_to_summary(p)


@router.patch(
    "/projects/{project_id}",
    response_model=ProjectSummary,
    tags=["대화"],
    summary="프로젝트 수정",
)
async def update_project(
    project_id: str,
    body: ProjectUpdateRequest,
    user: User = Depends(get_current_user),
) -> ProjectSummary:
    fields = body.model_dump(exclude_none=True)
    if fields:
        ok = conversation_store.update_project(project_id, user.username, **fields)
        if not ok:
            raise HTTPException(status_code=404, detail="project not found")
    p = conversation_store.get_project(project_id, user.username)
    if not p:
        raise HTTPException(status_code=404, detail="project not found")
    return _project_to_summary(p)


@router.delete(
    "/projects/{project_id}",
    tags=["대화"],
    summary="프로젝트 삭제",
    description="cascade=true 면 안에 있던 대화까지 삭제. 기본은 대화는 유지하고 프로젝트만 분리.",
)
async def delete_project(
    project_id: str,
    cascade: bool = False,
    user: User = Depends(get_current_user),
) -> dict:
    ok = conversation_store.delete_project(project_id, user.username, cascade_conversations=cascade)
    if not ok:
        raise HTTPException(status_code=404, detail="project not found")
    return {"ok": True, "project_id": project_id, "cascade": cascade}


@router.get(
    "/projects/{project_id}/conversations",
    response_model=ConversationListResponse,
    tags=["대화"],
    summary="프로젝트의 대화 목록",
)
async def list_project_conversations(
    project_id: str,
    user: User = Depends(get_current_user),
) -> ConversationListResponse:
    p = conversation_store.get_project(project_id, user.username)
    if not p:
        raise HTTPException(status_code=404, detail="project not found")
    items = conversation_store.list_conversations(user.username, project_id=project_id, limit=200)
    return ConversationListResponse(
        conversations=[
            ConversationSummary(
                conversation_id=c.conversation_id,
                title=c.title,
                created_at=c.created_at,
                updated_at=c.updated_at,
                message_count=c.message_count,
                project_id=c.project_id,
            )
            for c in items
        ]
    )


# ============================================================
# Conversations (UI 사이드바 — 영구 히스토리)
# ============================================================

@router.get(
    "/conversations",
    response_model=ConversationListResponse,
    tags=["대화"],
    summary="내 대화 목록",
    description="unfiled=true 면 프로젝트에 속하지 않은 대화만 반환.",
)
async def list_conversations(
    unfiled: bool = False,
    user: User = Depends(get_current_user),
) -> ConversationListResponse:
    if unfiled:
        items = conversation_store.list_conversations(user.username, project_id=None, limit=200)
    else:
        items = conversation_store.list_conversations(user.username, limit=200)
    return ConversationListResponse(
        conversations=[
            ConversationSummary(
                conversation_id=c.conversation_id,
                title=c.title,
                created_at=c.created_at,
                updated_at=c.updated_at,
                message_count=c.message_count,
                project_id=c.project_id,
            )
            for c in items
        ]
    )


@router.post(
    "/conversations",
    response_model=ConversationSummary,
    tags=["대화"],
    summary="빈 대화 생성",
)
async def create_conversation(
    body: ConversationCreateRequest,
    user: User = Depends(get_current_user),
) -> ConversationSummary:
    # 프로젝트 ID 검증 — 다른 사용자 프로젝트로 옮기지 못하게
    if body.project_id:
        p = conversation_store.get_project(body.project_id, user.username)
        if not p:
            raise HTTPException(status_code=404, detail="project not found")
    c = conversation_store.create_conversation(
        user.username,
        title=body.title or "새 대화",
        project_id=body.project_id,
    )
    return ConversationSummary(
        conversation_id=c.conversation_id,
        title=c.title,
        created_at=c.created_at,
        updated_at=c.updated_at,
        message_count=0,
        project_id=c.project_id,
    )


@router.post(
    "/conversations/{conversation_id}/move",
    response_model=ConversationSummary,
    tags=["대화"],
    summary="대화를 다른 프로젝트로 이동 (또는 프로젝트 밖으로)",
)
async def move_conversation(
    conversation_id: str,
    body: ConversationMoveRequest,
    user: User = Depends(get_current_user),
) -> ConversationSummary:
    if body.project_id:
        p = conversation_store.get_project(body.project_id, user.username)
        if not p:
            raise HTTPException(status_code=404, detail="project not found")
    ok = conversation_store.move_conversation(conversation_id, user.username, body.project_id)
    if not ok:
        raise HTTPException(status_code=404, detail="conversation not found")
    conv = conversation_store.get_conversation(conversation_id, user.username)
    return ConversationSummary(
        conversation_id=conv.conversation_id,
        title=conv.title,
        created_at=conv.created_at,
        updated_at=conv.updated_at,
        message_count=conv.message_count,
        project_id=conv.project_id,
    )


@router.get(
    "/conversations/{conversation_id}",
    response_model=ConversationDetailResponse,
    tags=["대화"],
    summary="대화 상세 (메시지 포함)",
)
async def get_conversation(
    conversation_id: str,
    user: User = Depends(get_current_user),
) -> ConversationDetailResponse:
    conv = conversation_store.get_conversation(conversation_id, user.username)
    if not conv:
        raise HTTPException(status_code=404, detail="conversation not found")
    msgs = conversation_store.list_messages(conversation_id)
    return ConversationDetailResponse(
        conversation_id=conv.conversation_id,
        title=conv.title,
        created_at=conv.created_at,
        updated_at=conv.updated_at,
        project_id=conv.project_id,
        messages=[
            StoredMessageOut(
                message_id=m.message_id,
                role=m.role,
                content=m.content,
                created_at=m.created_at,
                sources=m.sources,
                validation=m.validation,
                image_path=m.image_path,
            )
            for m in msgs
        ],
    )


@router.patch(
    "/conversations/{conversation_id}",
    response_model=ConversationSummary,
    tags=["대화"],
    summary="대화 제목 변경",
)
async def rename_conversation(
    conversation_id: str,
    body: ConversationRenameRequest,
    user: User = Depends(get_current_user),
) -> ConversationSummary:
    ok = conversation_store.rename_conversation(conversation_id, user.username, body.title)
    if not ok:
        raise HTTPException(status_code=404, detail="conversation not found")
    conv = conversation_store.get_conversation(conversation_id, user.username)
    return ConversationSummary(
        conversation_id=conv.conversation_id,
        title=conv.title,
        created_at=conv.created_at,
        updated_at=conv.updated_at,
    )


@router.delete(
    "/conversations/{conversation_id}",
    tags=["대화"],
    summary="대화 삭제",
)
async def delete_conversation(
    conversation_id: str,
    user: User = Depends(get_current_user),
) -> dict:
    ok = conversation_store.delete_conversation(conversation_id, user.username)
    if not ok:
        raise HTTPException(status_code=404, detail="conversation not found")
    return {"ok": True, "conversation_id": conversation_id}


@router.post(
    "/conversations/{conversation_id}/regenerate",
    tags=["대화"],
    summary="마지막 답변 삭제 (재생성용)",
    description="UI 의 '재생성' 버튼이 호출 — 마지막 assistant 메시지를 삭제한 뒤 "
                "프런트엔드가 같은 user 메시지로 /chat 을 재호출.",
)
async def regenerate_last_answer(
    conversation_id: str,
    user: User = Depends(get_current_user),
) -> dict:
    conv = conversation_store.get_conversation(conversation_id, user.username)
    if not conv:
        raise HTTPException(status_code=404, detail="conversation not found")
    removed = conversation_store.delete_last_assistant_message(conversation_id)
    return {"ok": True, "removed": removed}


# ============================================================
# Related questions (연관 질문 추천)
# ============================================================

@router.post(
    "/related-questions",
    response_model=RelatedResponse,
    tags=["대화"],
    summary="연관 질문 N개 추천",
    description="현재 답변을 기반으로 사용자가 다음으로 궁금해할 후속 질문을 LLM 으로 생성.",
)
async def related_questions(
    body: RelatedRequest,
    user: User = Depends(get_current_user),
) -> RelatedResponse:
    items = await generate_related_questions(body.question, body.answer, n=body.n)
    return RelatedResponse(questions=items)


# ============================================================
# Image upload
# ============================================================

@router.post(
    "/images/upload",
    response_model=ImageUploadResponse,
    tags=["대화"],
    summary="이미지 업로드 + 자동 분석",
    description="이미지를 업로드하면 메타데이터(크기, 색상, EXIF, OCR) 를 추출하고 "
                "ID 를 반환. 이후 /chat 에 image_id 를 전달하면 LLM 입력에 첨부됩니다.",
)
async def upload_image(
    file: UploadFile = File(...),
    user: User = Depends(get_current_user),
) -> ImageUploadResponse:
    content = await file.read()
    if not content:
        raise HTTPException(status_code=400, detail="empty file")
    try:
        stored = save_image(content, file.filename or "upload.png")
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    return ImageUploadResponse(
        image_id=stored.image_id,
        filename=stored.filename,
        size_bytes=stored.size_bytes,
        width=stored.width,
        height=stored.height,
        description=stored.description,
    )


@router.get(
    "/images/{image_id}",
    tags=["대화"],
    summary="이미지 원본 조회",
)
async def get_image_file(
    image_id: str,
    user: User = Depends(get_current_user),
):
    img = get_image(image_id)
    if not img:
        raise HTTPException(status_code=404, detail="image not found")
    return FileResponse(img.path, filename=img.filename)


# ============================================================
# Feedback (L7: Hallucination Feedback Loop)
# ============================================================

@router.post(
    "/feedback",
    response_model=FeedbackResponse,
    tags=["피드백"],
    summary="답변 피드백 신고",
    description="사용자가 틀린 답변을 신고하거나 만족도를 남깁니다. "
                "`rating`: good | incorrect | incomplete | hallucination",
)
async def submit_feedback(
    request: FeedbackRequest,
    user: User = Depends(get_current_user),
) -> FeedbackResponse:
    from ..verification.feedback_store import feedback_store

    try:
        record = feedback_store.record(
            user=user.username,
            query=request.query,
            answer=request.answer,
            rating=request.rating,
            session_id=request.session_id,
            message_id=request.message_id,
            reason=request.reason,
            sources=request.sources,
            validation=request.validation,
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))

    logger.info(f"[{user.username}] Feedback: {request.rating} — {request.reason[:60]}")

    return FeedbackResponse(
        feedback_id=record.feedback_id,
        timestamp=record.timestamp,
        accepted=True,
        loop_actions=getattr(feedback_store, "_last_hook_summary", None),
    )


@router.get(
    "/feedback/stats",
    response_model=FeedbackStatsResponse,
    tags=["피드백"],
    summary="피드백 통계",
    description="수집된 피드백의 집계 통계를 반환합니다.",
)
async def feedback_stats(
    user: User = Depends(get_current_user),
) -> FeedbackStatsResponse:
    from ..verification.feedback_store import feedback_store
    s = feedback_store.stats()
    return FeedbackStatsResponse(total=s["total"], by_rating=s["by_rating"])


# ============================================================
# Admin (품질 대시보드)
# ============================================================

@router.get(
    "/admin/stats",
    tags=["관리자"],
    summary="전체 통계 요약",
    description="최근 30일 평균 신뢰도·등급 분포",
)
async def admin_stats(user: User = Depends(get_current_user)) -> dict:
    from ..quality.quality_monitor import quality_monitor
    return quality_monitor.overall_stats(days=30)


@router.get(
    "/admin/trends",
    tags=["관리자"],
    summary="일일 신뢰도 추이",
    description="최근 N일간 일일 평균 신뢰도 및 A/B vs C/D/F 비율",
)
async def admin_trends(
    days: int = 14,
    user: User = Depends(get_current_user),
) -> dict:
    from ..quality.quality_monitor import quality_monitor
    days = max(1, min(days, 90))
    return {"days": days, "daily": quality_monitor.daily_avg(days=days)}


@router.get(
    "/admin/categories",
    tags=["관리자"],
    summary="카테고리별 약점 분석",
    description="최근 30일 카테고리별 평균 신뢰도 · 저등급 비율",
)
async def admin_categories(user: User = Depends(get_current_user)) -> dict:
    from ..quality.quality_monitor import quality_monitor
    return {"categories": quality_monitor.category_stats(days=30)}


@router.get(
    "/admin/low-confidence",
    tags=["관리자"],
    summary="최근 저신뢰 답변",
    description="C/D/F 등급 답변 최근 N건",
)
async def admin_low_conf(
    limit: int = 50,
    user: User = Depends(get_current_user),
) -> dict:
    from ..quality.quality_monitor import quality_monitor
    limit = max(1, min(limit, 500))
    return {"items": quality_monitor.recent_low_conf(limit=limit)}


@router.get(
    "/admin/gaps",
    tags=["관리자"],
    summary="갭 분석",
    description="저신뢰 답변에서 반복 등장하는 미확인 규격·약어",
)
async def admin_gaps(user: User = Depends(get_current_user)) -> dict:
    from ..quality.gap_analyzer import analyze
    return analyze()


@router.get(
    "/admin/root-causes",
    tags=["관리자"],
    summary="Root-cause 분포",
    description="최근 N일 저신뢰 답변(C/D/F)의 원인 태그 분포 + 카테고리 크로스탭. "
                "태그: fallback / number_mismatch / invalid_spec / unknown_acronym / "
                "low_confidence",
)
async def admin_root_causes(
    days: int = 30,
    user: User = Depends(get_current_user),
) -> dict:
    from ..quality.quality_monitor import quality_monitor
    days = max(1, min(days, 90))
    return {
        "days": days,
        "overall": quality_monitor.root_cause_stats(days=days),
        "by_category": quality_monitor.root_cause_by_category(days=days),
    }


@router.get(
    "/admin/weekly-report",
    tags=["관리자"],
    summary="주간 리포트 (markdown)",
    description="`logs/weekly_report.md` 최신본 반환. 매주 월 08:00 cron으로 갱신.",
)
async def admin_weekly_report(user: User = Depends(get_current_user)) -> dict:
    from pathlib import Path
    report = Path(__file__).resolve().parents[4] / "logs" / "weekly_report.md"
    if not report.exists():
        return {"exists": False, "content": None,
                "message": "weekly_report.md 없음 — 월요일 08:00 cron 대기 또는 수동 실행"}
    try:
        stat = report.stat()
        return {
            "exists": True,
            "path": str(report),
            "generated_at": stat.st_mtime,
            "size_bytes": stat.st_size,
            "content": report.read_text(encoding="utf-8"),
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"read failed: {e}")


@router.post(
    "/admin/trigger-weekly-report",
    tags=["관리자"],
    summary="주간 리포트 즉시 생성",
    description="대기 중인 cron 없이 즉시 weekly_report.md 를 재생성 (수분 이내).",
)
async def admin_trigger_weekly_report(user: User = Depends(get_current_user)) -> dict:
    if user.role not in ("admin",):
        raise HTTPException(status_code=403, detail="admin role required")
    from pathlib import Path
    import sys
    scripts_dir = Path(__file__).resolve().parents[4] / "scripts"
    sys.path.insert(0, str(scripts_dir))
    try:
        import importlib
        wr = importlib.import_module("weekly_report")
        md = wr.build_report()
        out = scripts_dir.parent / "logs" / "weekly_report.md"
        out.write_text(md, encoding="utf-8")
        return {"ok": True, "path": str(out), "size_bytes": len(md)}
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"weekly report failed: {e}")


@router.get(
    "/admin/enricher-state",
    tags=["관리자"],
    summary="Enricher 재시도 상태",
    description="이전 실행에서 실패한 spec 목록 + 최근 성공 이력 (auto_enricher 내부 상태)",
)
async def admin_enricher_state(user: User = Depends(get_current_user)) -> dict:
    from ..quality.auto_enricher import _load_state
    return _load_state()


@router.post(
    "/admin/trigger-enrich",
    tags=["관리자"],
    summary="수동 enrichment 트리거",
    description="갭 분석 후 누락 규격 크롤+인덱싱 (운영자 전용, 실행에 수분 소요)",
)
async def admin_trigger_enrich(user: User = Depends(get_current_user)) -> dict:
    if user.role not in ("admin",):
        raise HTTPException(status_code=403, detail="admin role required")
    from ..quality.auto_enricher import enrich
    return enrich(max_specs=5)


@router.post(
    "/admin/trigger-retrain-check",
    tags=["관리자"],
    summary="재학습 트리거 검사",
    description="월간 평균이 임계치 미만이면 추천 로그 + 학습 데이터 수집. "
                "환경변수 QUBI_AUTO_RETRAIN=1 이면 실제 QLoRA 실행.",
)
async def admin_trigger_retrain(user: User = Depends(get_current_user)) -> dict:
    if user.role not in ("admin",):
        raise HTTPException(status_code=403, detail="admin role required")
    from ..quality.retrain_trigger import check
    return check(threshold=80.0)


# ============================================================
# Company Docs (NAS) Admin
# ============================================================

@router.get(
    "/admin/company-docs/status",
    tags=["관리자"],
    summary="사내 NAS 문서 색인 상태",
    description="qubi_company_docs 컬렉션의 row count + state 파일 요약",
)
async def admin_company_docs_status(user: User = Depends(get_current_user)) -> dict:
    from ..data.company_indexer import status as _status
    return _status()


@router.post(
    "/admin/company-docs/reindex",
    tags=["관리자"],
    summary="사내 NAS 문서 재색인 트리거",
    description="지정 경로(들)을 스캔. body 에 `roots: [...]` (또는 단일 `root`) 가 없으면 "
                "기본 루트(`QUBI_COMPANY_DOCS_ROOTS`)를 모두 스캔. "
                "`full=true` 면 컬렉션 drop 후 전체 재색인. "
                "`max_files=N` 으로 한 번 실행에서 처리할 신규/변경 파일 수 제한 가능. "
                "재색인 후 RAG 서비스의 BM25 인덱스도 자동 리로드.",
)
async def admin_company_docs_reindex(
    body: dict | None = None,
    user: User = Depends(get_current_user),
) -> dict:
    if user.role not in ("admin",):
        raise HTTPException(status_code=403, detail="admin role required")
    body = body or {}
    roots = body.get("roots")
    if roots is None:
        single = body.get("root")
        if single:
            roots = [single]
    full = bool(body.get("full", False))
    max_files = body.get("max_files")

    from ..data.company_indexer import index_directory, DEFAULT_NAS_ROOTS, COLLECTION_NAME
    import asyncio as _aio

    # 회사 컬렉션은 별도 Milvus DB 파일 (`milvus_company.db`).
    # 인덱서가 그 파일 락만 잡으므로 표준 DB (`milvus_qubi.db`) 검색은 영향 없음.
    # API 가 이미 회사 DB 클라이언트를 갖고 있으면 재사용해 락 충돌도 피한다.
    from .rag_service import COMPANY_COLLECTION
    company_client = rag_service._client_for(COMPANY_COLLECTION)
    result = await _aio.to_thread(
        index_directory,
        roots if roots else list(DEFAULT_NAS_ROOTS),
        full_rebuild=full,
        embed_model=rag_service._embed_model,  # 같은 모델 재사용
        milvus_client=company_client,  # 회사 DB 파일을 가리키는 클라이언트
        max_files=int(max_files) if max_files is not None else None,
    )
    # BM25 리로드 (검색에 즉시 반영)
    try:
        reload_info = rag_service.reload_collection(COLLECTION_NAME)
        result["bm25_reload"] = reload_info
    except Exception as e:
        result["bm25_reload"] = {"ok": False, "error": str(e)}
    # details 는 너무 길어질 수 있어 처음 50개만
    if "details" in result:
        result["details"] = result["details"][:50]
    return result


@router.get(
    "/admin/auto-spec-status",
    tags=["관리자"],
    summary="3GPP 자동 수집 파이프라인 상태",
    description="APScheduler 상태 + 다음 실행 시각 + 마지막 run 요약",
)
async def admin_auto_spec_status(user: User = Depends(get_current_user)) -> dict:
    from ..data.auto_spec_scheduler import auto_spec_scheduler
    return auto_spec_scheduler.status()


@router.post(
    "/admin/auto-spec-trigger",
    tags=["관리자"],
    summary="3GPP 자동 수집 즉시 트리거",
    description="스케줄 대기 없이 3GPP 증분 크롤+인덱싱을 즉시 실행. "
                "Milvus 파일 잠금 때문에 FastAPI 중단 후 cron 사용 권장. "
                "이 API는 파이프라인이 자체적으로 skip 처리함.",
)
async def admin_auto_spec_trigger(user: User = Depends(get_current_user)) -> dict:
    if user.role not in ("admin",):
        raise HTTPException(status_code=403, detail="admin role required")
    from ..data.auto_spec_scheduler import auto_spec_scheduler
    return auto_spec_scheduler.trigger_now()


# ============================================================
# Human Escalation Queue (L7 부정 피드백/저신뢰 답변 검토)
# ============================================================

@router.get(
    "/admin/escalations",
    tags=["관리자"],
    summary="에스컬레이션 대기 큐",
    description="부정 피드백/저신뢰 답변으로 큐에 push 된 검토 대기 요청. "
                "priority(critical>high>medium>low) → created_at 순.",
)
async def admin_list_escalations(
    status: str | None = None,
    limit: int = 100,
    user: User = Depends(get_current_user),
) -> dict:
    from ..verification.human_escalation import human_escalation_manager
    limit = max(1, min(limit, 500))
    items = human_escalation_manager.list_all(limit=limit, status=status)
    return {
        "items": items,
        "stats": human_escalation_manager.stats(),
    }


@router.post(
    "/admin/escalations/{request_id}/resolve",
    tags=["관리자"],
    summary="에스컬레이션 해소",
    description="전문가가 검토 결과를 등록. corrected_response 가 있으면 "
                "retrain_trigger 가 학습 데이터셋에 합류.",
)
async def admin_resolve_escalation(
    request_id: str,
    body: dict,
    user: User = Depends(get_current_user),
) -> dict:
    if user.role not in ("admin", "engineer"):
        raise HTTPException(status_code=403, detail="admin/engineer role required")
    from ..verification.human_escalation import human_escalation_manager
    ok = human_escalation_manager.resolve(
        request_id,
        approved=bool(body.get("approved", False)),
        corrected_response=body.get("corrected_response") or None,
        expert_notes=str(body.get("expert_notes", "")),
        reviewed_by=user.username,
        dismiss=bool(body.get("dismiss", False)),
    )
    if not ok:
        raise HTTPException(status_code=404, detail=f"escalation {request_id} not found")
    return {"ok": True, "request_id": request_id}


@router.get(
    "/admin/escalations/stats",
    tags=["관리자"],
    summary="에스컬레이션 통계",
    description="status × priority 분포 + 총건수.",
)
async def admin_escalation_stats(user: User = Depends(get_current_user)) -> dict:
    from ..verification.human_escalation import human_escalation_manager
    return human_escalation_manager.stats()


# ============================================================
# Search
# ============================================================

@router.post(
    "/search",
    response_model=SearchResponse,
    tags=["검색"],
    summary="규격 검색",
    description="3GPP 규격 문서 하이브리드 검색 (Dense + BM25 + RRF).\n\n"
                "소스, 릴리즈, 문서타입 필터를 지원합니다.",
)
async def search(
    request: SearchRequest,
    user: User = Depends(get_current_user),
) -> SearchResponse:
    logger.info(f"[{user.username}] Search: {request.query[:80]}")
    t0 = time.time()

    results = rag_service.hybrid_search(
        query=request.query,
        top_k=request.top_k,
        dense_weight=request.dense_weight,
        source_filter=request.source_filter,
        doc_type_filter=request.doc_type_filter,
    )

    elapsed = round(time.time() - t0, 3)

    return SearchResponse(
        results=[
            SearchResult(
                doc_id=r.get("doc_id", ""),
                spec=r.get("spec", ""),
                section=r.get("section", ""),
                title=r.get("title", ""),
                content=r.get("content", ""),
                fused_score=r.get("fused_score", 0.0),
                dense_cos=r.get("dense_cos", 0.0),
            )
            for r in results
        ],
        total=len(results),
        query=request.query,
        elapsed_seconds=elapsed,
    )


# ============================================================
# Calculate
# ============================================================

@router.post(
    "/calculate",
    response_model=LinkBudgetResponse,
    tags=["RF 계산"],
    summary="RF 계산 (링크 버짓 / 경로손실)",
    description="통신 RF 계산을 수행합니다.\n\n"
                "- `link_budget`: 링크 버짓 계산 (EIRP, MAPL, 셀 반경)\n"
                "- `path_loss`: 경로손실 계산 (Free Space, COST-231, Okumura-Hata)",
)
async def calculate(
    request: LinkBudgetRequest,
    user: User = Depends(get_current_user),
) -> LinkBudgetResponse:
    logger.info(f"[{user.username}] Calculate: {request.calc_type}")

    params = request.model_dump()

    if request.calc_type == "path_loss":
        results = calculate_path_loss_result(params)
    else:
        results = calculate_link_budget(params)

    return LinkBudgetResponse(
        calc_type=request.calc_type,
        results=results,
        parameters=params,
    )


# ============================================================
# Health
# ============================================================

@router.get(
    "/health",
    response_model=HealthResponse,
    tags=["시스템"],
    summary="헬스체크 (liveness)",
    description=(
        "가벼운 liveness 체크. 프로세스가 떠서 요청을 처리할 수 있으면 항상 200. "
        "Milvus/임베딩/vLLM 같은 무거운 의존성 검증은 하지 않는다 — 그건 "
        "/health/ready 로 분리됐다. watchdog 처럼 '프로세스가 살아있나' 만 보는 "
        "용도. cron readiness(좀비 모드 차단) 는 /health/ready 를 써야 한다."
    ),
)
async def health_check() -> HealthResponse:
    # I/O 없이 즉답. 라우트가 실행됐다는 것 자체가 프로세스 생존 증거.
    return HealthResponse(status="ok", version="0.1.0", components={})


@router.get(
    "/activity",
    tags=["시스템"],
    summary="사용자 트래픽 활동 상태",
    description=(
        "최근 실사용자 chat/search 활동 여부를 반환한다. 자가학습 루프가 이 신호를 "
        "폴링해 사용자가 활성이면 양보(백오프)한다. 인증 불필요(카운트 정보만 노출)."
    ),
)
async def user_activity() -> dict:
    from .activity import snapshot
    return snapshot()


@router.get(
    "/health/ready",
    response_model=HealthResponse,
    tags=["시스템"],
    summary="readiness 체크 (무거운 의존성 검증)",
    description=(
        "서버 및 주요 컴포넌트 상태를 확인합니다. standards Milvus 가 disconnected "
        "이거나 embedding 모델이 로드되지 않은 경우 HTTP 503 으로 응답해 cron "
        "readiness 가 좀비 모드를 'ready' 로 오인하지 않도록 한다. "
        "Milvus 연결·임베딩·vLLM·SON DB 점검을 포함하므로 /health 보다 무겁다."
    ),
)
async def health_ready(response: Response) -> HealthResponse:
    vllm_health = await rag_service.check_vllm_health()
    milvus_health = rag_service.check_milvus_health()
    embedding_health = rag_service.check_embedding_health()


    core_components = [vllm_health, milvus_health, embedding_health]
    all_healthy = all(c.get("status") == "healthy" for c in core_components)

    # Readiness gate: standards Milvus 또는 임베딩 모델이 죽었으면 503.
    # vLLM 은 외부 의존성이라 degraded 만 표시 (200).
    rag_dead = (
        milvus_health.get("status") not in ("healthy",)
        or embedding_health.get("status") != "healthy"
    )
    if rag_dead:
        response.status_code = 503

    return HealthResponse(
        status="healthy" if all_healthy else "degraded",
        version="0.1.0",
        components={
            "vllm": vllm_health,
            "milvus": milvus_health,
            "embedding": embedding_health,
        },
    )
