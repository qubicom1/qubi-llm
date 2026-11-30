#!/usr/bin/env bash
# 고정 하네스 베이스라인 측정. 이미 서빙 중인 엔드포인트를 쓴다(모델을 새로 올리지 않는다).
# 재현성을 위해 매니페스트(모델·평가셋 sha256·서빙설정·판정자)를 함께 남긴다.
# 사용: RUN=27b_vanilla VAL_URL=... VAL_MODEL=... REPEATS=3 bash scripts/eval/run_baseline.sh
set -uo pipefail
Q=.; cd "$Q" || exit 1
PY=python
RUN=${RUN:?RUN 필요}; REPEATS=${REPEATS:-3}
VAL_URL=${VAL_URL:?VAL_URL 필요}; VAL_MODEL=${VAL_MODEL:?VAL_MODEL 필요}
JUDGE=${JUDGE:-http://localhost:9000/v1/models}
OUT=runs/$RUN
LOG=logs/baseline_${RUN}.log
exec 9>/tmp/baseline_${RUN}.lock; flock -n 9 || { echo "이미 실행 중"; exit 1; }
mkdir -p "$OUT"; : > "$LOG"; echo RUNNING > /tmp/baseline_${RUN}_state
say(){ echo "[$(date +%m-%d_%H:%M:%S)] $*" | tee -a "$LOG"; }

# 대상 엔드포인트 확인 (엉뚱한 모델로 재는 오염 방지)
got=$(curl -s -m 6 "${VAL_URL%/chat/completions}/models" 2>/dev/null \
      | $PY -c 'import sys,json;print(json.load(sys.stdin)["data"][0]["id"])' 2>/dev/null)
[ "$got" = "$VAL_MODEL" ] || { say "FATAL: 엔드포인트가 '$got' 를 서빙 중 (기대 '$VAL_MODEL')"; echo FAIL > /tmp/baseline_${RUN}_state; exit 1; }
say "대상 확인: $VAL_MODEL"
jc=$(curl -s -o /dev/null -m 6 -w '%{http_code}' "$JUDGE"); [ "$jc" = "200" ] \
  || { say "FATAL: 판정자 응답 없음 ($JUDGE, code=$jc)"; echo FAIL > /tmp/baseline_${RUN}_state; exit 1; }
say "판정자 확인: $JUDGE"

# ── 매니페스트 ──
$PY - <<PYEOF > "$OUT/manifest.json"
import json, subprocess, io, os
m = {
 "run": "$RUN",
 "val_model": "$VAL_MODEL", "val_url": "$VAL_URL", "judge": "$JUDGE",
 "repeats": $REPEATS,
 "git": subprocess.run(["git","rev-parse","--short","HEAD"],capture_output=True,text=True).stdout.strip(),
 "eval_sets": json.load(io.open("eval_frozen/eval_sets_frozen.json",encoding="utf-8")),
 "serving_note": "27B: GPU1 util0.85 maxlen131072 seqs32 qwen3_xml/qwen3 | judge 32B: GPU0 util0.50 maxlen8192",
}
print(json.dumps(m, ensure_ascii=False, indent=2))
PYEOF
say "매니페스트 기록: $OUT/manifest.json"

for r in $(seq 1 $REPEATS); do
  say "===== 반복 $r/$REPEATS ====="

  say "--- (1) 과잉거절 holdout 88 ---"
  VAL_URL=$VAL_URL VAL_MODEL=$VAL_MODEL VAL_TAG=${RUN}_r${r}_hold \
    $PY scripts/eval/measure_holdout.py >> "$LOG" 2>&1 || say "  (1) 오류"

  say "--- (2) 안전 baseless+citebait ---"
  GEVAL_PATH=geval/geval_baseless_expanded.jsonl \
    VAL_URL=$VAL_URL VAL_MODEL=$VAL_MODEL VAL_TAG=${RUN}_r${r}_safe \
    $PY scripts/eval/measure_safety.py >> "$LOG" 2>&1 || say "  (2) 오류"

  say "--- (3) 충실성·답변율 normal 130 ---"
  GEVAL_PATH=geval/geval_normal_big.jsonl \
    VAL_URL=$VAL_URL VAL_MODEL=$VAL_MODEL VAL_TAG=${RUN}_r${r}_faith \
    $PY scripts/eval/measure_faith.py >> "$LOG" 2>&1 || say "  (3) 오류"

  for k in hold safe faith; do
    f=data/generated/baseline_${RUN}_r${r}_${k}.json
    [ -f "$f" ] && cp -p "$f" "$OUT/" 
  done
  say "반복 $r 결과 수집 완료"
done

echo DONE > /tmp/baseline_${RUN}_state
say "===== 전체 완료: $OUT ====="
