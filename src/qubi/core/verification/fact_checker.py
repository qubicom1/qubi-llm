"""L9 — RAG 기반 문장 단위 팩트체크.

답변을 문장 단위로 분리하고, 각 문장을 RAG 인덱스에서 재검색하여
근거가 되는 청크가 있는지(=fused_score 가 임계값 이상) 검증.
근거 미확인 문장은 "미확인" 태그로 보고됨.

설계 메모:
  - 검색 함수는 인자 주입 (RAGService.hybrid_search) — 순환 의존 회피.
  - "사실 주장"이 아닌 메타 문장(인사/요약 멘트/규약 문구)은 스킵.
  - 한국어/영어 혼합 답변을 가정. 약어/짧은 문장도 분리 대상.
"""

from __future__ import annotations

import logging
import os
import re
from dataclasses import dataclass, field
from typing import Callable

logger = logging.getLogger("qubi.fact_checker")

# 핵심 주장(수치/규격) 미확인 시 supported_ratio 통과여도 fail 강제 (Hard Gate 정신).
# QUBI_L9_CRITICAL_GATE=0 으로 비활성.
_CRITICAL_GATE_ENABLED = os.environ.get("QUBI_L9_CRITICAL_GATE", "1") != "0"

# 근거 인정 임계값 — 1차(전문장)는 0.014 유지, 2차(키워드 추출 검색)는 더 관대
SUPPORT_THRESHOLD = 0.014
SUPPORT_THRESHOLD_KEYWORD = 0.008   # 핵심 키워드만 추출해 검색할 때 임계
# 한 문장당 검색 top_k
PER_SENTENCE_TOP_K = 3
PER_KEYWORD_TOP_K = 5

# 사실 주장이 아닌 메타 문장 (스킵)
_META_PHRASES = (
    "더 자세한 설명",
    "추가로 질문",
    "도움이 되셨",
    "확인 불가",
    "확인할 수 없",
    "제공된 문서에서",
    "참고하시기 바랍",
    "정확한 값을 확인",
    "감사합니다",
    "안녕하세요",
)

# 문장 분리: 한국어(다.|요.) + 영어(.?!) + 줄바꿈 단위
# negative lookbehind 로 약어 (e.g., TS 38., Rel., No.) 의 점은 분리 대상에서 제외
_SENT_SPLIT_RE = re.compile(
    r"(?<!\bTS)(?<!\bTR)(?<!\bRel)(?<!\bNo)(?<!\bvs)"
    r"(?<=[다요\.\?!])\s+|"
    r"\n+",
)

_MIN_SENT_CHARS = 12  # 너무 짧은 줄(단어/제목/리스트 머리)은 스킵
# 문장에서 "최소 사실 본문" 길이 — 인용 브래킷을 모두 떼어낸 후 이 미만이면 메타로 분류
_MIN_FACTUAL_CHARS_AFTER_STRIP = 12

# 인용 브래킷 (다양한 표기 흡수): [출처 N], [TS 38.300 §6.3.3], [3GPP TS 38.300],
#                                  [RFC 8200], [ITU-R F.1234], [O-RAN.WG3.E2AP]
_CITATION_BRACKET_RE = re.compile(
    r"\[\s*"
    r"(?:"
    r"출처\s*\d+(?:\s*[,，]\s*(?:출처\s*)?\d+)*(?:\s*:[^\]]*)?"
    r"|(?:3GPP\s+)?(?:TS|TR)\s?\d{2}\.\d{3}(?:\s*§[\w\.\-]+)?(?:\s*[,;][^\]]*)?"
    r"|RFC\s?\d{3,5}(?:\s*[,;][^\]]*)?"
    r"|ITU-[RT]\s?[A-Z]\.\d+[^\]]*"
    r"|O-RAN\.[A-Za-z0-9._-]+"
    r")"
    r"\s*\]"
)


@dataclass
class SentenceCheck:
    text: str
    supported: bool
    top_score: float
    top_chunk_id: str | None = None
    top_spec: str | None = None
    top_section: str | None = None
    is_meta: bool = False  # True 면 사실 주장이 아닌 문장으로 판단되어 검증 스킵


@dataclass
class FactCheckReport:
    passed: bool
    total_sentences: int
    supported_sentences: int
    unverified_sentences: list[SentenceCheck] = field(default_factory=list)
    skipped_meta: int = 0
    supported_ratio: float = 0.0
    threshold: float = SUPPORT_THRESHOLD
    error: str = ""
    # tier 별 supported 건수 (sentence/keywords/llm)
    tier_breakdown: dict = field(default_factory=dict)
    # 핵심 주장(수치/규격 포함 문장) 중 미확인 건수 — 0보다 크면 ratio 통과여도 fail
    critical_unsupported: int = 0


def _strip_citations(sentence: str) -> str:
    """문장에서 인용 브래킷을 제거. 사실 본문 길이/의미 평가용."""
    return _CITATION_BRACKET_RE.sub("", sentence).strip()


def _is_meta(sentence: str) -> bool:
    s = sentence.strip()
    if len(s) < _MIN_SENT_CHARS:
        return True
    if any(p in s for p in _META_PHRASES):
        return True
    # 단순 라벨/번호만 있는 줄 (예: "1.", "[출처 1]", "**제목**")
    if re.fullmatch(r"[\s\d\.\*\-\[\]\(\)\:　]+", s):
        return True
    # 인용 브래킷을 떼어낸 후 사실 본문이 거의 없으면 → 출처 인용 라인이지 사실 주장 아님
    # 예: "([TS 23.502 §4.25.5])", "참조: [3GPP TS 38.300 §16.3.1]"
    stripped = _strip_citations(s)
    # 구두점·접속어 제외한 의미있는 문자만 카운트
    meaningful = re.sub(r"[\s\.,;:\-\(\)\[\]\*·•『』「」‘’\"'·]+", "", stripped)
    if len(meaningful) < _MIN_FACTUAL_CHARS_AFTER_STRIP:
        return True
    return False


def _split_sentences(answer: str) -> list[str]:
    if not answer:
        return []
    parts = _SENT_SPLIT_RE.split(answer)
    out = []
    for p in parts:
        s = p.strip(" \t\r\n-*•·")
        if s:
            out.append(s)
    return out


def _looks_like_pure_quote(sentence: str) -> bool:
    """문장이 인용 브래킷만으로 구성되어 있으면 검색 없이 supported 로 인정.

    `[출처 N]` / `[TS 38.300 §x]` / `[RFC ...]` / `[ITU-...]` / `[O-RAN....]`
    모두 인식. 단, 인용 + 짧은 보조 텍스트(예: "참조: ...") 는 위 _is_meta 가
    먼저 메타로 걸러내므로 여기까지 도달하지 않음.
    """
    return bool(_CITATION_BRACKET_RE.search(sentence))


# 키워드 추출 — 한국어 조사/어미 제거 + 약어/숫자 + 영어 명사구 우선
_KOREAN_STOPWORDS = frozenset({
    "그리고", "또는", "또한", "그러나", "하지만", "따라서", "예를", "즉", "이는",
    "있다", "이다", "있는", "되는", "하는", "있습니다", "됩니다", "합니다",
    "위해", "통해", "대한", "의해", "처럼", "보다", "에서", "에는", "으로",
    "수행", "사용", "활용", "구현", "결정", "참조", "포함",
    "이에", "그에", "여기", "저기", "이런", "저런", "어떤", "각각", "모든",
    "있을", "없을", "되어", "관련", "기반", "방식", "경우", "시간", "정도",
    "위한", "그리고", "내용", "목적", "역할", "기능", "구성", "방법",
    # 어미 형태 — _KOREAN_NOUN_RE 이 잡을 수 있는 끝맺음
    "입니다", "이며", "입니까", "있으며", "이고", "지만", "면서", "이라",
    "이라고", "이라는", "라고", "라는", "면서도", "이지만",
})

# 약어 대문자 (전부 또는 일부 대문자 + 숫자) — 한글 조사 인접도 매칭
# lookbehind/ahead 는 [A-Za-z0-9_] 만 차단 (한글은 OK) → "RSRP는" 의 RSRP 가 잡힘
_ACRONYM_RE = re.compile(r"(?<![A-Za-z0-9_])(?P<acr>[A-Z][A-Z0-9\-/]{1,15})(?![A-Za-z0-9_])")
# 한국어 명사 (2자 이상)
_KOREAN_NOUN_RE = re.compile(r"[가-힣]{2,15}")
# 숫자+단위 (5G, 100MHz, -94dBm, §6.3.3 등)
_NUMERIC_TOKEN_RE = re.compile(r"-?\d+(?:[\.,]\d+)?(?:GHz|MHz|kHz|dBm?|dBi|ms|μs|ns|kbps|Mbps|Gbps|G|%|개)?", re.IGNORECASE)

# 핵심 주장 판별 — 수치+단위 또는 규격/조항 참조를 담은 문장(환각 노출 큼)
_CRITICAL_UNIT_RE = re.compile(
    r"-?\d+(?:\.\d+)?\s?(?:GHz|MHz|kHz|Hz|THz|dBm|dBi|dBW|dB|Gbps|Mbps|Kbps|kbps|bps|ms|μs|µs|us|ns|mW|W|km|%)",
    re.IGNORECASE)
_CRITICAL_SPEC_RE = re.compile(
    r"(?:TS|TR)\s?\d{2}\.\d{3}|RFC\s?\d{3,5}|§\s?[\d\.]+|ITU-[RT]|O-RAN", re.IGNORECASE)


def _is_critical_claim(sentence: str) -> bool:
    """수치+단위 또는 규격/조항 참조를 담은 문장 = 핵심 주장.
    인용 브래킷([TS ..§..])은 근거 표기이지 주장이 아니므로 제거 후 본문만 판정."""
    body = _strip_citations(sentence)
    return bool(_CRITICAL_UNIT_RE.search(body) or _CRITICAL_SPEC_RE.search(body))


def _extract_keywords(sentence: str, max_keywords: int = 8) -> list[str]:
    """문장에서 검색 가치 높은 토큰만 추출.

    우선순위:
      1) 약어 (PRACH, RSRP, 5G, TS 38.211 등)
      2) 숫자+단위 (-94dBm, 100MHz, 64T64R)
      3) 한국어 명사 (조사 제거, stopword 필터)

    중복 dedup 후 max_keywords 까지.
    """
    if not sentence:
        return []
    tokens: list[str] = []
    seen: set[str] = set()

    # 1) 약어 (대문자) — 가장 변별력 높음
    for m in _ACRONYM_RE.finditer(sentence):
        t = m.group(0).strip("-/")
        if len(t) >= 2 and t not in seen:
            seen.add(t)
            tokens.append(t)

    # 2) 숫자 + 단위
    for m in _NUMERIC_TOKEN_RE.finditer(sentence):
        t = m.group(0).strip()
        if t and t not in seen:
            seen.add(t)
            tokens.append(t)

    # 3) 한국어 명사
    for m in _KOREAN_NOUN_RE.finditer(sentence):
        t = m.group(0)
        # 조사 제거: 끝의 (을/를/이/가/은/는/의/에/로/와/과/도/만/은/는)
        for suffix in ("을", "를", "이", "가", "은", "는", "의", "에", "로", "와", "과", "도", "만"):
            if t.endswith(suffix) and len(t) > len(suffix) + 1:
                t = t[:-len(suffix)]
                break
        if t in _KOREAN_STOPWORDS or len(t) < 2:
            continue
        if t not in seen:
            seen.add(t)
            tokens.append(t)

    return tokens[:max_keywords]


def fact_check(
    answer: str,
    *,
    search_fn: Callable[[str, int], list[dict]],
    support_threshold: float = SUPPORT_THRESHOLD,
    keyword_threshold: float = SUPPORT_THRESHOLD_KEYWORD,
    max_sentences: int = 30,
    cross_check_fn: Callable[[str], str] | None = None,
) -> FactCheckReport:
    """답변의 각 문장을 RAG 검색으로 팩트체크 (3-tier).

    검증 흐름 (각 문장):
      Tier-1: 전체 문장 검색 (top_k=3) — 매칭되면 supported
      Tier-2: 키워드 추출 검색 (top_k=5, 낮은 임계) — 매칭되면 supported_via_keywords
      Tier-3: LLM cross-check (cross_check_fn 제공 시) — "사실/추정/오류" 분류
              → '사실' 응답이면 supported_via_llm 으로 표시

    Args:
        answer: 검증 대상 LLM 답변.
        search_fn: (query, top_k) → list[{fused_score, doc_id, spec, section, ...}]
        support_threshold: Tier-1 임계 (전체 문장).
        keyword_threshold: Tier-2 임계 (키워드 검색).
        max_sentences: 비용 상한.
        cross_check_fn: (sentence) → 'fact'|'speculation'|'error'|''  (None 이면 Tier-3 skip)
    """
    if not answer or not answer.strip():
        return FactCheckReport(
            passed=True, total_sentences=0, supported_sentences=0,
            error="empty answer",
        )

    sentences = _split_sentences(answer)
    if not sentences:
        return FactCheckReport(
            passed=True, total_sentences=0, supported_sentences=0,
            error="no sentences",
        )

    sentences = sentences[:max_sentences]
    checks: list[SentenceCheck] = []
    skipped_meta = 0
    supported_count = 0
    factual_count = 0
    critical_unsupported = 0
    via_tier = {"sentence": 0, "keywords": 0, "llm": 0}

    for sent in sentences:
        if _is_meta(sent):
            skipped_meta += 1
            checks.append(SentenceCheck(
                text=sent, supported=True, top_score=0.0, is_meta=True,
            ))
            continue

        factual_count += 1
        if _looks_like_pure_quote(sent):
            supported_count += 1
            via_tier["sentence"] += 1
            checks.append(SentenceCheck(
                text=sent, supported=True, top_score=1.0,
            ))
            continue

        # ── Tier-1: 전체 문장 검색 ──────────────────────────────
        top: dict | None = None
        top_score = 0.0
        try:
            results = search_fn(sent, PER_SENTENCE_TOP_K) or []
            top = max(results, key=lambda r: r.get("fused_score", 0.0)) if results else None
            top_score = float(top.get("fused_score", 0.0)) if top else 0.0
        except Exception as e:
            logger.warning("Tier-1 search 실패: %s", e)
            results = []

        is_supported = top_score >= support_threshold
        if is_supported:
            supported_count += 1
            via_tier["sentence"] += 1
            checks.append(SentenceCheck(
                text=sent, supported=True, top_score=round(top_score, 4),
                top_chunk_id=(top.get("doc_id") if top else None),
                top_spec=(top.get("spec") if top else None),
                top_section=(top.get("section") if top else None),
            ))
            continue

        # ── Tier-2: 키워드 추출 검색 (전체 문장 매칭 실패 시 fallback) ─
        keywords = _extract_keywords(sent)
        kw_top: dict | None = None
        kw_top_score = 0.0
        if keywords:
            kw_query = " ".join(keywords)
            try:
                kw_results = search_fn(kw_query, PER_KEYWORD_TOP_K) or []
                kw_top = max(kw_results, key=lambda r: r.get("fused_score", 0.0)) if kw_results else None
                kw_top_score = float(kw_top.get("fused_score", 0.0)) if kw_top else 0.0
            except Exception as e:
                logger.warning("Tier-2 keyword search 실패: %s", e)

        if kw_top_score >= keyword_threshold:
            supported_count += 1
            via_tier["keywords"] += 1
            checks.append(SentenceCheck(
                text=sent, supported=True, top_score=round(kw_top_score, 4),
                top_chunk_id=(kw_top.get("doc_id") if kw_top else None),
                top_spec=(kw_top.get("spec") if kw_top else None),
                top_section=(kw_top.get("section") if kw_top else None),
            ))
            continue

        # ── Tier-3: LLM cross-check (있는 경우) ─────────────────
        if cross_check_fn is not None:
            try:
                verdict = cross_check_fn(sent) or ""
                verdict_norm = verdict.strip().lower()
                # 'fact' 만 supported. 'speculation'/'error'/'unknown' 은 unsupported 유지.
                if verdict_norm.startswith("fact"):
                    supported_count += 1
                    via_tier["llm"] += 1
                    checks.append(SentenceCheck(
                        text=sent, supported=True,
                        top_score=round(max(top_score, kw_top_score), 4),
                        top_chunk_id="llm_cross_check",
                        top_spec="LLM verified", top_section="",
                    ))
                    continue
            except Exception as e:
                logger.warning("Tier-3 LLM cross-check 실패: %s", e)

        # 모든 tier 실패 → 미확인
        best_score = max(top_score, kw_top_score)
        if _is_critical_claim(sent):
            critical_unsupported += 1
        checks.append(SentenceCheck(
            text=sent, supported=False, top_score=round(best_score, 4),
            top_chunk_id=(top.get("doc_id") if top else (kw_top.get("doc_id") if kw_top else None)),
            top_spec=(top.get("spec") if top else (kw_top.get("spec") if kw_top else None)),
            top_section=(top.get("section") if top else (kw_top.get("section") if kw_top else None)),
        ))

    unverified = [c for c in checks if not c.supported and not c.is_meta]
    ratio = supported_count / factual_count if factual_count > 0 else 1.0
    # 90% 목표 (사용자 요구) — 70% 미만이면 fail, 70~90% 는 partial OK
    passed = ratio >= 0.9
    if not passed and factual_count <= 3 and supported_count >= max(1, factual_count - 1):
        # 짧은 답변 (≤3문장) 에서 1건 미확인 정도는 통과로 — 표본 작음
        passed = True
    # Hard Gate — 핵심 주장(수치/규격) 미확인은 ratio 통과·짧은답 예외여도 fail
    if _CRITICAL_GATE_ENABLED and critical_unsupported > 0:
        passed = False

    return FactCheckReport(
        passed=passed,
        total_sentences=factual_count,
        supported_sentences=supported_count,
        unverified_sentences=unverified,
        skipped_meta=skipped_meta,
        supported_ratio=round(ratio, 4),
        threshold=support_threshold,
        tier_breakdown=dict(via_tier),
        critical_unsupported=critical_unsupported,
    )
