#!/usr/bin/env bash
# Qwen3-32B Telecom Fine-tuned vLLM Serving Script
# GPU: NVIDIA RTX PRO 6000 Blackwell 96GB x1
# Port: 9000
# Thinking mode: disabled (Qwen3 outputs answers directly without <think> tags)

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
PROJECT_DIR="$(dirname "$(dirname "$SCRIPT_DIR")")"

# Priority: v5 (verified +11.92 avg vs v3) → v4 (rollback target)
# → v2 → v1 → base.  (v3 는 검증 후 삭제 — v5 가 전 카테고리 우위)
if [ -d "${PROJECT_DIR}/data/training/qwen3-32b-telecom-merged-v5" ]; then
    MODEL="${PROJECT_DIR}/data/training/qwen3-32b-telecom-merged-v5"
elif [ -d "${PROJECT_DIR}/data/training/qwen3-32b-telecom-merged-v4" ]; then
    MODEL="${PROJECT_DIR}/data/training/qwen3-32b-telecom-merged-v4"
elif [ -d "${PROJECT_DIR}/data/training/qwen3-32b-telecom-merged-v2" ]; then
    MODEL="${PROJECT_DIR}/data/training/qwen3-32b-telecom-merged-v2"
elif [ -d "${PROJECT_DIR}/data/training/qwen3-32b-telecom-merged" ]; then
    MODEL="${PROJECT_DIR}/data/training/qwen3-32b-telecom-merged"
else
    MODEL="Qwen/Qwen3-32B"
fi

PORT=9000
GPU_MEMORY_UTILIZATION=0.70
MAX_MODEL_LEN=8192

echo "=== Qwen3-32B Telecom vLLM Server ==="
echo "Model: ${MODEL}"
echo "Port: ${PORT}"
echo "GPU Memory Utilization: ${GPU_MEMORY_UTILIZATION}"
echo "Max Model Length: ${MAX_MODEL_LEN}"
echo "Thinking Mode: DISABLED"
echo "======================================="

python3 -m vllm.entrypoints.openai.api_server \
    --model "${MODEL}" \
    --port "${PORT}" \
    --host 0.0.0.0 \
    --gpu-memory-utilization "${GPU_MEMORY_UTILIZATION}" \
    --max-model-len "${MAX_MODEL_LEN}" \
    --tensor-parallel-size 1 \
    --trust-remote-code \
    --dtype auto \
    --default-chat-template-kwargs '{"enable_thinking": false}'
