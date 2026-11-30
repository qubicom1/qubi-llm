"""L4 통신 물리법칙 검증 엔진.

답변 내 RF 계산 결과(채널 용량, 경로 손실, 수신 전력 등)가 Shannon 한계,
Friis 공식, 경로 손실 공식에 위배되지 않는지 검증한다.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass, field


@dataclass
class PhysicsCheck:
    """물리법칙 검증 결과."""

    law: str
    claim: str
    valid: bool
    calculated_value: float | None = None
    claimed_value: float | None = None
    deviation_pct: float | None = None
    explanation: str = ""


@dataclass
class PhysicsReport:
    """L4 검증 종합 결과."""

    passed: bool
    score: float
    checks: list[PhysicsCheck] = field(default_factory=list)
    violations: list[PhysicsCheck] = field(default_factory=list)


# 물리 상수
SPEED_OF_LIGHT = 299_792_458.0  # m/s
THERMAL_NOISE_DBM_PER_HZ = -174.0  # kT at 290K, per Hz


# ----------------------------------------------------------------------
# 답변에서 물리 파라미터 세트를 추출하기 위한 패턴
# 예: "BW 100 MHz, SNR 20 dB → 약 665 Mbps"
# ----------------------------------------------------------------------
_CAPACITY_PATTERN = re.compile(
    r"(?P<bw>\d+(?:\.\d+)?)\s*MHz[^.]{0,80}?"
    r"(?P<snr>-?\d+(?:\.\d+)?)\s*dB[^.]{0,80}?"
    r"(?P<cap>\d+(?:\.\d+)?)\s*(?P<unit>Gbps|Mbps|Kbps|bps)",
    re.IGNORECASE,
)

_FSPL_PATTERN = re.compile(
    r"(?P<freq>\d+(?:\.\d+)?)\s*(?P<funit>MHz|GHz)[^.]{0,80}?"
    r"(?P<dist>\d+(?:\.\d+)?)\s*(?P<dunit>m|km)[^.]{0,80}?"
    r"(?:FSPL|free\s*space|경로\s*손실|path\s*loss).{0,30}?"
    r"(?P<pl>\d+(?:\.\d+)?)\s*dB",
    re.IGNORECASE,
)


def _to_mbps(value: float, unit: str) -> float:
    """다양한 처리량 단위를 Mbps로 환산."""
    u = unit.lower()
    return {
        "gbps": value * 1000.0,
        "mbps": value,
        "kbps": value / 1000.0,
        "bps":  value / 1_000_000.0,
    }.get(u, value)


def _to_mhz(value: float, unit: str) -> float:
    u = unit.lower()
    return {"ghz": value * 1000.0, "mhz": value}.get(u, value)


def _to_km(value: float, unit: str) -> float:
    u = unit.lower()
    return {"m": value / 1000.0, "km": value}.get(u, value)


class PhysicsEngine:
    """Shannon, Friis, 경로 손실 기반 물리 타당성 검증."""

    def __init__(self, tolerance_pct: float = 15.0) -> None:
        """
        Args:
            tolerance_pct: 계산값 대비 허용 편차(%) — 기본 15%.
        """
        self._tolerance_pct = tolerance_pct

    # ------------------------------------------------------------------
    # Shannon-Hartley 채널 용량
    # ------------------------------------------------------------------
    def verify_shannon_capacity(
        self,
        bandwidth_mhz: float,
        snr_db: float,
        claimed_capacity_mbps: float,
    ) -> PhysicsCheck:
        """C = B · log2(1 + SNR) — claimed 값이 이론 상한 이내인지 검증."""
        snr_linear = 10 ** (snr_db / 10.0)
        bw_hz = bandwidth_mhz * 1e6
        capacity_bps = bw_hz * math.log2(1.0 + snr_linear)
        capacity_mbps = capacity_bps / 1e6

        # Shannon은 상한 — claimed가 상한을 넘으면 위배
        valid = claimed_capacity_mbps <= capacity_mbps * (1.0 + self._tolerance_pct / 100.0)
        deviation = (claimed_capacity_mbps - capacity_mbps) / capacity_mbps * 100.0

        return PhysicsCheck(
            law="Shannon-Hartley",
            claim=f"B={bandwidth_mhz} MHz, SNR={snr_db} dB → C={claimed_capacity_mbps} Mbps",
            valid=valid,
            calculated_value=round(capacity_mbps, 2),
            claimed_value=claimed_capacity_mbps,
            deviation_pct=round(deviation, 2),
            explanation=(
                f"Shannon 상한: {capacity_mbps:.2f} Mbps. "
                + ("Claimed 값이 상한 초과 — 물리적으로 불가능." if not valid else "이론 상한 이내.")
            ),
        )

    # ------------------------------------------------------------------
    # Friis 전송 방정식
    # ------------------------------------------------------------------
    def verify_friis_transmission(
        self,
        frequency_ghz: float,
        distance_km: float,
        tx_power_dbm: float,
        claimed_rx_power_dbm: float,
        tx_gain_dbi: float = 0.0,
        rx_gain_dbi: float = 0.0,
    ) -> PhysicsCheck:
        """Pr = Pt + Gt + Gr - FSPL (dB scale) 검증."""
        # FSPL(dB) = 20·log10(f_MHz) + 20·log10(d_km) + 32.45
        fspl = 20 * math.log10(frequency_ghz * 1000.0) + 20 * math.log10(distance_km) + 32.45
        calculated_rx = tx_power_dbm + tx_gain_dbi + rx_gain_dbi - fspl

        abs_tol = self._tolerance_pct / 100.0 * max(abs(calculated_rx), 1.0)
        valid = abs(claimed_rx_power_dbm - calculated_rx) <= max(3.0, abs_tol)
        deviation = claimed_rx_power_dbm - calculated_rx

        return PhysicsCheck(
            law="Friis Transmission",
            claim=f"Pt={tx_power_dbm} dBm, f={frequency_ghz} GHz, d={distance_km} km → Pr={claimed_rx_power_dbm} dBm",
            valid=valid,
            calculated_value=round(calculated_rx, 2),
            claimed_value=claimed_rx_power_dbm,
            deviation_pct=round(deviation, 2),
            explanation=(
                f"Friis 계산값: {calculated_rx:.2f} dBm (FSPL={fspl:.2f} dB). "
                + ("Claimed 값 편차 과다." if not valid else "Friis 공식 이내.")
            ),
        )

    # ------------------------------------------------------------------
    # 경로 손실
    # ------------------------------------------------------------------
    def verify_path_loss(
        self,
        model: str,
        frequency_mhz: float,
        distance_m: float,
        claimed_loss_db: float,
    ) -> PhysicsCheck:
        """Free Space 모델 기준 최소값 + 물리 상한 검증."""
        if distance_m <= 0 or frequency_mhz <= 0:
            return PhysicsCheck(
                law=f"Path Loss ({model})", claim="invalid inputs",
                valid=False, explanation="주파수/거리가 0 이하",
            )

        # Free Space는 최소 하한 — 실제 환경에선 FSPL 이상
        d_km = distance_m / 1000.0
        fspl = 20 * math.log10(frequency_mhz) + 20 * math.log10(d_km) + 32.45

        # 상한은 실질적으로 300 dB 정도 (초고주파 극거리 제외 물리 불가)
        upper_bound = 350.0

        below_fspl = claimed_loss_db < fspl - self._tolerance_pct
        too_high = claimed_loss_db > upper_bound
        valid = not (below_fspl or too_high)

        explanation = f"FSPL 하한: {fspl:.2f} dB"
        if below_fspl:
            explanation += " — Claimed 값이 자유공간 손실 미만 (물리 위배)."
        elif too_high:
            explanation += f" — Claimed 값이 비현실적으로 큼 (>{upper_bound} dB)."
        else:
            explanation += " — 범위 적정."

        return PhysicsCheck(
            law=f"Path Loss ({model})",
            claim=f"f={frequency_mhz} MHz, d={distance_m} m → PL={claimed_loss_db} dB",
            valid=valid,
            calculated_value=round(fspl, 2),
            claimed_value=claimed_loss_db,
            deviation_pct=round(claimed_loss_db - fspl, 2),
            explanation=explanation,
        )

    # ------------------------------------------------------------------
    # 링크 버짓 일관성
    # ------------------------------------------------------------------
    def verify_link_budget(self, parameters: dict) -> PhysicsCheck:
        """링크 버짓 구성요소가 EIRP, 감도, MAPL 관계를 만족하는지."""
        tx = parameters.get("tx_power_dbm", 0.0)
        tx_gain = parameters.get("tx_antenna_gain_dbi", 0.0)
        cable = parameters.get("cable_loss_db", 0.0)
        rx_gain = parameters.get("rx_antenna_gain_dbi", 0.0)
        nf = parameters.get("rx_noise_figure_db", 0.0)
        bw_mhz = parameters.get("bandwidth_mhz", 0.0)
        sinr = parameters.get("target_sinr_db", 0.0)
        claimed_mapl = parameters.get("mapl_db")

        eirp = tx + tx_gain - cable
        noise = THERMAL_NOISE_DBM_PER_HZ + 10 * math.log10(max(bw_mhz * 1e6, 1.0))
        sensitivity = noise + nf + sinr
        mapl = eirp + rx_gain - sensitivity - parameters.get("body_loss_db", 0.0) \
            - parameters.get("fade_margin_db", 0.0) - parameters.get("interference_margin_db", 0.0)

        if claimed_mapl is None:
            valid = True
            explanation = f"EIRP={eirp:.2f} dBm, Sensitivity={sensitivity:.2f} dBm, MAPL={mapl:.2f} dB (계산만)"
            return PhysicsCheck(
                law="Link Budget", claim=str(parameters), valid=valid,
                calculated_value=round(mapl, 2), explanation=explanation,
            )

        deviation = claimed_mapl - mapl
        valid = abs(deviation) <= 3.0
        return PhysicsCheck(
            law="Link Budget",
            claim=f"claimed MAPL={claimed_mapl} dB",
            valid=valid,
            calculated_value=round(mapl, 2),
            claimed_value=claimed_mapl,
            deviation_pct=round(deviation, 2),
            explanation=f"EIRP={eirp:.2f}, Sensitivity={sensitivity:.2f}, Calculated MAPL={mapl:.2f} dB",
        )

    # ------------------------------------------------------------------
    # 텍스트 기반 전체 검증
    # ------------------------------------------------------------------
    def verify_text(self, text: str) -> PhysicsReport:
        """답변 텍스트에서 Shannon/Friis/PL 패턴을 추출해 일괄 검증."""
        checks: list[PhysicsCheck] = []
        if not text:
            return PhysicsReport(passed=True, score=1.0)

        # Shannon 패턴
        for m in _CAPACITY_PATTERN.finditer(text):
            try:
                bw = float(m.group("bw"))
                snr = float(m.group("snr"))
                cap_raw = float(m.group("cap"))
                cap_mbps = _to_mbps(cap_raw, m.group("unit"))
                checks.append(self.verify_shannon_capacity(bw, snr, cap_mbps))
            except (ValueError, ZeroDivisionError):
                continue

        # FSPL 패턴
        for m in _FSPL_PATTERN.finditer(text):
            try:
                freq_mhz = _to_mhz(float(m.group("freq")), m.group("funit"))
                dist_km = _to_km(float(m.group("dist")), m.group("dunit"))
                pl = float(m.group("pl"))
                checks.append(self.verify_path_loss(
                    "Free Space (inferred)",
                    freq_mhz,
                    dist_km * 1000.0,
                    pl,
                ))
            except (ValueError, ZeroDivisionError):
                continue

        violations = [c for c in checks if not c.valid]
        score = 1.0 if not checks else (len(checks) - len(violations)) / len(checks)
        return PhysicsReport(
            passed=len(violations) == 0,
            score=round(score, 4),
            checks=checks,
            violations=violations,
        )
