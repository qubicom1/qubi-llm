#!/usr/bin/env bash
# 8888 정지 → milvus_qubi.db 일관 스냅샷(milvus_qubi_eval.db) → 8888 즉시 재기동.
# 풀스택 probe 용. setsid 로 실행해 SSH 끊겨도 끝까지 진행. 단계별 /tmp/snapshot_state 기록.
cd "$(dirname "$0")/../.." || exit 1
LOG=logs/snapshot_eval.log
SRC=data/milvus_qubi.db
DST=data/milvus_qubi_eval.db
say(){ echo "[$(date +%H:%M:%S)] $*" >> "$LOG"; }
say "=== snapshot 시작 ==="
echo START > /tmp/snapshot_state

# 1) graceful stop (KILL-9 금지 — milvus flush 보장 → 일관 복사)
pkill -TERM -f "uvicorn src.qubi.core.api.server:app"
say "8888 TERM 보냄, 종료 대기(<=120s)"
gone=0
for i in $(seq 1 60); do
  if ! pgrep -f "uvicorn src.qubi.core.api.server:app" >/dev/null 2>&1; then gone=1; break; fi
  sleep 2
done
if [ "$gone" != "1" ]; then
  say "FATAL: 8888 120s 내 미종료 — 스냅샷 중단(일관성 위험), 8888 그대로 둠"
  echo ABORT_NOSTOP > /tmp/snapshot_state
  exit 1
fi
say "8888 종료 확인 (db 닫힘)"
sleep 2

# 2) 일관 복사
say "복사 시작 $SRC -> $DST"
cp -f "$SRC" "$DST"
ss1=$(stat -c %s "$SRC" 2>/dev/null); ss2=$(stat -c %s "$DST" 2>/dev/null)
say "복사 완료 src=$ss1 dst=$ss2"
if [ "$ss1" != "$ss2" ]; then say "WARN: 크기 불일치 src=$ss1 dst=$ss2"; fi
echo COPY_DONE > /tmp/snapshot_state

# 3) 8888 즉시 재기동 (원본 db, 백그라운드)
CUDA_VISIBLE_DEVICES=1 setsid nohup python -m uvicorn src.qubi.core.api.server:app \
  --host 0.0.0.0 --port 8888 >> logs/cloud_api.log 2>&1 < /dev/null &
disown 2>/dev/null
say "8888 재기동 launch (부팅중)"
echo RELAUNCHED > /tmp/snapshot_state
say "=== snapshot 끝 ==="
