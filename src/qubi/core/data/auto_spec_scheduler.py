"""APScheduler 기반 3GPP 문서 자동 수집 스케줄러.

주요 잡:
  - daily_incremental  : 매일 04:10  (3GPP 증분 수집+인덱싱, FastAPI idle 시간대)
  - weekly_full_refresh: 일요일 03:30 (전체 소스 재스캔)

스케줄러는 BackgroundScheduler (daemon thread) 로 동작한다.
- 단독 실행: `python scripts/run_auto_spec_scheduler.py` (foreground)
- 프로그래매틱 기동: `start()` 호출 (FastAPI lifespan 등에서 사용)

Milvus Lite 파일 잠금 이슈를 피하려 `skip_if_api_running=True` 가 기본.
"""

from __future__ import annotations

import logging
import threading
from dataclasses import dataclass
from typing import Callable

from .auto_spec_pipeline import auto_spec_pipeline

logger = logging.getLogger("qubi.auto_spec.scheduler")


@dataclass
class SchedulerState:
    running: bool = False
    daily_cron: str = "10 4 * * *"           # 매일 04:10
    weekly_cron: str = "30 3 * * 0"          # 일요일 03:30
    triggered_count: int = 0


class AutoSpecScheduler:
    """BackgroundScheduler 래퍼."""

    def __init__(self) -> None:
        self._scheduler = None
        self._lock = threading.Lock()
        self._state = SchedulerState()

    # ------------------------------------------------------------------
    def start(self, daily_cron: str | None = None, weekly_cron: str | None = None) -> None:
        """스케줄러 시작 — 이미 동작 중이면 no-op."""
        with self._lock:
            if self._state.running:
                logger.info("scheduler already running; ignoring start()")
                return
            from apscheduler.schedulers.background import BackgroundScheduler
            from apscheduler.triggers.cron import CronTrigger

            sched = BackgroundScheduler(timezone="Asia/Seoul")
            daily = daily_cron or self._state.daily_cron
            weekly = weekly_cron or self._state.weekly_cron

            sched.add_job(
                self._job_daily,
                CronTrigger.from_crontab(daily, timezone="Asia/Seoul"),
                id="3gpp_daily_incremental",
                name="3GPP Daily Incremental",
                replace_existing=True,
                max_instances=1,
                coalesce=True,
            )
            sched.add_job(
                self._job_weekly,
                CronTrigger.from_crontab(weekly, timezone="Asia/Seoul"),
                id="3gpp_weekly_full",
                name="3GPP Weekly Full Refresh",
                replace_existing=True,
                max_instances=1,
                coalesce=True,
            )
            sched.start()
            self._scheduler = sched
            self._state.running = True
            self._state.daily_cron = daily
            self._state.weekly_cron = weekly
            logger.info("AutoSpecScheduler started — daily: '%s', weekly: '%s'", daily, weekly)

    def stop(self) -> None:
        with self._lock:
            if self._scheduler and self._state.running:
                try:
                    self._scheduler.shutdown(wait=False)
                except Exception as e:
                    logger.warning("shutdown error: %s", e)
                self._state.running = False
                logger.info("AutoSpecScheduler stopped")

    def trigger_now(self) -> dict:
        """수동 트리거 (admin endpoint에서 호출) — daily job 즉시 실행."""
        logger.info("[auto_spec] manual trigger (trigger_now)")
        self._state.triggered_count += 1
        return self._job_daily()

    def status(self) -> dict:
        jobs = []
        if self._scheduler and self._state.running:
            for job in self._scheduler.get_jobs():
                jobs.append({
                    "id":        job.id,
                    "name":      job.name,
                    "next_run":  str(job.next_run_time) if job.next_run_time else None,
                    "trigger":   str(job.trigger),
                })
        return {
            "running":         self._state.running,
            "daily_cron":      self._state.daily_cron,
            "weekly_cron":     self._state.weekly_cron,
            "triggered_count": self._state.triggered_count,
            "jobs":            jobs,
            "last_run":        auto_spec_pipeline.last_run_summary(),
        }

    # ------------------------------------------------------------------
    # 잡 정의
    # ------------------------------------------------------------------
    def _job_daily(self) -> dict:
        """증분 3GPP 수집."""
        logger.info("[auto_spec] DAILY job starting")
        result = auto_spec_pipeline.run()
        summary = auto_spec_pipeline.last_run_summary() or {}
        logger.info("[auto_spec] DAILY done: status=%s new=%d vectors=%d",
                    summary.get("status"), summary.get("new_docs", 0),
                    summary.get("indexed", 0))
        return summary

    def _job_weekly(self) -> dict:
        """주간 전체 재스캔 (모든 소스 포함)."""
        logger.info("[auto_spec] WEEKLY full refresh starting")
        # 주간에는 모든 소스 포함하여 재스캔 (크롤러는 manifest 기반 dedup)
        from .auto_spec_pipeline import AutoSpecPipeline
        full = AutoSpecPipeline(
            include_ietf=True, include_itu_r=True, include_oran=True,
            include_arxiv=True, include_news=True, include_vendor_blogs=True,
        )
        result = full.run()
        summary = full.last_run_summary() or {}
        logger.info("[auto_spec] WEEKLY done: status=%s new=%d",
                    summary.get("status"), summary.get("new_docs", 0))
        return summary


# 싱글턴
auto_spec_scheduler = AutoSpecScheduler()
