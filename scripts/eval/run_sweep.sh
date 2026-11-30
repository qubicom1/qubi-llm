#!/usr/bin/env bash
# (1) 검색 임계값 스윕 — 우리 8B BF16 · 원본 8B, 전체(가드 켬), 임계값 0.35/0.40/0.50/0.55/0.60
#               (0.45 는 새 세션 결과 재사용) normal 은 300문항(3번째마다), 나머지 셋은 전부
#            (2) 9B 층별 — 원본 Qwen3.5-9B · 우리 첫 9B 학습판(SFT · 자가대전 DPO) × {순정, 가드X, 전체@0.45}, normal 900
# 모두 문항마다 새 세션. GPU1 만. 모델마다 vLLM 하나(:9012)에 측정 프로세스 여럿이 같이 질문하고,
# 프로세스마다 Milvus Lite DB 파일을 따로 쓴다(원본 + 사본 B~E).
set -uo pipefail
cd "$(dirname "$0")/../.." || exit 1
LOG=logs/sweep9b.log
say(){ echo "[$(date +%m-%d_%H:%M:%S)] $*" | tee -a "$LOG"; }
export HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 HF_HOME=${HF_HOME:-$HOME/.cache/huggingface} CUDA_VISIBLE_DEVICES=1
SP=9012; JP=9014
T=data/training
HUB=${HF_HOME:-$HOME/.cache/huggingface}/hub
BASE8=$HUB/models--Qwen--Qwen3-8B/snapshots/b968826d9c46dd6066d109eabc6255188de91218
BASE9=$HUB/models--Qwen--Qwen3.5-9B/snapshots/c202236235762e1c871ad0ccb60c8ee5ba337b9a
TEACH=$T/qwen3-32b-telecom-merged-v5
DBA=data/milvus_qubi_eval.db
DBS="$DBA data/milvus_qubi_eval_copyB.db data/milvus_qubi_eval_copyC.db data/milvus_qubi_eval_copyD.db data/milvus_qubi_eval_copyE.db"
THRS="0.35 0.40 0.50 0.55 0.60"
SWEEP_MODELS="stu8b_bf16|$T/qwen3-8b-student-merged-allcleanfilt-r32e2-dpo base8b|$BASE8"
NINE_MODELS="base9b|$BASE9 stu9b_sft|$T/qwen3.5-9b-student-merged-9b_allclean_sft stu9b_dpo|$T/qwen3.5-9b-student-merged-9b_selfplay_dpo"
JTAGS=""

free1(){ nvidia-smi --query-gpu=memory.free --format=csv,noheader,nounits -i 1 | tr -d ' '; }
pidport(){ pgrep -f "vllm.entrypoints.openai.api_server" | while read p; do
  c=$(tr "\0" " " </proc/$p/cmdline 2>/dev/null); case "$c" in *"--port $1 "*) echo $p;; esac; done | head -1; }
killport(){
  local A; A=$(pidport "$1")
  if [ -n "$A" ]; then
    local G; G=$(ps -o pgid= -p "$A" | tr -d " ")
    kill -TERM -- "-$G" 2>/dev/null; sleep 8
    curl -s -m2 "http://localhost:$1/health" >/dev/null 2>&1 && kill -KILL -- "-$G" 2>/dev/null
    say "  :$1 내림 (pgid $G)"
  fi
}
health(){ [ "$(curl -s -m3 -o /dev/null -w %{http_code} "http://localhost:$1/health" 2>/dev/null)" = "200" ]; }
wait_health(){ for i in $(seq 1 "$2"); do health "$1" && return 0; sleep 5; done; return 1; }
wait_free(){ for i in $(seq 1 30); do [ "$(free1)" -ge "$1" ] && return 0; say "  GPU1 빈 메모리 $(free1) MiB < $1 — 1분 대기"; sleep 60; done; return 1; }
serve(){  # $1=tag $2=model
  wait_free 46000 || { say "FATAL GPU1 메모리 부족 — 중단"; exit 1; }
  killport $SP
  setsid nohup python -m vllm.entrypoints.openai.api_server \
    --model "$2" --served-model-name "$2" --port $SP --host 0.0.0.0 \
    --gpu-memory-utilization 0.25 --max-model-len 16384 --max-num-seqs 64 --dtype auto --trust-remote-code \
    > logs/sweep9b_serve_$1.log 2>&1 < /dev/null &
  if ! wait_health $SP 180; then say "FATAL 서빙 실패 [$1]"; tail -8 logs/sweep9b_serve_$1.log >> "$LOG"; killport $SP; return 1; fi
  say "  서빙 OK [$1] :$SP (GPU1 빈 메모리 $(free1) MiB)"
}
# job: $1=tag $2=model $3=layer $4=thr(빈칸 가능) $5=norm_every $6=suffix $7=db
job(){
  local GL=logs/sweep9b_$1$6.log
  QUBI_JUDGE_BASE=http://localhost:$JP VAL_URL=http://localhost:$SP/v1/chat/completions VAL_MODEL="$2" \
    VAL_TAG=$1 LAYER=$3 THR=$4 NORM_EVERY=$5 OUT_SUFFIX=$6 MILVUS_DB=$7 NORMSET=geval/geval_normal_xxl.jsonl \
    python scripts/eval/gen_fresh.py > "$GL" 2>&1
}
collect(){ for f in "$@"; do grep -h "^\[\|^===\|가드 상태\|리랭커 준비\|순정:\|주의" "$f" >> "$LOG"; done; }

: > "$LOG"
say "=== 임계값 스윕 + 9B 층별 시작 (GPU1 only) GPU1 빈 메모리 $(free1) MiB ==="
SZ=$(stat -c %s "$DBA")
for d in $DBS; do
  [ "$d" = "$DBA" ] && continue
  if [ "$(stat -c %s "$d" 2>/dev/null)" != "$SZ" ]; then
    say "  Milvus DB 사본 만드는 중 → $d"; cp "$DBA" "$d.part" && mv "$d.part" "$d" || { say "FATAL DB 사본 실패"; exit 1; }
  fi
done
say "  DB 5벌 준비 완료"

# ---------- (1) 임계값 스윕 ----------
for ent in $SWEEP_MODELS; do
  TAG=${ent%%|*}; M=${ent#*|}
  say "--- 스윕 [$TAG] $M"
  serve "$TAG" "$M" || continue
  set -- $DBS; PIDS=""; LOGS=""
  for th in $THRS; do
    SUF=_t$(echo "$th" | tr -d .); DB=$1; shift
    JTAGS="$JTAGS${JTAGS:+,}${TAG}${SUF}"
    [ -s "data/generated/eval_${TAG}${SUF}.json" ] && { say "  [$th] 이미 있음"; continue; }
    job "$TAG" "$M" full "$th" 3 "$SUF" "$DB" & PIDS="$PIDS $!"; LOGS="$LOGS logs/sweep9b_${TAG}${SUF}.log"
    sleep 75
  done
  say "  측정 프로세스 다 뜸 (GPU1 빈 메모리 $(free1) MiB)"
  RC=0; for p in $PIDS; do wait "$p" || RC=1; done
  [ -n "$LOGS" ] && collect $LOGS
  killport $SP
  if grep -q "리랭크 실패" logs/sweep9b_${TAG}_t*.log; then say "FATAL 리랭크 실패가 기록됨 — 중단"; exit 1; fi
  [ $RC = 0 ] || { say "FATAL 생성 오류 [$TAG] — 중단"; exit 1; }
  sleep 10
done

# ---------- (2) 9B 층별 ----------
for ent in $NINE_MODELS; do
  TAG=${ent%%|*}; M=${ent#*|}
  say "--- 9B [$TAG] $M"
  [ -f "$M/config.json" ] || { say "FATAL 모델 없음"; continue; }
  JTAGS="$JTAGS,${TAG}_freshnoguard,${TAG}_freshfull,${TAG}_plain"
  serve "$TAG" "$M" || continue
  PIDS=""; LOGS=""
  if [ ! -s "data/generated/eval_${TAG}_freshnoguard.json" ]; then
    job "$TAG" "$M" noguard "" 1 _freshnoguard data/milvus_qubi_eval_copyB.db & PIDS="$PIDS $!"
    LOGS="$LOGS logs/sweep9b_${TAG}_freshnoguard.log"; sleep 75; fi
  if [ ! -s "data/generated/eval_${TAG}_freshfull.json" ]; then
    job "$TAG" "$M" full 0.45 1 _freshfull "$DBA" & PIDS="$PIDS $!"
    LOGS="$LOGS logs/sweep9b_${TAG}_freshfull.log"; fi
  RC=0; for p in $PIDS; do wait "$p" || RC=1; done
  [ $RC = 0 ] || { collect $LOGS; say "FATAL 생성 오류 [$TAG] — 중단"; killport $SP; exit 1; }
  if [ ! -s "data/generated/eval_${TAG}_plain.json" ]; then
    job "$TAG" "$M" plain "" 1 _plain "" || { say "  순정 오류 [$TAG]"; }
    LOGS="$LOGS logs/sweep9b_${TAG}_plain.log"; fi
  [ -n "$LOGS" ] && collect $LOGS
  killport $SP
  if grep -q "리랭크 실패" logs/sweep9b_${TAG}_*.log; then say "FATAL 리랭크 실패가 기록됨 — 중단"; exit 1; fi
  sleep 10
done

# ---------- 판정 ----------
JT=""; for t in $(echo "$JTAGS" | tr , " "); do [ -s "data/generated/eval_$t.json" ] && JT="$JT${JT:+,}$t" || say "  판정 건너뜀(파일 없음) $t"; done
JTAGS=$JT
say "=== Teacher 판정 ($JTAGS) ==="
wait_free 74000 || { say "FATAL GPU1 메모리 부족(Teacher) — 중단"; exit 1; }
killport $JP
setsid nohup python -m vllm.entrypoints.openai.api_server \
  --model "$TEACH" --served-model-name "$TEACH" --port $JP --host 0.0.0.0 \
  --gpu-memory-utilization 0.5 --max-model-len 8192 --tensor-parallel-size 1 --dtype auto --trust-remote-code \
  --default-chat-template-kwargs '{"enable_thinking": false}' \
  > logs/sweep9b_serve_teacher.log 2>&1 < /dev/null &
if ! wait_health $JP 240; then say "FATAL Teacher 서빙 실패"; tail -8 logs/sweep9b_serve_teacher.log >> "$LOG"; killport $JP; exit 1; fi
say "  Teacher OK :$JP (GPU1 빈 메모리 $(free1) MiB)"
QUBI_JUDGE_BASE=http://localhost:$JP VAL_URL=none VAL_MODEL=none TAGS=$JTAGS CONC=8 \
  python scripts/eval/judge_teacher.py >> "$LOG" 2>&1 || say "  판정 오류"
killport $JP

{ echo "##### 임계값 스윕"; python scripts/eval/compare_sweep.py stu8b_bf16 base8b
  echo; echo "##### 9B 층별 (원본 9B vs 우리 9B)"; python scripts/eval/compare_layers.py base9b stu9b_sft stu9b_dpo
  echo; echo "##### 우리 8B vs 우리 9B"; python scripts/eval/compare_layers.py stu8b_bf16 stu9b_sft stu9b_dpo
} > logs/sweep9b_compare.txt 2>&1
cat logs/sweep9b_compare.txt >> "$LOG"
say "=== 전체 완료 ==="
echo SWEEP9B_DONE > logs/sweep9b.done
