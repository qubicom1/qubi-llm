#!/usr/bin/env bash
# on-policy 자기대전 대조쌍 채굴 (allclean SFT 모델용).
# ⚠ v10 판의 `pgrep -f "vllm serve" | head -1` 는 쓰지 않는다 — GPU0 의 VL 72B 를
#   먼저 잡아 죽인 전례가 있다. 반드시 --port 로 대상을 특정한다.
# 사용: MODEL=<병합모델경로> TAG=<태그> SFTREF=<sft참조> GPU=1 PORT=9006 bash scripts/student/run_9b_selfplay.sh
set -uo pipefail
Q=.; cd "$Q" || exit 1
export HF_HOME=${HF_HOME:-$HOME/.cache/huggingface} HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1
T=data/training
MODEL=${MODEL:?MODEL 필요}; TAG=${TAG:?TAG 필요}; SFTREF=${SFTREF:?SFTREF 필요}
GPU=${GPU:-1}; PORT=${PORT:-9006}; CONC=${CONC:-24}
POOL=data/dpo_v10                      # 문항 풀은 v10 것 재사용 (8,529문항)
OUT=data/dpo_${TAG}
export V10_BASE=$Q/$POOL V10_CONC=$CONC
LOG=logs/selfplay_${TAG}.log; ST=/tmp/selfplay_${TAG}_state
exec 9>/tmp/selfplay_${TAG}.lock; flock -n 9 || { echo "이미 실행 중"; exit 1; }
mkdir -p "$OUT"; : > "$LOG"; echo RUNNING > "$ST"
say(){ echo "[$(date +%m-%d_%H:%M:%S)] $*" | tee -a "$LOG"; }

# 이 PORT 를 쓰는 vllm 만 골라 종료 (다른 GPU 의 서버는 절대 건드리지 않는다)
kill_on_port() {
  for p in $(pgrep -f "vllm serve" 2>/dev/null); do
    tr '\0' ' ' < "/proc/$p/cmdline" 2>/dev/null | grep -q -- "--port $PORT" || continue
    pgid=$(ps -o pgid= -p "$p" 2>/dev/null | tr -d ' ')
    [ -n "$pgid" ] && { say "  종료 pid $p (pgid $pgid, port $PORT)"; kill -TERM -- -"$pgid" 2>/dev/null; }
  done
}

say "=== 자기대전 채굴 [$TAG] ==="
say "모델 $MODEL"
say "문항 $(wc -l < $POOL/contexts.jsonl) × 4샘플 / temp 0.8 / GPU$GPU / port $PORT"

kill_on_port; sleep 3
CUDA_VISIBLE_DEVICES=$GPU setsid nohup .venv/bin/vllm serve \
  "$T/$MODEL" --served-model-name student_${TAG} \
  --port $PORT --gpu-memory-utilization 0.45 --max-model-len 16384 --max-num-seqs 64 \
  --trust-remote-code >> logs/selfplay_${TAG}_vllm.log 2>&1 < /dev/null &
disown
for i in $(seq 1 150); do
  code=$(curl -s -o /dev/null -w '%{http_code}' -m 4 http://localhost:$PORT/v1/models)
  if [ "$code" = "200" ]; then
    curl -s -m 4 http://localhost:$PORT/v1/models | grep -q "student_${TAG}" && break
  fi
  sleep 10
done
curl -s -m 4 http://localhost:$PORT/v1/models | grep -q "student_${TAG}" \
  || { say "FAIL: 적재 실패 / 다른 모델이 응답"; echo FAIL > "$ST"; kill_on_port; exit 1; }
say "적재 완료"

say "--- 샘플 생성 ---"
python -u scripts/student/selfplay_sample.py $PORT student_${TAG} $OUT/samples.jsonl 4 0.8 >> "$LOG" 2>&1
rc=$?
kill_on_port; sleep 20
say "  GPU$GPU 여유 $(nvidia-smi -i $GPU --query-gpu=memory.free --format=csv,noheader,nounits) MiB"
[ $rc -eq 0 ] && [ -s "$OUT/samples.jsonl" ] || { say "FAIL: 샘플 생성 실패"; echo FAIL > "$ST"; exit 1; }

say "--- 쌍 구성 ---"
python bench/build_dpo_selfplay.py \
  $POOL/contexts.jsonl $OUT/samples.jsonl $T/${TAG}_dpo >> "$LOG" 2>&1
[ -f "$T/${TAG}_dpo_train.jsonl" ] || { say "FAIL: 쌍 생성 실패"; echo FAIL > "$ST"; exit 1; }

say "--- 건강진단 ---"
python scripts/common/dpo_health_check.py $T/${TAG}_dpo_train.jsonl --sft $T/$SFTREF 2>&1 | tee -a "$LOG"
echo DONE > "$ST"; say "=== 채굴 완료: $T/${TAG}_dpo_train.jsonl ==="
