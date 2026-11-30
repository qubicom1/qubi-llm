"""L2 수치/단위 검증기.

답변에 포함된 주파수, 전력, 대역폭, 처리량 등의 수치를 추출해
(1) 도메인별 유효 범위 내인지, (2) RAG 소스 문서의 수치와 일치하는지 검증한다.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field


@dataclass
class NumericalCheck:
    """수치 검증 항목."""

    value: float
    unit: str
    context: str
    valid: bool
    expected_range: tuple[float, float] | None = None
    issue: str | None = None
    source_match: bool | None = None  # True=소스에 동일 수치 존재, False=불일치


@dataclass
class NumericalReport:
    """L2 검증 종합 결과."""

    passed: bool
    score: float  # 0.0 ~ 1.0
    checks: list[NumericalCheck] = field(default_factory=list)
    mismatched: list[NumericalCheck] = field(default_factory=list)


# 통신 도메인 수치 유효 범위 (단위별 최소/최대)
# 참고: 3GPP TS 38.101, ITU-R P.525 등
_VALID_RANGES: dict[str, tuple[float, float]] = {
    # 주파수
    "khz": (0.3, 300_000.0),          # 300 kHz ~ 300 MHz (LF~VHF)
    "mhz": (0.3, 300_000.0),          # 실질적 통신 대역
    "ghz": (0.0003, 300.0),           # 0.3 MHz ~ 300 GHz
    # 전력
    "dbm": (-174.0, 60.0),            # thermal noise floor ~ high power PA
    "dbw": (-144.0, 30.0),
    "w":   (0.0, 1_000.0),
    "mw":  (0.0, 1_000_000.0),
    # 이득/손실 — base 범위는 물리적으로 가능한 최대치 (MAPL 링크 버짓은 170~180dB 까지).
    # 세부 의미(RSRQ/SINR/PathLoss/Gain)는 context-aware 분기(_DB_CONTEXT_RANGES)로 좁힘.
    "db":  (-200.0, 250.0),           # path loss(MAPL) 최대 180dB 넘어 장거리 위성링크도 포함
    "dbi": (-10.0, 80.0),             # antenna gain
    # 대역폭 — 5G NR CBW 범위
    # (NR FR1 최대 100 MHz, FR2 최대 400 MHz; LTE 최대 20 MHz/CC)
    "bw_mhz": (0.1, 2000.0),
    # 처리량
    "bps":  (1.0, 1e14),
    "kbps": (0.001, 1e11),
    "mbps": (0.000_001, 1e8),
    "gbps": (1e-9, 1e5),
    # 거리
    "m":   (0.0, 1e7),
    "km":  (0.0, 40_000.0),
    # 시간 / 주기
    "ms":  (0.0, 86_400_000.0),
    "us":  (0.0, 1e12),
    "ns":  (0.0, 1e15),
    # 비율
    "%":   (0.0, 100.0),
}

# Context 기반 dB/dBm 유효 범위 — 수치 주변 40자 context 에 패턴이 보이면
# 더 좁은 기대 범위를 적용한다 (우선순위 상위→하위 순서대로 match).
# 없으면 _VALID_RANGES 의 기본값 사용.
#
# Note: Python `re.\b` 는 word/non-word 경계를 사용 — 한글이 word char 라
# "EIRP는" 같은 표현에서 boundary 가 발생하지 않음. lookaround 로 명시적 처리.
_NB = r"(?<![A-Za-z0-9])"  # before-acronym non-boundary (Latin alnum 아닌 것 — 한글 OK)
_NA = r"(?![A-Za-z0-9])"   # after-acronym non-boundary

_DB_CONTEXT_RANGES: list[tuple[re.Pattern, tuple[float, float]]] = [
    # Path loss / MAPL / 링크 버짓 — 50~200 dB
    (re.compile(
        rf"{_NB}MAPL{_NA}|{_NB}MCL{_NA}|path\s*loss|pathloss|propagation\s*loss|"
        r"경로\s*손실|전파\s*손실|링크\s*버짓|link\s*budget|coupling\s*loss",
        re.IGNORECASE), (50.0, 200.0)),
    # RSRQ — 3GPP TS 38.133 §10 측정 범위 -20..-3 dB
    (re.compile(rf"{_NB}RSRQ{_NA}|{_NB}SS-?RSRQ{_NA}|{_NB}CSI-?RSRQ{_NA}",
                re.IGNORECASE), (-20.0, -3.0)),
    # SINR/SNR/CINR — 일반적 운용 범위 -10..40 dB
    (re.compile(rf"{_NB}SS-?SINR{_NA}|{_NB}CSI-?SINR{_NA}|{_NB}SINR{_NA}|"
                rf"{_NB}SNR{_NA}|{_NB}CINR{_NA}|{_NB}EsNo{_NA}|{_NB}EbNo{_NA}",
                re.IGNORECASE), (-10.0, 40.0)),
    # Antenna gain — -10..80 dBi 와 동일 (dB로 쓰이는 경우)
    (re.compile(rf"antenna\s*gain|{_NB}gain{_NA}|안테나\s*이득|beamforming\s*gain|"
                rf"{_NB}BF\s*gain|array\s*gain", re.IGNORECASE), (-10.0, 80.0)),
]

_DBM_CONTEXT_RANGES: list[tuple[re.Pattern, tuple[float, float]]] = [
    # RSRP — 3GPP TS 38.133 §10 측정 범위 -140..-44 dBm
    (re.compile(rf"{_NB}RSRP{_NA}|{_NB}SS-?RSRP{_NA}|{_NB}CSI-?RSRP{_NA}",
                re.IGNORECASE), (-140.0, -44.0)),
    # RSSI — 대역폭 의존이지만 실무 -120..-30 dBm
    (re.compile(rf"{_NB}RSSI{_NA}|carrier\s*RSSI", re.IGNORECASE), (-120.0, -30.0)),
    # EIRP — Effective Isotropic Radiated Power; 0..80 dBm
    # (mmWave 빔포밍 EIRP 60~75 dBm, FR2 위성 ~80 dBm)
    (re.compile(rf"{_NB}EIRP{_NA}|{_NB}ERP{_NA}|effective\s*isotropic|effective\s*radiated",
                re.IGNORECASE), (0.0, 80.0)),
    # 송신전력 / 출력 — 0..60 dBm (UE 23dBm ~ gNB 대형 BTS 60dBm)
    (re.compile(rf"output\s*power|tx\s*power|transmit\s*power|"
                rf"송신\s*전력|출력|{_NB}Pmax{_NA}|PC1|PC2|PC3|PC4|PC5",
                re.IGNORECASE), (0.0, 60.0)),
]


def _pick_db_range(
    unit_key: str,
    context: str,
    base_ranges: dict[str, tuple[float, float]],
) -> tuple[float, float] | None:
    """dB/dBm 수치에 대해 context 기반 좁은 범위 선택. 없으면 base로 fallback."""
    if not context:
        return base_ranges.get(unit_key)
    if unit_key == "db":
        for pat, rng in _DB_CONTEXT_RANGES:
            if pat.search(context):
                return rng
    elif unit_key == "dbm":
        for pat, rng in _DBM_CONTEXT_RANGES:
            if pat.search(context):
                return rng
    return base_ranges.get(unit_key)

# 단위 정규화 (케이스 통합 + 유니코드 μ → u)
_UNIT_CANONICAL = {
    "hz": "hz",
    "khz": "khz", "kHz": "khz",
    "mhz": "mhz", "MHz": "mhz",
    "ghz": "ghz", "GHz": "ghz",
    "thz": "thz",
    "dbm": "dbm", "dBm": "dbm",
    "dbw": "dbw", "dBW": "dbw",
    "dbi": "dbi", "dBi": "dbi",
    "db":  "db",  "dB":  "db",
    "w":   "w",   "W":   "w",
    "mw":  "mw",  "mW":  "mw",
    "bps": "bps", "kbps": "kbps", "mbps": "mbps", "gbps": "gbps",
    "Kbps": "kbps", "Mbps": "mbps", "Gbps": "gbps",
    "m":   "m",
    "km":  "km",  "Km":  "km",
    "ms":  "ms",
    "us":  "us",  "μs":  "us",  "µs":  "us",
    "ns":  "ns",
    "%":   "%",
}

# 숫자 + 단위 패턴 (예: "100 MHz", "-110dBm", "3.5 GHz", "15 kHz")
_NUM_UNIT_RE = re.compile(
    r"""(?<![A-Za-z0-9_\.])         # 앞에 영숫자/점 없어야 함
        (?P<value>-?\d+(?:\.\d+)?)   # 숫자 (정수/소수)
        \s*
        (?P<unit>
          GHz|MHz|kHz|Hz|THz|
          dBm|dBW|dBi|dB|
          Gbps|Mbps|Kbps|kbps|Mbps|Gbps|bps|
          mW|W|
          km|Km|
          μs|µs|us|ms|ns|
          %
        )
        (?![A-Za-z])                 # 뒤에 영문자 없어야 함 (단위 혼동 방지)
    """,
    re.VERBOSE,
)

# 범위 값 패턴 (예: "1~3 km", "1-3km", "between 1 and 3 km")
# 매칭되는 문자열 범위에 위치한 수치는 L2 검증 대상에서 제외 (FP 회피)
_RANGE_PATTERN = re.compile(
    r"""
      (?:
        # X~Y unit   or   X-Y unit
        \d+(?:\.\d+)? \s* [~\-−–—/] \s* \d+(?:\.\d+)?
        \s* (?:GHz|MHz|kHz|Hz|THz|dBm|dBW|dBi|dB|
              Gbps|Mbps|Kbps|kbps|bps|mW|W|km|Km|
              μs|µs|us|ms|ns|%)
      )
      |
      (?:
        # "between X and Y unit"  or  "X 부터 Y unit"
        (?:between|from|약|대략)\s+\d+(?:\.\d+)?\s+(?:and|to|부터|~)\s+\d+(?:\.\d+)?
      )
    """,
    re.VERBOSE | re.IGNORECASE,
)


def _is_inside_range(text: str, pos: int) -> bool:
    """주어진 위치의 수치가 범위 표현 안에 있는지 확인."""
    for m in _RANGE_PATTERN.finditer(text):
        if m.start() <= pos <= m.end():
            return True
    return False


# 널리 알려진 셀룰러 주파수 대역 — RAG 소스에 없어도 상식 수준으로 통과시킨다.
# (단위 정규화 후 값, 허용 오차 3%)
# 참고: 3GPP TS 38.101-1/2 (NR FR1/FR2 bands), LTE commercial bands
_WELL_KNOWN_FREQS: dict[str, tuple[float, ...]] = {
    "mhz": (
        # Sub-GHz 상용 대역
        380.0, 410.0, 450.0, 600.0, 700.0, 750.0, 800.0, 850.0, 900.0,
        # Low-band
        1400.0, 1500.0, 1700.0, 1800.0, 1900.0, 2000.0, 2100.0, 2300.0,
        2400.0, 2500.0, 2600.0, 2700.0,
        # Mid-band / C-band
        3300.0, 3400.0, 3500.0, 3600.0, 3700.0, 3800.0, 3900.0,
        4200.0, 4400.0, 4700.0, 4800.0, 4900.0, 5000.0, 5150.0, 5200.0,
        5500.0, 5800.0, 5900.0, 6000.0, 6425.0, 7000.0, 7125.0,
    ),
    "ghz": (
        # Sub-GHz → MHz 단위가 일반적이지만 사용자 답변에서 GHz로 표현 가능
        0.45, 0.6, 0.7, 0.75, 0.8, 0.85, 0.9,
        # Low/Mid-band in GHz
        1.4, 1.5, 1.7, 1.8, 1.9, 2.0, 2.1, 2.3, 2.4, 2.5, 2.6, 2.7,
        3.3, 3.4, 3.5, 3.6, 3.7, 3.8, 3.9,
        4.2, 4.4, 4.7, 4.8, 4.9, 5.0, 5.15, 5.2, 5.5, 5.8, 5.9, 6.0,
        6.425, 7.0, 7.125,
        # mmWave (FR2)
        24.0, 24.25, 24.5, 26.0, 27.0, 27.5, 28.0, 29.5, 30.0,
        37.0, 37.5, 39.0, 40.0, 40.5, 43.5, 47.0, 47.2, 48.0, 48.2,
        # Sub-THz / D-band / THz 상용 후보
        50.4, 52.6, 57.0, 60.0, 66.0, 71.0, 76.0, 81.0, 86.0, 92.0,
        100.0, 110.0, 114.25, 120.0, 130.0, 140.0, 150.0, 170.0, 200.0,
        220.0, 275.0, 300.0, 450.0, 600.0, 1000.0,
    ),
    # 표준 OFDM SCS (TS 38.211) — 15/30/60/120/240/480/960 kHz
    # + LTE SCS 7.5 kHz (MBSFN)
    "khz": (7.5, 15.0, 30.0, 60.0, 120.0, 240.0, 480.0, 960.0),
    # NR Channel Bandwidth (TS 38.101-1 §5.3.5)
    "bw_mhz": (
        1.4, 3.0, 5.0, 10.0, 15.0, 20.0, 25.0, 30.0, 40.0, 50.0,
        60.0, 70.0, 80.0, 90.0, 100.0, 200.0, 400.0, 800.0, 1600.0, 2000.0,
    ),
    # THz: 6G 후보 대역 (IMT-2030)
    "thz": (0.1, 0.14, 0.3, 0.45, 0.6, 1.0, 3.0, 10.0),
}

# 널리 알려진 표준/상용 비주파수 수치 — 소스 대조 대상에서 제외
_WELL_KNOWN_MISC: dict[str, tuple[float, ...]] = {
    # UE Power Class (TS 38.101-1 §6.2, TS 36.101 §6.2): PC1~PC5 in dBm
    "dbm": (23.0, 26.0, 29.0, 33.0, 35.0, -174.0, -100.0),
    # LTE/NR resource block count: 100 RB @ 20MHz, 273 RB @ 100MHz etc (무단위로 처리)
    # OFDM symbol period, subframe duration
    "ms": (0.125, 0.25, 0.5, 1.0, 10.0, 20.0, 40.0, 160.0, 320.0, 640.0),
    "us": (66.67, 71.4, 133.3, 1000.0),
    # typical packet delay budget (ms) — 5QI std values (TS 23.501 table 5.7.4-1)
    # 이미 ms 에 포함
}

_WELL_KNOWN_TOL_PCT = 3.0


def _is_well_known_freq(value: float, unit: str) -> bool:
    """상용 셀룰러/표준 주파수 대역에 포함되는지 (±3% 허용)."""
    cands = _WELL_KNOWN_FREQS.get(unit)
    if not cands:
        return False
    tol = max(abs(value) * _WELL_KNOWN_TOL_PCT / 100.0, 1e-6)
    return any(abs(value - c) <= tol for c in cands)


def _is_well_known_misc(value: float, unit: str) -> bool:
    """상용/표준으로 알려진 非주파수 수치 (UE power, OFDM 심볼 길이 등)."""
    cands = _WELL_KNOWN_MISC.get(unit)
    if not cands:
        return False
    tol = max(abs(value) * _WELL_KNOWN_TOL_PCT / 100.0, 1e-6)
    return any(abs(value - c) <= tol for c in cands)


# 로그 단위(dB/dBm/dBi/dBW)는 퍼센트 비교가 물리적으로 부적절 → 절대오차(±0.5 dB) 사용.
# 그 외 단위는 기존 상대 tolerance_pct 유지. (L2 개선)
_ABS_TOL_UNITS = {"db", "dbm", "dbi", "dbw"}
_ABS_TOL_DB = 0.5


def _source_match_tol(unit: str, target: float, tolerance_pct: float) -> float:
    """소스 대조 허용오차 — 로그 단위는 절대(±0.5dB), 그 외는 상대(%)."""
    if unit in _ABS_TOL_UNITS:
        return _ABS_TOL_DB
    return max(abs(target) * tolerance_pct / 100.0, 1e-6)


def _extract_query_numerics(query: str | None) -> set[tuple[float, str]]:
    """사용자 질문에서 언급된 (값, 단위) 쌍을 추출해 검증 skip set 으로 사용.

    답변이 질문의 수치를 그대로 반복한 경우는 할루시네이션이 아니므로
    L2 소스 대조 대상에서 제외한다.
    """
    if not query:
        return set()
    out: set[tuple[float, str]] = set()
    for m in _NUM_UNIT_RE.finditer(query):
        try:
            v = float(m.group("value"))
        except ValueError:
            continue
        u = _UNIT_CANONICAL.get(m.group("unit"), m.group("unit").lower())
        out.add((round(v, 6), u))
    return out


def _matches_query_numeric(value: float, unit: str,
                            query_nums: set[tuple[float, str]],
                            tol_pct: float = 1.0) -> bool:
    """질문 수치와 ±tol_pct 이내로 일치하는지."""
    if not query_nums:
        return False
    tol = max(abs(value) * tol_pct / 100.0, 1e-6)
    for q_val, q_unit in query_nums:
        if q_unit == unit and abs(q_val - value) <= tol:
            return True
    return False


class NumericalVerifier:
    """통신 도메인 수치 정합성 및 소스 대조 검증기."""

    def __init__(self, valid_ranges: dict[str, tuple[float, float]] | None = None) -> None:
        self._valid_ranges = {**_VALID_RANGES, **(valid_ranges or {})}

    # ------------------------------------------------------------------
    # 추출
    # ------------------------------------------------------------------
    def extract_numerical_claims(self, text: str) -> list[NumericalCheck]:
        """텍스트에서 수치+단위 주장을 추출. 범위 표현 내 수치는 제외."""
        if not text:
            return []
        claims: list[NumericalCheck] = []
        seen: set[tuple[float, str]] = set()
        for m in _NUM_UNIT_RE.finditer(text):
            # 범위 표현 ("1~3 km", "between 1 and 3 km") 내 수치는 검증 대상 제외
            if _is_inside_range(text, m.start()):
                continue
            try:
                value = float(m.group("value"))
            except ValueError:
                continue
            raw_unit = m.group("unit")
            unit = _UNIT_CANONICAL.get(raw_unit, raw_unit.lower())
            key = (round(value, 6), unit)
            if key in seen:
                continue
            seen.add(key)
            # 수치 주변 맥락 추출 (최대 40자 전후)
            start = max(0, m.start() - 40)
            end = min(len(text), m.end() + 40)
            context = text[start:end].replace("\n", " ").strip()
            claims.append(NumericalCheck(
                value=value,
                unit=unit,
                context=context,
                valid=True,
            ))
        return claims

    # ------------------------------------------------------------------
    # 범위 검증
    # ------------------------------------------------------------------
    def verify_range(self, value: float, unit: str, context: str = "") -> NumericalCheck:
        """수치가 도메인 유효 범위 내에 있는지 검증.

        dB / dBm 은 context 에 RSRP/RSRQ/SINR/MAPL 등 용도 표지어가 있으면
        더 좁은 전용 범위를 적용한다 (_DB_CONTEXT_RANGES / _DBM_CONTEXT_RANGES).
        없으면 _VALID_RANGES 기본값(넓은 물리 범위)을 사용.
        """
        unit_key = _UNIT_CANONICAL.get(unit, unit.lower())
        if unit_key in ("db", "dbm"):
            rng = _pick_db_range(unit_key, context, self._valid_ranges)
        else:
            rng = self._valid_ranges.get(unit_key)
        if rng is None:
            return NumericalCheck(
                value=value, unit=unit_key, context=context, valid=True,
                expected_range=None,
            )
        lo, hi = rng
        valid = lo <= value <= hi
        issue = None if valid else (
            f"{value} {unit_key} is outside valid range [{lo}, {hi}]"
        )
        return NumericalCheck(
            value=value, unit=unit_key, context=context, valid=valid,
            expected_range=rng, issue=issue,
        )

    # ------------------------------------------------------------------
    # 소스 대조
    # ------------------------------------------------------------------
    def verify_against_sources(
        self,
        claim: NumericalCheck,
        sources: list[dict],
        *,
        tolerance_pct: float = 10.0,
    ) -> NumericalCheck:
        """답변의 수치가 표준 파라미터 DB 또는 소스 문서 내 수치와 일치하는지 대조.

        검증 순서:
          0차 (NEW): **표준 파라미터 DB 매칭** — eDRX/DRX/SSB 주기/SCS/MCS/CQI 등
                3GPP 표준 정의값과 ±0.5% 일치하면 즉시 source_match=True (RAG 불필요)
          1차: 정확 매칭 (±tolerance_pct)
          2차: 근접 범위 (±20%) — 단정 보류, source_match=None
          3차: 스케일/값 완전 다름 → source_match=False (감점 사유)

        자동 학습:
          소스 매칭 (1차) 시 (value, unit) 쌍을 standard_params 학습 후보로 보고.
          같은 값이 임계 횟수 누적되면 표준 DB 로 자동 승급.
        """
        target = claim.value
        unit = claim.unit

        # ── 0차: 표준 파라미터 DB 매칭 ──────────────────────────────────
        try:
            from .standard_params import lookup as _std_lookup
            std_hit = _std_lookup(target, unit, claim.context)
            if std_hit is not None:
                claim.source_match = True
                claim.issue = None
                # 디버그/감사용 — issue 자리에 소스 정보 (감점 안 됨)
                claim.context = (claim.context + f" [std:{std_hit['category']}]")[:400]
                return claim
        except Exception as _e:
            # standard_params import 실패해도 RAG 대조는 진행
            pass

        if not sources:
            claim.source_match = None
            return claim

        # 소스 내 동일 단위 수치 모두 추출
        source_numbers: list[float] = []
        for src in sources:
            text = " ".join(str(src.get(k, "")) for k in ("content", "title", "section"))
            for m in _NUM_UNIT_RE.finditer(text):
                try:
                    v = float(m.group("value"))
                except ValueError:
                    continue
                u = _UNIT_CANONICAL.get(m.group("unit"), m.group("unit").lower())
                if u == unit:
                    source_numbers.append(v)

        if not source_numbers:
            # 소스에 해당 단위 수치가 전혀 없음 → 대조 불가 (중립)
            claim.source_match = None
            return claim

        # 1차: 정확 매칭 (단위 타입별 허용오차 — 로그단위는 절대 ±0.5dB)
        tol = _source_match_tol(unit, target, tolerance_pct)
        exact_match = any(abs(v - target) <= tol for v in source_numbers)
        if exact_match:
            claim.source_match = True
            # ── 자동 학습 — 표준 DB 후보로 보고 ────────────────────────
            try:
                from .standard_params import report_rag_match
                report_rag_match(target, unit, context=claim.context,
                                 category_hint="auto")
            except Exception:
                pass
            return claim

        # 2차: "같은 스케일" 근접 범위 — 20% 이내 (저평가 FP 회피)
        near_threshold = max(abs(target) * 0.20, 1.0)
        near_match = any(abs(v - target) <= near_threshold for v in source_numbers)
        if near_match:
            claim.source_match = None
            return claim

        # 3차: 스케일이 다르거나 값이 완전히 다름 → 불일치로 판정
        claim.source_match = False
        closest = min(source_numbers, key=lambda v: abs(v - target))
        claim.issue = (
            f"Answer value {target} {unit} does not match source values "
            f"(closest: {closest} {unit}, within ±{tolerance_pct}%)"
        )
        return claim

    # ------------------------------------------------------------------
    # 단위 일관성
    # ------------------------------------------------------------------
    def verify_unit_consistency(self, text: str) -> list[NumericalCheck]:
        """텍스트 내 단위가 물리적으로 혼용되지 않았는지 검증.

        예: "100 MHz 대역폭"과 "100 GHz 대역폭"이 같은 문맥에서 동시 등장 시 플래그.
        """
        if not text:
            return []
        claims = self.extract_numerical_claims(text)
        # 현재는 범위 검증만 재수행 (향후 더 정교한 상호 일관성 체크 확장 가능)
        return [self.verify_range(c.value, c.unit, c.context) for c in claims]

    # ------------------------------------------------------------------
    # 전체 실행
    # ------------------------------------------------------------------
    def verify_all(
        self,
        text: str,
        sources: list[dict] | None = None,
        *,
        tolerance_pct: float = 10.0,
        query: str | None = None,
    ) -> NumericalReport:
        """답변 전체에 대해 L2 수치 검증을 수행.

        FP 회피 규칙 (v2):
          (A) **사용자 질문(query)에 포함된 수치는 L2 검증 대상에서 완전 제외**
              (range check도 skip — claims 자체에 추가하지 않음). 사용자가 언급한
              수치를 답변이 인용·되풀이 하는 것은 할루시네이션이 아니므로.
          (B) 널리 알려진 셀룰러/표준 주파수 대역 + NR CBW + UE power class dBm 등
              상식 수준 수치는 RAG 소스에 없어도 감점하지 않음 (source_match=None).
          위 (B) 의 경우 `verify_range` (물리 범위 체크)는 적용되지만
          `source_match` 는 평가하지 않는다.
        """
        claims = self.extract_numerical_claims(text)
        query_nums = _extract_query_numerics(query)
        checked: list[NumericalCheck] = []
        for c in claims:
            # (A) 사용자 질문 수치 → L2 완전 제외
            if _matches_query_numeric(c.value, c.unit, query_nums):
                continue

            # 1단계: 범위 검증 (물리적 유효성만 — 항상 적용)
            ranged = self.verify_range(c.value, c.unit, c.context)

            # 2단계: 소스 대조 — skip 조건 체크
            skip_source_check = (
                _is_well_known_freq(c.value, c.unit)
                or _is_well_known_misc(c.value, c.unit)
            )

            if sources and not skip_source_check:
                ranged = self.verify_against_sources(
                    ranged, sources, tolerance_pct=tolerance_pct,
                )
            else:
                # 상식 대역 → 중립 처리 (source_match=None)
                ranged.source_match = None

            checked.append(ranged)

        mismatched = [
            c for c in checked
            if (not c.valid) or (c.source_match is False)
        ]

        # 점수: (통과 수치) / (전체 수치), 소스 대조 가능했던 것만 카운트
        if not checked:
            score = 1.0
        else:
            ok = sum(
                1 for c in checked
                if c.valid and c.source_match is not False
            )
            score = ok / len(checked)

        return NumericalReport(
            passed=len(mismatched) == 0,
            score=round(score, 4),
            checks=checked,
            mismatched=mismatched,
        )
