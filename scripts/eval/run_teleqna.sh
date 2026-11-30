#!/usr/bin/env bash
# TeleQnA 벤치 실행: 모델 서빙 → closed-book(전체) → RAG(층화표본) → 서빙 반납.
# 사용:  run_teleqna.sh <모델경로> <태그> <GPU> <포트>
# env:  CLOSED_N(0=전체)  RAG_STRAT(RAG 층화표본 크기, 0=건너뜀)
set -uo pipefail
cd "$(dirname "$0")/../.." || exit 1
M="${1:?모델경로}"; TAG="${2:?태그}"; GPU="${3:-0}"; SP="${4:-9010}"
CLOSED_N="${CLOSED_N:-0}"; RAG_STRAT="${RAG_STRAT:-2000}"
LOG=logs/teleqna_${TAG}.log; : > "$LOG"
say(){ echo "[$(date +%H:%M:%S)] $*" | tee -a "$LOG"; }
export HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 HF_HOME=${HF_HOME:-$HOME/.cache/huggingface}
case "$M" in *fp8w*) export VLLM_TEST_FORCE_FP8_MARLIN=1 ;; esac

killp(){
  local A=$(pgrep -f "vllm.entrypoints.openai.api_server" | while read p; do
    c=$(tr "\0" " " </proc/$p/cmdline 2>/dev/null); case "$c" in *"--port $SP"*) echo $p;; esac; done | head -1)
  if [ -n "$A" ]; then local G=$(ps -o pgid= -p "$A" | tr -d " ")
    kill -TERM -- "-$G" 2>/dev/null; sleep 6
    curl -s -m2 http://localhost:$SP/health >/dev/null 2>&1 && kill -KILL -- "-$G" 2>/dev/null; fi
}

say "=== TeleQnA 벤치: $TAG (GPU$GPU:$SP) 모델=$M ==="
[ -f "$M/config.json" ] || { say "FATAL 모델없음"; exit 1; }
[ -n "${VLLM_TEST_FORCE_FP8_MARLIN:-}" ] && say "fp8w 감지 → Marlin 강제"
killp
CUDA_VISIBLE_DEVICES=$GPU setsid nohup python -m vllm.entrypoints.openai.api_server \
  --model "$M" --served-model-name "$M" --port $SP --host 0.0.0.0 \
  --gpu-memory-utilization 0.25 --max-model-len 16384 --dtype auto --trust-remote-code \
  > logs/teleqna_serve_${TAG}.log 2>&1 < /dev/null &
disown
for i in $(seq 1 90); do
  [ "$(curl -s -m3 -o /dev/null -w %{http_code} http://localhost:$SP/health 2>/dev/null)" = "200" ] && break; sleep 5; done
if [ "$(curl -s -m3 -o /dev/null -w %{http_code} http://localhost:$SP/health 2>/dev/null)" != "200" ]; then
  say "FATAL 서빙실패"; tail -10 logs/teleqna_serve_${TAG}.log >> "$LOG"; killp; exit 1; fi
say "서빙 OK"
U=http://localhost:$SP/v1/chat/completions

say "--- ① closed-book (N=${CLOSED_N:-전체}) ---"
CUDA_VISIBLE_DEVICES=$GPU BENCH_URL=$U BENCH_MODEL="$M" BENCH_MODE=closed BENCH_TAG=${TAG}_closed \
  BENCH_N=$CLOSED_N BENCH_CONC=32 \
  python scripts/eval/bench_teleqna.py >> "$LOG" 2>&1 || say "  closed 오류"

if [ "$RAG_STRAT" -gt 0 ]; then
  say "--- ② RAG open-book (층화표본 ${RAG_STRAT}) ---"
  CUDA_VISIBLE_DEVICES=$GPU BENCH_URL=$U BENCH_MODEL="$M" BENCH_MODE=rag BENCH_TAG=${TAG}_rag \
    BENCH_STRAT=$RAG_STRAT BENCH_TOPK=5 BENCH_CONC=24 BENCH_RAGCONC=3 \
    python scripts/eval/bench_teleqna.py >> "$LOG" 2>&1 || say "  rag 오류"
fi

say "=== 완료: 서빙 반납 ==="
killp
echo "TELEQNA_DONE_${TAG}" >> "$LOG"
