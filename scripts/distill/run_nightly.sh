#!/usr/bin/env bash
# Distillation 야간 배치 매니저.
#
# 정책: 매일 22:00 시작 → 익일 08:00 자동 중지. 낮 시간(08:00~22:00)에는
# GPU 를 사용자 chat 트래픽 우선 사용. distillation 스크립트 자체가 resumable
# (data/distillation/<category>.jsonl + progress.json) 이라 중단/재개 안전.
#
# 사용법:
#   run_nightly.sh start   # 시작 (중복 실행 방지)
#   run_nightly.sh stop    # graceful SIGTERM, 30s 후 SIGKILL
#   run_nightly.sh status  # 현재 상태 출력
#
# crontab:
#   0 22 * * * scripts/distill/run_nightly.sh start
#   0  8 * * * scripts/distill/run_nightly.sh stop

set -u

PROJECT_ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
PID_FILE="$PROJECT_ROOT/data/distillation/distillation.pid"
LOG_DIR="$PROJECT_ROOT/logs"
PYTHON="python"
WORKERS="${QUBI_DISTILL_WORKERS:-8}"

mkdir -p "$LOG_DIR" "$(dirname "$PID_FILE")"

cmd="${1:-status}"

_pid_alive() {
    local pid="$1"
    [ -n "$pid" ] && kill -0 "$pid" 2>/dev/null
}

_running_pid() {
    if [ -f "$PID_FILE" ]; then
        local pid
        pid="$(cat "$PID_FILE" 2>/dev/null || true)"
        if _pid_alive "$pid"; then
            echo "$pid"
            return
        fi
    fi
    # PID 파일이 없거나 죽었으면 process tree 에서 한 번 더 찾는다 (수동 실행 흔적).
    pgrep -f "gen_distill.py" 2>/dev/null | head -n1 || true
}

case "$cmd" in
    start)
        pid="$(_running_pid)"
        if [ -n "$pid" ]; then
            echo "[$(date -Iseconds)] 이미 실행 중 (pid=$pid) — start 스킵" \
                >> "$LOG_DIR/cron_distillation.log"
            exit 0
        fi
        ts="$(date +%Y%m%d_%H%M%S)"
        log_file="$LOG_DIR/distillation_nightly_${ts}.log"
        echo "[$(date -Iseconds)] start workers=$WORKERS log=$log_file" \
            >> "$LOG_DIR/cron_distillation.log"
        # cwd 로 PROJECT_ROOT 사용. nohup 으로 부모 cron 종료 후에도 유지.
        cd "$PROJECT_ROOT" || exit 1
        nohup "$PYTHON" scripts/distill/gen_distill.py --workers "$WORKERS" \
            >> "$log_file" 2>&1 &
        new_pid=$!
        echo "$new_pid" > "$PID_FILE"
        echo "[$(date -Iseconds)] started pid=$new_pid" \
            >> "$LOG_DIR/cron_distillation.log"
        ;;
    stop)
        pid="$(_running_pid)"
        if [ -z "$pid" ]; then
            echo "[$(date -Iseconds)] 실행 중 아님 — stop 스킵" \
                >> "$LOG_DIR/cron_distillation.log"
            rm -f "$PID_FILE"
            exit 0
        fi
        echo "[$(date -Iseconds)] SIGTERM pid=$pid (graceful)" \
            >> "$LOG_DIR/cron_distillation.log"
        kill -TERM "$pid" 2>/dev/null || true
        # 30s 까지 graceful 종료 대기 (resumable 이라 진행 분 보존).
        for _ in $(seq 1 30); do
            _pid_alive "$pid" || break
            sleep 1
        done
        if _pid_alive "$pid"; then
            echo "[$(date -Iseconds)] SIGTERM 30s 초과 → SIGKILL pid=$pid" \
                >> "$LOG_DIR/cron_distillation.log"
            kill -KILL "$pid" 2>/dev/null || true
            sleep 1
        fi
        rm -f "$PID_FILE"
        echo "[$(date -Iseconds)] stopped" \
            >> "$LOG_DIR/cron_distillation.log"
        # 야간 누적 종료 후 pool 갱신: distillation_pool.jsonl =
        # (현재 카테고리 누적) − (동결된 모든 qid). v1 동결 이후 신규분만 남는다.
        # 동결 스냅샷은 read-only 라 영향 없음. 실패해도 stop 자체는 성공 처리.
        "$PYTHON" "$PROJECT_ROOT/scripts/distill/versioning.py" build-pool \
            >> "$LOG_DIR/cron_distillation.log" 2>&1 \
            && echo "[$(date -Iseconds)] pool 갱신 완료" >> "$LOG_DIR/cron_distillation.log" \
            || echo "[$(date -Iseconds)] pool 갱신 실패 (다음 tick 재시도)" >> "$LOG_DIR/cron_distillation.log"
        ;;
    status)
        pid="$(_running_pid)"
        if [ -n "$pid" ]; then
            echo "running pid=$pid"
            ps -p "$pid" -o pid,etime,pcpu,pmem,args --no-headers 2>/dev/null || true
        else
            echo "stopped"
        fi
        ;;
    *)
        echo "usage: $0 {start|stop|status}" >&2
        exit 2
        ;;
esac
