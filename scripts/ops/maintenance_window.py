#!/usr/bin/env python3
"""일일 유지보수 창 — FastAPI를 잠시 내리고 셀프 개선 사이클을 원자적으로 수행.

순서:
  1. FastAPI 서버 상태 기록 (run/down)
  2. 실행 중이면 SIGTERM, Milvus file lock 해제 대기
  3. daily_update.py (전체 소스 증분 크롤)
  4. daily_quality_loop.py (갭 분석 / enrichment / query_learner / retrain_trigger)
  5. harvest_acronyms.py (TR21.905 + RFC + O-RAN 약어 자동 수집)
  6. improvement_report.py (델타 지표 기록)
  7. FastAPI 재시작 (원래 실행 중이었을 때만)
  8. FastAPI readiness 확인

로그:
  logs/maintenance_YYYYMMDD_HHMMSS.log — 상세
  logs/maintenance_history.jsonl        — 매 실행 한 줄 요약
"""
from __future__ import annotations

import json
import logging
import os
import shutil
import signal
import socket
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]
LOG_DIR = PROJECT_ROOT / "logs"
FASTAPI_LOG = Path("/tmp/fastapi_restart.log")
FASTAPI_CMD = [
    "python", "-m", "uvicorn",
    "src.qubi.core.api.server:app",
    "--host", "0.0.0.0", "--port", "8888",
]
PORT = 8888

# 디스크 가드 — 5/22~5/26 ENOSPC 사고 (4일 cron 침묵) 재발 방지.
# 임계 미만이면 maintenance 자체를 abort 하고 history 에 명시 기록.
DISK_GUARD_MIN_FREE_GB = 5.0
DISK_GUARD_MAX_USED_RATIO = 0.90


def check_disk_space(logger: logging.Logger) -> tuple[bool, list[dict]]:
    """root/tmp/project 디렉터리의 디스크 잔량 점검. 한 device 는 한 번만."""
    paths = [PROJECT_ROOT, LOG_DIR, Path("/tmp"), Path("/")]
    seen_devs: set[int] = set()
    reports: list[dict] = []
    ok = True
    for p in paths:
        try:
            dev = os.stat(p).st_dev
            if dev in seen_devs:
                continue
            seen_devs.add(dev)
            du = shutil.disk_usage(p)
            free_gb = du.free / (1024 ** 3)
            used_ratio = du.used / du.total
            healthy = free_gb >= DISK_GUARD_MIN_FREE_GB and used_ratio <= DISK_GUARD_MAX_USED_RATIO
            reports.append({
                "path": str(p),
                "free_gb": round(free_gb, 2),
                "used_pct": round(used_ratio * 100, 1),
                "ok": healthy,
            })
            if not healthy:
                ok = False
                logger.error(
                    "DISK GUARD 위반: %s free=%.2fGB used=%.1f%% (요구 free>=%sGB & used<=%.0f%%)",
                    p, free_gb, used_ratio * 100,
                    DISK_GUARD_MIN_FREE_GB, DISK_GUARD_MAX_USED_RATIO * 100,
                )
            else:
                logger.info(
                    "DISK GUARD OK: %s free=%.2fGB used=%.1f%%",
                    p, free_gb, used_ratio * 100,
                )
        except Exception as e:
            logger.warning("disk check 실패 %s: %s", p, e)
    return ok, reports


def setup_logging() -> Path:
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    log_file = LOG_DIR / f"maintenance_{ts}.log"
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(message)s",
        handlers=[
            logging.FileHandler(log_file, encoding="utf-8"),
            logging.StreamHandler(sys.stdout),
        ],
        force=True,
    )
    return log_file


def _pgrep_fastapi_pid() -> int | None:
    """ss 가 pid 를 못 줄 때의 fallback — pgrep 으로 uvicorn python pid 탐색.

    `ss -tlnp` 는 비-root/제한 환경(일부 컨테이너·샌드박스)에서 소켓 소유 pid 를
    안 보여줄 수 있다. 그 경우 listening pid 를 None 으로 보고 → stop_fastapi 가
    '미실행' 으로 오판해 재시작을 스킵하는 사고가 난다. pgrep 으로 보강한다.
    bash -c 래퍼는 제외하고 실제 `python -m uvicorn` pid 를 돌려준다.
    """
    try:
        out = subprocess.check_output(
            ["pgrep", "-f", "uvicorn src.qubi.core.api.server:app"],
            stderr=subprocess.DEVNULL, text=True, timeout=5,
        )
    except Exception:
        return None
    for tok in out.split():
        try:
            pid = int(tok)
            cmd = Path(f"/proc/{pid}/cmdline").read_bytes().replace(
                b"\x00", b" ").decode(errors="replace").strip()
        except Exception:
            continue
        first = cmd.split(" ")[0] if cmd else ""
        if first.endswith("bash"):  # bash -c 래퍼 제외
            continue
        # 실제 `python -m uvicorn ...` 서버만. 검색어를 인자로 가진 다른 프로세스
        # (예: grep/편집기/`python -c "...uvicorn..."`)는 -m uvicorn 이 없어 제외됨.
        if "-m uvicorn" not in cmd:
            continue
        return pid
    return None


def find_fastapi_pid() -> int | None:
    try:
        out = subprocess.check_output(
            ["ss", "-tlnp"], stderr=subprocess.DEVNULL, text=True, timeout=5,
        )
    except Exception:
        out = ""
    for line in out.splitlines():
        if f":{PORT} " in line or f":{PORT}\n" in line:
            # pid 추출: "users:(("python3",pid=12345,fd=58))"
            import re
            m = re.search(r"pid=(\d+)", line)
            if m:
                return int(m.group(1))
    # ss 가 pid 를 못 줬으면(권한/환경) pgrep 으로 fallback
    return _pgrep_fastapi_pid()


MILVUS_LOCK_FILE = PROJECT_ROOT / "data" / ".milvus_qubi.db.lock"


def _children_of(pid: int) -> list[int]:
    """직접 자식 PID 목록 (ps --ppid)."""
    try:
        out = subprocess.check_output(
            ["ps", "--no-headers", "-o", "pid", "--ppid", str(pid)],
            stderr=subprocess.DEVNULL, text=True, timeout=5,
        )
    except Exception:
        return []
    return [int(x) for x in out.split() if x.strip().isdigit()]


def _lock_held(path: Path) -> bool:
    """lsof 로 파일을 누가 열고 있는지 확인. 없거나 못열리면 False."""
    if not path.exists():
        return False
    try:
        out = subprocess.run(
            ["lsof", str(path)], capture_output=True, text=True, timeout=5,
        )
        return bool(out.stdout.strip())
    except Exception:
        return False


def stop_fastapi(logger: logging.Logger) -> bool:
    """FastAPI 종료. 실행 중이었으면 True 반환 (재시작 필요).

    중요: 자식 milvus 서브프로세스가 DB lock 을 잡고 있으면 다음 재시작이
    Milvus 연결에 실패한다. 따라서 uvicorn 정지 후 milvus 자식도 정리하고
    lock 해제까지 대기한다.
    """
    pid = find_fastapi_pid()
    if not pid:
        logger.info("FastAPI 미실행 — 재시작 스킵")
        return False

    # uvicorn 정지 전에 milvus 자식 PID 캡쳐 (정지 후엔 ppid 가 1 로 바뀜)
    milvus_pids = _children_of(pid)
    logger.info("FastAPI pid=%d, milvus 자식=%s", pid, milvus_pids)

    logger.info("FastAPI pid=%d 에 SIGTERM 전송", pid)
    try:
        os.kill(pid, signal.SIGTERM)
    except ProcessLookupError:
        return False
    for i in range(30):
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            logger.info("FastAPI 중지 확인 (%ds)", i + 1)
            break
        time.sleep(1)
    else:
        logger.warning("FastAPI 30s 내 종료 안됨 — SIGKILL")
        try:
            os.kill(pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        time.sleep(2)

    # 남은 milvus 자식 정리 — 이게 없으면 Milvus 파일 lock 이 해제되지 않아
    # 새 uvicorn 의 MilvusClient() 가 ConnectionConfigException 으로 실패함.
    for mpid in milvus_pids:
        try:
            os.kill(mpid, 0)
        except ProcessLookupError:
            continue
        logger.info("milvus 자식 pid=%d 잔존 — SIGTERM", mpid)
        try:
            os.kill(mpid, signal.SIGTERM)
        except ProcessLookupError:
            continue
        for _ in range(15):
            try:
                os.kill(mpid, 0)
            except ProcessLookupError:
                break
            time.sleep(1)
        else:
            try:
                os.kill(mpid, signal.SIGKILL)
            except ProcessLookupError:
                pass

    # lock 해제 대기 (최대 30s)
    for i in range(30):
        if not _lock_held(MILVUS_LOCK_FILE):
            logger.info("Milvus DB lock 해제 확인 (%ds)", i + 1)
            break
        time.sleep(1)
    else:
        logger.warning("Milvus DB lock 30s 내 해제 안됨 — 그대로 진행")

    return True


def start_fastapi(logger: logging.Logger) -> bool:
    """FastAPI 재시작 + readiness 확인.

    /api/v1/health/ready 가 standards Milvus disconnected 시 503 을 반환한다
    (가벼운 /health 는 항상 200 이므로 readiness 판정엔 /health/ready 를 써야 함).
    여기 readiness 는 그 503 을 보면 200 으로 회복될 때까지 계속 대기 →
    최종 타임아웃이면 fatal alert + False 반환 (호출자가 후속 단계 abort).
    """
    # 인덱싱 직후 milvus-lite SQLite WAL 락이 남아 있을 수 있으니 시작 전 대기.
    for i in range(30):
        if not _lock_held(MILVUS_LOCK_FILE):
            if i > 0:
                logger.info("Milvus DB lock 해제 확인 (FastAPI 시작 전, %ds)", i + 1)
            break
        time.sleep(1)
    else:
        logger.warning("Milvus DB lock 30s 내 해제 안됨 — 시작 강행 (lazy retry 의존)")

    logger.info("FastAPI 재시작 중…")
    with FASTAPI_LOG.open("a") as lf:
        proc = subprocess.Popen(
            FASTAPI_CMD,
            cwd=str(PROJECT_ROOT),
            stdout=lf, stderr=lf,
            start_new_session=True,
        )
    logger.info("FastAPI pid=%d 시작", proc.pid)
    # Readiness: /api/v1/health/ready 가 200 (=standards Milvus + 임베딩 둘 다 정상) 일 때까지.
    # standards 가 disconnected 면 endpoint 가 503 반환 → 계속 대기.
    import urllib.request, urllib.error
    last_reason = ""
    for i in range(120):
        try:
            with urllib.request.urlopen(
                f"http://127.0.0.1:{PORT}/api/v1/health/ready", timeout=2,
            ) as r:
                if r.status == 200:
                    logger.info("FastAPI ready (%ds)", i + 1)
                    return True
                last_reason = f"http={r.status}"
        except urllib.error.HTTPError as e:
            last_reason = f"http={e.code}"
        except Exception as e:
            last_reason = f"connect={type(e).__name__}"
        time.sleep(1)
    # 타임아웃 — fatal alert. stderr 와 logger 양쪽으로 신호.
    msg = (
        f"FATAL: FastAPI readiness 타임아웃 (120s, last={last_reason}) — "
        f"standards Milvus 가 disconnected 일 수 있음. 후속 maintenance 단계 abort."
    )
    logger.error(msg)
    print(msg, file=sys.stderr)
    return False


def run_script(path: Path, logger: logging.Logger, timeout: int = 1800) -> dict:
    """서브스크립트 실행, 결과 요약 반환."""
    logger.info(">> %s", path.name)
    t0 = time.time()
    try:
        proc = subprocess.run(
            [sys.executable, str(path)],
            cwd=str(PROJECT_ROOT),
            capture_output=True, text=True, timeout=timeout,
        )
        elapsed = time.time() - t0
        # 마지막 5줄만 캡쳐 (과다 출력 방지)
        tail = "\n".join(proc.stdout.splitlines()[-10:])
        err_tail = "\n".join(proc.stderr.splitlines()[-5:]) if proc.stderr else ""
        logger.info("   rc=%d elapsed=%.1fs", proc.returncode, elapsed)
        if tail:
            logger.info("   stdout tail:\n%s", tail)
        if err_tail:
            logger.warning("   stderr tail:\n%s", err_tail)
        return {
            "script": path.name,
            "rc": proc.returncode,
            "elapsed": round(elapsed, 1),
            "stdout_tail": tail[-2000:],
        }
    except subprocess.TimeoutExpired:
        logger.error("   TIMEOUT after %ds", timeout)
        return {"script": path.name, "rc": -1, "elapsed": timeout, "error": "timeout"}
    except Exception as e:
        logger.error("   ERROR: %s", e)
        return {"script": path.name, "rc": -2, "elapsed": 0, "error": str(e)}


def main() -> int:
    log_file = setup_logging()
    logger = logging.getLogger("maint")
    logger.info("=" * 70)
    logger.info("Maintenance Window — %s", datetime.now().isoformat())
    logger.info("=" * 70)

    # 디스크 가드: 미달 시 즉시 abort + history 기록. ENOSPC 로 cron 이 4일간 침묵하는 사고 재발 방지.
    disk_ok, disk_reports = check_disk_space(logger)
    if not disk_ok:
        logger.error("ABORT: 디스크 잔량 부족 — maintenance 건너뜀")
        hist = LOG_DIR / "maintenance_history.jsonl"
        try:
            with hist.open("a", encoding="utf-8") as f:
                f.write(json.dumps({
                    "ts": time.time(),
                    "date": datetime.now().strftime("%Y-%m-%d"),
                    "aborted": "disk_guard",
                    "disk_reports": disk_reports,
                    "finished_at": datetime.now().isoformat(),
                }, ensure_ascii=False) + "\n")
        except OSError as e:
            print(f"FATAL: history append 실패 ({e}) — 디스크 풀 확정", file=sys.stderr)
        print("ABORT: 디스크 잔량 부족 — maintenance skip", file=sys.stderr)
        return 2

    t0 = time.time()

    summary: dict = {
        "ts": time.time(),
        "date": datetime.now().strftime("%Y-%m-%d"),
        "log_file": str(log_file),
        "steps": [],
    }

    fastapi_was_running = stop_fastapi(logger)
    summary["fastapi_was_running"] = fastapi_was_running

    # 실행할 스크립트들 순서대로
    scripts_ordered = [
        ("daily_update", PROJECT_ROOT / "scripts" / "daily_update.py", 5400),  # 90분 한도 (5/12 3600s 정확히 timeout 한 이력)
        ("index_energy_savings", PROJECT_ROOT / "scripts" / "index_energy_savings.py", 900),  # 에너지 절감 fixture upsert
        ("daily_quality_loop", PROJECT_ROOT / "scripts" / "daily_quality_loop.py", 1800),  # 30분 (LLM 검증 포함)
        ("harvest_acronyms", PROJECT_ROOT / "scripts" / "harvest_acronyms.py", 600),
        ("improvement_report", PROJECT_ROOT / "scripts" / "improvement_report.py", 120),
    ]
    for name, path, tmout in scripts_ordered:
        if not path.exists():
            logger.warning("missing script: %s", path)
            summary["steps"].append({"step": name, "skipped": "missing"})
            continue
        r = run_script(path, logger, timeout=tmout)
        r["step"] = name
        summary["steps"].append(r)

    # FastAPI 재시작
    restart_ok = True
    if fastapi_was_running:
        restart_ok = start_fastapi(logger)
        summary["fastapi_restart_ok"] = restart_ok
    else:
        summary["fastapi_restart_ok"] = "skipped_not_running"

    summary["total_elapsed_s"] = round(time.time() - t0, 1)
    summary["finished_at"] = datetime.now().isoformat()

    # 이력 append
    hist_path = LOG_DIR / "maintenance_history.jsonl"
    with hist_path.open("a", encoding="utf-8") as f:
        f.write(json.dumps(summary, ensure_ascii=False, default=str) + "\n")

    logger.info("=" * 70)
    logger.info("Maintenance DONE in %.1fs. History: %s", summary["total_elapsed_s"], hist_path)
    logger.info("=" * 70)
    # readiness 실패 = 좀비 모드 위험. exit code 1 로 abort 시그널 → cron 이 메일/모니터링에 잡음.
    if fastapi_was_running and not restart_ok:
        print(
            "FATAL: maintenance 완료했으나 FastAPI readiness 실패 — "
            "RAG 가 좀비 모드일 수 있음. 즉시 점검 필요.",
            file=sys.stderr,
        )
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
