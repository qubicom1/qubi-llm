"""RF 계산 모듈.

링크 버짓, 경로손실 (Free Space, COST-231, Okumura-Hata) 계산.
"""

import math


def calculate_thermal_noise(bandwidth_mhz: float) -> float:
    """열잡음 전력 계산 (dBm).

    N = -174 + 10*log10(BW in Hz)
    """
    bw_hz = bandwidth_mhz * 1e6
    return -174.0 + 10.0 * math.log10(bw_hz)


def calculate_rx_sensitivity(
    noise_figure_db: float,
    bandwidth_mhz: float,
    target_sinr_db: float,
) -> float:
    """수신 감도 계산 (dBm).

    Sensitivity = Thermal Noise + NF + Required SINR
    """
    thermal_noise = calculate_thermal_noise(bandwidth_mhz)
    return thermal_noise + noise_figure_db + target_sinr_db


def free_space_path_loss(frequency_mhz: float, distance_km: float) -> float:
    """자유 공간 경로 손실 (dB).

    FSPL = 32.45 + 20*log10(f_MHz) + 20*log10(d_km)
    """
    if distance_km <= 0 or frequency_mhz <= 0:
        return 0.0
    return 32.45 + 20.0 * math.log10(frequency_mhz) + 20.0 * math.log10(distance_km)


def cost231_hata_path_loss(
    frequency_mhz: float,
    distance_km: float,
    bs_height_m: float = 30.0,
    ue_height_m: float = 1.5,
    environment: str = "urban",
) -> float:
    """COST-231 Hata 경로 손실 모델 (dB).

    유효 범위: 1500-2000 MHz, 1-20 km, bs_height 30-200m, ue_height 1-10m
    확장하여 서브6 GHz 대역까지 근사 적용.
    """
    f = min(max(frequency_mhz, 150), 6000)
    d = max(distance_km, 0.01)
    hb = max(bs_height_m, 1.0)
    hm = max(ue_height_m, 1.0)

    # 단말 안테나 보정 계수
    if environment == "urban" and f > 400:
        a_hm = 3.2 * (math.log10(11.75 * hm)) ** 2 - 4.97
    else:
        a_hm = (1.1 * math.log10(f) - 0.7) * hm - (1.56 * math.log10(f) - 0.8)

    # 도시 보정 계수
    cm = 3.0 if environment == "urban" else 0.0

    # COST-231 Hata 공식
    pl = (
        46.3
        + 33.9 * math.log10(f)
        - 13.82 * math.log10(hb)
        - a_hm
        + (44.9 - 6.55 * math.log10(hb)) * math.log10(d)
        + cm
    )

    return pl


def okumura_hata_path_loss(
    frequency_mhz: float,
    distance_km: float,
    bs_height_m: float = 30.0,
    ue_height_m: float = 1.5,
    environment: str = "urban",
) -> float:
    """Okumura-Hata 경로 손실 모델 (dB).

    유효 범위: 150-1500 MHz
    """
    f = min(max(frequency_mhz, 150), 1500)
    d = max(distance_km, 0.01)
    hb = max(bs_height_m, 1.0)
    hm = max(ue_height_m, 1.0)

    # 단말 안테나 보정
    if environment == "urban":
        if f >= 400:
            a_hm = 3.2 * (math.log10(11.75 * hm)) ** 2 - 4.97
        else:
            a_hm = 8.29 * (math.log10(1.54 * hm)) ** 2 - 1.1
    else:
        a_hm = (1.1 * math.log10(f) - 0.7) * hm - (1.56 * math.log10(f) - 0.8)

    # 기본 경로 손실
    pl = (
        69.55
        + 26.16 * math.log10(f)
        - 13.82 * math.log10(hb)
        - a_hm
        + (44.9 - 6.55 * math.log10(hb)) * math.log10(d)
    )

    # 교외/시골 보정
    if environment == "suburban":
        pl -= 2 * (math.log10(f / 28)) ** 2 - 5.4
    elif environment == "rural":
        pl -= 4.78 * (math.log10(f)) ** 2 + 18.33 * math.log10(f) - 40.94

    return pl


def get_path_loss(
    model: str,
    frequency_mhz: float,
    distance_km: float,
    bs_height_m: float = 30.0,
    ue_height_m: float = 1.5,
    environment: str = "urban",
) -> float:
    """전파 모델에 따른 경로 손실 계산."""
    if model == "free_space":
        return free_space_path_loss(frequency_mhz, distance_km)
    elif model == "okumura_hata":
        return okumura_hata_path_loss(
            frequency_mhz, distance_km, bs_height_m, ue_height_m, environment
        )
    else:  # cost231 (기본)
        return cost231_hata_path_loss(
            frequency_mhz, distance_km, bs_height_m, ue_height_m, environment
        )


def calculate_cell_radius(
    mapl_db: float,
    frequency_mhz: float,
    bs_height_m: float = 30.0,
    ue_height_m: float = 1.5,
    environment: str = "urban",
    model: str = "cost231",
) -> float:
    """MAPL로부터 셀 반경 역산 (km).

    이진 검색으로 MAPL과 일치하는 거리를 찾음.
    """
    lo, hi = 0.01, 100.0
    for _ in range(50):
        mid = (lo + hi) / 2
        pl = get_path_loss(model, frequency_mhz, mid, bs_height_m, ue_height_m, environment)
        if pl < mapl_db:
            lo = mid
        else:
            hi = mid
    return round((lo + hi) / 2, 3)


def calculate_link_budget(params: dict) -> dict:
    """링크 버짓 계산.

    Args:
        params: 링크 버짓 파라미터 딕셔너리.

    Returns:
        계산 결과 딕셔너리.
    """
    tx_power = params.get("tx_power_dbm", 43.0)
    tx_gain = params.get("tx_antenna_gain_dbi", 18.0)
    rx_gain = params.get("rx_antenna_gain_dbi", 0.0)
    cable_loss = params.get("cable_loss_db", 2.0)
    body_loss = params.get("body_loss_db", 3.0)
    fade_margin = params.get("fade_margin_db", 8.0)
    interference_margin = params.get("interference_margin_db", 3.0)
    rx_nf = params.get("rx_noise_figure_db", 7.0)
    bandwidth = params.get("bandwidth_mhz", 100.0)
    target_sinr = params.get("target_sinr_db", -5.0)
    frequency = params.get("frequency_mhz", 3500.0)
    environment = params.get("environment", "urban")
    bs_height = params.get("bs_height_m", 30.0)
    ue_height = params.get("ue_height_m", 1.5)
    model = params.get("propagation_model", "cost231")
    direction = params.get("direction", "downlink")

    # EIRP
    eirp = tx_power + tx_gain - cable_loss

    # 수신 감도
    rx_sensitivity = calculate_rx_sensitivity(rx_nf, bandwidth, target_sinr)

    # MAPL 계산
    mapl = (
        eirp
        + rx_gain
        - rx_sensitivity
        - body_loss
        - fade_margin
        - interference_margin
    )

    # 셀 반경
    cell_radius = calculate_cell_radius(
        mapl, frequency, bs_height, ue_height, environment, model
    )

    return {
        "direction": direction,
        "eirp_dbm": round(eirp, 2),
        "rx_sensitivity_dbm": round(rx_sensitivity, 2),
        "thermal_noise_dbm": round(calculate_thermal_noise(bandwidth), 2),
        "mapl_db": round(mapl, 2),
        "cell_radius_km": cell_radius,
        "tx_power_dbm": tx_power,
        "tx_antenna_gain_dbi": tx_gain,
        "rx_antenna_gain_dbi": rx_gain,
        "cable_loss_db": cable_loss,
        "body_loss_db": body_loss,
        "fade_margin_db": fade_margin,
        "interference_margin_db": interference_margin,
        "rx_noise_figure_db": rx_nf,
        "bandwidth_mhz": bandwidth,
        "target_sinr_db": target_sinr,
        "frequency_mhz": frequency,
        "propagation_model": model,
        "environment": environment,
    }


def calculate_path_loss_result(params: dict) -> dict:
    """경로손실 계산.

    Args:
        params: 경로손실 파라미터 딕셔너리.

    Returns:
        계산 결과 딕셔너리.
    """
    frequency = params.get("frequency_mhz", 3500.0)
    distance = params.get("distance_km", 1.0)
    bs_height = params.get("bs_height_m", 30.0)
    ue_height = params.get("ue_height_m", 1.5)
    environment = params.get("environment", "urban")
    model = params.get("propagation_model", "cost231")

    pl = get_path_loss(model, frequency, distance, bs_height, ue_height, environment)

    # 비교를 위해 모든 모델의 결과도 제공
    comparisons = {}
    for m in ["free_space", "cost231", "okumura_hata"]:
        try:
            comparisons[m] = round(
                get_path_loss(m, frequency, distance, bs_height, ue_height, environment), 2
            )
        except Exception:
            comparisons[m] = None

    return {
        "path_loss_db": round(pl, 2),
        "model_used": model,
        "frequency_mhz": frequency,
        "distance_km": distance,
        "bs_height_m": bs_height,
        "ue_height_m": ue_height,
        "environment": environment,
        "model_comparison": comparisons,
    }
