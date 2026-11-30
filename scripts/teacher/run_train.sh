#!/usr/bin/env bash
# QLoRA v5 야간 학습 launcher.
#
# 단계:
#   1) FastAPI 정지
#   2) vLLM 정지 (GPU 확보)
#   3) train_qlora_v5.py 실행 (~4-8 시간)
#   4) merge adapter (별도 스크립트 — 학습 종료 후 자동 트리거)
#   5) vLLM 재시작 (v5 merged)
#   6) FastAPI 재시작
#
# crontab 야간 22:00 등록용:
#   0 22 * * 6 scripts/teacher/run_train.sh \
#     >> logs/cron_qlora_v5.log 2>&1

set -e
PROJECT_ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
cd "$PROJECT_ROOT"

LOG_DIR="$PROJECT_ROOT/logs"
mkdir -p "$LOG_DIR"
TS="$(date +%Y%m%d_%H%M%S)"
LOG_FILE="$LOG_DIR/qlora_v5_run_$TS.log"
exec > >(tee -a "$LOG_FILE") 2>&1

echo "=== QLoRA v5 학습 시작: $(date) ==="

# 1) Dataset 존재 확인
if [ ! -f "$PROJECT_ROOT/data/training/telecom_qa_v5.jsonl" ]; then
    echo "ERROR: telecom_qa_v5.jsonl 부재 — scripts/teacher/build_dataset_v5.py 먼저 실행"
    exit 1
fi
N_PAIRS=$(wc -l < "$PROJECT_ROOT/data/training/telecom_qa_v5.jsonl")
echo "데이터셋 페어: $N_PAIRS"
if [ "$N_PAIRS" -lt 100 ]; then
    echo "ERROR: 100 페어 미만"
    exit 1
fi

# 2) FastAPI 정지
API_PID=$(ss -tlnp 2>/dev/null | grep ':8888 ' | grep -oP 'pid=\K\d+' | head -1)
if [ -n "$API_PID" ]; then
    echo "FastAPI 정지 (PID=$API_PID)"
    kill -TERM "$API_PID" || true
    for i in $(seq 1 20); do
        kill -0 "$API_PID" 2>/dev/null || break
        sleep 1
    done
fi

# 3) vLLM 정지
VLLM_PID=$(ss -tlnp 2>/dev/null | grep ':8001 ' | grep -oP 'pid=\K\d+' | head -1)
if [ -n "$VLLM_PID" ]; then
    echo "vLLM 정지 (PID=$VLLM_PID)"
    kill -TERM "$VLLM_PID" || true
    for i in $(seq 1 30); do
        kill -0 "$VLLM_PID" 2>/dev/null || break
        sleep 2
    done
    # 강제 종료 백업
    kill -KILL "$VLLM_PID" 2>/dev/null || true
fi

# GPU 메모리 정리 대기
sleep 10
echo "GPU 메모리 상태:"
nvidia-smi --query-gpu=memory.used,memory.free --format=csv

# 4) QLoRA 학습 실행
echo "=== QLoRA 학습 시작: $(date) ==="
python3 "$PROJECT_ROOT/scripts/teacher/train_qlora_v5.py"
echo "=== QLoRA 학습 종료: $(date) ==="

# 5) Merge adapter (v3/v4 merge 스크립트 패턴 활용 — 별도 작성 필요)
MERGE_SCRIPT="$PROJECT_ROOT/scripts/teacher/merge_adapter.py"
if [ -f "$MERGE_SCRIPT" ]; then
    echo "Adapter merge 시작: $(date)"
    python3 "$MERGE_SCRIPT"
fi

# 6) vLLM 재시작 (v5 merged)
MERGED_DIR="$PROJECT_ROOT/data/training/qwen3-32b-telecom-merged-v5"
if [ -d "$MERGED_DIR" ]; then
    echo "vLLM v5 재시작..."
    nohup python3 -m vllm.entrypoints.openai.api_server \
        --model "$MERGED_DIR" \
        --port 8001 --host 0.0.0.0 \
        --gpu-memory-utilization 0.70 \
        --max-model-len 8192 \
        --tensor-parallel-size 1 \
        --trust-remote-code --dtype auto \
        > "$LOG_DIR/vllm_v5_$TS.log" 2>&1 &
    disown
    echo "vLLM PID: $!"
    # 60s 대기 — vLLM 모델 로드 시간
    sleep 60
fi

# 7) FastAPI 재시작
nohup python3 -m uvicorn src.qubi.core.api.server:app \
    --host 0.0.0.0 --port 8888 \
    > "$LOG_DIR/fastapi_v5_$TS.log" 2>&1 &
disown
echo "FastAPI PID: $!"

echo "=== 전체 종료: $(date) ==="
echo "다음 단계: python3 scripts/benchmark_v3_vs_v5.py --label v5"
echo "         python3 scripts/benchmark_v3_vs_v5.py --compare"
