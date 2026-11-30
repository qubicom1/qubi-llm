#!/usr/bin/env bash
# 9B 재학습 본 사슬 (GPU1 만, GPU0 안 씀):
#  A 채점관 Qwen3.8-27B(생각 켬) :9015 → 학습 재료 판정(시간 제한 LABEL_SECS) + 원본 9B 새 프롬프트 결과 채점
#  B 쌍 만들기 → 27B 내림 → DPO(원본 Qwen3.5-9B 바탕, 운영 형식·enable_thinking=False) → 병합
#  C 새 모델 :9012 → 4축 측정(가드 켬·끔, normal 300)
#  D 27B 다시 → 새 모델 채점 → 비교표 → 27B 내림
set -uo pipefail
cd "$(dirname "$0")/../.." || exit 1
LOG=logs/pf_dpo_chain.log; : > "$LOG"; ST=logs/pf_dpo_chain.state
say(){ echo "[$(date +%m-%d_%H:%M:%S)] $*" | tee -a "$LOG"; }
fail(){ say "FATAL $*"; echo "FAIL $*" > $ST; exit 1; }
export HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 HF_HOME=${HF_HOME:-$HOME/.cache/huggingface} CUDA_VISIBLE_DEVICES=1
Q38=Qwen/Qwen3.8-27B
B9=Qwen/Qwen3.5-9B
T=data/training; TAG=9b_pf_dpo; MERGED=$T/qwen3.5-9b-student-merged-$TAG
JP=9015; SP=9012; LABEL_SECS=${LABEL_SECS:-6600}
JURL=http://localhost:$JP/v1/chat/completions
echo "RUNNING A" > $ST
health(){ [ "$(curl -s -m3 -o /dev/null -w %{http_code} localhost:$1/health)" = 200 ]; }
used1(){ nvidia-smi --query-gpu=memory.used --format=csv,noheader -i 1; }
free1(){ nvidia-smi --query-gpu=memory.free --format=csv,noheader,nounits -i 1 | tr -d ' '; }
serve(){ # port tag model util maxseqs
  setsid nohup python -m vllm.entrypoints.openai.api_server --model "$3" --served-model-name "$3" --port $1 --host 0.0.0.0 \
    --gpu-memory-utilization $4 --max-model-len 16384 --max-num-seqs $5 --dtype auto --trust-remote-code \
    > logs/pf_dpo_serve_$2.log 2>&1 < /dev/null &
  local P=$!; echo $P > logs/pf_dpo_serve_$1.pid
  for i in $(seq 1 120); do health $1 && { say "  서빙 OK [$2] :$1 (GPU1 사용 $(used1))"; return 0; }; kill -0 $P 2>/dev/null || break; sleep 10; done
  tail -5 logs/pf_dpo_serve_$2.log >> "$LOG"; return 1
}
down(){ local P; P=$(cat logs/pf_dpo_serve_$1.pid 2>/dev/null)
  if [ -n "$P" ] && tr "\0" " " < /proc/$P/cmdline 2>/dev/null | grep -q -- "--port $1 "; then
    local G; G=$(ps -o pgid= -p $P | tr -d ' '); kill -TERM -- "-$G" 2>/dev/null; sleep 15; kill -0 $P 2>/dev/null && kill -KILL -- "-$G" 2>/dev/null
    say "  :$1 내림 (pid $P)"; sleep 5
  fi; }
wait_free(){ for i in $(seq 1 30); do [ "$(free1)" -ge "$1" ] && return 0; say "  GPU1 빈 메모리 $(free1) MiB < $1 — 1분 대기"; sleep 60; done; return 1; }

# ---------- A ----------
say "=== A 채점 (27B 생각 켬) — 학습 재료 ${LABEL_SECS}s 제한 + 원본 9B 새 프롬프트 결과 ==="
wait_free 90000 || fail "GPU1 메모리 부족(27B)"
serve $JP q38 "$Q38" 0.60 128 || fail "27B 서빙 실패"
JUDGE_URL=$JURL JUDGE_MODEL=$Q38 VARIANT=think CONC=40 MAX_OWN=2 timeout $LABEL_SECS \
  python scripts/prodfmt/judge_samples.py > logs/pf_dpo_judge.log 2>&1 & LP=$!
JUDGE_URL=$JURL JUDGE_MODEL=$Q38 VARIANT=think CONC=24 NORM_EVERY=3 TAGS=base9b_np_freshfull,base9b_np_freshnoguard \
  python scripts/eval/judge_4axis.py > logs/pf_dpo_nj_base.log 2>&1 & EP=$!
wait $EP; say "  원본 9B 채점: $(grep -h '^\[' logs/pf_dpo_nj_base.log | tr '\n' ' ')"
wait $LP; say "  학습 재료 판정 $(wc -l < data/prodfmt/judged.jsonl) 문항 (시간 제한 종료 포함)"
echo "RUNNING B" > $ST
python scripts/prodfmt/build_dpo_pairs.py data/prodfmt/judged.jsonl $T/pf_dpo_dpo >> "$LOG" 2>&1
NP=$(wc -l < $T/pf_dpo_dpo_train.jsonl 2>/dev/null || echo 0)
down $JP
[ "$NP" -ge 200 ] || fail "DPO 쌍 부족 ($NP)"

# ---------- B ----------
say "=== B DPO 학습 (train $NP쌍) ==="
wait_free 60000 || fail "GPU1 메모리 부족(DPO)"
# qwen35_env.sh(triton 3.7.1 PYTHONPATH 등)는 학습 프로세스에만 — 서브셸에 가둬 뒤의 vLLM·서비스 기동에 새지 않게
( . scripts/student/qwen35_env.sh
  STUDENT_V1_TRAIN_OK=yes DPO_LORA_RANK=32 DPO_EPOCHS=2 DPO_BETA=0.2 DPO_LR=5e-6 DPO_EVAL_STEPS=50 DPO_SAVE_STEPS=50 \
  DPO_RESUME=auto DPO_MAX_LENGTH=6144 DPO_BASE=$B9 DPO_OUTPUT_DIR=$T/qlora_dpo_student_$TAG \
  DPO_TRAIN_PATH=$T/pf_dpo_dpo_train.jsonl DPO_EVAL_PATH=$T/pf_dpo_dpo_eval.jsonl CUDA_VISIBLE_DEVICES=1 \
    python -u scripts/prodfmt/train_dpo.py > logs/pf_dpo_dpo.log 2>&1 )
[ -d $T/qlora_dpo_student_$TAG/final ] || fail "DPO 산출물 없음 (logs/pf_dpo_dpo.log)"
say "  DPO 완료"
STUDENT_BASE_MODEL=$B9 STUDENT_ADAPTER_PATH=$T/qlora_dpo_student_$TAG/final STUDENT_MERGED_PATH=$MERGED \
  CUDA_VISIBLE_DEVICES="" python -u scripts/student/merge_adapter.py > logs/pf_dpo_merge.log 2>&1
[ -f $MERGED/config.json ] || fail "병합 실패"
[ -f $MERGED/preprocessor_config.json ] || cp $B9/preprocessor_config.json $MERGED/ 2>/dev/null
say "  병합 완료 $MERGED"

# ---------- C ----------
echo "RUNNING C" > $ST
say "=== C 새 모델 4축 측정 (normal 300) ==="
serve $SP stu9b_pf "$MERGED" 0.25 64 || fail "새 모델 서빙 실패"
PIDS=()
for ent in "full|_np_freshfull|data/milvus_qubi_eval.db" "noguard|_np_freshnoguard|data/milvus_qubi_eval_copyB.db"; do
  IFS="|" read -r L SUF DB <<< "$ent"
  QUBI_JUDGE_BASE=http://localhost:9014 VAL_URL=http://localhost:$SP/v1/chat/completions VAL_MODEL=$MERGED \
  VAL_TAG=stu9b_pf LAYER=$L NORM_EVERY=3 OUT_SUFFIX=$SUF MILVUS_DB=$DB NORMSET=geval/geval_normal_xxl.jsonl \
    python scripts/eval/gen_fresh.py > logs/pf_dpo_stu9b_pf$SUF.log 2>&1 &
  PIDS+=($!)
done
for p in "${PIDS[@]}"; do wait "$p"; done
grep -h "^\[stu9b_pf" logs/pf_dpo_stu9b_pf_np_fresh*.log >> "$LOG"
down $SP
[ -s data/generated/eval_stu9b_pf_np_freshfull.json ] && [ -s data/generated/eval_stu9b_pf_np_freshnoguard.json ] || fail "새 모델 측정 실패"

# ---------- D ----------
echo "RUNNING D" > $ST
say "=== D 새 모델 채점 + 비교 ==="
wait_free 90000 || fail "GPU1 메모리 부족(27B 재기동)"
serve $JP q38 "$Q38" 0.60 128 || fail "27B 재서빙 실패"
JUDGE_URL=$JURL JUDGE_MODEL=$Q38 VARIANT=think CONC=48 NORM_EVERY=3 TAGS=stu9b_pf_np_freshfull,stu9b_pf_np_freshnoguard \
  python scripts/eval/judge_4axis.py > logs/pf_dpo_nj_new.log 2>&1
down $JP
MODE=compare TAGS=base9b_np_freshnoguard,stu9b_pf_np_freshnoguard,base9b_np_freshfull,stu9b_pf_np_freshfull \
PAIRS=base9b_np_freshnoguard:stu9b_pf_np_freshnoguard,base9b_np_freshfull:stu9b_pf_np_freshfull \
  python scripts/eval/judge_4axis.py > logs/pf_dpo_compare.txt 2>&1
cat logs/pf_dpo_compare.txt >> "$LOG"

echo DONE > $ST; say "=== 사슬 끝 ==="
