#!/usr/bin/env bash
# FastAPI 자동 복구 워치독.
# 의도: 5/22~5/26 사이 FastAPI 가 4일간 죽은 채 방치된 사고 재발 방지.
#
# crontab 등록 예 (2분마다):
#   */2 * * * * scripts/ops/api_watchdog.sh
#
# 동작:
#   1. maintenance_window.py 가 실행 중이면 skip (의도된 stop 가능성)
#   2. /api/v1/health(가벼운 liveness) 1회 시도, 타임아웃 30s — 200/503 이면 정상
#   3. 실패 시 "연속 실패" 카운터를 누적. 연속 3회(=cron 3틱)부터 재시작.
#      → 단발성 blip(GC·일시 부하·짧은 락)으로는 재시작하지 않음.
#   4. 재시작 시 8888 점유 좀비 정리 후 readiness 폴링하고 결과 기록.
#
# 정상이면 stdout 무출력 (cron 메일 폭주 방지). 이상 시에만 로그.

set -u
PROJECT_ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
LOG="$PROJECT_ROOT/logs/fastapi_watchdog.log"
HEALTH_URL="http://127.0.0.1:8888/api/v1/health"
RESTART_LOG="/tmp/fastapi_restart.log"
FAIL_STATE="/tmp/fastapi_watchdog_fails"   # 연속 실패 카운터 (cron 틱 간 유지)
MAX_FAILS=3                                # 연속 N회 실패 시에만 재시작
TIMEOUT=30                                 # health 응답 대기 (초)
TS=$(date +"%Y-%m-%d %H:%M:%S")

log() { echo "[$TS] $*" >> "$LOG"; }

# 1) maintenance 가 도는 동안엔 절대 건드리지 않음
if pgrep -fa "scripts/ops/maintenance_window.py" >/dev/null 2>&1; then
    exit 0
fi

# 2) health 단일 시도 (가벼운 liveness, 타임아웃 ${TIMEOUT}s)
code=$(curl -s -o /dev/null -w "%{http_code}" -m "$TIMEOUT" "$HEALTH_URL" 2>/dev/null || echo "000")
# 200=healthy, 503=일부 컴포넌트 unhealthy 이지만 FastAPI 자체 살아있음
if [ "$code" = "200" ] || [ "$code" = "503" ]; then
    # 정상 — 연속 실패 카운터 리셋
    [ -f "$FAIL_STATE" ] && rm -f "$FAIL_STATE"
    exit 0
fi

# 실패 — 연속 실패 카운터 누적. 연속 MAX_FAILS 회 도달 전엔 재시작 보류.
fails=$(cat "$FAIL_STATE" 2>/dev/null || echo 0)
case "$fails" in ''|*[!0-9]*) fails=0 ;; esac
fails=$((fails + 1))
echo "$fails" > "$FAIL_STATE"
if [ "$fails" -lt "$MAX_FAILS" ]; then
    log "UNHEALTHY (code=$code) — 연속 실패 ${fails}/${MAX_FAILS}, 재시작 보류 (다음 틱 대기)"
    exit 0
fi

log "UNHEALTHY (code=$code) — 연속 ${fails}회 실패 → 재시작 시도"
rm -f "$FAIL_STATE"

# 3) 8888 점유 좀비 정리
# ss 는 비-root/제한 환경에서 pid 를 안 보여줄 수 있다. 그 경우 PIDS 가 비어
# 기존 인스턴스를 못 죽이고 새 uvicorn 만 띄워 split-brain(다중 인스턴스가 8888·
# Milvus 락 다툼 → 전부 마비)이 발생한다. pgrep fallback 으로 보강한다.
PIDS=$(ss -tlnp 2>/dev/null | grep ":8888 " | grep -oP "pid=\K\d+" | sort -u)
if [ -z "$PIDS" ]; then
    # uvicorn python pid (bash -c 래퍼 제외) — server:app 인자로 매칭
    PIDS=$(pgrep -f "uvicorn src.qubi.core.api.server:app" 2>/dev/null | while read -r p; do
        c=$(tr '\0' ' ' < "/proc/$p/cmdline" 2>/dev/null)
        case "$c" in *bash*) ;; *"-m uvicorn"*) echo "$p" ;; esac
    done | sort -u)
    [ -n "$PIDS" ] && log "ss 가 pid 미제공 → pgrep fallback: $PIDS"
fi
# uvicorn + 그 milvus 자식까지 정리 (자식이 Milvus 락 쥐면 새 인스턴스 기동 실패)
KILL_PIDS=""
for pid in $PIDS; do
    KILL_PIDS="$KILL_PIDS $pid $(ps --no-headers -o pid --ppid "$pid" 2>/dev/null | tr '\n' ' ')"
done
for pid in $KILL_PIDS; do
    log "kill -TERM $pid"
    kill -TERM "$pid" 2>/dev/null || true
done
sleep 3
for pid in $KILL_PIDS; do
    if kill -0 "$pid" 2>/dev/null; then
        log "kill -KILL $pid"
        kill -KILL "$pid" 2>/dev/null || true
    fi
done

# 4) 재시작
cd "$PROJECT_ROOT" || { log "FATAL: cd $PROJECT_ROOT 실패"; exit 1; }
CUDA_VISIBLE_DEVICES=1 nohup python -m uvicorn src.qubi.core.api.server:app \
    --host 0.0.0.0 --port 8888 \
    >> "$RESTART_LOG" 2>&1 &
NEW_PID=$!
disown
log "재시작 PID=$NEW_PID"

# 5) readiness 폴링 (최대 120초)
for i in $(seq 1 60); do
    sleep 2
    code=$(curl -s -o /dev/null -w "%{http_code}" -m 2 "$HEALTH_URL" 2>/dev/null || echo "000")
    if [ "$code" = "200" ] || [ "$code" = "503" ]; then
        log "READY after $((i*2))s (code=$code) PID=$NEW_PID"
        exit 0
    fi
done

log "FAIL — readiness 안 됨 (마지막 code=$code, PID=$NEW_PID)"
exit 1
