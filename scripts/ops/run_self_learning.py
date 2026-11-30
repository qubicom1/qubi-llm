#!/usr/bin/env python3
"""자가 학습 일일 cron entry point.

매일 01:00 — `crontab` 으로 등록.
API 가 떠 있어야 동작 — 03:00 maintenance_window 와 시간대 분리.
"""

from __future__ import annotations

import datetime
import fcntl
import logging
import os
import sys
import time
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(PROJECT_ROOT / "src"))

# 자가학습 공유 락 — run_self_learning_batch.py 와 동일 경로.
# 풀런/배치가 동시에 vLLM 을 치지 않도록 상호 배제. 풀런(이 스크립트)은
# 배치가 돌고 있으면 즉시 skip 하지 않고 끝날 때까지 양보 대기한다(일일 리포트 누락 방지).
LOCK_PATH = Path("/tmp/qubi_self_learning.lock")
LOCK_WAIT_S = float(os.environ.get("SELF_LEARN_LOCK_WAIT_S", "900"))  # 최대 대기 15분


def _acquire_lock(log: logging.Logger):
    """공유 락을 (유한) 블로킹으로 획득. 반환된 핸들은 호출자가 닫는다.

    배치가 실행 중이면 5s 간격으로 재시도하며 LOCK_WAIT_S 까지 양보 대기.
    초과하면 (배치 행 등 비정상) 풀런 강행 — 일일 리포트는 빠뜨리지 않는다.
    """
    fh = LOCK_PATH.open("w")
    waited = 0.0
    while True:
        try:
            fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
            if waited > 0:
                log.info("배치 종료 — 풀런 시작 (양보 대기 %.0fs)", waited)
            return fh
        except BlockingIOError:
            if waited == 0.0:
                log.info("다른 자가학습(배치) 실행 중 — 양보 대기")
            if waited >= LOCK_WAIT_S:
                log.warning("락 대기 %.0fs 초과 — 풀런 강행(리포트 누락 방지)", waited)
                return fh  # 락 없이 진행 (degraded)
            time.sleep(5)
            waited += 5.0


def main() -> int:
    log_dir = PROJECT_ROOT / "logs"
    log_dir.mkdir(parents=True, exist_ok=True)
    ts = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
    log_file = log_dir / f"self_learning_{ts}.log"
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        handlers=[
            logging.FileHandler(log_file, encoding="utf-8"),
            logging.StreamHandler(sys.stdout),
        ],
    )
    log = logging.getLogger("self_learning_cron")
    log.info("=== 자가 학습 시작 (date=%s) ===", datetime.date.today())

    lock_fh = _acquire_lock(log)
    try:
        from qubi.core.quality.self_learner import run_daily
        summary = run_daily()
        log.info("=== 완료: avg=%s, A+B=%s%% ===",
                 summary.get("avg_overall"), summary.get("a_b_ratio"))
        return 0
    except Exception as e:
        log.exception("self_learning 실패")
        return 1
    finally:
        fcntl.flock(lock_fh, fcntl.LOCK_UN)
        lock_fh.close()


if __name__ == "__main__":
    sys.exit(main())
