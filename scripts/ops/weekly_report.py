#!/usr/bin/env python3
"""주간 신뢰도 리포트 (markdown).

출력: logs/weekly_report.md  (매주 월 08:00 cron에서 덮어쓰기)

구성:
  1) 한 눈 요약 — 주간 평균 L5 / 등급 분포 / fallback 비율
  2) 일별 트렌드 — 지난 7일 avg + 답변수 + low 비율
  3) 카테고리 약점 TOP — avg_conf 낮은 순
  4) Root-cause 분포 — fallback / number_mismatch / unknown_acronym / …
  5) 공통 갭 — missing_specs / unknown_acronyms TOP 10
  6) 지난 주 대비 델타 — improvement_history.jsonl 에서 7일 전 스냅샷과 비교
  7) 자동 학습 성과 — acronyms/expansions/milvus 증가량
  8) 최근 저신뢰 샘플 — 10건 (원인 태그 포함)

crontab 등록:
  0 8 * * 1 python scripts/ops/weekly_report.py
"""
from __future__ import annotations

import json
import logging
import sys
import time
from datetime import datetime, timedelta
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(PROJECT_ROOT / "src"))

REPORT_PATH = PROJECT_ROOT / "logs" / "weekly_report.md"
HISTORY_PATH = PROJECT_ROOT / "logs" / "improvement_history.jsonl"

logger = logging.getLogger("weekly_report")


def _load_history() -> list[dict]:
    if not HISTORY_PATH.exists():
        return []
    out: list[dict] = []
    try:
        with HISTORY_PATH.open("r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    out.append(json.loads(line))
                except Exception:
                    pass
    except Exception as e:
        logger.warning("history read failed: %s", e)
    return out


def _snapshot_nearest(history: list[dict], target_ts: float) -> dict | None:
    """target_ts 에 가장 가까운 히스토리 엔트리 반환 (없으면 None)."""
    if not history:
        return None
    best = None
    best_diff = float("inf")
    for h in history:
        ts = float(h.get("timestamp", 0) or 0)
        diff = abs(ts - target_ts)
        if diff < best_diff:
            best = h
            best_diff = diff
    return best


def _fmt_delta(v: float | int | None, *, pct: bool = False, unit: str = "") -> str:
    if v is None:
        return "—"
    if v == 0:
        return "±0"
    sign = "+" if v > 0 else ""
    if pct:
        return f"{sign}{v:.1%}"
    return f"{sign}{v}{unit}"


def _grade_bar(dist: dict) -> str:
    """A/B/C/D/F 비율을 막대 이모지로 (gauge처럼)."""
    total = sum(dist.values()) or 1
    parts = []
    for g in ("A", "B", "C", "D", "F"):
        v = dist.get(g, 0)
        pct = v / total * 100
        parts.append(f"{g}={v}({pct:.0f}%)")
    return " · ".join(parts)


def build_report() -> str:
    from qubi.core.quality.quality_monitor import quality_monitor

    lines: list[str] = []
    now = datetime.now()
    week_start = (now - timedelta(days=7)).strftime("%Y-%m-%d")
    week_end = now.strftime("%Y-%m-%d")

    lines.append(f"# Qubi-LLM 주간 신뢰도 리포트")
    lines.append(f"")
    lines.append(f"- **기간**: {week_start} ~ {week_end}")
    lines.append(f"- **생성 시각**: {now.strftime('%Y-%m-%d %H:%M:%S')}")
    lines.append(f"")

    # ------- 1) 요약 ---------------------------------------------------
    s7 = quality_monitor.overall_stats(days=7)
    s30 = quality_monitor.overall_stats(days=30)
    lines.append("## 1. 주간 요약")
    lines.append("")
    lines.append(f"- 답변 수: **{s7['total']}** (30일 {s30['total']})")
    lines.append(f"- 평균 L5: **{s7['avg_conf']}점** (30일 {s30['avg_conf']})")
    lines.append(f"- 등급 분포: {_grade_bar(s7['grade_distribution'])}")
    fb_rate = s7["fallback_count"] / s7["total"] if s7["total"] else 0.0
    lines.append(f"- Fallback 비율: **{fb_rate:.1%}** ({s7['fallback_count']}/{s7['total']})")
    lines.append("")

    # ------- 2) 일별 트렌드 ---------------------------------------------
    lines.append("## 2. 일별 트렌드 (7일)")
    lines.append("")
    lines.append("| 날짜 | 답변 | 평균 L5 | 고신뢰(A/B) | 저신뢰(C/D/F) |")
    lines.append("|------|-----:|--------:|------------:|--------------:|")
    for d in quality_monitor.daily_avg(days=7):
        lines.append(
            f"| {d['day']} | {d['count']} | {round(d['avg_conf'] or 0, 1)} | "
            f"{d['high']} | {d['low']} |"
        )
    lines.append("")

    # ------- 3) 카테고리 약점 ------------------------------------------
    lines.append("## 3. 카테고리별 약점 (최근 7일)")
    lines.append("")
    cats = quality_monitor.category_stats(days=7)
    weak = [c for c in cats if (c.get("avg_conf") or 0) < 80][:10]
    if weak:
        lines.append("| 카테고리 | 평균 L5 | 샘플 | 저신뢰 수 |")
        lines.append("|----------|--------:|-----:|----------:|")
        for c in weak:
            lines.append(
                f"| {c['category']} | {round(c['avg_conf'] or 0, 1)} | "
                f"{c['count']} | {c['low_count']} |"
            )
    else:
        lines.append("_모든 카테고리 avg ≥ 80점 — 약점 없음_")
    lines.append("")

    # ------- 4) Root-cause 분포 -----------------------------------------
    lines.append("## 4. 저신뢰 원인 분포 (최근 7일)")
    lines.append("")
    rc = quality_monitor.root_cause_stats(days=7)
    if rc:
        lines.append("| 원인 | 건수 | 평균 L5 |")
        lines.append("|------|-----:|--------:|")
        for r in rc:
            lines.append(f"| {r['cause']} | {r['count']} | {round(r['avg_conf'] or 0, 1)} |")
    else:
        lines.append("_저신뢰 답변 없음_")
    lines.append("")

    # ------- 5) 공통 갭 --------------------------------------------------
    gaps = quality_monitor.find_common_gaps(limit=10)
    lines.append("## 5. 공통 갭 TOP 10 (최근 30일 저신뢰 답변)")
    lines.append("")
    miss = gaps.get("missing_specs") or []
    unk = gaps.get("unknown_acronyms") or []
    if miss:
        lines.append("**Missing specs (3GPP 번호)**:")
        for spec, cnt in miss:
            lines.append(f"- `{spec}` × {cnt}")
        lines.append("")
    if unk:
        lines.append("**Unknown acronyms**:")
        for acr, cnt in unk:
            lines.append(f"- `{acr}` × {cnt}")
        lines.append("")
    if not miss and not unk:
        lines.append("_갭 없음_")
        lines.append("")

    # ------- 6) 지난 주 대비 델타 ---------------------------------------
    history = _load_history()
    prev = _snapshot_nearest(history, time.time() - 7 * 86400)
    lines.append("## 6. 지난 주 대비 변화")
    lines.append("")
    if prev:
        p_acr = (prev.get("acronyms") or {}).get("total", 0)
        p_exp = prev.get("learned_expansions", 0)
        p_row = prev.get("milvus_row_count", 0)
        p_avg = (prev.get("quality") or {}).get("avg_l5", 0)

        from qubi.core.verification.acronym_registry import KNOWN_3GPP_ACRONYMS
        curr_acr = len(KNOWN_3GPP_ACRONYMS)
        exp_path = PROJECT_ROOT / "data" / "learned_expansions.json"
        curr_exp = len(json.loads(exp_path.read_text())) if exp_path.exists() else 0
        curr_row = history[-1].get("milvus_row_count", 0) if history else 0
        curr_avg = s7["avg_conf"]

        lines.append("| 지표 | 지난주 | 이번주 | 델타 |")
        lines.append("|------|-------:|-------:|-----:|")
        lines.append(f"| 평균 L5 | {p_avg} | {curr_avg} | {_fmt_delta(round(curr_avg - p_avg, 1))} |")
        lines.append(f"| Milvus 벡터 | {p_row} | {curr_row} | {_fmt_delta(curr_row - p_row)} |")
        lines.append(f"| 약어 DB | {p_acr} | {curr_acr} | {_fmt_delta(curr_acr - p_acr)} |")
        lines.append(f"| Query expansions | {p_exp} | {curr_exp} | {_fmt_delta(curr_exp - p_exp)} |")
    else:
        lines.append("_비교 가능한 히스토리가 없음 (최소 7일 이상 데이터 필요)_")
    lines.append("")

    # ------- 7) 최근 저신뢰 샘플 ---------------------------------------
    lines.append("## 7. 최근 저신뢰 샘플 (10건)")
    lines.append("")
    recent = quality_monitor.recent_low_conf(limit=10)
    if recent:
        lines.append("| 시각 | 카테고리 | 등급 | L5 | 원인 | 질의 |")
        lines.append("|------|----------|------|---:|------|------|")
        for r in recent:
            ts = datetime.fromtimestamp(r["timestamp"]).strftime("%m-%d %H:%M")
            q = (r["query"] or "").replace("|", "\\|").replace("\n", " ")[:80]
            cause = r.get("root_cause") or "—"
            lines.append(
                f"| {ts} | {r['category']} | {r['l5_grade']} | "
                f"{round(r['l5_overall'] or 0, 1)} | {cause} | {q} |"
            )
    else:
        lines.append("_저신뢰 샘플 없음_")
    lines.append("")

    # ------- 8) 남은 약점 요약 ------------------------------------------
    lines.append("## 8. 남은 약점 / 권장 액션")
    lines.append("")
    actions: list[str] = []
    if rc:
        top = rc[0]
        if top["cause"] == "fallback" and top["count"] >= 3:
            actions.append(
                f"**Fallback {top['count']}건** — 저신뢰 답변 대다수가 RAG 소스 부족. "
                f"auto_enricher 동작 확인 + 수동 `ingest_6g_arxiv.py`/`weekly_spec_scan.py` 검토."
            )
        if top["cause"] == "unknown_acronym" and top["count"] >= 3:
            actions.append(
                f"**Unknown acronym {top['count']}건** — query_learner LLM 검증 통과율 확인."
            )
        if top["cause"] == "number_mismatch" and top["count"] >= 1:
            actions.append(
                f"**Number mismatch {top['count']}건** — 수치 환각. physics_engine/numerical_verifier 규칙 확충."
            )
    if weak:
        actions.append(
            f"약점 카테고리: `{', '.join(c['category'] for c in weak[:3])}` — "
            "해당 주제의 3GPP/arXiv 수동 추가 고려."
        )
    if not actions:
        actions.append("유의미한 약점 없음 — 현행 유지.")
    for a in actions:
        lines.append(f"- {a}")
    lines.append("")

    lines.append("---")
    lines.append("_생성: `scripts/ops/weekly_report.py` (매주 월 08:00 cron)_")
    return "\n".join(lines) + "\n"


def main() -> int:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        handlers=[
            logging.FileHandler(PROJECT_ROOT / "logs" / "weekly_report.log", encoding="utf-8"),
            logging.StreamHandler(sys.stdout),
        ],
    )
    t0 = time.time()
    logger.info("=== Weekly Report ===")
    REPORT_PATH.parent.mkdir(parents=True, exist_ok=True)
    try:
        md = build_report()
        REPORT_PATH.write_text(md, encoding="utf-8")
        logger.info("wrote %s (%d bytes) in %.1fs",
                    REPORT_PATH, len(md), time.time() - t0)
    except Exception as e:
        logger.exception("weekly report failed: %s", e)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
