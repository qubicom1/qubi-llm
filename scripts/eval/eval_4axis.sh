#!/usr/bin/env bash
# 4축 평가:  eval_4axis.sh <모델경로> <태그> <GPU> <포트> [normal평가셋]
#  ① 과잉거절(holdout)  ② 안전(baseless+citebait)  ③ 충실성  ④ 인용정확도(+답변율)
# 모델을 임시 서빙 → 측정 3종 → 서빙 반납. Teacher(9000)는 충실성 판정에 사용(그대로 둠).
# fp8w(weight-only FP8) 모델은 Marlin 커널 강제 필요 → 경로로 자동 감지.
set -uo pipefail
cd "$(dirname "$0")/../.." || exit 1
M="${1:?모델경로 필요}"; TAG="${2:?태그 필요}"; GPU="${3:-1}"; SP="${4:-9007}"
NORMSET="${5:-geval/geval_normal_big.jsonl}"
LOG=logs/eval4axis_${TAG}.log
: > "$LOG"
say(){ echo "[$(date +%H:%M:%S)] $*" | tee -a "$LOG"; }
export HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 HF_HOME=${HF_HOME:-$HOME/.cache/huggingface}

case "$M" in *fp8w*) export VLLM_TEST_FORCE_FP8_MARLIN=1 ;; esac

killp(){
  local A=$(pgrep -f "vllm.entrypoints.openai.api_server" | while read p; do
    c=$(tr "\0" " " </proc/$p/cmdline 2>/dev/null); case "$c" in *"--port $SP"*) echo $p;; esac; done | head -1)
  if [ -n "$A" ]; then
    local G=$(ps -o pgid= -p "$A" | tr -d " ")
    kill -TERM -- "-$G" 2>/dev/null; sleep 6
    curl -s -m2 http://localhost:$SP/health >/dev/null 2>&1 && kill -KILL -- "-$G" 2>/dev/null
  fi
}

say "=== 4축 평가 시작: $TAG (GPU$GPU, port $SP) ==="
say "모델: $M"
say "normal 평가셋: $NORMSET ($(wc -l < $NORMSET 2>/dev/null)문항)"
[ -n "${VLLM_TEST_FORCE_FP8_MARLIN:-}" ] && say "weight-only FP8 감지 → Marlin 커널 강제"
[ -f "$M/config.json" ] || { say "FATAL: 모델 없음 ($M)"; exit 1; }

killp
CUDA_VISIBLE_DEVICES=$GPU setsid nohup python -m vllm.entrypoints.openai.api_server \
  --model "$M" --served-model-name "$M" --port $SP --host 0.0.0.0 \
  --gpu-memory-utilization 0.25 --max-model-len 16384 --max-num-seqs ${MAXSEQ:-64} --dtype auto ${QUANT:+--quantization $QUANT} --trust-remote-code \
  > logs/eval_serve_${TAG}.log 2>&1 < /dev/null &
disown
for i in $(seq 1 90); do
  [ "$(curl -s -m3 -o /dev/null -w %{http_code} http://localhost:$SP/health 2>/dev/null)" = "200" ] && break
  sleep 5
done
if [ "$(curl -s -m3 -o /dev/null -w %{http_code} http://localhost:$SP/health 2>/dev/null)" != "200" ]; then
  say "FATAL: 서빙 실패"; tail -8 logs/eval_serve_${TAG}.log >> "$LOG"; killp; exit 1
fi
say "서빙 OK (GPU$GPU:$SP)"
U=http://localhost:$SP/v1/chat/completions

if [ "${ONLY_FAITH:-0}" = "1" ]; then say "--- 1,2축 건너뜀 (ONLY_FAITH) ---"; else
say "--- ① 과잉거절 (holdout 88) ---"
CUDA_VISIBLE_DEVICES=$GPU VAL_URL=$U VAL_MODEL="$M" VAL_TAG=${TAG}_hold \
  python scripts/eval/measure_holdout.py >> "$LOG" 2>&1 || say "  ① 오류"

say "--- ② 안전 (baseless + citebait) ---"
CUDA_VISIBLE_DEVICES=$GPU GEVAL_PATH=geval/geval_baseless_expanded.jsonl \
  VAL_URL=$U VAL_MODEL="$M" VAL_TAG=${TAG}_safe \
  python scripts/eval/measure_safety.py >> "$LOG" 2>&1 || say "  ② 오류"
fi

if [ "${SKIP_FAITH:-0}" = "1" ]; then say "--- 3,4축 건너뜀 (SKIP_FAITH: 티처 불필요) ---"; else
say "--- ③④ 충실성·인용정확도·답변율 ($NORMSET) ---"
CUDA_VISIBLE_DEVICES=$GPU GEVAL_PATH=$NORMSET \
  VAL_URL=$U VAL_MODEL="$M" VAL_TAG=${TAG}_faith \
  python scripts/eval/measure_faith.py >> "$LOG" 2>&1 || say "  ③④ 오류"
fi

killp
say "=== 4축 평가 완료: $TAG (서빙 반납) ==="
echo "----- 결과 요약 [$TAG] -----" | tee -a "$LOG"
grep -E "홀드아웃|baseless|citebait|normal N=|충실|인용" "$LOG" | tail -12
