"""API 요청/응답 Pydantic 모델.

Chat, Search, Calculate, Health 엔드포인트용 데이터 모델 정의.
"""

from pydantic import BaseModel, Field


# ============================================================
# Auth Models
# ============================================================

class TokenRequest(BaseModel):
    """JWT 토큰 발급 요청."""
    username: str = Field(..., min_length=1, max_length=100)
    password: str = Field(..., min_length=1)


class TokenResponse(BaseModel):
    """JWT 토큰 발급 응답."""
    access_token: str
    token_type: str = "bearer"
    expires_in: int = Field(description="토큰 만료까지 남은 초")


# ============================================================
# Chat Models
# ============================================================

class ChatMessage(BaseModel):
    """대화 메시지."""
    role: str = Field(..., description="메시지 역할 (user/assistant/system)")
    content: str = Field(..., description="메시지 내용")


class ChatRequest(BaseModel):
    """RAG 기반 대화 요청."""
    message: str = Field(..., description="사용자 질의", min_length=1)
    session_id: str | None = Field(None, description="세션 ID (없으면 새 세션 생성)")
    history: list[ChatMessage] = Field(default_factory=list, description="이전 대화 이력")
    max_tokens: int = Field(2048, description="최대 응답 토큰 수 (기본=2048, 심화 질문 대응)", ge=1, le=8192)
    temperature: float = Field(0.1, description="샘플링 온도 (정확도 우선 0.1 기본)", ge=0.0, le=2.0)
    top_k: int = Field(5, description="RAG 검색 상위 문서 수", ge=1, le=20)
    stream: bool = Field(False, description="스트리밍 응답 여부")
    detailed: bool = Field(False, description="상세 답변 모드 (간결 500~1000자 규칙 우회, max_tokens 상한 2048)")
    conversation_id: str | None = Field(None, description="대화 히스토리 ID (없으면 자동 생성)")
    image_id: str | None = Field(None, description="첨부 이미지 ID (선택)")
    project_id: str | None = Field(None, description="프로젝트 ID (시스템 프롬프트/규격 필터 적용)")
    fast_validation: bool = Field(
        False,
        description="고속 검증 모드 (A등급 필수 L1·L3·L5만 적용, L8 cross/L9 fact/L10 external/L11 후처리/cross_validate 두 번 생성/realtime acronym/escalation/quality_monitor 비활성). 대량 distillation 용.",
    )
    route_hint: str | None = Field(
        None,
        description="컬렉션 라우팅 힌트: 'theory'(3GPP만) / 'company'(NAS만) / 'hybrid'(둘 다) / 'auto'(자동). self_learning·distillation 등 자동화 호출에서 통신 이론으로 강제할 때 사용. None=자동.",
    )
    include_context: bool = Field(
        False,
        description="응답 sources에 검색 청크 본문(content)을 포함. self_learning·distillation 등 RAG-내장 학습 데이터 수집 전용. 기본 off — 일반 UI 응답 페이로드는 불변.",
    )


class SourceReference(BaseModel):
    """출처 참조 정보."""
    doc_id: str = ""
    spec: str = ""
    section: str = ""
    title: str = ""
    relevance_score: float = 0.0
    collection: str = Field("", description="출처 컬렉션 (qubi_3gpp_docs / qubi_company_docs)")
    content: str = Field("", description="검색 청크 본문. include_context=True 인 요청에만 채워짐 (RAG-내장 학습 데이터 수집용). 기본 빈 문자열.")


class ChatResponse(BaseModel):
    """RAG 기반 대화 응답."""
    answer: str
    session_id: str
    sources: list[SourceReference] = []
    usage: dict = Field(default_factory=dict, description="토큰 사용량")
    elapsed_seconds: float = 0.0
    fallback: bool = Field(False, description="RAG 관련성 부족으로 fallback 사용 여부")
    validation: dict | None = Field(None, description="7중 할루시네이션 검증 결과 (L1~L7)")
    routing: dict | None = Field(None, description="질의 라우팅 결과 (intent: realtime/theory/hybrid)")
    related_questions: list[str] = Field(default_factory=list, description="후속 연관 질문 3개 (답변 끝에 함께 표시)")
    context: str = Field("", description="생성에 실제 투입된 RAG 컨텍스트 블록(_build_context 출력 verbatim). include_context=True 이고 fallback 아님일 때만 채워짐 — RAG-내장 학습 데이터의 byte-identical context 원천. 기본 빈 문자열.")


# ============================================================
# Feedback Models (L7)
# ============================================================

class FeedbackRequest(BaseModel):
    """사용자 피드백 신고 요청 (L7)."""
    query: str = Field(..., description="사용자 질의")
    answer: str = Field(..., description="신고 대상 답변")
    rating: str = Field(
        ...,
        description="평가 등급: good | incorrect | incomplete | hallucination",
    )
    reason: str = Field("", description="신고 사유 (자유 입력)")
    session_id: str | None = None
    message_id: str | None = None
    sources: list[dict] = Field(default_factory=list)
    validation: dict | None = None


class FeedbackResponse(BaseModel):
    """피드백 저장 결과."""
    feedback_id: str
    timestamp: float
    accepted: bool = True
    loop_actions: dict | None = Field(
        None,
        description="L7 폐쇄 루프 트리거 요약 (down_weight/force_enrich/escalate/retrain_pending)",
    )


class FeedbackStatsResponse(BaseModel):
    """피드백 집계 통계."""
    total: int
    by_rating: dict = Field(default_factory=dict)


# ============================================================
# Search Models
# ============================================================

class SearchRequest(BaseModel):
    """규격 검색 요청."""
    query: str = Field(..., description="검색 질의", min_length=1)
    top_k: int = Field(10, description="반환할 최대 결과 수", ge=1, le=50)
    source_filter: str | None = Field(None, description="소스 필터 (예: '3GPP TS 38.213')")
    release_filter: str | None = Field(None, description="릴리즈 필터 (예: 'Rel-17')")
    doc_type_filter: str | None = Field(None, description="문서 타입 필터 (예: 'TS', 'TR')")
    dense_weight: float = Field(0.7, description="Dense 검색 가중치 (0~1)", ge=0.0, le=1.0)


class SearchResult(BaseModel):
    """검색 결과 단건."""
    doc_id: str
    spec: str
    section: str
    title: str
    content: str
    fused_score: float = 0.0
    # dense cosine(COSINE metric). grounding floor τ 게이트·calibration 용.
    # fused_score(RRF rank 아티팩트)와 달리 실제 의미 유사도 강도를 담는다.
    dense_cos: float = 0.0


class SearchResponse(BaseModel):
    """규격 검색 응답."""
    results: list[SearchResult] = []
    total: int = 0
    query: str = ""
    elapsed_seconds: float = 0.0


# ============================================================
# Calculate Models
# ============================================================

class LinkBudgetRequest(BaseModel):
    """링크 버짓 계산 요청."""
    calc_type: str = Field("link_budget", description="계산 타입: link_budget | path_loss")

    # 공통
    frequency_mhz: float = Field(3500.0, description="운용 주파수 (MHz)", gt=0)
    environment: str = Field("urban", description="환경: urban | suburban | rural")

    # 링크 버짓 파라미터
    direction: str = Field("downlink", description="링크 방향: uplink | downlink")
    tx_power_dbm: float = Field(43.0, description="송신 출력 (dBm)")
    tx_antenna_gain_dbi: float = Field(18.0, description="송신 안테나 이득 (dBi)")
    rx_antenna_gain_dbi: float = Field(0.0, description="수신 안테나 이득 (dBi)")
    cable_loss_db: float = Field(2.0, description="케이블 손실 (dB)", ge=0)
    body_loss_db: float = Field(3.0, description="인체 손실 (dB)", ge=0)
    fade_margin_db: float = Field(8.0, description="페이딩 마진 (dB)", ge=0)
    interference_margin_db: float = Field(3.0, description="간섭 마진 (dB)", ge=0)
    rx_noise_figure_db: float = Field(7.0, description="수신 잡음 지수 (dB)", ge=0)
    bandwidth_mhz: float = Field(100.0, description="대역폭 (MHz)", gt=0)
    target_sinr_db: float = Field(-5.0, description="목표 SINR (dB)")

    # 경로손실 파라미터
    distance_km: float = Field(1.0, description="거리 (km)", gt=0)
    bs_height_m: float = Field(30.0, description="기지국 안테나 높이 (m)", gt=0)
    ue_height_m: float = Field(1.5, description="단말 높이 (m)", gt=0)
    propagation_model: str = Field("cost231", description="전파 모델: cost231 | free_space | okumura_hata")


class LinkBudgetResponse(BaseModel):
    """링크 버짓 / 경로손실 계산 결과."""
    calc_type: str
    results: dict = Field(default_factory=dict)
    parameters: dict = Field(default_factory=dict)


# ============================================================
# Project Models
# ============================================================

class ProjectSummary(BaseModel):
    project_id: str
    name: str
    description: str = ""
    icon: str = "📁"
    color: str = "#6366f1"
    system_prompt: str = ""
    spec_filter: str = ""
    created_at: float
    updated_at: float
    conversation_count: int = 0


class ProjectListResponse(BaseModel):
    projects: list[ProjectSummary] = []


class ProjectCreateRequest(BaseModel):
    name: str = Field(..., min_length=1, max_length=200)
    description: str = ""
    icon: str = "📁"
    color: str = "#6366f1"
    system_prompt: str = ""
    spec_filter: str = ""


class ProjectUpdateRequest(BaseModel):
    name: str | None = None
    description: str | None = None
    icon: str | None = None
    color: str | None = None
    system_prompt: str | None = None
    spec_filter: str | None = None


class ConversationMoveRequest(BaseModel):
    project_id: str | None = Field(None, description="대상 프로젝트 ID (null = 프로젝트 밖)")


# ============================================================
# Conversation history Models (UI sidebar)
# ============================================================

class ConversationSummary(BaseModel):
    conversation_id: str
    title: str
    created_at: float
    updated_at: float
    message_count: int = 0
    project_id: str | None = None


class ConversationListResponse(BaseModel):
    conversations: list[ConversationSummary] = []


class StoredMessageOut(BaseModel):
    message_id: str
    role: str
    content: str
    created_at: float
    sources: list[dict] = []
    validation: dict | None = None
    image_path: str | None = None


class ConversationDetailResponse(BaseModel):
    conversation_id: str
    title: str
    created_at: float
    updated_at: float
    project_id: str | None = None
    messages: list[StoredMessageOut] = []


class ConversationCreateRequest(BaseModel):
    title: str | None = None
    project_id: str | None = None


class ConversationRenameRequest(BaseModel):
    title: str = Field(..., min_length=1, max_length=200)


# ============================================================
# Related questions
# ============================================================

class RelatedRequest(BaseModel):
    question: str = Field(..., min_length=1)
    answer: str = Field(..., min_length=1)
    n: int = Field(3, ge=1, le=5)


class RelatedResponse(BaseModel):
    questions: list[str] = []


# ============================================================
# Image upload
# ============================================================

class ImageUploadResponse(BaseModel):
    image_id: str
    filename: str
    size_bytes: int
    width: int
    height: int
    description: str = ""


# ============================================================
# Health Models
# ============================================================

class HealthResponse(BaseModel):
    """시스템 상태 응답."""
    status: str = "ok"
    version: str = "0.1.0"
    components: dict[str, dict] = Field(default_factory=dict)
