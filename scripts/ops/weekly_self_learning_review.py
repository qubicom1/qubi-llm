#!/usr/bin/env python3
"""주간 자가 학습 트렌드 점검 — 매주 월 09:00 KST cron.

지난 7일 self-learning 결과를 분석하여 `logs/self_learning_weekly.md` 생성.

분석 항목:
- 일별 평균 신뢰도, A+B 비율 추이
- 카테고리별 약점 (반복 C 이하 카테고리)
- root_cause 분포 (어떤 이슈가 만성화되는가)
- improvement_history 의 grade_delta — 개선 액션이 효과 있나?
- 알림 임계: A+B 비율 < 70% 7일 평균이면 자동 경고
"""

from __future__ import annotations

import datetime
import json
import logging
import sys
from collections import Counter, defaultdict
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]
HISTORY_PATH = PROJECT_ROOT / "data" / "improvement_history.jsonl"
SELF_LEARN_LOG = PROJECT_ROOT / "logs"
WEEKLY_REPORT = SELF_LEARN_LOG / "self_learning_weekly.md"

# 임계값
AB_RATIO_WARN_THRESHOLD = 70.0   # A+B 비율 7일 평균이 이 미만이면 ⚠
DEGRADING_CATEGORY_F_RATIO = 0.4  # 카테고리에서 C/D/F 비율 40% 초과시 ⚠


def _parse_jsonl(path: Path) -> list[dict]:
    if not path.exists():
        return []
    out = []
    with path.open(encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                out.append(json.loads(line))
            except Exception:
                pass
    return out


def _recent_daily_logs(days: int = 7) -> list[Path]:
    """logs/self_learning_*.log 중 최근 N일."""
    cutoff = datetime.datetime.now() - datetime.timedelta(days=days)
    out: list[Path] = []
    if not SELF_LEARN_LOG.exists():
        return out
    for f in SELF_LEARN_LOG.glob("self_learning_*.log"):
        try:
            mtime = datetime.datetime.fromtimestamp(f.stat().st_mtime)
            if mtime >= cutoff:
                out.append(f)
        except Exception:
            pass
    return sorted(out)


def main() -> int:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )
    log = logging.getLogger("weekly_review")

    today = datetime.date.today()
    week_ago = today - datetime.timedelta(days=7)

    # 1) improvement_history 누적 분석
    history = _parse_jsonl(HISTORY_PATH)
    recent_imps = [
        h for h in history
        if h.get("timestamp", 0) >= (datetime.datetime.now()
                                      - datetime.timedelta(days=7)).timestamp()
    ]

    grade_deltas = [h.get("grade_delta", 0) for h in recent_imps]
    overall_deltas = [h.get("overall_delta", 0) for h in recent_imps]
    improved = sum(1 for d in grade_deltas if d > 0)
    degraded = sum(1 for d in grade_deltas if d < 0)
    unchanged = sum(1 for d in grade_deltas if d == 0)

    by_root_cause = Counter(h.get("root_cause", "") for h in recent_imps)
    by_category = Counter(h.get("category", "") for h in recent_imps)

    # 2) self_learning_pool.jsonl — 최근 retrain pool 추가 추세
    pool_path = PROJECT_ROOT / "data" / "training" / "auto_improvement" / "self_learning_pool.jsonl"
    pool = _parse_jsonl(pool_path)
    cutoff_ts = (datetime.datetime.now() - datetime.timedelta(days=7)).timestamp()
    recent_pool = [p for p in pool if p.get("ts", 0) >= cutoff_ts]
    pool_a = sum(1 for p in recent_pool if p.get("grade") == "A")
    pool_b = sum(1 for p in recent_pool if p.get("grade") == "B")

    # 3) quality_log 최근 7일 트렌드 (자가 학습 한정)
    try:
        sys.path.insert(0, str(PROJECT_ROOT / "src"))
        from qubi.core.quality.quality_monitor import quality_monitor
        daily_avg = quality_monitor.daily_avg(days=7)
        cat_stats = quality_monitor.category_stats(days=7)
    except Exception as e:
        log.warning("quality_monitor 접근 실패: %s", e)
        daily_avg = []
        cat_stats = []

    avg_overall = (sum(d.get("avg", 0) for d in daily_avg) / max(1, len(daily_avg))) \
        if daily_avg else 0.0
    total_q = sum(d.get("count", 0) for d in daily_avg) if daily_avg else 0
    a_count = sum(d.get("grade_a", 0) for d in daily_avg) if daily_avg else 0
    b_count = sum(d.get("grade_b", 0) for d in daily_avg) if daily_avg else 0
    ab_ratio = ((a_count + b_count) / max(1, total_q)) * 100 if total_q else 0.0

    # 4) 약점 카테고리 (C/D/F 비율 높은 순)
    weak_categories = []
    for cs in cat_stats:
        cnt = cs.get("count", 0)
        if cnt < 3:  # sample size 작으면 skip
            continue
        cdf = cs.get("grade_c", 0) + cs.get("grade_d", 0) + cs.get("grade_f", 0)
        if cdf / cnt > DEGRADING_CATEGORY_F_RATIO:
            weak_categories.append({
                "category": cs.get("category", ""),
                "count": cnt,
                "cdf_ratio": round(cdf / cnt * 100, 1),
                "avg": cs.get("avg", 0),
            })
    weak_categories.sort(key=lambda x: -x["cdf_ratio"])

    # 5) 알림 판정
    alerts: list[str] = []
    if ab_ratio and ab_ratio < AB_RATIO_WARN_THRESHOLD:
        alerts.append(
            f"⚠ A+B 비율 {ab_ratio:.1f}% (임계 {AB_RATIO_WARN_THRESHOLD}%) 미만 — 모델 품질 저하 가능"
        )
    if degraded > improved:
        alerts.append(
            f"⚠ 등급 하락({degraded}건) > 상승({improved}건) — 개선 액션 효과 검토 필요"
        )
    if weak_categories:
        cats = ", ".join(c["category"] for c in weak_categories[:3])
        alerts.append(f"⚠ 약점 카테고리: {cats}")
    if not alerts:
        alerts.append("✅ 안정적 — 임계 위반 없음")

    # 6) 리포트 작성
    lines = [
        f"# Self-Learning 주간 점검 — {week_ago.isoformat()} ~ {today.isoformat()}",
        "",
        "## 핵심 지표",
        f"- 7일 평균 신뢰도: **{avg_overall:.1f} / 100**",
        f"- 7일 A+B 비율: **{ab_ratio:.1f}%** (총 {total_q}건)",
        f"- 7일 retrain pool 추가: **{len(recent_pool)}건** (A {pool_a} / B {pool_b})",
        f"- 7일 improvement 시도: **{len(recent_imps)}건** (개선 {improved} / 유지 {unchanged} / 하락 {degraded})",
        "",
        "## 알림",
        *[f"- {a}" for a in alerts],
        "",
        "## 일별 추이 (quality_monitor.daily_avg)",
        "| 날짜 | 답변 수 | 평균 | A | B | C | D | F |",
        "|------|---------|------|---|---|---|---|---|",
    ]
    for d in daily_avg:
        lines.append(
            f"| {d.get('day','')} | {d.get('count',0)} | {d.get('avg',0):.1f} "
            f"| {d.get('grade_a',0)} | {d.get('grade_b',0)} | "
            f"{d.get('grade_c',0)} | {d.get('grade_d',0)} | {d.get('grade_f',0)} |"
        )

    lines.extend([
        "",
        "## Root Cause 누적 (improvement_history 7일)",
        "| Cause | Count |",
        "|-------|-------|",
    ])
    for cause, cnt in by_root_cause.most_common():
        lines.append(f"| {cause or '(none)'} | {cnt} |")

    lines.extend([
        "",
        "## 약점 카테고리 (C/D/F 비율 > 40%)",
        "| Category | Count | C/D/F% | 평균 |",
        "|----------|-------|--------|------|",
    ])
    if weak_categories:
        for w in weak_categories:
            lines.append(
                f"| {w['category']} | {w['count']} | {w['cdf_ratio']}% | {w['avg']:.1f} |"
            )
    else:
        lines.append("| (없음) | — | — | — |")

    lines.extend([
        "",
        "## 개선 액션 효과 (improvement_history)",
        f"- 평균 grade_delta: **{(sum(grade_deltas)/max(1,len(grade_deltas))):.2f}** (양수=개선)",
        f"- 평균 overall_delta: **{(sum(overall_deltas)/max(1,len(overall_deltas))):.1f}** 점",
        "",
        "## 카테고리 분포 (개선 시도 7일)",
        "| Category | improvement attempts |",
        "|----------|---------------------|",
    ])
    for cat, cnt in by_category.most_common():
        lines.append(f"| {cat or '(none)'} | {cnt} |")

    lines.append("")
    lines.append(f"_Generated: {datetime.datetime.now().isoformat(timespec='seconds')}_")

    SELF_LEARN_LOG.mkdir(parents=True, exist_ok=True)
    WEEKLY_REPORT.write_text("\n".join(lines), encoding="utf-8")
    log.info("리포트 생성: %s", WEEKLY_REPORT)
    log.info("avg=%.1f, ab=%.1f%%, alerts=%d", avg_overall, ab_ratio, len(alerts))
    return 0


if __name__ == "__main__":
    sys.exit(main())
