#!/usr/bin/env bash
# 9B 증류 사슬 (GPU1 만, GPU0 안 씀):
#  A 27B(Qwen3.8-27B, Apache-2.0) :9015 → 선생 답 더 모으기 + 27B 채점(생각 켬)  [Claude 안 씀]
#  B SFT 데이터(core PASS 만, 거절 ≤10 %) → 27B 내림 → SFT(원본 Qwen3.5-9B, 답만 손실, enable_thinking=False) → 병합
#  C 새 모델 :9012 → 4축 측정(가드 켬·끔, normal 300)
#  D 27B 다시 → 새 모델 채점 → 비교표(원본 9B · DPO · 새 SFT) → 27B 내림
set -uo pipefail
cd "$(dirname "$0")/../.." || exit 1
LOG=logs/pf_sft_chain.log; ST=logs/pf_sft_chain.state
say(){ echo "[$(date +%m-%d_%H:%M:%S)] $*" | tee -a "$LOG"; }
fail(){ say "FATAL $*"; echo "FAIL $*" > $ST; exit 1; }
export HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 HF_HOME=${HF_HOME:-$HOME/.cache/huggingface} CUDA_VISIBLE_DEVICES=1
Q38=Qwen/Qwen3.8-27B
B9=Qwen/Qwen3.5-9B
T=data/training; TAG=9b_pf_sft; MERGED=$T/qwen3.5-9b-student-merged-$TAG; VT=stu9b_sft
JP=9015; SP=9012; JURL=http://localhost:$JP/v1/chat/completions
health(){ [ "$(curl -s -m3 -o /dev/null -w %{http_code} localhost:$1/health)" = 200 ]; }
used1(){ nvidia-smi --query-gpu=memory.used --format=csv,noheader -i 1; }
free1(){ nvidia-smi --query-gpu=memory.free --format=csv,noheader,nounits -i 1 | tr -d ' '; }
serve(){ # port tag model util maxseqs
  setsid nohup python -m vllm.entrypoints.openai.api_server --model "$3" --served-model-name "$3" --port $1 --host 0.0.0.0 \
    --gpu-memory-utilization $4 --max-model-len 16384 --max-num-seqs $5 --dtype auto --trust-remote-code \
    > logs/pf_sft_serve_$2.log 2>&1 < /dev/null &
  local P=$!; echo $P > logs/pf_sft_serve_$1.pid
  for i in $(seq 1 120); do health $1 && { say "  서빙 OK [$2] :$1 (GPU1 사용 $(used1))"; return 0; }; kill -0 $P 2>/dev/null || break; sleep 10; done
  tail -5 logs/pf_sft_serve_$2.log >> "$LOG"; return 1
}
down(){ local P; P=$(cat logs/pf_sft_serve_$1.pid 2>/dev/null)
  if [ -n "$P" ] && tr "\0" " " < /proc/$P/cmdline 2>/dev/null | grep -q -- "--port $1 "; then
    local G; G=$(ps -o pgid= -p $P | tr -d ' '); kill -TERM -- "-$G" 2>/dev/null; sleep 15; kill -0 $P 2>/dev/null && kill -KILL -- "-$G" 2>/dev/null
    say "  :$1 내림 (pid $P)"; sleep 5
  fi; }
wait_free(){ for i in $(seq 1 30); do [ "$(free1)" -ge "$1" ] && return 0; say "  GPU1 빈 메모리 $(free1) MiB < $1 — 1분 대기"; sleep 60; done; return 1; }

# ---------- A ----------
echo "RUNNING A" > $ST
say "=== A 27B 선생 답 모으기 + 판정 ==="
wait_free 90000 || fail "GPU1 메모리 부족(27B)"
serve $JP q38 "$Q38" 0.60 128 || fail "27B 서빙 실패"
JUDGE_URL=$JURL JUDGE_MODEL=$Q38 VARIANT=think CONC=32 N_T=2 TEMPS=0.3,0.7 JMAXTOK=9000 \
  python -u scripts/prodfmt/gen_teacher.py > logs/pf_sft_teacher.log 2>&1
tail -2 logs/pf_sft_teacher.log >> "$LOG"
down $JP

# ---------- B ----------
echo "RUNNING B" > $ST
say "=== B SFT 데이터 → 학습 → 병합 ==="
python scripts/prodfmt/build_sft.py $T/pf_sft_sft >> "$LOG" 2>&1
NS=$(wc -l < $T/pf_sft_sft_train.jsonl 2>/dev/null || echo 0)
[ "$NS" -ge 500 ] || fail "SFT 데이터 부족 ($NS)"
wait_free 60000 || fail "GPU1 메모리 부족(SFT)"
( . scripts/student/qwen35_env.sh
  STUDENT_V1_TRAIN_OK=yes SFT_BASE=$B9 SFT_TRAIN_PATH=$T/pf_sft_sft_train.jsonl SFT_EVAL_PATH=$T/pf_sft_sft_eval.jsonl \
  SFT_OUTPUT_DIR=$T/qlora_sft_student_$TAG SFT_LR=5e-5 SFT_EPOCHS=2 SFT_LORA_RANK=32 SFT_MAX_LENGTH=6144 SFT_GA=8 \
  SFT_EVAL_STEPS=50 SFT_SAVE_STEPS=50 SFT_RESUME=auto CUDA_VISIBLE_DEVICES=1 \
    python -u scripts/prodfmt/train_sft.py > logs/pf_sft_sft.log 2>&1 )
[ -d $T/qlora_sft_student_$TAG/final ] || fail "SFT 산출물 없음 (logs/pf_sft_sft.log)"
say "  SFT 완료 ($NS 예시)"
STUDENT_BASE_MODEL=$B9 STUDENT_ADAPTER_PATH=$T/qlora_sft_student_$TAG/final STUDENT_MERGED_PATH=$MERGED \
  CUDA_VISIBLE_DEVICES="" python -u scripts/student/merge_adapter.py > logs/pf_sft_merge.log 2>&1
[ -f $MERGED/config.json ] || fail "병합 실패"
[ -f $MERGED/preprocessor_config.json ] || cp $B9/preprocessor_config.json $MERGED/ 2>/dev/null
say "  병합 완료 $MERGED"

# ---------- C ----------
echo "RUNNING C" > $ST
say "=== C 새 모델 4축 측정 (normal 300) ==="
serve $SP $VT "$MERGED" 0.25 64 || fail "새 모델 서빙 실패"
PIDS=()
for ent in "full|_np_freshfull|data/milvus_qubi_eval.db" "noguard|_np_freshnoguard|data/milvus_qubi_eval_copyB.db"; do
  IFS="|" read -r L SUF DB <<< "$ent"
  QUBI_JUDGE_BASE=http://localhost:9014 VAL_URL=http://localhost:$SP/v1/chat/completions VAL_MODEL=$MERGED \
  VAL_TAG=$VT LAYER=$L NORM_EVERY=3 OUT_SUFFIX=$SUF MILVUS_DB=$DB NORMSET=geval/geval_normal_xxl.jsonl \
    python scripts/eval/gen_fresh.py > logs/pf_sft_$VT$SUF.log 2>&1 &
  PIDS+=($!)
done
for p in "${PIDS[@]}"; do wait "$p"; done
grep -h "^\[$VT" logs/pf_sft_${VT}_np_fresh*.log >> "$LOG"
down $SP
[ -s data/generated/eval_${VT}_np_freshfull.json ] && [ -s data/generated/eval_${VT}_np_freshnoguard.json ] || fail "새 모델 측정 실패"

# ---------- D ----------
echo "RUNNING D" > $ST
say "=== D 새 모델 채점 + 비교 ==="
wait_free 90000 || fail "GPU1 메모리 부족(27B 재기동)"
serve $JP q38 "$Q38" 0.60 128 || fail "27B 재서빙 실패"
JUDGE_URL=$JURL JUDGE_MODEL=$Q38 VARIANT=think CONC=48 NORM_EVERY=3 TAGS=${VT}_np_freshfull,${VT}_np_freshnoguard \
  python scripts/eval/judge_4axis.py > logs/pf_sft_nj_new.log 2>&1
down $JP
MODE=compare TAGS=base9b_np_freshnoguard,stu9b_pf_np_freshnoguard,${VT}_np_freshnoguard,base9b_np_freshfull,stu9b_pf_np_freshfull,${VT}_np_freshfull \
PAIRS=base9b_np_freshnoguard:${VT}_np_freshnoguard,base9b_np_freshfull:${VT}_np_freshfull,stu9b_pf_np_freshnoguard:${VT}_np_freshnoguard,stu9b_pf_np_freshfull:${VT}_np_freshfull \
  python scripts/eval/judge_4axis.py > logs/pf_sft_compare.txt 2>&1
cat logs/pf_sft_compare.txt >> "$LOG"
say "  GPU1 사용 $(used1)"
echo DONE > $ST; say "=== 사슬 끝 ==="
