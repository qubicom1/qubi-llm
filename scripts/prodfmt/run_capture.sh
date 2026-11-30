#!/usr/bin/env bash
# 9B 재학습 1단계: 운영 형식 수집(원본 Qwen3.5-9B :9012 가 떠 있어야 함). 5조각 × DB 사본 A~E, GPU1.
set -uo pipefail
cd "$(dirname "$0")/../.." || exit 1
LOG=logs/pf_dpo_capture.log; : > "$LOG"
say(){ echo "[$(date +%m-%d_%H:%M:%S)] $*" | tee -a "$LOG"; }
export HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 HF_HOME=${HF_HOME:-$HOME/.cache/huggingface} CUDA_VISIBLE_DEVICES=1
B9=Qwen/Qwen3.5-9B
DBS=(data/milvus_qubi_eval.db data/milvus_qubi_eval_copyB.db data/milvus_qubi_eval_copyC.db data/milvus_qubi_eval_copyD.db data/milvus_qubi_eval_copyE.db)
[ "$(curl -s -m3 -o /dev/null -w %{http_code} localhost:9012/health)" = 200 ] || { say "FATAL :9012 안 떠 있음"; echo FAIL > logs/pf_dpo_capture.state; exit 1; }
echo RUNNING > logs/pf_dpo_capture.state
say "=== 수집 시작 5조각 (일반 2400 + 근거없음 1200) ==="
PIDS=()
for s in 0 1 2 3 4; do
  VAL_URL=http://localhost:9012/v1/chat/completions VAL_MODEL=$B9 QUBI_JUDGE_BASE=http://localhost:9014 \
  SHARD=$s NSHARD=5 NORMAL_N=2400 BASELESS_N=1200 CONC=6 MILVUS_DB=${DBS[$s]} \
    python scripts/prodfmt/capture_prod_format.py > logs/pf_dpo_capture_$s.log 2>&1 &
  PIDS+=($!)
done
echo "${PIDS[*]}" > logs/pf_dpo_capture.pids
rc=0; for p in "${PIDS[@]}"; do wait "$p" || rc=1; done
for s in 0 1 2 3 4; do grep -h "^=== 완료\|^=== 수집\|Traceback\|Error" logs/pf_dpo_capture_$s.log | tail -3 >> "$LOG"; done
n=$(cat data/prodfmt/capture_[0-4].jsonl 2>/dev/null | wc -l)
say "=== 수집 끝 rc=$rc 기록 $n 문항 ==="
[ "$rc" = 0 ] && [ "$n" -ge 3500 ] && echo DONE > logs/pf_dpo_capture.state || echo FAIL > logs/pf_dpo_capture.state
