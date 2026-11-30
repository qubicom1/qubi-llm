#!/usr/bin/env bash
# 야간 데이터셋 오케스트레이터 — STOP(arg1, epoch=내일 08:00)까지.
# Phase1: ①(현재 gen_rag) 완료대기 → ②③④ → 조립+검증. Phase2: 검증 일찍 끝나면 8시까지 라운드 누적.
# eval.db 단일프로세스 → 생성기는 순차(동기 호출). setsid 로 실행(세션 끊겨도 유지).
cd "$(dirname "$0")/../.." || exit 1
STOP="$1"; [ -z "$STOP" ] && { echo "STOP epoch 인자 필요"; exit 1; }
PY=python
LOG=logs/dataset_overnight.log
say(){ echo "[$(date +%m-%d_%H:%M:%S)] $*" >> "$LOG"; }
now(){ date +%s; }
: > "$LOG"; echo "RUNNING" > /tmp/dataset_overnight_state
say "=== 야간 오케스트레이터 시작, STOP=$(date -d @$STOP) ==="

# ── Phase 1 (카테고리별 deadline 으로 시간 배분 — ①이 밤을 독점하지 않게) ──
START=$(now)
D1=$((START + 21600))   # ① 최대 6h
D2=$((START + 30600))   # ② 최대 ~2.5h 추가
D3=$((START + 37800))   # ③ 최대 ~2h 추가
say "phase1: ① RAG 생성 (deadline $(date -d @$D1))"
[ "$(now)" -lt "$STOP" ] && RAGGEN_APPEND=1 RAGGEN_TARGET=1500 RAGGEN_C=${RAGGEN_C:-24} RAGGEN_MAXQ=12000 RAGGEN_STOP_TS=$D1 $PY scripts/gen_rag_grounded.py >> "$LOG" 2>&1
say "① 완료 (SFT $(wc -l < data/training/rag_sft_hard.jsonl 2>/dev/null)줄). ② abstention (deadline $(date -d @$D2))"
[ "$(now)" -lt "$STOP" ] && ABS_APPEND=1 ABS_TARGET=700 ABS_C=10 ABS_STOP_TS=$D2 $PY scripts/distill/build_abstention.py >> "$LOG" 2>&1
say "③ summary (deadline $(date -d @$D3))"
[ "$(now)" -lt "$STOP" ] && SUM_APPEND=1 SUM_TARGET=350 SUM_C=10 SUM_STOP_TS=$D3 $PY scripts/distill/build_summarization.py >> "$LOG" 2>&1
say "④ general"
$PY scripts/distill/build_general.py >> "$LOG" 2>&1
say "조립+검증 (phase1)"
$PY scripts/distill/assemble_dataset.py >> "$LOG" 2>&1
$PY scripts/distill/validate_dataset.py >> "$LOG" 2>&1
echo "PHASE1_DONE" > /tmp/dataset_overnight_state
say "phase1 완료: $(tr -d '\n' < data/training/allclean_manifest.json 2>/dev/null | cut -c1-260)"

# ── Phase 2: 시간 남으면 8시까지 누적 ──
r=1
while [ "$(now)" -lt "$((STOP-1800))" ]; do
  say "phase2 round $r 시작"
  [ "$(now)" -lt "$STOP" ] && ABS_APPEND=1 ABS_SEED=$((100+r)) ABS_TARGET=400 ABS_STOP_TS=$STOP $PY scripts/distill/build_abstention.py >> "$LOG" 2>&1
  [ "$(now)" -lt "$STOP" ] && SUM_APPEND=1 SUM_SEED=$((200+r)) SUM_TARGET=250 SUM_STOP_TS=$STOP $PY scripts/distill/build_summarization.py >> "$LOG" 2>&1
  [ "$(now)" -lt "$STOP" ] && RAGGEN_APPEND=1 RAGGEN_C=${RAGGEN_C:-24} RAGGEN_SEED=$((13+r)) RAGGEN_TARGET=300 RAGGEN_MAXQ=15000 RAGGEN_STOP_TS=$STOP $PY scripts/gen_rag_grounded.py >> "$LOG" 2>&1
  $PY scripts/distill/assemble_dataset.py >> "$LOG" 2>&1
  say "round $r 후: $(tr -d '\n' < data/training/allclean_manifest.json 2>/dev/null | cut -c1-260)"
  r=$((r+1))
done
say "phase2 종료(STOP 임박)"

# ── 최종 ──
$PY scripts/distill/assemble_dataset.py >> "$LOG" 2>&1
$PY scripts/distill/validate_dataset.py >> "$LOG" 2>&1
echo "ALL_DONE" > /tmp/dataset_overnight_state
say "=== 야간 완료 $(date) ==="
