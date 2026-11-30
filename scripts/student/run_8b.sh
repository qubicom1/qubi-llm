#!/usr/bin/env bash
# 8B 재증류 (rank 32 + epoch 2, 같은 allclean 데이터). GPU0. base Qwen3-8B.
# 4B/8B rank16-epoch1 과 동일 데이터 → "학습 강도" 효과만 비교.
# 출력: data/training/qwen3-8b-student-merged-allcleanfilt-r32e2-dpo
set -uo pipefail
cd "$(dirname "$0")/../.." || exit 1
GPU="${GPU:-0}"
PY=python
T=data/training
TAG=allcleanfilt_8b_r32e2
LOG=logs/redistill_${TAG}.log
ST=/tmp/redistill_${TAG}_state
LOCK=/tmp/redistill_${TAG}.lock

exec 9>"$LOCK"
if ! flock -n 9; then echo "❌ 이미 실행중 (lock $LOCK)"; ps -eo pid,etimes,args | grep "$TAG" | grep -v grep; exit 1; fi

export HF_HOME=${HF_HOME:-$HOME/.cache/huggingface} HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1
export STUDENT_V1_TRAIN_OK=yes
# ★ 강한 학습 설정 (rank 32 / epoch 2) — alpha 는 스크립트가 2×rank=64 로 자동
export STUDENT_LORA_RANK=32 STUDENT_EPOCHS=2
export DPO_LORA_RANK=32 DPO_EPOCHS=2

: > "$LOG"; echo RUNNING > "$ST"
say(){ echo "[$(date +%H:%M:%S)] $*" | tee -a "$LOG"; }

SNAP=$(ls -d "$HF_HOME"/hub/models--Qwen--Qwen3-8B/snapshots/*/ 2>/dev/null | head -1)
[ -n "$SNAP" ] && [ "$(ls "$SNAP"*.safetensors 2>/dev/null | wc -l)" -ge 1 ] || { say "FATAL: Qwen3-8B 가중치 없음"; echo FAIL > "$ST"; exit 1; }

say "=== 8B 재증류 (rank32/epoch2) 시작 (GPU$GPU) ==="
say "설정: LoRA rank=32 alpha=64 / SFT epoch=2 / DPO epoch=2 / 데이터 동일(allclean)"
say "SFT $(wc -l < $T/allclean_sft_train.jsonl)줄 / DPO $(wc -l < $T/allclean_dpo_train.jsonl)줄"

# ── [1] SFT ──
say "=== [1/4] SFT → qlora_output_student_${TAG} (GPU$GPU) ==="
STUDENT_DATASET=$TAG STUDENT_BASE_MODEL=Qwen/Qwen3-8B \
  STUDENT_TRAIN_PATH=$T/allclean_sft_train.jsonl STUDENT_EVAL_PATH=$T/allclean_sft_eval.jsonl \
  CUDA_VISIBLE_DEVICES=$GPU $PY -u scripts/student/train_sft.py >> "$LOG" 2>&1
[ -d "$T/qlora_output_student_${TAG}/final" ] || { say "FATAL: SFT adapter 없음"; echo FAIL > "$ST"; exit 1; }
echo SFT_DONE > "$ST"

# ── [2] Merge SFT (CPU) ──
say "=== [2/4] Merge SFT → qwen3-8b-student-merged-${TAG}sft (CPU) ==="
STUDENT_BASE_MODEL=Qwen/Qwen3-8B STUDENT_ADAPTER_PATH=$T/qlora_output_student_${TAG}/final \
  STUDENT_MERGED_PATH=$T/qwen3-8b-student-merged-${TAG}sft \
  CUDA_VISIBLE_DEVICES="" $PY -u scripts/student/merge_adapter.py >> "$LOG" 2>&1
[ -f "$T/qwen3-8b-student-merged-${TAG}sft/config.json" ] || { say "FATAL: SFT merge 실패"; echo FAIL > "$ST"; exit 1; }
echo SFT_MERGED > "$ST"

# ── [3] DPO ──
say "=== [3/4] DPO (base=8b-r32e2-sft, rank32/epoch2) GPU$GPU ==="
DPO_BASE=$T/qwen3-8b-student-merged-${TAG}sft DPO_OUTPUT_DIR=$T/qlora_dpo_student_${TAG} \
  DPO_TRAIN_PATH=$T/allclean_dpo_train.jsonl DPO_EVAL_PATH=$T/allclean_dpo_eval.jsonl \
  CUDA_VISIBLE_DEVICES=$GPU $PY -u scripts/student/train_dpo.py >> "$LOG" 2>&1
[ -d "$T/qlora_dpo_student_${TAG}/final" ] || { say "FATAL: DPO adapter 없음"; echo FAIL > "$ST"; exit 1; }
echo DPO_DONE > "$ST"

# ── [4] Merge DPO (CPU) → FINAL ──
say "=== [4/4] Merge DPO → qwen3-8b-student-merged-allcleanfilt-r32e2-dpo (CPU) ==="
STUDENT_BASE_MODEL=$T/qwen3-8b-student-merged-${TAG}sft STUDENT_ADAPTER_PATH=$T/qlora_dpo_student_${TAG}/final \
  STUDENT_MERGED_PATH=$T/qwen3-8b-student-merged-allcleanfilt-r32e2-dpo \
  CUDA_VISIBLE_DEVICES="" $PY -u scripts/student/merge_adapter.py >> "$LOG" 2>&1
[ -f "$T/qwen3-8b-student-merged-allcleanfilt-r32e2-dpo/config.json" ] || { say "FATAL: DPO merge 실패"; echo FAIL > "$ST"; exit 1; }
say "✅ 완료: qwen3-8b-student-merged-allcleanfilt-r32e2-dpo"
echo DONE > "$ST"
