"""저신뢰 답변에서 부족한 규격·주제를 분석하여 다음 크롤 대상 산출.

입력: quality_monitor.find_common_gaps()
출력: { new_specs_to_crawl, new_acronyms_to_learn, weak_categories,
        query_expansion_suggestions }
"""

from __future__ import annotations

import logging
import re
from collections import Counter
from typing import Any

from .quality_monitor import quality_monitor

logger = logging.getLogger("qubi.gap_analyzer")


# 3GPP spec number 패턴 — 답변/쿼리에서 추출
_SPEC_REF = re.compile(r"\b(\d{2}\.\d{3})\b")


def analyze() -> dict[str, Any]:
    """최근 30일 저신뢰 답변 기반 갭 분석."""
    gaps = quality_monitor.find_common_gaps(limit=100)

    # 1) 크롤링 필요한 spec 번호
    missing_specs: list[str] = []
    for spec, count in gaps.get("missing_specs") or []:
        if count >= 2:  # 2회 이상 나타나면 후보
            missing_specs.append(spec)

    # 2) 저신뢰 카테고리의 패턴을 쿼리에서 추출 → 관련 spec 추정
    category_to_specs = _category_to_specs_map()
    weak_cats = [c for c, _ in (gaps.get("weak_categories") or [])[:5]]
    suggested_specs = set(missing_specs)
    for cat in weak_cats:
        suggested_specs.update(category_to_specs.get(cat, set()))

    # 3) 미확인 약어 (→ 등록 대상)
    unknown_acronyms = [a for a, count in (gaps.get("unknown_acronyms") or []) if count >= 2]

    # 4) 쿼리 확장 후보 — 최근 저신뢰 답변의 쿼리 토큰 패턴
    recent = quality_monitor.recent_low_conf(limit=100)
    query_tokens = Counter()
    for r in recent:
        tokens = re.findall(r"[A-Za-z0-9가-힣]{2,}", r.get("query", ""))
        for t in tokens:
            query_tokens[t.lower()] += 1

    expansion_suggestions = [
        (t, c) for t, c in query_tokens.most_common(30)
        if c >= 3 and len(t) >= 3
    ]

    return {
        "missing_specs": sorted(suggested_specs),
        "unknown_acronyms": unknown_acronyms,
        "weak_categories": weak_cats,
        "query_expansion_suggestions": expansion_suggestions,
        "low_conf_count": len(recent),
    }


def _category_to_specs_map() -> dict[str, set[str]]:
    """카테고리 → 핵심 spec 매핑 (갭 분석 시 크롤 대상 제안)."""
    return {
        "rach":           {"38.211", "38.213", "38.321"},
        "handover":       {"38.300", "38.331", "38.423"},
        "rlf":            {"38.300", "38.321", "38.331"},
        "throughput":     {"38.214", "38.306", "38.104"},
        "interference":   {"38.104", "38.113", "38.133"},
        "rf_calc":        {"38.104", "38.901", "38.211"},
        "rrc":            {"38.331", "36.331"},
        "mac_rlc_pdcp":   {"38.321", "38.322", "38.323"},
        "phy":            {"38.211", "38.212", "38.213", "38.214"},
        "5gc":            {"23.501", "23.502", "23.503"},
        "service_req":    {"22.261", "22.186", "22.104"},
        "deployment":     {"37.340", "38.300"},
        "lte":            {"36.211", "36.212", "36.213", "36.300", "36.331"},
        "oran":           {"O-RAN.WG2.A1AP", "O-RAN.WG3.E2AP"},  # 외부 소스
        "6g":             {"38.913", "38.866"},
        "ntn":            {"38.811", "38.821"},
        "security":       {"33.501", "33.210", "33.220"},
        "oam_qos":        {"28.541", "28.552", "28.554", "23.501"},
    }
