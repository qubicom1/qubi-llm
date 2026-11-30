#!/usr/bin/env python3
"""통합 약어 자동 수집.

소스:
  1. 3GPP TR 21.905 (기존 parse_tr21905.py 재활용) → acronym_registry_official.py
  2. IETF RFC 본문의 'Abbreviations/Acronyms' 블록 → acronym_registry_ietf.py
  3. O-RAN 코퍼스(data/raw/oran/*.txt) 본문에서 ALL-CAPS 토큰 빈도 기반 → acronym_registry_oran.py

KNOWN_3GPP_ACRONYMS union 에 IETF/O-RAN 도 자동 포함되도록 acronym_registry.py
의 import를 동적으로 찾아 쓴다.

크론: 매주 월요일 04:30 에 실행.
"""
from __future__ import annotations

import logging
import re
import subprocess
import sys
import time
from collections import Counter
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(PROJECT_ROOT / "src"))

VERIF_DIR = PROJECT_ROOT / "src" / "qubi" / "core" / "verification"
IETF_DIR = PROJECT_ROOT / "data" / "raw" / "ietf"
ORAN_DIR = PROJECT_ROOT / "data" / "raw" / "oran"
TEXTBOOK_DIR = PROJECT_ROOT / "data" / "raw" / "textbook"

_ACR_TOKEN = re.compile(r"^[A-Z0-9][A-Z0-9/+\-]{1,14}[A-Z0-9]$")
# ALL-CAPS 단어 (3~12자) 후보
_ALLCAPS = re.compile(r"\b([A-Z][A-Z0-9/\-]{1,14}[A-Z0-9])\b")

# 확실한 false positives (일반 영어/조직명/버전 표기)
FP_TOKENS: set[str] = {
    "THE", "AND", "FOR", "NOT", "ARE", "CAN", "HAS", "HAD", "BUT", "ALL",
    "ANY", "OUR", "YOU", "YES", "NO", "GET", "SET", "USE", "RUN", "END", "NEW",
    "OLD", "WHO", "WHY", "HOW", "WHEN", "WHERE", "WHAT", "SAME", "ALSO", "WELL",
    "OVER", "SOME", "MOST", "MANY", "EACH", "FROM", "THEN", "THIS", "THAT",
    "THESE", "THOSE", "WITH", "WITHOUT", "MAY", "MUST", "WILL", "SHALL",
    "SHOULD", "WOULD", "COULD", "TO", "OF", "IN", "IS", "IT", "AT", "ON", "OR",
    # 대문자 업계 용어(이미 공식 약어 아님)
    "TRUE", "FALSE", "NULL", "NONE", "NONE", "VOID", "FREE",
    # RFC 문서 자주 등장하는 일반 대문자
    "RFC", "IESG", "IAB", "IRTF", "IANA",  # RFC는 레지스트리에 별도 패턴으로 처리
    "MUST", "MAY", "REQUIRED",
    # 단위
    "MBPS", "GBPS", "KBPS", "HZ", "KHZ", "MHZ", "GHZ",
}

logger = logging.getLogger("acronym_harvest")


def harvest_tr21905() -> set[str]:
    """기존 parser 재실행 → OFFICIAL_3GPP_ACRONYMS 읽기."""
    script = PROJECT_ROOT / "scripts" / "parse_tr21905.py"
    try:
        subprocess.run(
            [sys.executable, str(script)],
            check=True, cwd=str(PROJECT_ROOT),
            capture_output=True, timeout=120,
        )
    except Exception as e:
        logger.warning("parse_tr21905 실패: %s", e)
    # 결과 읽기
    try:
        from qubi.core.verification.acronym_registry_official import OFFICIAL_3GPP_ACRONYMS
        return set(OFFICIAL_3GPP_ACRONYMS)
    except Exception:
        return set()


def harvest_ietf() -> set[str]:
    """IETF RFC 본문에서 'Abbreviations' 또는 'Acronyms' 섹션 추출.

    섹션 없으면 본문 ALL-CAPS 토큰 빈도 ≥3 으로 fallback.
    """
    if not IETF_DIR.exists():
        return set()
    acronyms: set[str] = set()
    # Abbreviation/Acronym 섹션 헤더 검출
    hdr = re.compile(
        r"^(?:\d+(?:\.\d+)*\.?\s+)?(?:[Aa]bbreviations|[Aa]cronyms(?:\s+and\s+[Ii]nitialisms)?)\b",
        re.MULTILINE,
    )
    # 섹션 내부 "ABC  Definition" 패턴 (RFC 본문 스타일)
    line_pat = re.compile(
        r"^\s*([A-Z][A-Z0-9/\-]{1,14}[A-Z0-9])\s{2,}([A-Z].{2,})\s*$",
        re.MULTILINE,
    )
    token_counter: Counter = Counter()
    for f in sorted(IETF_DIR.glob("*.txt")):
        try:
            text = f.read_text(encoding="utf-8", errors="replace")
        except Exception:
            continue
        # 1) Abbreviations 섹션 우선
        m = hdr.search(text)
        if m:
            rest = text[m.end():m.end() + 8000]
            for lm in line_pat.finditer(rest):
                tok = lm.group(1)
                if tok in FP_TOKENS or not _ACR_TOKEN.match(tok):
                    continue
                acronyms.add(tok)
        # 2) 전체 본문에서 후보 수집 (빈도 합산용)
        for lm in _ALLCAPS.finditer(text):
            tok = lm.group(1)
            if tok in FP_TOKENS or len(tok) < 3 or not _ACR_TOKEN.match(tok):
                continue
            token_counter[tok] += 1

    # 3) 빈도 ≥5 인 ALL-CAPS 토큰 중 Abbreviations 에 없던 것도 포함
    for tok, cnt in token_counter.most_common(1000):
        if cnt >= 5:
            acronyms.add(tok)
    return acronyms


def harvest_oran() -> set[str]:
    """O-RAN 코퍼스 + textbook 에서 ALL-CAPS + O-RAN 특이 약어 추출.

    빈도 ≥3 기반. 스펙 번호("38.211"), 버전 토큰 등은 false-positive 필터로 제외.
    """
    acronyms: set[str] = set()
    token_counter: Counter = Counter()

    for d in (ORAN_DIR, TEXTBOOK_DIR):
        if not d.exists():
            continue
        for f in sorted(d.glob("*.txt")):
            try:
                text = f.read_text(encoding="utf-8", errors="replace")
            except Exception:
                continue
            for lm in _ALLCAPS.finditer(text):
                tok = lm.group(1)
                if tok in FP_TOKENS or len(tok) < 2 or not _ACR_TOKEN.match(tok):
                    continue
                # 숫자만 혹은 버전 토큰 제외
                if tok.replace("-", "").replace("/", "").isdigit():
                    continue
                token_counter[tok] += 1

    # O-RAN 특이 약어는 빈도 ≥3 이면 포함
    for tok, cnt in token_counter.most_common(2000):
        if cnt >= 3:
            acronyms.add(tok)
    return acronyms


def write_registry(path: Path, varname: str, acronyms: set[str], source: str) -> None:
    sorted_acr = sorted(acronyms)
    lines = [
        f'"""자동 수집된 공식 약어 ({source}). 수동 수정 금지.',
        "",
        f"출처: {source}. 갱신 시 `scripts/data/harvest_acronyms.py` 재실행.",
        f"총 {len(sorted_acr)}개 약어.",
        '"""',
        "",
        "from __future__ import annotations",
        "",
        f"{varname}: frozenset[str] = frozenset({{",
    ]
    for i in range(0, len(sorted_acr), 10):
        batch = sorted_acr[i:i + 10]
        lines.append("    " + ", ".join(repr(a) for a in batch) + ",")
    lines.append("})")
    lines.append("")
    path.write_text("\n".join(lines), encoding="utf-8")


def main() -> int:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        handlers=[
            logging.FileHandler(PROJECT_ROOT / "logs" / "acronym_harvest.log", encoding="utf-8"),
            logging.StreamHandler(sys.stdout),
        ],
    )
    t0 = time.time()
    logger.info("=== Auto Acronym Harvest ===")

    tr = harvest_tr21905()
    logger.info("TR 21.905: %d acronyms", len(tr))

    ietf = harvest_ietf()
    logger.info("IETF RFC: %d acronyms", len(ietf))
    if ietf:
        write_registry(
            VERIF_DIR / "acronym_registry_ietf.py",
            "IETF_ACRONYMS",
            ietf,
            "IETF RFC corpus (data/raw/ietf)",
        )

    oran = harvest_oran()
    logger.info("O-RAN corpus: %d acronyms", len(oran))
    if oran:
        write_registry(
            VERIF_DIR / "acronym_registry_oran.py",
            "ORAN_ACRONYMS",
            oran,
            "O-RAN + textbook corpus",
        )

    union = tr | ietf | oran
    logger.info("TOTAL union (TR+IETF+O-RAN): %d unique acronyms", len(union))
    logger.info("DONE in %.1fs", time.time() - t0)
    return 0


if __name__ == "__main__":
    sys.exit(main())
