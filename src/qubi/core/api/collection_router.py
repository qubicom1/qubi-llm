"""Collection 라우터 — 질의 의도로 검색할 Milvus 컬렉션 자동 선택.

두 컬렉션을 운영:
- ``qubi_3gpp_docs`` (standards): 3GPP/O-RAN/IETF/ITU-R 등 공개 표준 규격
- ``qubi_company_docs`` (company): NAS 사내 문서 (규정/매뉴얼/회의록 등)

라우팅 규칙:
1) 키워드 매칭으로 1차 분류
2) 둘 다 해당하면 양쪽 모두 검색
3) 어느 쪽도 명확하지 않으면 둘 다 검색 (recall 우선)
"""

from __future__ import annotations

import re

STANDARDS_COLLECTION = "qubi_3gpp_docs"
COMPANY_COLLECTION = "qubi_company_docs"

ALL_COLLECTIONS = (STANDARDS_COLLECTION, COMPANY_COLLECTION)

# 사내 문서 의도 키워드 (대소문자 무시, 부분 매칭)
_COMPANY_KEYWORDS = (
    "사내", "회사", "우리 회사", "내규", "사규", "정책", "절차", "규정", "지침",
    "매뉴얼", "가이드라인", "운영규정", "운영 규정", "조직도", "부서",
    "결재", "휴가", "연차", "근태", "복무", "내부",
    "qubicom", "큐비콤", "qubi-llm", "내사",
    "회의록", "공지", "공지사항", "공유 폴더", "공유폴더", "nas", "NAS",
    "qms", "iso", "품질절차", "품질 절차",
    "프로젝트 계획", "납품", "고객사", "수주", "견적",
    "복리후생", "급여", "임금", "보안 정책", "보안정책",
)

# 표준 규격 의도 키워드
_STANDARDS_KEYWORDS = (
    "3gpp", "3GPP", "TS ", "TR ", "Release ", "Rel-", "rel-",
    "o-ran", "O-RAN", "RFC ", "rfc ", "IETF", "ietf", "ITU-R", "ITU-T", "ITU ",
    "5G NR", "5G-NR", "NR ", "LTE", "MIB", "SIB",
    "PDCCH", "PDSCH", "PRACH", "PUCCH", "PUSCH", "SSB", "RSRP", "RSRQ", "SINR",
    "RACH", "HARQ", "DCI", "UCI", "CSI", "BWP", "BLER", "MCS",
    "RLC", "PDCP", "MAC", "PHY", "RRC", "NGAP", "S1AP", "SCTP", "GTP",
    "AMF", "SMF", "UPF", "UDM", "PCF", "AUSF", "NRF",
)

# 표준 규격 spec 패턴 (TS 38.211, TR 38.913, RFC 9000 등)
_SPEC_PATTERNS = (
    re.compile(r"\bTS\s*\d{2}\.\d{3}\b", re.IGNORECASE),
    re.compile(r"\bTR\s*\d{2}\.\d{3}\b", re.IGNORECASE),
    re.compile(r"\bRFC\s*\d{3,5}\b", re.IGNORECASE),
    re.compile(r"\bO-?RAN\s*WG\d+\b", re.IGNORECASE),
)


def _match_any(text: str, keywords: tuple[str, ...]) -> list[str]:
    """대소문자 무시 + 부분 매칭으로 일치한 키워드 목록 반환."""
    lower = text.lower()
    return [kw for kw in keywords if kw.lower() in lower]


def _has_spec_pattern(text: str) -> bool:
    return any(p.search(text) for p in _SPEC_PATTERNS)


def route(
    query: str,
    *,
    available: tuple[str, ...] = ALL_COLLECTIONS,
) -> dict:
    """질의를 보고 어떤 컬렉션을 검색할지 결정.

    Args:
        query: 사용자 질의.
        available: 실제로 존재하는 컬렉션 목록 (없는 컬렉션은 라우팅에서 제외).

    Returns:
        dict — 디버그/가시성을 위한 라우팅 결정:
            {
                "collections": [실제 검색할 컬렉션 이름 list],
                "intent": "standards" | "company" | "both" | "ambiguous",
                "matched_company": [...],
                "matched_standards": [...],
                "spec_pattern_hit": bool,
            }
    """
    matched_company = _match_any(query, _COMPANY_KEYWORDS)
    matched_standards = _match_any(query, _STANDARDS_KEYWORDS)
    spec_hit = _has_spec_pattern(query)

    # 표준 spec 패턴이 있으면 강하게 standards 쪽
    standards_signal = bool(matched_standards) or spec_hit
    company_signal = bool(matched_company)

    if company_signal and standards_signal:
        intent = "both"
        coll = list(available)
    elif company_signal and not standards_signal:
        intent = "company"
        coll = [c for c in (COMPANY_COLLECTION, STANDARDS_COLLECTION) if c in available]
        # standards 는 폴백으로만 — 회사 컬렉션이 없으면 standards
        if COMPANY_COLLECTION in available:
            coll = [COMPANY_COLLECTION]
    elif standards_signal and not company_signal:
        intent = "standards"
        coll = [STANDARDS_COLLECTION] if STANDARDS_COLLECTION in available else list(available)
    else:
        # 어느 쪽도 명확하지 않음 — recall 우선해 둘 다 검색
        intent = "ambiguous"
        coll = list(available)

    if not coll:
        coll = list(available)  # 폴백 — 적어도 하나는 검색

    return {
        "collections": coll,
        "intent": intent,
        "matched_company": matched_company,
        "matched_standards": matched_standards,
        "spec_pattern_hit": spec_hit,
    }
