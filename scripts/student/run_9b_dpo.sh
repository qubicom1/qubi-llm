#!/usr/bin/env bash
# on-policy DPO (계열). v11 설정 계승: rank32 / epoch2 / beta 0.2.
# beta 0.2 인 이유: v9 에서 rewards/chosen 이 epoch 0.5 부터 음수로 돌아섰다(+0.11 → -1.28).
#   참조모델에서 멀어지는 걸 억제해 부수 손상을 줄인다.
# ⚠ vLLM 종료는 반드시 --port 로 특정한다. `pgrep -f "vllm serve" | head -1` 금지.
# 사용: SFT=<병합SFT> TAG=<태그> PAIRS=<접두사> SIZE=<9b|4b> GPU=1 bash scripts/student/run_9b_dpo.sh
set -uo pipefail
Q=.; cd "$Q" || exit 1
. scripts/student/qwen35_env.sh
PY=python; T=data/training
SFT=${SFT:?SFT 필요}; TAG=${TAG:?TAG 필요}; PAIRS=${PAIRS:?PAIRS 필요}; SIZE=${SIZE:?SIZE 필요}
GPU=${GPU:-1}
LOG=logs/dpo_${TAG}.log; ST=/tmp/dpo_${TAG}_state
exec 9>/tmp/dpo_${TAG}.lock; flock -n 9 || { echo "이미 실행 중"; exit 1; }
: > "$LOG"; echo RUNNING > "$ST"
say(){ echo "[$(date +%m-%d_%H:%M:%S)] $*" | tee -a "$LOG"; }

export HF_HOME=${HF_HOME:-$HOME/.cache/huggingface} HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1
export STUDENT_V1_TRAIN_OK=yes DPO_LORA_RANK=32 DPO_EPOCHS=2 DPO_BETA=0.2
export DPO_EVAL_STEPS=150 DPO_SAVE_STEPS=150 DPO_RESUME=auto

[ -f "$T/${PAIRS}_train.jsonl" ] || { say "FATAL: 쌍 없음 $T/${PAIRS}_train.jsonl"; echo FAIL > "$ST"; exit 1; }
[ -d "$T/$SFT" ] || { say "FATAL: SFT 베이스 없음 $T/$SFT"; echo FAIL > "$ST"; exit 1; }

say "=== DPO [$TAG] (자기샘플 / beta 0.2 / rank32 / epoch2 / GPU$GPU) ==="
say "베이스 $SFT"
say "train $(wc -l < $T/${PAIRS}_train.jsonl)쌍 / eval $(wc -l < $T/${PAIRS}_eval.jsonl)쌍"

say "--- [1/2] DPO ---"
DPO_BASE=$T/$SFT DPO_OUTPUT_DIR=$T/qlora_dpo_student_${TAG} \
  DPO_TRAIN_PATH=$T/${PAIRS}_train.jsonl DPO_EVAL_PATH=$T/${PAIRS}_eval.jsonl \
  CUDA_VISIBLE_DEVICES=$GPU $PY -u scripts/student/train_dpo.py >> "$LOG" 2>&1
[ -d "$T/qlora_dpo_student_${TAG}/final" ] || { say "FATAL: adapter 없음"; echo FAIL > "$ST"; exit 1; }
say "DPO 완료"

say "--- [2/2] Merge (CPU) ---"
STUDENT_BASE_MODEL=$T/$SFT STUDENT_ADAPTER_PATH=$T/qlora_dpo_student_${TAG}/final \
  STUDENT_MERGED_PATH=$T/qwen3.5-${SIZE}-student-merged-${TAG} \
  CUDA_VISIBLE_DEVICES="" $PY -u scripts/student/merge_adapter.py >> "$LOG" 2>&1
[ -f "$T/qwen3.5-${SIZE}-student-merged-${TAG}/preprocessor_config.json" ] \
  || { say "FATAL: 병합 실패"; echo FAIL > "$ST"; exit 1; }
echo DONE > "$ST"; say "=== 완료: $T/qwen3.5-${SIZE}-student-merged-${TAG} ==="
