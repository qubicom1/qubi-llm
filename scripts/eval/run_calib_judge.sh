#!/usr/bin/env bash
# 로컬 채점관 고르기: 원본 9B 재측정이 끝나면 9B(:9012)를 내리고
# Qwen3.8-27B(BF16) → 선생 v5(32B BF16) 순서로 :9015 에 올려 Claude 판정 기준선에 댄다. GPU1 만.
set -uo pipefail
cd "$(dirname "$0")/../.." || exit 1
LOG=logs/pf_dpo_calib.log; : > "$LOG"
say(){ echo "[$(date +%m-%d_%H:%M:%S)] $*" | tee -a "$LOG"; }
export HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 HF_HOME=${HF_HOME:-$HOME/.cache/huggingface} CUDA_VISIBLE_DEVICES=1
Q38=Qwen/Qwen3.8-27B
V5=data/training/qwen3-32b-telecom-merged-v5
JP=9015
echo RUNNING > logs/pf_dpo_calib.state
say "원본 9B 재측정 끝나기 기다림"
for i in $(seq 1 240); do s=$(cat logs/pf_dpo_base9b_np.state 2>/dev/null); [ "$s" = DONE ] || [ "$s" = FAIL ] && break; sleep 30; done
say "재측정 상태: $(cat logs/pf_dpo_base9b_np.state)"
P=$(cat logs/pf_dpo_serve_9012.pid 2>/dev/null)
if [ -n "$P" ] && tr "\0" " " < /proc/$P/cmdline 2>/dev/null | grep -q -- "--port 9012"; then
  kill -TERM -- "-$(ps -o pgid= -p $P | tr -d ' ')" 2>/dev/null; sleep 15; kill -0 $P 2>/dev/null && kill -KILL $P
  say "9B :9012 내림 (pid $P)"
fi
serve(){ # $1 tag $2 model $3 util
  setsid nohup python -m vllm.entrypoints.openai.api_server --model "$2" --served-model-name "$2" --port $JP --host 0.0.0.0 \
    --gpu-memory-utilization $3 --max-model-len 16384 --max-num-seqs 48 --dtype auto --trust-remote-code \
    > logs/pf_dpo_serve_$1.log 2>&1 < /dev/null & echo $! > logs/pf_dpo_serve_$JP.pid
  for i in $(seq 1 90); do [ "$(curl -s -m2 -o /dev/null -w %{http_code} localhost:$JP/health)" = 200 ] && { say "  서빙 OK [$1] (GPU1 사용 $(nvidia-smi --query-gpu=memory.used --format=csv,noheader -i 1))"; return 0; }; sleep 10; done
  say "FATAL 서빙 실패 [$1]"; tail -5 logs/pf_dpo_serve_$1.log >> "$LOG"; return 1
}
down(){ P=$(cat logs/pf_dpo_serve_$JP.pid); kill -TERM -- "-$(ps -o pgid= -p $P | tr -d ' ')" 2>/dev/null; sleep 15; kill -0 $P 2>/dev/null && kill -KILL $P; say "  :$JP 내림"; }
cal(){ JUDGE_URL=http://localhost:$JP/v1/chat/completions JUDGE_MODEL="$1" VARIANT=$2 N_Q=100 CONC=24 \
  python scripts/common/calib_judge.py 2>&1 | grep -v -iE "warn" | tee -a "$LOG"; }
free=$(nvidia-smi --query-gpu=memory.free --format=csv,noheader,nounits -i 1); say "GPU1 빈 메모리 ${free} MiB"
if serve q38 "$Q38" 0.60; then cal "$Q38" terse; cal "$Q38" think; down; fi
if serve v5 "$V5" 0.62; then cal "$V5" terse; cal "$V5" think; down; fi
echo DONE > logs/pf_dpo_calib.state; say "=== 채점관 비교 끝 ==="
