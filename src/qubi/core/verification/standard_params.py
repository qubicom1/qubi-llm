"""3GPP 표준 파라미터 값 DB.

L2 수치 검증에서 답변에 등장하는 수치가 RAG 소스에 없어도 표준 정의된 값과
일치하면 자동 통과시키기 위한 캐논 값 집합.

구조:
- `STANDARD_PARAMS`: dict[(category, unit)] -> set[float]
  category 는 도메인 분류 (drx, ssb_period, scs, bwp, mcs, cqi, rach, ...)
  unit 은 정규화된 단위 ("ms", "khz", "mhz", ""(unitless) 등)
- `lookup(value, unit, context)`: 모든 카테고리에 대해 ±tolerance 매칭
- `add_value(category, unit, value, source)`: 자동 학습으로 신규 표준값 등록
  → `data/learned_standard_params.json` 디스크 저장 (cron 대기 없음)

자동 학습 규칙: L2 검증에서 미확인 처리됐던 (value, unit) 쌍이 나중에
같은 (또는 유사) RAG 컨텍스트에서 N=2회 이상 발견되면 표준값으로 승급.
"""

from __future__ import annotations

import json
import logging
import time
from pathlib import Path
from threading import Lock

logger = logging.getLogger("qubi.standard_params")

PROJECT_ROOT = Path(__file__).resolve().parents[4]
LEARNED_PARAMS_FILE = PROJECT_ROOT / "data" / "learned_standard_params.json"

# 매칭 허용 오차 (%) — 정확값이 dominant 이지만 부동소수 오차 흡수
MATCH_TOLERANCE_PCT = 0.5

# 자동 학습 임계 — 같은 값이 N회 이상 RAG 매칭되면 표준값으로 승급
LEARN_PROMOTE_THRESHOLD = 2


# ----------------------------------------------------------------------
# 정적 표준 파라미터 DB — 3GPP 규격 기반
# ----------------------------------------------------------------------
# 형식: {(category, unit): frozenset[float]}
# 한 값이 여러 카테고리에 등장 가능 (예: 1.0 ms 는 slot/symbol/PDB 모두 해당).
STANDARD_PARAMS: dict[tuple[str, str], frozenset[float]] = {

    # ── DRX 주기 (RRC_IDLE/INACTIVE) — TS 38.331 SIB1, TS 38.304 §7 ─────────
    # default DRX cycle (radio frame 단위 32/64/128/256 → ms 환산)
    ("drx_idle_ms", "ms"): frozenset({
        320.0, 640.0, 1280.0, 2560.0,  # 32/64/128/256 frame × 10ms
    }),
    # Connected DRX (C-DRX) — TS 38.331 DRX-Config
    ("drx_connected_ms", "ms"): frozenset({
        2.0, 5.0, 8.0, 10.0, 16.0, 20.0, 32.0, 40.0, 60.0, 64.0,
        80.0, 128.0, 160.0, 256.0, 320.0, 512.0, 640.0, 1024.0, 1280.0, 2048.0, 2560.0,
        5120.0, 10240.0,
    }),
    # eDRX (NR/LTE-M/NB-IoT) — TS 24.501, TS 24.301
    # NR eDRX: PTW 단위 ms 변환 / NB-IoT eDRX: H_SFN 기반 → 10485.76s 까지
    ("edrx_ms", "ms"): frozenset({
        # NR eDRX cycle 후보 (10.24s ~ 10485.76s)
        10240.0, 20480.0, 40960.0, 81920.0, 163840.0,
        327680.0, 655360.0, 1310720.0, 2621440.0,
        5242880.0, 10485760.0,
    }),
    # eDRX 초 단위로 답변 시
    ("edrx_s", "s"): frozenset({
        10.24, 20.48, 40.96, 81.92, 163.84, 327.68,
        655.36, 1310.72, 2621.44, 5242.88, 10485.76,
    }),

    # ── SSB 주기 (TS 38.213 §4.1, TS 38.331 ssb-PeriodicityServingCell) ───
    ("ssb_period_ms", "ms"): frozenset({
        5.0, 10.0, 20.0, 40.0, 80.0, 160.0,
    }),

    # ── SCS (Subcarrier Spacing) — TS 38.211 §4.2 ──────────────────────────
    ("scs_khz", "khz"): frozenset({
        15.0, 30.0, 60.0, 120.0, 240.0, 480.0, 960.0,
        7.5,  # LTE MBSFN
        1.25,  # LTE PRACH long preamble
    }),

    # ── Slot duration — TS 38.211 §4.3 (SCS 별 slot 길이 ms) ───────────────
    ("slot_ms", "ms"): frozenset({
        1.0,    # SCS 15 kHz
        0.5,    # SCS 30 kHz
        0.25,   # SCS 60 kHz
        0.125,  # SCS 120 kHz
        0.0625, # SCS 240 kHz
    }),

    # ── Symbol duration ────────────────────────────────────────────────────
    ("symbol_us", "us"): frozenset({
        66.67, 71.4, 133.3,  # NR/LTE OFDM symbol approx
    }),

    # ── Frame/Subframe ─────────────────────────────────────────────────────
    ("frame_ms", "ms"): frozenset({1.0, 10.0}),  # subframe / radio frame

    # ── Channel Bandwidth (NR) — TS 38.101-1/2 §5.3.5 ─────────────────────
    ("nr_cbw_mhz", "mhz"): frozenset({
        1.4, 3.0, 5.0, 10.0, 15.0, 20.0, 25.0, 30.0, 40.0, 50.0,
        60.0, 70.0, 80.0, 90.0, 100.0,
        # FR2
        50.0, 100.0, 200.0, 400.0,
        # FR2 6G
        800.0, 1600.0, 2000.0,
    }),

    # ── BWP — TS 38.211 §4.4.5 (PRB 수 — 무단위) ───────────────────────────
    # PRB 수: 11, 18, 24, 25, 31, 38, 51, 52, 65, 78, 79, 106, 132, 133, 162,
    #         189, 216, 217, 245, 264, 270, 273
    ("bwp_prb", ""): frozenset({
        11.0, 18.0, 24.0, 25.0, 31.0, 38.0, 51.0, 52.0, 65.0, 78.0, 79.0,
        106.0, 132.0, 133.0, 162.0, 189.0, 216.0, 217.0, 245.0, 264.0, 270.0, 273.0,
    }),

    # ── MCS 인덱스 — TS 38.214 Table 5.1.3.1-1/2/3 (0~31) ──────────────────
    ("mcs", ""): frozenset(float(i) for i in range(0, 32)),

    # ── CQI 인덱스 — TS 38.214 Table 5.2.2.1-1 (0~15) ─────────────────────
    ("cqi", ""): frozenset(float(i) for i in range(0, 16)),

    # ── RI / PMI ───────────────────────────────────────────────────────────
    ("ri", ""): frozenset(float(i) for i in range(1, 9)),  # 1~8

    # ── RACH preamble 수 — TS 38.211 §6.3.3.1 ─────────────────────────────
    ("rach_preamble", ""): frozenset({
        64.0, 32.0, 16.0, 8.0, 4.0,  # totalNumberOfRA-Preambles 옵션
    }),
    # PRACH preamble length (long format L=839, short L=139)
    ("prach_preamble_len", ""): frozenset({839.0, 139.0}),
    # PRACH SCS
    ("prach_scs_khz", "khz"): frozenset({
        1.25, 5.0, 15.0, 30.0, 60.0, 120.0,
    }),

    # ── 5QI / QCI — TS 23.501 §5.7.4 ───────────────────────────────────────
    ("5qi", ""): frozenset(float(i) for i in [
        1, 2, 3, 4, 65, 66, 67, 71, 72, 73, 74, 75, 76,  # GBR
        5, 6, 7, 8, 9, 69, 70, 79, 80,  # Non-GBR
        82, 83, 84, 85, 86, 87, 88, 89, 90,  # Delay-critical GBR
    ]),
    # 5QI PDB (Packet Delay Budget) — TS 23.501 표 5.7.4-1
    ("5qi_pdb_ms", "ms"): frozenset({
        50.0, 100.0, 150.0, 300.0, 75.0, 200.0, 60.0, 250.0,
        10.0, 20.0, 5.0,
    }),

    # ── NAS 타이머 — TS 24.501 / TS 24.301 ─────────────────────────────────
    # T3324 (Active Time): minute 단위 — 0~186분
    # T3412 (Periodic TAU/RU): default 54분
    # T3502 (Registration backoff)
    # T3346 (Mobility backoff)
    # T3513/T3413 (Paging response timer) — 구현 의존, 기본 6초
    ("nas_timer_min", "min"): frozenset({
        54.0,  # T3412 default
        12.0, 24.0, 1.0, 2.0, 4.0, 8.0,  # T3324 step values
    }),
    ("nas_timer_s", "s"): frozenset({
        15.0, 30.0, 60.0, 360.0, 600.0,  # 다양한 NAS timer 기본값
    }),

    # ── BLER 임계값 — TS 38.214 §5.1.3 ────────────────────────────────────
    # BLER target 10^-1 (eMBB), 10^-5 (URLLC)
    ("bler_target", ""): frozenset({
        0.1, 0.01, 0.001, 0.0001, 0.00001, 1e-6,
    }),
    ("bler_pct", "%"): frozenset({
        10.0, 1.0, 0.1, 0.01, 0.001,
    }),

    # ── PRB 카운트 (per CBW × SCS) — TS 38.101-1 표 5.3.2-1 ──────────────
    ("prb_count", ""): frozenset({
        11.0, 24.0, 25.0, 38.0, 51.0, 52.0, 65.0, 78.0, 79.0,
        106.0, 132.0, 133.0, 162.0, 189.0, 216.0, 217.0, 245.0, 264.0, 270.0, 273.0,
    }),

    # ── HARQ process count ─────────────────────────────────────────────────
    ("harq_process", ""): frozenset({
        4.0, 8.0, 16.0, 32.0,  # NR DL/UL HARQ process 수
    }),

    # ── UE Power Class (dBm) — TS 38.101-1/2 §6.2 ─────────────────────────
    ("ue_power_class_dbm", "dbm"): frozenset({
        23.0, 26.0, 29.0, 33.0, 35.0,  # PC3/PC2/PC1.5/PC1/PC1.5 정확값들
    }),

    # ── Antenna config (M, N, P) ports → 일반 8/16/32/64/128/256 ──────────
    ("antenna_ports", ""): frozenset({
        1.0, 2.0, 4.0, 8.0, 16.0, 32.0, 64.0, 128.0, 256.0, 512.0, 1024.0,
    }),

    # ── PSM Active Time (T3324) / Periodic TAU (T3412) ─────────────────────
    # T3324: Active Time 단위 multiples of 2s, 30s, 1min, 1hour
    # T3412: 6 분, 30분, 1시간, 10시간, 320시간 등
    ("t3324_s", "s"): frozenset({
        2.0, 4.0, 6.0, 10.0, 30.0, 60.0, 120.0, 360.0, 600.0, 1080.0,
    }),
    ("t3412_min", "min"): frozenset({
        6.0, 30.0, 54.0, 60.0, 240.0, 600.0,
    }),

    # ── Connection Density (mMTC) — IMT-2020 ───────────────────────────────
    ("density_per_km2", ""): frozenset({1000000.0}),  # 10^6 devices/km²

    # ── Latency targets ────────────────────────────────────────────────────
    ("urllc_latency_ms", "ms"): frozenset({1.0, 0.5, 5.0, 10.0}),
    ("embb_latency_ms", "ms"): frozenset({4.0, 10.0, 20.0}),

    # ── Coding rate options — TS 38.214 ───────────────────────────────────
    # 일반 운영 코드레이트 (% 또는 0~1)
    # 모드별로 정의된 값 너무 많아 catch-all 으로 처리

    # ── HFN / SFN ──────────────────────────────────────────────────────────
    ("sfn_max", ""): frozenset({1024.0, 4096.0}),  # NR SFN range
    ("hfn_bits", ""): frozenset({10.0, 12.0}),
}


# ----------------------------------------------------------------------
# 자동 학습된 표준값 — 디스크 저장
# ----------------------------------------------------------------------
_LEARNED: dict[str, dict] = {}  # category_unit → {"values": {...}, "candidates": {...}}
_LOCK = Lock()
_LOADED = False


def _load_learned() -> None:
    """디스크에서 학습된 표준값 로드 (모듈 첫 호출 시)."""
    global _LOADED, _LEARNED
    if _LOADED:
        return
    if LEARNED_PARAMS_FILE.exists():
        try:
            _LEARNED = json.loads(LEARNED_PARAMS_FILE.read_text(encoding="utf-8"))
        except Exception as e:
            logger.warning("learned_standard_params 로드 실패: %s", e)
            _LEARNED = {}
    _LOADED = True


def _save_learned() -> None:
    LEARNED_PARAMS_FILE.parent.mkdir(parents=True, exist_ok=True)
    LEARNED_PARAMS_FILE.write_text(
        json.dumps(_LEARNED, ensure_ascii=False, indent=2, default=str),
        encoding="utf-8",
    )


# ----------------------------------------------------------------------
# 매칭
# ----------------------------------------------------------------------
def _is_close(a: float, b: float, tol_pct: float = MATCH_TOLERANCE_PCT) -> bool:
    """±tol_pct 이내 일치 (절대 0.5% — 매우 엄격, 표준값 정확 매칭 의도)."""
    if a == b:
        return True
    tol = max(abs(a) * tol_pct / 100.0, 1e-9)
    return abs(a - b) <= tol


def lookup(value: float, unit: str, context: str = "") -> dict | None:
    """수치가 표준 파라미터 DB 에 있는지 검색.

    Returns:
        {category, source: "static"|"learned", unit, matched_value} 또는 None.
    """
    _load_learned()
    unit_norm = (unit or "").lower().strip()

    # 1) 정적 DB (가장 신뢰)
    for (cat, u), values in STANDARD_PARAMS.items():
        if u != unit_norm:
            continue
        for v in values:
            if _is_close(value, v):
                return {"category": cat, "source": "static",
                        "unit": unit_norm, "matched_value": v}

    # 2) 학습된 DB
    for cat_unit, info in _LEARNED.items():
        try:
            cat, u = cat_unit.rsplit("__", 1)
        except ValueError:
            continue
        if u != unit_norm:
            continue
        for v in info.get("values", []):
            if _is_close(value, float(v)):
                return {"category": cat, "source": "learned",
                        "unit": unit_norm, "matched_value": float(v)}

    return None


# ----------------------------------------------------------------------
# 자동 학습
# ----------------------------------------------------------------------
def report_rag_match(value: float, unit: str, context: str = "",
                     category_hint: str = "auto") -> bool:
    """L2 검증에서 RAG 와 매칭된 (value, unit) 쌍을 보고 — 후보 카운트 증가.

    같은 (value, unit) 가 LEARN_PROMOTE_THRESHOLD 회 이상 보고되면 표준값으로 승급.

    Returns: True 면 이번 호출에서 신규 표준값으로 승급됨.
    """
    _load_learned()
    unit_norm = (unit or "").lower().strip()

    # 이미 정적 DB 에 있으면 스킵
    for (_, u), values in STANDARD_PARAMS.items():
        if u != unit_norm:
            continue
        for v in values:
            if _is_close(value, v):
                return False

    cat_unit_key = f"{category_hint}__{unit_norm}"

    promoted = False
    with _LOCK:
        info = _LEARNED.setdefault(cat_unit_key, {"values": [], "candidates": {}})
        # 이미 학습값이면 스킵
        for v in info["values"]:
            if _is_close(value, float(v)):
                return False
        # 후보 카운트
        key = f"{value:.6g}"
        cand = info["candidates"].setdefault(key, {"count": 0, "first_seen": time.time(),
                                                     "contexts": []})
        cand["count"] += 1
        cand["last_seen"] = time.time()
        if context and len(cand["contexts"]) < 3:
            cand["contexts"].append(context[:120])

        # 승급
        if cand["count"] >= LEARN_PROMOTE_THRESHOLD:
            info["values"].append(float(value))
            del info["candidates"][key]
            promoted = True
            logger.info("자동 학습: %s = %s %s (%d hits)",
                        category_hint, value, unit_norm, cand["count"])

        _save_learned()

    return promoted


def stats() -> dict:
    """현재 표준 DB 통계."""
    _load_learned()
    static_count = sum(len(v) for v in STANDARD_PARAMS.values())
    learned_count = sum(len(info.get("values", [])) for info in _LEARNED.values())
    pending = sum(len(info.get("candidates", {})) for info in _LEARNED.values())
    return {
        "static_categories": len(STANDARD_PARAMS),
        "static_values_total": static_count,
        "learned_values_total": learned_count,
        "pending_candidates": pending,
    }
