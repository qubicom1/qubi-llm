#!/usr/bin/env bash
# 재증류: 현재 allclean 데이터로 SFT→merge→DPO→merge. GPU0(기본). base Qwen3-4B.
# 출력: data/training/qwen3-4b-student-merged-allclean-dpo
set -uo pipefail
cd "$(dirname "$0")/../.." || exit 1
GPU="${GPU:-0}"
PY=python
T=data/training
LOG=logs/redistill_allclean.log
ST=/tmp/redistill_allclean_state
: > "$LOG"; echo RUNNING > "$ST"
say(){ echo "[$(date +%H:%M:%S)] $*" | tee -a "$LOG"; }
# 오프라인 모델 로드 (Qwen3-4B 가 HF 캐시에 있어야 함)
export HF_HOME=${HF_HOME:-$HOME/.cache/huggingface} HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1

say "=== 재증류 allclean 시작 (GPU$GPU) ==="
say "SFT $(wc -l < $T/allclean_sft_train.jsonl)줄 / DPO $(wc -l < $T/allclean_dpo_train.jsonl)줄"

# ── [1] SFT (QLoRA) ──
say "=== [1/4] SFT → qlora_output_student_allclean_sft (GPU$GPU) ==="
STUDENT_DATASET=allclean_sft STUDENT_BASE_MODEL=Qwen/Qwen3-4B \
  STUDENT_TRAIN_PATH=$T/allclean_sft_train.jsonl STUDENT_EVAL_PATH=$T/allclean_sft_eval.jsonl \
  CUDA_VISIBLE_DEVICES=$GPU $PY -u scripts/student/train_sft.py >> "$LOG" 2>&1
[ -d "$T/qlora_output_student_allclean_sft/final" ] || { say "FATAL: SFT adapter 없음"; echo FAIL > "$ST"; exit 1; }
echo SFT_DONE > "$ST"

# ── [2] Merge SFT (CPU) ──
say "=== [2/4] Merge SFT → qwen3-4b-student-merged-allclean_sft (CPU) ==="
STUDENT_BASE_MODEL=Qwen/Qwen3-4B STUDENT_ADAPTER_PATH=$T/qlora_output_student_allclean_sft/final \
  STUDENT_MERGED_PATH=$T/qwen3-4b-student-merged-allclean_sft \
  CUDA_VISIBLE_DEVICES="" $PY -u scripts/student/merge_adapter.py >> "$LOG" 2>&1
[ -f "$T/qwen3-4b-student-merged-allclean_sft/config.json" ] || { say "FATAL: SFT merge 실패"; echo FAIL > "$ST"; exit 1; }
echo SFT_MERGED > "$ST"

# ── [3] DPO (QLoRA on merged-SFT) ──
say "=== [3/4] DPO (base=allclean_sft merged) GPU$GPU ==="
DPO_BASE=$T/qwen3-4b-student-merged-allclean_sft DPO_OUTPUT_DIR=$T/qlora_dpo_student_allclean \
  DPO_TRAIN_PATH=$T/allclean_dpo_train.jsonl DPO_EVAL_PATH=$T/allclean_dpo_eval.jsonl \
  CUDA_VISIBLE_DEVICES=$GPU $PY -u scripts/student/train_dpo.py >> "$LOG" 2>&1
[ -d "$T/qlora_dpo_student_allclean/final" ] || { say "FATAL: DPO adapter 없음"; echo FAIL > "$ST"; exit 1; }
echo DPO_DONE > "$ST"

# ── [4] Merge DPO (CPU) → FINAL ──
say "=== [4/4] Merge DPO → qwen3-4b-student-merged-allclean-dpo (CPU) ==="
STUDENT_BASE_MODEL=$T/qwen3-4b-student-merged-allclean_sft STUDENT_ADAPTER_PATH=$T/qlora_dpo_student_allclean/final \
  STUDENT_MERGED_PATH=$T/qwen3-4b-student-merged-allclean-dpo \
  CUDA_VISIBLE_DEVICES="" $PY -u scripts/student/merge_adapter.py >> "$LOG" 2>&1
[ -f "$T/qwen3-4b-student-merged-allclean-dpo/config.json" ] || { say "FATAL: DPO merge 실패"; echo FAIL > "$ST"; exit 1; }
say "✅ 재증류 완료: qwen3-4b-student-merged-allclean-dpo"
echo DONE > "$ST"
