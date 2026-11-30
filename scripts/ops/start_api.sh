#!/bin/bash
# ============================================================
# Qubi-LLM FastAPI 서버 시작 스크립트
# ============================================================
#
# 사용법:
#   ./scripts/ops/start_api.sh              # 기본 실행 (포트 8000)
#   ./scripts/ops/start_api.sh --reload     # 개발 모드 (자동 리로드)
#   ./scripts/ops/start_api.sh --port 9000  # 커스텀 포트
#
# 환경 변수:
#   API_HOST       - 바인딩 호스트 (기본: 0.0.0.0)
#   API_PORT       - 서버 포트 (기본: 8000)
#   LOG_LEVEL      - 로그 레벨 (기본: INFO)
#   API_WORKERS    - 워커 수 (기본: 1, GPU 모델 공유를 위해)
# ============================================================

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
PROJECT_DIR="$(dirname "$(dirname "$SCRIPT_DIR")")"
cd "$PROJECT_DIR"

# 기본값
HOST="${API_HOST:-0.0.0.0}"
PORT="${API_PORT:-8000}"
LOG_LEVEL="${LOG_LEVEL:-info}"
WORKERS="${API_WORKERS:-1}"
RELOAD=""

# 인자 파싱
while [[ $# -gt 0 ]]; do
    case "$1" in
        --reload)
            RELOAD="--reload"
            shift
            ;;
        --port)
            PORT="$2"
            shift 2
            ;;
        --host)
            HOST="$2"
            shift 2
            ;;
        --workers)
            WORKERS="$2"
            shift 2
            ;;
        *)
            echo "Unknown option: $1"
            exit 1
            ;;
    esac
done

echo "============================================================"
echo " Qubi-LLM API Server"
echo "============================================================"
echo " Host:      $HOST"
echo " Port:      $PORT"
echo " Workers:   $WORKERS"
echo " Log Level: $LOG_LEVEL"
echo " Reload:    ${RELOAD:-disabled}"
echo " Swagger:   http://localhost:${PORT}/docs"
echo " ReDoc:     http://localhost:${PORT}/redoc"
echo " Health:    http://localhost:${PORT}/api/v1/health"
echo "============================================================"
echo ""

# vLLM 서버 상태 확인
echo "[체크] vLLM 서버 (포트 8001) 확인 중..."
if curl -s --connect-timeout 3 http://localhost:8001/health > /dev/null 2>&1; then
    echo "  ✓ vLLM 서버 연결 확인"
else
    echo "  ⚠ vLLM 서버 미응답 (http://localhost:8001)"
    echo "    RAG 대화는 vLLM 서버가 필요합니다."
    echo "    시작: ./scripts/ops/serve_vllm.sh"
    echo ""
fi

# PYTHONPATH 설정
export PYTHONPATH="${PROJECT_DIR}/src:${PYTHONPATH:-}"

# 서버 시작
exec python3 -m uvicorn \
    qubi.core.api.server:app \
    --host "$HOST" \
    --port "$PORT" \
    --log-level "$LOG_LEVEL" \
    --workers "$WORKERS" \
    $RELOAD
