#!/usr/bin/env python3
"""상시 자가학습 배치 entry point (주기적 cron, 예: */30).

run_self_learning.py(매일 01:00 풀패스 45문제)와 별개로, 짧은 배치를 자주 돌려
'상시 학습'을 구현한다. 안전장치:

  1. flock — 이전 배치가 아직 돌고 있으면 즉시 skip (cron 틱 쌓임/중복 부하 방지).
  2. 일일 예산 — 하루 누적 질문 수가 SELF_LEARN_DAILY_BUDGET 를 넘으면 skip (비용 상한).
  3. 트래픽 백오프 — run_batch 내부에서 사용자 활동 시 자동 양보(self_learner).

env:
  SELF_LEARN_DAILY_BUDGET  하루 최대 질문 수 (기본 400)
  SELF_LEARN_BATCH_SIZE    배치당 질문 수 (기본 12, self_learner)
"""

from __future__ import annotations

import datetime
import fcntl
import json
import logging
import os
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(PROJECT_ROOT / "src"))

# 자가학습 공유 락 — run_self_learning.py(새벽 풀런)와 동일 경로.
# 풀런이 락을 쥐고 있으면 이 배치 틱은 즉시 skip(LOCK_NB), 배치끼리도 중복 방지.
LOCK_PATH = Path("/tmp/qubi_self_learning.lock")
BUDGET_STATE = PROJECT_ROOT / "data" / "self_learning" / "daily_budget.json"
DAILY_BUDGET = int(os.environ.get("SELF_LEARN_DAILY_BUDGET", "400"))


def _load_budget() -> dict:
    today = datetime.date.today().isoformat()
    try:
        st = json.loads(BUDGET_STATE.read_text())
        if st.get("date") == today:
            return st
    except Exception:
        pass
    return {"date": today, "count": 0}


def _save_budget(st: dict) -> None:
    BUDGET_STATE.parent.mkdir(parents=True, exist_ok=True)
    BUDGET_STATE.write_text(json.dumps(st))


def main() -> int:
    log_dir = PROJECT_ROOT / "logs"
    log_dir.mkdir(parents=True, exist_ok=True)
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        handlers=[
            logging.FileHandler(log_dir / "self_learning_batch.log", encoding="utf-8"),
            logging.StreamHandler(sys.stdout),
        ],
    )
    log = logging.getLogger("self_learning_batch")

    # 1) flock — 이전 배치 실행 중이면 skip
    lock_fh = LOCK_PATH.open("w")
    try:
        fcntl.flock(lock_fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        log.info("다른 자가학습(배치/새벽 풀런) 실행 중 — 이번 틱 skip")
        return 0

    try:
        # 2) 일일 예산 확인
        st = _load_budget()
        if st["count"] >= DAILY_BUDGET:
            log.info("일일 예산 소진 (%d/%d) — skip", st["count"], DAILY_BUDGET)
            return 0

        # 3) 배치 실행
        from qubi.core.quality.self_learner import run_batch
        summary = run_batch()
        ran = int(summary.get("total_questions", 0))
        st["count"] += ran
        _save_budget(st)
        log.info("배치 완료: %d문제, avg=%s, A+B=%s%%, 오늘누적=%d/%d",
                 ran, summary.get("avg_overall"), summary.get("a_b_ratio"),
                 st["count"], DAILY_BUDGET)
        return 0
    except Exception:
        log.exception("self_learning 배치 실패")
        return 1
    finally:
        fcntl.flock(lock_fh, fcntl.LOCK_UN)
        lock_fh.close()


if __name__ == "__main__":
    sys.exit(main())
