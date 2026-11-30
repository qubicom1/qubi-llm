#!/usr/bin/env bash
# Qwen3.5-9b allclean 재학습 . v6(V4증류) 폐기 후 클린 재실행. DPO 제외 — allclean_dpo 는 chosen 96.9%가 SFT에 중복이라 신호 없음.
set -uo pipefail
Q=.; cd "$Q" || exit 1
. scripts/student/qwen35_env.sh
PY=python; T=data/training
TAG=9b_allclean9b; BASE=Qwen/Qwen3.5-9B; SIZE=9b; EP=2
GPU=${GPU:-1}
LOG=logs/train_${TAG}.log; ST=/tmp/train_${TAG}_state
exec 9>/tmp/train_${TAG}.lock; flock -n 9 || { echo "이미 실행 중"; exit 1; }
: > "$LOG"; echo RUNNING > "$ST"
say(){ echo "[$(date +%m-%d_%H:%M:%S)] $*" | tee -a "$LOG"; }

export HF_HOME=${HF_HOME:-$HOME/.cache/huggingface} HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1
export STUDENT_V1_TRAIN_OK=yes
export STUDENT_LORA_RANK=32 STUDENT_EPOCHS=$EP
export STUDENT_EVAL_STEPS=500 STUDENT_SAVE_STEPS=500 STUDENT_RESUME=auto

say "=== $SIZE SFT (allclean, rank32/epoch$EP, GPU$GPU) ==="
say "SFT $(wc -l < $T/allclean_sft_train.jsonl)건 / eval $(wc -l < $T/allclean_sft_eval.jsonl)건"
nvidia-smi --query-gpu=index,memory.used --format=csv,noheader,nounits | sed 's/^/  GPU /' | tee -a "$LOG"

say "--- [1/2] SFT ---"
STUDENT_DATASET=$TAG STUDENT_BASE_MODEL=$BASE \
  STUDENT_TRAIN_PATH=$T/allclean_sft_train.jsonl STUDENT_EVAL_PATH=$T/allclean_sft_eval.jsonl \
  STUDENT_OUTPUT_DIR=$T/qlora_output_student_${TAG} \
  CUDA_VISIBLE_DEVICES=$GPU $PY -u scripts/student/train_sft.py >> "$LOG" 2>&1
[ -d "$T/qlora_output_student_${TAG}/final" ] || { say "FATAL: SFT adapter 없음"; echo FAIL > "$ST"; exit 1; }
echo SFT_DONE > "$ST"; say "SFT 완료"

say "--- [2/2] Merge (CPU) ---"
STUDENT_BASE_MODEL=$BASE STUDENT_ADAPTER_PATH=$T/qlora_output_student_${TAG}/final \
  STUDENT_MERGED_PATH=$T/qwen3.5-${SIZE}-student-merged-${TAG}sft \
  CUDA_VISIBLE_DEVICES="" $PY -u scripts/student/merge_adapter.py >> "$LOG" 2>&1
[ -f "$T/qwen3.5-${SIZE}-student-merged-${TAG}sft/preprocessor_config.json" ] \
  || { say "FATAL: 병합 실패"; echo FAIL > "$ST"; exit 1; }
echo DONE > "$ST"
say "완료: $T/qwen3.5-${SIZE}-student-merged-${TAG}sft"
