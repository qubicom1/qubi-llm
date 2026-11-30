#!/usr/bin/env python3
"""Stage 1 v2: Fast telecom Q&A generation using document structure + LLM augmentation.

Strategy:
1. Programmatic extraction from structured 3GPP/arXiv text (fast, ~4000 pairs)
2. Template-based RF calculation Q&A (fast, ~200 pairs)
3. Ollama augmentation for complex/diverse Q&A (slower, ~1000 pairs)

Target: 5000+ unique pairs in under 2 hours.
"""

import json
import os
import re
import sys
import time
import random
import hashlib
import logging
import math
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor, as_completed

import requests

# ── Config ──────────────────────────────────────────────────────────
EXTRACTED_DIR = Path("data/extracted_text")
OUTPUT_DIR = Path("data/training")
OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
LOG_PATH = Path("logs/pipeline_qa_gen_v2.log")
LOG_PATH.parent.mkdir(parents=True, exist_ok=True)

OLLAMA_URL = "http://localhost:11434/api/generate"
MODEL = "my-6g-analyst"

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    handlers=[
        logging.FileHandler(LOG_PATH, encoding="utf-8"),
        logging.StreamHandler(),
    ],
)
log = logging.getLogger(__name__)

# ── 3GPP Knowledge Base ────────────────────────────────────────────
SPEC_INFO = {
    "23.060": ("GPRS Service Description", "5GC/EPC"),
    "23.228": ("IP Multimedia Subsystem (IMS)", "5GC"),
    "23.247": ("Architectural enhancements for 5G multicast-broadcast", "5GC"),
    "23.256": ("Support of Uncrewed Aerial Systems (UAS)", "5GC"),
    "23.288": ("Architecture enhancements for 5G System to support network data analytics", "5GC/NWDAF"),
    "23.401": ("GPRS enhancements for E-UTRAN access", "EPC"),
    "23.501": ("System architecture for the 5G System", "5GC"),
    "23.502": ("Procedures for the 5G System", "5GC"),
    "23.503": ("Policy and charging control framework for 5G System", "5GC/PCF"),
    "23.548": ("5G System Enhancements for Edge Computing", "5GC/MEC"),
    "36.104": ("BS radio transmission and reception (E-UTRA)", "LTE RF"),
    "36.133": ("Requirements for support of radio resource management (E-UTRA)", "LTE RRM"),
    "36.211": ("Physical channels and modulation (E-UTRA)", "LTE PHY"),
    "36.212": ("Multiplexing and channel coding (E-UTRA)", "LTE PHY"),
    "36.213": ("Physical layer procedures (E-UTRA)", "LTE PHY"),
    "36.214": ("Physical layer - Measurements (E-UTRA)", "LTE PHY"),
    "36.300": ("E-UTRA and E-UTRAN Overall description", "LTE Architecture"),
    "36.304": ("UE Procedures in Idle Mode (E-UTRA)", "LTE Idle"),
    "36.321": ("MAC protocol specification (E-UTRA)", "LTE MAC"),
    "36.322": ("RLC protocol specification (E-UTRA)", "LTE RLC"),
    "36.323": ("PDCP protocol specification (E-UTRA)", "LTE PDCP"),
    "36.331": ("RRC protocol specification (E-UTRA)", "LTE RRC"),
    "36.401": ("Architecture description (E-UTRAN)", "LTE Architecture"),
    "36.413": ("S1 Application Protocol (S1AP)", "LTE S1"),
    "38.104": ("BS radio transmission and reception (NR)", "NR RF"),
    "38.133": ("Requirements for support of radio resource management (NR)", "NR RRM"),
    "38.174": ("NR Integrated Access and Backhaul (IAB)", "NR IAB"),
    "38.201": ("NR Physical layer General description", "NR PHY"),
    "38.202": ("NR Physical layer services provided by the physical layer", "NR PHY"),
    "38.211": ("NR Physical channels and modulation", "NR PHY"),
    "38.212": ("NR Multiplexing and channel coding", "NR PHY"),
    "38.213": ("NR Physical layer procedures for control", "NR PHY"),
    "38.214": ("NR Physical layer procedures for data", "NR PHY"),
    "38.215": ("NR Physical layer measurements", "NR PHY"),
    "38.300": ("NR and NG-RAN Overall description", "NR Architecture"),
    "38.304": ("UE Procedures in Idle mode and RRC Inactive state (NR)", "NR Idle"),
    "38.306": ("UE radio access capabilities (NR)", "NR UE Capability"),
    "38.321": ("NR MAC protocol specification", "NR MAC"),
    "38.322": ("NR RLC protocol specification", "NR RLC"),
    "38.323": ("NR PDCP protocol specification", "NR PDCP"),
    "38.331": ("NR RRC protocol specification", "NR RRC"),
    "38.401": ("NG-RAN Architecture description", "NR Architecture"),
    "38.410": ("NG-RAN NG general aspects and principles", "NR NG"),
    "38.413": ("NG Application Protocol (NGAP)", "NR NGAP"),
    "38.415": ("PDU Session User Plane Protocol", "NR User Plane"),
    "38.420": ("Xn general aspects and principles", "NR Xn"),
    "38.423": ("Xn Application Protocol (XnAP)", "NR XnAP"),
    "38.425": ("NR user plane protocol", "NR UP"),
    "38.460": ("E1 general aspects and principles", "NR E1"),
    "38.461": ("E1 layer 1", "NR E1"),
    "38.462": ("E1 signalling transport", "NR E1"),
    "38.463": ("E1 Application Protocol (E1AP)", "NR E1AP"),
    "38.470": ("F1 general aspects and principles", "NR F1"),
    "38.471": ("F1 layer 1", "NR F1"),
    "38.472": ("F1 signalling transport", "NR F1"),
    "38.473": ("F1 Application Protocol (F1AP)", "NR F1AP"),
    "38.474": ("F1 data transport", "NR F1"),
}

# ── Section/Topic Pattern Extraction ───────────────────────────────
SECTION_PATTERNS = [
    # e.g., "5.4.2 Random Access Procedure"
    re.compile(r'^(\d+(?:\.\d+)+)\s+([A-Z][^\n]{10,80})$', re.MULTILINE),
    # e.g., "Random Access Procedure"
    re.compile(r'^([A-Z][A-Za-z\s/\-\(\)]{10,60})$', re.MULTILINE),
]

DEFINITION_PATTERNS = [
    # "X: definition text"
    re.compile(r'([A-Z][A-Za-z\-\s]{3,40}):\s+(.{30,300})', re.MULTILINE),
    # "X is defined as ..."
    re.compile(r'([A-Z][A-Za-z\-\s]{3,40})\s+is\s+(?:defined as|a|the)\s+(.{20,300})', re.MULTILINE),
]

PROCEDURE_KEYWORDS = [
    "procedure", "process", "mechanism", "method", "algorithm",
    "handover", "registration", "authentication", "establishment",
    "release", "modification", "configuration", "measurement",
    "reporting", "selection", "scheduling", "allocation",
]

# ── Question Templates ──────────────────────────────────────────────
Q_TEMPLATES = {
    "definition": [
        "{spec_domain}에서 {concept}의 정의와 역할을 설명해주세요.",
        "{concept}란 무엇인지 {spec_ref} 기준으로 설명하세요.",
        "3GPP {spec_ref}에서 정의하는 {concept}의 개념을 설명해주세요.",
    ],
    "procedure": [
        "{spec_domain}에서 {concept} 절차의 단계별 동작을 설명해주세요.",
        "{concept} 프로세스가 어떻게 동작하는지 {spec_ref} 기준으로 설명하세요.",
        "3GPP {spec_ref}에 따른 {concept}의 수행 절차를 상세히 설명해주세요.",
    ],
    "comparison": [
        "{concept_a}와 {concept_b}의 차이점을 비교하여 설명해주세요.",
        "{spec_domain}에서 {concept_a}와 {concept_b}는 어떻게 다른가요?",
    ],
    "purpose": [
        "{concept}가 {spec_domain}에서 필요한 이유는 무엇인가요?",
        "{spec_ref}에서 {concept}를 도입한 목적과 장점을 설명하세요.",
    ],
    "detail": [
        "{concept}의 구성 요소와 각각의 기능을 설명해주세요.",
        "{spec_ref}에서 {concept}의 주요 파라미터와 설정 방법을 설명하세요.",
    ],
}


def extract_sections(text: str) -> list[dict]:
    """Extract section headers and their content."""
    sections = []
    lines = text.split('\n')

    current_section = None
    current_content = []

    for line in lines:
        stripped = line.strip()
        if not stripped:
            continue

        # Check if this is a section header
        is_header = False
        for pat in SECTION_PATTERNS:
            m = pat.match(stripped)
            if m:
                if current_section and current_content:
                    content_text = '\n'.join(current_content)
                    if len(content_text) > 100:
                        sections.append({
                            "title": current_section,
                            "content": content_text[:3000],
                        })
                current_section = stripped
                current_content = []
                is_header = True
                break

        if not is_header and current_section:
            current_content.append(stripped)

    # Don't forget last section
    if current_section and current_content:
        content_text = '\n'.join(current_content)
        if len(content_text) > 100:
            sections.append({
                "title": current_section,
                "content": content_text[:3000],
            })

    return sections


def extract_definitions(text: str) -> list[dict]:
    """Extract term definitions from text."""
    definitions = []
    for pat in DEFINITION_PATTERNS:
        for m in pat.finditer(text):
            term = m.group(1).strip()
            definition = m.group(2).strip()
            if len(term) > 3 and len(definition) > 20:
                definitions.append({"term": term, "definition": definition})
    return definitions


def create_qa_from_section(section: dict, spec: str, source: str) -> list[dict]:
    """Create Q&A pairs from a document section."""
    pairs = []
    title = section["title"]
    content = section["content"]
    spec_info = SPEC_INFO.get(spec, (spec, source))
    spec_name = spec_info[0] if isinstance(spec_info, tuple) else spec
    spec_domain = spec_info[1] if isinstance(spec_info, tuple) else source
    spec_ref = f"TS {spec}" if spec else source

    # Clean title (remove section numbers)
    clean_title = re.sub(r'^\d+(?:\.\d+)*\s+', '', title).strip()
    if not clean_title or len(clean_title) < 5:
        return []

    # Check if it's a procedure
    is_procedure = any(kw in title.lower() or kw in content[:200].lower() for kw in PROCEDURE_KEYWORDS)

    # Generate Q&A based on content type
    if is_procedure:
        templates = Q_TEMPLATES["procedure"]
    else:
        templates = Q_TEMPLATES["definition"] + Q_TEMPLATES["detail"]

    template = random.choice(templates)
    question = template.format(
        concept=clean_title,
        spec_domain=spec_domain,
        spec_ref=spec_ref,
    )

    # Create answer from content
    # Summarize the content into a structured answer
    answer_parts = []
    answer_parts.append(f"{clean_title}에 대해 {spec_ref}를 기준으로 설명하겠습니다.\n")

    # Take the most relevant content
    sentences = re.split(r'[.。]\s+', content)
    relevant = [s.strip() for s in sentences if len(s.strip()) > 30][:8]

    if relevant:
        answer_parts.append('\n'.join(f"- {s}." for s in relevant))

    answer_parts.append(f"\n(출처: 3GPP {spec_ref})")
    answer = '\n'.join(answer_parts)

    if len(answer) > 100:
        pairs.append({"instruction": question, "output": answer})

    # Also create a "purpose" question if content is substantial
    if len(content) > 500:
        purpose_template = random.choice(Q_TEMPLATES["purpose"])
        purpose_q = purpose_template.format(
            concept=clean_title,
            spec_domain=spec_domain,
            spec_ref=spec_ref,
        )
        pairs.append({"instruction": purpose_q, "output": answer})

    return pairs


def create_qa_from_definitions(definitions: list[dict], spec: str, source: str) -> list[dict]:
    """Create Q&A pairs from extracted definitions."""
    pairs = []
    spec_ref = f"TS {spec}" if spec else source
    spec_info = SPEC_INFO.get(spec, (spec, source))
    spec_domain = spec_info[1] if isinstance(spec_info, tuple) else source

    for defn in definitions[:20]:  # Cap per document
        term = defn["term"]
        definition = defn["definition"]

        template = random.choice(Q_TEMPLATES["definition"])
        question = template.format(
            concept=term,
            spec_domain=spec_domain,
            spec_ref=spec_ref,
        )
        answer = f"{term}: {definition}\n\n(출처: 3GPP {spec_ref})"

        if len(answer) > 50:
            pairs.append({"instruction": question, "output": answer})

    return pairs


def create_comparison_qa(sections: list[dict], spec: str) -> list[dict]:
    """Create comparison Q&A between related concepts."""
    pairs = []
    spec_ref = f"TS {spec}" if spec else ""
    spec_info = SPEC_INFO.get(spec, (spec, ""))
    spec_domain = spec_info[1] if isinstance(spec_info, tuple) else ""

    # Find pairs of related sections
    for i in range(len(sections)):
        for j in range(i + 1, min(i + 3, len(sections))):
            title_a = re.sub(r'^\d+(?:\.\d+)*\s+', '', sections[i]["title"]).strip()
            title_b = re.sub(r'^\d+(?:\.\d+)*\s+', '', sections[j]["title"]).strip()

            if not title_a or not title_b or len(title_a) < 5 or len(title_b) < 5:
                continue

            template = random.choice(Q_TEMPLATES["comparison"])
            question = template.format(
                concept_a=title_a,
                concept_b=title_b,
                spec_domain=spec_domain,
            )

            answer = (
                f"{title_a}와 {title_b}를 비교하겠습니다.\n\n"
                f"**{title_a}:**\n{sections[i]['content'][:400]}\n\n"
                f"**{title_b}:**\n{sections[j]['content'][:400]}\n\n"
                f"(출처: 3GPP {spec_ref})"
            )

            if len(answer) > 200:
                pairs.append({"instruction": question, "output": answer})

            if len(pairs) >= 5:
                return pairs

    return pairs


def generate_rf_calculation_qa() -> list[dict]:
    """Generate RF calculation Q&A pairs programmatically."""
    pairs = []

    # FSPL calculations
    fspl_cases = [
        (3500, 1.0, "n78", "5G NR"),
        (3500, 0.5, "n78", "5G NR"),
        (3500, 2.0, "n78", "5G NR"),
        (700, 1.0, "n28", "5G NR"),
        (700, 5.0, "n28", "5G NR"),
        (2100, 1.0, "n1", "5G NR"),
        (2600, 1.0, "n7", "5G NR"),
        (26000, 0.1, "n258", "5G NR mmWave"),
        (28000, 0.2, "n257", "5G NR mmWave"),
        (1800, 1.0, "Band 3", "LTE"),
        (2600, 2.0, "Band 7", "LTE"),
        (800, 5.0, "Band 20", "LTE"),
        (900, 3.0, "Band 8", "LTE"),
        (3500, 0.3, "n78", "5G NR Indoor"),
        (2100, 0.8, "n1", "5G NR"),
    ]

    for freq_mhz, dist_km, band, tech in fspl_cases:
        fspl = 32.45 + 20 * math.log10(freq_mhz) + 20 * math.log10(dist_km)
        q = f"{tech} {band} 밴드({freq_mhz}MHz)에서 기지국-단말 간 거리 {dist_km}km일 때 Free Space Path Loss를 계산하세요."
        a = (
            f"FSPL(Free Space Path Loss) 계산:\n\n"
            f"FSPL = 32.45 + 20·log₁₀(f[MHz]) + 20·log₁₀(d[km])\n"
            f"FSPL = 32.45 + 20·log₁₀({freq_mhz}) + 20·log₁₀({dist_km})\n"
            f"FSPL = 32.45 + {20*math.log10(freq_mhz):.2f} + {20*math.log10(dist_km):.2f}\n"
            f"FSPL = {fspl:.2f} dB\n\n"
            f"따라서 {tech} {band} 밴드에서 {dist_km}km 거리의 자유공간 경로 손실은 약 {fspl:.1f}dB입니다.\n"
            f"참고: 실제 환경에서는 건물, 지형, 기상 조건 등에 의한 추가 손실이 발생합니다."
        )
        pairs.append({"instruction": q, "output": a})

    # SNR calculations
    snr_cases = [
        (-90, -120), (-95, -115), (-100, -120), (-105, -125),
        (-80, -110), (-85, -120), (-100, -130), (-110, -125),
        (-75, -105), (-92, -118), (-98, -122), (-103, -128),
    ]

    for rsrp, noise in snr_cases:
        snr = rsrp - noise
        q = f"RSRP가 {rsrp}dBm이고 노이즈 플로어가 {noise}dBm일 때 SNR은 얼마인가요?"
        a = (
            f"SNR(Signal-to-Noise Ratio) 계산:\n\n"
            f"SNR = RSRP - Noise Floor\n"
            f"SNR = {rsrp}dBm - ({noise}dBm)\n"
            f"SNR = {snr}dB\n\n"
            f"SNR {snr}dB는 {'우수한' if snr >= 20 else '양호한' if snr >= 10 else '보통의' if snr >= 0 else '불량한'} 신호 품질을 나타냅니다.\n"
            f"일반적으로 SNR > 20dB이면 64QAM 이상, 10-20dB이면 16QAM, 0-10dB이면 QPSK 변조가 적용됩니다."
        )
        pairs.append({"instruction": q, "output": a})

    # Thermal noise calculations
    bw_cases = [
        (20, "LTE 20MHz"), (10, "LTE 10MHz"), (5, "LTE 5MHz"),
        (100, "5G NR 100MHz"), (50, "5G NR 50MHz"), (400, "5G NR mmWave 400MHz"),
        (200, "5G NR 200MHz"), (40, "5G NR 40MHz"),
    ]

    for bw_mhz, desc in bw_cases:
        noise_dbm = -174 + 10 * math.log10(bw_mhz * 1e6)
        q = f"{desc} 대역폭에서 열잡음(Thermal Noise) 전력을 계산하세요."
        a = (
            f"열잡음 전력 계산:\n\n"
            f"N = kTB (선형) 또는 N[dBm] = -174 + 10·log₁₀(BW[Hz])\n"
            f"BW = {bw_mhz}MHz = {bw_mhz*1e6:.0f}Hz\n"
            f"N = -174 + 10·log₁₀({bw_mhz*1e6:.0f})\n"
            f"N = -174 + {10*math.log10(bw_mhz*1e6):.2f}\n"
            f"N = {noise_dbm:.2f} dBm\n\n"
            f"여기서 k는 볼츠만 상수(1.38×10⁻²³ J/K), T는 290K(표준 온도)입니다.\n"
            f"-174dBm/Hz는 실온에서의 열잡음 전력 밀도입니다."
        )
        pairs.append({"instruction": q, "output": a})

    # EIRP calculations
    eirp_cases = [
        (43, 18, 3, "Macro 5G NR"), (33, 15, 2, "Small Cell"),
        (46, 21, 4, "High Power Macro"), (38, 12, 2, "Micro Cell"),
        (24, 0, 0, "UE (단말)"), (43, 18, 5, "Rural Macro"),
    ]

    for tx_power, ant_gain, cable_loss, desc in eirp_cases:
        eirp = tx_power + ant_gain - cable_loss
        q = f"{desc} 기지국의 송신 출력이 {tx_power}dBm, 안테나 이득이 {ant_gain}dBi, 케이블 손실이 {cable_loss}dB일 때 EIRP를 계산하세요."
        a = (
            f"EIRP(Effective Isotropic Radiated Power) 계산:\n\n"
            f"EIRP = Tx Power + Antenna Gain - Cable Loss\n"
            f"EIRP = {tx_power}dBm + {ant_gain}dBi - {cable_loss}dB\n"
            f"EIRP = {eirp}dBm = {eirp-30:.1f}dBW\n\n"
            f"이는 등방성 안테나 기준으로 {10**(eirp/10)/1000:.1f}W의 방사 전력에 해당합니다.\n"
            f"참고: EIRP 규제 한도는 국가/밴드별로 다르며, 일반적으로 Sub-6GHz에서 최대 EIRP는 78dBm(n78 기준)입니다."
        )
        pairs.append({"instruction": q, "output": a})

    # Link budget
    link_cases = [
        (43, 18, 3, 130, 3, "5G NR n78 Macro", "Urban"),
        (33, 12, 2, 120, 5, "5G NR Small Cell", "Dense Urban"),
        (46, 21, 4, 140, 7, "LTE Band 3 Macro", "Suburban"),
        (24, 0, 0, 100, 0, "UE Uplink", "Urban"),
    ]

    for tx_power, ant_gain, cable_loss, path_loss, fade_margin, desc, env in link_cases:
        eirp = tx_power + ant_gain - cable_loss
        rx_power = eirp - path_loss - fade_margin
        q = f"{desc} ({env}) 환경에서 Link Budget을 계산하세요. 조건: Tx Power={tx_power}dBm, Antenna Gain={ant_gain}dBi, Cable Loss={cable_loss}dB, Path Loss={path_loss}dB, Fade Margin={fade_margin}dB"
        a = (
            f"Link Budget 계산:\n\n"
            f"1. EIRP = Tx Power + Antenna Gain - Cable Loss\n"
            f"   EIRP = {tx_power} + {ant_gain} - {cable_loss} = {eirp}dBm\n\n"
            f"2. Received Power = EIRP - Path Loss - Fade Margin\n"
            f"   Rx Power = {eirp} - {path_loss} - {fade_margin} = {rx_power}dBm\n\n"
            f"3. 수신 감도와 비교:\n"
            f"   - 5G NR 기지국 수신 감도: 약 -105~-110dBm\n"
            f"   - 수신 전력 {rx_power}dBm {'> -105dBm → 정상 수신 가능' if rx_power > -105 else '< -105dBm → 수신 감도 이하, 커버리지 개선 필요'}\n\n"
            f"Link Budget은 통신 시스템 설계의 기본으로, 충분한 마진 확보가 중요합니다."
        )
        pairs.append({"instruction": q, "output": a})

    # Shannon capacity
    shannon_cases = [
        (20, 20, "LTE 20MHz"), (100, 25, "5G NR 100MHz"),
        (50, 15, "5G NR 50MHz"), (400, 10, "5G NR mmWave"),
        (10, 30, "LTE 10MHz"), (200, 20, "5G NR 200MHz"),
    ]

    for bw_mhz, snr_db, desc in shannon_cases:
        capacity = bw_mhz * math.log2(1 + 10 ** (snr_db / 10))
        q = f"{desc} 대역폭과 SNR {snr_db}dB 조건에서 Shannon 채널 용량을 계산하세요."
        a = (
            f"Shannon 채널 용량 계산:\n\n"
            f"C = BW × log₂(1 + SNR)\n"
            f"BW = {bw_mhz}MHz, SNR = {snr_db}dB = {10**(snr_db/10):.1f} (선형)\n"
            f"C = {bw_mhz} × log₂(1 + {10**(snr_db/10):.1f})\n"
            f"C = {bw_mhz} × {math.log2(1 + 10**(snr_db/10)):.2f}\n"
            f"C = {capacity:.1f} Mbps\n\n"
            f"이것은 이론적 최대 용량이며, 실제 처리량은 오버헤드, 스케줄링 효율, MIMO 등에 따라 달라집니다.\n"
            f"5G NR에서는 4x4 MIMO를 적용하면 이론적으로 최대 {capacity*4:.0f}Mbps까지 가능합니다."
        )
        pairs.append({"instruction": q, "output": a})

    # dB conversion
    db_cases = [
        (1, "mW"), (10, "mW"), (100, "mW"), (1000, "mW"), (0.001, "mW"),
        (20, "W"), (40, "W"), (0.1, "W"),
    ]

    for power, unit in db_cases:
        if unit == "mW":
            dbm = 10 * math.log10(power)
            q = f"{power}{unit}를 dBm으로 변환하세요."
            a = (
                f"dBm 변환:\n\n"
                f"P[dBm] = 10·log₁₀(P[mW])\n"
                f"P = 10·log₁₀({power})\n"
                f"P = {dbm:.1f} dBm\n\n"
                f"참고: 0dBm = 1mW, 10dBm = 10mW, 20dBm = 100mW, 30dBm = 1W"
            )
        else:
            dbw = 10 * math.log10(power)
            dbm = dbw + 30
            q = f"{power}W를 dBm과 dBW로 변환하세요."
            a = (
                f"전력 변환:\n\n"
                f"P[dBW] = 10·log₁₀(P[W]) = 10·log₁₀({power}) = {dbw:.1f} dBW\n"
                f"P[dBm] = P[dBW] + 30 = {dbw:.1f} + 30 = {dbm:.1f} dBm\n\n"
                f"또는 P[dBm] = 10·log₁₀(P[mW]) = 10·log₁₀({power*1000:.0f}) = {dbm:.1f} dBm"
            )
        pairs.append({"instruction": q, "output": a})

    log.info(f"Generated {len(pairs)} RF calculation Q&A pairs")
    return pairs


def generate_protocol_qa() -> list[dict]:
    """Generate protocol and procedure Q&A pairs."""
    pairs = []

    protocol_qa = [
        {
            "instruction": "5G NR에서 Initial Access 절차를 단계별로 설명해주세요.",
            "output": "5G NR Initial Access 절차는 다음 단계로 구성됩니다:\n\n1. **SSB 탐색**: UE가 SSB(SS/PBCH Block)를 탐색하여 셀 ID, 타이밍 정보를 획득합니다. SSB는 PSS(Primary Sync Signal), SSS(Secondary Sync Signal), PBCH로 구성됩니다.\n\n2. **시스템 정보 수신**: PBCH에서 MIB(Master Information Block)를 디코딩하고, SIB1(System Information Block 1)을 수신하여 셀 접속 파라미터를 획득합니다.\n\n3. **Random Access (RACH)**:\n   - MSG1: UE가 PRACH 프리앰블을 전송 (RA-RNTI 기반)\n   - MSG2: gNB가 RAR(Random Access Response) 전송 (TC-RNTI 할당, TA 값 포함)\n   - MSG3: UE가 RRC Setup Request 전송\n   - MSG4: gNB가 RRC Setup 또는 Contention Resolution 전송\n\n4. **RRC 연결 설정**: RRC Setup Complete 이후 NAS 메시지 교환\n\n(출처: 3GPP TS 38.300, TS 38.213, TS 38.321)"
        },
        {
            "instruction": "5G NR PDCCH의 구조와 DCI 포맷에 대해 설명해주세요.",
            "output": "5G NR PDCCH(Physical Downlink Control Channel)의 구조:\n\n**CORESET (Control Resource Set):**\n- PDCCH가 전송되는 시간-주파수 자원 영역\n- 1~3 OFDM 심볼, 주파수 도메인은 6 PRB 단위(REG Bundle)\n- UE별로 최대 3개 CORESET 설정 가능\n\n**Search Space:**\n- Common Search Space: 셀 공통 정보 (SIB, Paging, RAR)\n- UE-specific Search Space: UE별 데이터 스케줄링\n- PDCCH Candidate를 모니터링하는 위치와 집계 수준(AL 1,2,4,8,16) 정의\n\n**DCI 포맷:**\n- DCI 0_0/0_1: UL 스케줄링 (PUSCH)\n- DCI 1_0/1_1: DL 스케줄링 (PDSCH)\n- DCI 2_0: Slot format indicator\n- DCI 2_1: Preemption indicator\n- DCI 2_2: TPC for PUCCH/PUSCH\n- DCI 2_3: SRS request\n\nPDCCH는 Polar 코딩과 QPSK 변조를 사용합니다.\n\n(출처: 3GPP TS 38.211, TS 38.212, TS 38.213)"
        },
        {
            "instruction": "5G NR에서 빔 관리(Beam Management)의 P1, P2, P3 절차를 설명해주세요.",
            "output": "5G NR 빔 관리는 3단계 절차로 구성됩니다:\n\n**P1 (Initial Beam Selection):**\n- SSB 빔 스위핑을 통한 초기 빔 쌍 선택\n- gNB가 여러 SSB 빔을 순차 전송, UE가 최적 빔 식별\n- FR1: Lmax=8, FR2: Lmax=64\n- RSRP 기반 최적 빔 보고\n\n**P2 (Beam Refinement - gNB Tx):**\n- CSI-RS 기반 gNB 송신 빔 미세 조정\n- P1에서 선택된 빔 주변의 좁은 빔으로 정밀 탐색\n- UE가 CSI-RS RSRP를 측정하여 보고\n\n**P3 (Beam Refinement - UE Rx):**\n- UE 수신 빔 미세 조정\n- gNB 빔 고정, UE가 수신 빔을 스위핑\n- 최적 UE Rx 빔 결정\n\n**빔 실패 복구(BFR):**\n- 빔 실패 감지 (PDCCH 디코딩 실패 누적)\n- 새로운 후보 빔 식별\n- PRACH 기반 빔 복구 요청\n\n(출처: 3GPP TS 38.213, TS 38.214, TS 38.321)"
        },
        {
            "instruction": "5GC PDU Session Establishment 절차를 상세히 설명해주세요.",
            "output": "5GC PDU Session Establishment 절차:\n\n**1. UE → AMF (NAS):**\n- PDU Session Establishment Request\n- 포함 정보: PDU Session ID, S-NSSAI, DNN, PDU Session Type (IPv4/IPv6/Ethernet)\n\n**2. AMF → SMF (N11):**\n- Nsmf_PDUSession_CreateSMContext Request\n- AMF가 SMF 선택 (NRF를 통한 서비스 디스커버리)\n\n**3. SMF → UDM (N10):**\n- 가입자 데이터 조회 및 세션 관리 가입 확인\n\n**4. SMF → PCF (N7):**\n- SM Policy Association 설정\n- PCC Rule, QoS 정책 수신\n\n**5. SMF → UPF (N4/PFCP):**\n- PFCP Session Establishment Request\n- PDR/FAR/QER/URR 규칙 설치\n- N3 터널 (gNB↔UPF) 및 N6 인터페이스 설정\n\n**6. SMF → AMF → gNB (N2):**\n- PDU Session Resource Setup Request\n- QoS Flow 정보, UP 터널 정보 전달\n\n**7. gNB → UE (RRC):**\n- RRC Reconfiguration (DRB 설정)\n\n**8. UE → gNB → AMF → SMF:**\n- PDU Session Establishment Accept\n\nIP 주소는 SMF가 UPF를 통해 할당하거나 외부 DHCP 서버에서 할당합니다.\n\n(출처: 3GPP TS 23.502, TS 23.501)"
        },
        {
            "instruction": "5G NR에서 HARQ 프로세스의 동작 원리와 LTE와의 차이점을 설명해주세요.",
            "output": "5G NR HARQ 프로세스:\n\n**기본 동작:**\n- Incremental Redundancy 방식의 Hybrid ARQ\n- 송신 실패 시 추가 패리티 비트를 전송하여 결합\n- ACK/NACK 피드백 기반 재전송 제어\n\n**NR HARQ 특징 (LTE 대비):**\n\n| 항목 | LTE | NR |\n|------|-----|----|\n| 프로세스 수 | 고정 8개 | 최대 16개 (설정 가능) |\n| 타이밍 | 고정 (4ms RTT) | 유연 (슬롯 기반, k1 파라미터) |\n| Async/Sync | DL: Async, UL: Sync | DL: Async, UL: Async |\n| CBG 재전송 | 미지원 | 지원 (Code Block Group) |\n| 피드백 | 1-bit ACK/NACK | ACK/NACK + CBG 레벨 |\n\n**CBG (Code Block Group) 재전송:**\n- Transport Block을 여러 CBG로 분할\n- 실패한 CBG만 선택적 재전송 → 효율성 향상\n- CBGTI/CBGFI DCI 필드로 제어\n\n**NR HARQ 타이밍:**\n- DL: PDSCH 수신 후 k1 슬롯 후 PUCCH로 ACK/NACK\n- UL: PHICH 없음, DCI로 NDI(New Data Indicator) 토글하여 재전송 지시\n- k1 값: RRC/DCI로 설정 (유연한 처리 지연)\n\n(출처: 3GPP TS 38.212, TS 38.213, TS 38.321)"
        },
        {
            "instruction": "O-RAN 아키텍처에서 7-2x functional split의 의미와 Open Fronthaul 인터페이스를 설명해주세요.",
            "output": "O-RAN 7-2x Functional Split:\n\n**분리 포인트:**\n- PHY 계층 내에서 상위(High-PHY)와 하위(Low-PHY)를 분리\n- O-DU: High-PHY 이상 (채널 코딩, 스크램블링, 변조, 레이어 매핑, 프리코딩)\n- O-RU: Low-PHY (iFFT/FFT, CP 추가/제거, 빔포밍, Digital Front-End)\n\n**7-2x에서 'x'의 의미:**\n- Category A: 프리코딩을 O-DU에서 수행 → O-RU 단순화\n- Category B: 프리코딩을 O-RU에서 수행 → 프론트홀 대역폭 절약\n\n**Open Fronthaul 인터페이스:**\n\n1. **CUS-Plane (Control/User/Sync):**\n   - C-Plane: 스케줄링, 빔포밍 명령 (Section Type 1/3)\n   - U-Plane: IQ 샘플 데이터 전송 (Section Type 1)\n   - S-Plane: 동기화 (PTP/SyncE, IEEE 1588)\n\n2. **M-Plane (Management):**\n   - O-RU 구성 및 관리 (NETCONF/YANG)\n   - 소프트웨어 관리, 성능 모니터링\n\n**프론트홀 요구사항:**\n- 지연: 100~250μs (one-way)\n- 대역폭: ~25Gbps (100MHz, 4T4R)\n- 동기화: ±1.5μs (Phase), ±65ns (최적)\n\n(출처: O-RAN.WG4.CUS.0, O-RAN.WG4.MP.0)"
        },
        {
            "instruction": "5G에서 Network Slicing의 End-to-End 구현 방안을 설명해주세요.",
            "output": "5G Network Slicing E2E 구현:\n\n**1. 슬라이스 정의 (S-NSSAI):**\n- SST (Slice/Service Type): 1(eMBB), 2(URLLC), 3(mMTC), 4(V2X)\n- SD (Slice Differentiator): SST 내 세부 구분 (24-bit)\n- Configured/Allowed/Rejected NSSAI 관리\n\n**2. RAN 슬라이싱:**\n- RAN 자원 분할: PRB 할당, 스케줄링 우선순위\n- QoS Flow → DRB 매핑\n- RRC 시그널링으로 슬라이스별 측정/보고 설정\n- Network Slice Selection Assistance Information\n\n**3. Core Network 슬라이싱:**\n- AMF: 슬라이스별 AMF 선택 (NSSF 통해)\n- SMF/UPF: 슬라이스 전용 인스턴스 또는 공유\n- PCF: 슬라이스별 QoS 정책\n- NRF: 슬라이스별 NF 디스커버리\n\n**4. Transport 슬라이싱:**\n- VLAN/VxLAN/SR-MPLS 기반 트래픽 분리\n- FlexE (Flexible Ethernet) 하드 슬라이싱\n- TSN (Time-Sensitive Networking) 연동\n\n**5. 슬라이스 선택 절차:**\n- UE → AMF: Registration Request (Requested NSSAI)\n- AMF → NSSF: Slice Selection\n- NSSF → AMF: Allowed NSSAI, Target AMF Set\n- 필요시 AMF Rerouting\n\n**6. SLA 관리:**\n- NWDAF 기반 슬라이스 성능 분석\n- 자동 스케일링 및 자원 조정\n\n(출처: 3GPP TS 23.501, TS 23.502, TS 28.530)"
        },
        {
            "instruction": "LTE와 5G NR의 물리 계층 주요 차이점을 비교해주세요.",
            "output": "LTE vs 5G NR 물리 계층 비교:\n\n| 항목 | LTE | 5G NR |\n|------|-----|-------|\n| **파형** | OFDM (DL: OFDMA, UL: SC-FDMA) | OFDM (DL/UL: CP-OFDM, UL: DFT-s-OFDM) |\n| **SCS** | 15kHz 고정 | 15/30/60/120/240kHz (Numerology μ=0~4) |\n| **대역폭** | 최대 20MHz (CA로 확장) | 최대 100MHz(Sub-6), 400MHz(mmWave) |\n| **프레임** | 10ms, 1ms 서브프레임 | 10ms, 슬롯 기반 (SCS에 따라 가변) |\n| **채널코딩** | Turbo Code (데이터), TBCC (제어) | LDPC (데이터), Polar (제어) |\n| **변조** | 최대 256QAM (DL) | 최대 256QAM (1024QAM 옵션) |\n| **MIMO** | 최대 8 레이어 | 최대 16 레이어 (Massive MIMO) |\n| **빔관리** | 미지원 | P1/P2/P3 빔 관리, BFR |\n| **BWP** | 미지원 | Bandwidth Part (최대 4개/UE) |\n| **스케줄링** | 서브프레임 기반 | 슬롯/미니슬롯 기반 |\n| **HARQ** | 동기식(UL), 8 프로세스 | 비동기식, 최대 16 프로세스, CBG |\n| **Ref Signal** | CRS (셀 공통) | DMRS/CSI-RS (UE 전용, 유연) |\n\nNR은 유연한 numerology와 슬롯 구조로 다양한 서비스(eMBB/URLLC/mMTC)를 지원합니다.\n\n(출처: 3GPP TS 38.211, TS 36.211)"
        },
        {
            "instruction": "5G NR에서 Configured Grant와 Dynamic Grant의 차이점을 설명하세요.",
            "output": "Configured Grant vs Dynamic Grant:\n\n**Dynamic Grant (Type 1 스케줄링):**\n- gNB가 DCI를 통해 매 전송 시마다 UL 자원 할당\n- PDCCH 모니터링 → UL Grant 수신 → PUSCH 전송\n- 장점: 유연한 자원 할당, 높은 자원 효율\n- 단점: 스케줄링 지연 발생 (SR → BSR → Grant → Data)\n\n**Configured Grant (CG):**\n\n*Type 1:*\n- RRC로 주기적 UL 자원 사전 설정\n- DCI 없이 설정된 시점에 바로 전송\n- HARQ 프로세스 ID는 시간 기반 자동 매핑\n\n*Type 2:*\n- RRC로 파라미터 설정 후 DCI로 활성화/비활성화\n- Type 1보다 유연한 제어 가능\n\n**URLLC 적용:**\n- Configured Grant는 URLLC 서비스에 필수\n- 스케줄링 지연 제거 → 1ms 이하 레이턴시 달성\n- 소량의 주기적 트래픽에 적합 (산업 IoT, 로봇 제어)\n\n**자원 효율 vs 지연 트레이드오프:**\n- Dynamic Grant: 높은 효율, 높은 지연\n- Configured Grant: 자원 낭비 가능, 초저지연\n\n(출처: 3GPP TS 38.321, TS 38.214)"
        },
        {
            "instruction": "5GC에서 NWDAF(Network Data Analytics Function)의 역할과 활용 방안을 설명하세요.",
            "output": "NWDAF (Network Data Analytics Function):\n\n**역할:**\n- 5G 코어 네트워크의 AI/ML 기반 데이터 분석 기능\n- 네트워크 데이터를 수집, 분석하여 NF에 인사이트 제공\n- 3GPP TS 23.288에서 정의\n\n**아키텍처:**\n- NWDAF-AnLF (Analytics Logical Function): ML 모델 기반 분석\n- NWDAF-MTLF (Model Training Logical Function): ML 모델 학습\n- Nnwdaf 서비스 인터페이스 (SBI)\n\n**분석 서비스:**\n1. 슬라이스 부하 수준 분석 → 슬라이스 자원 관리\n2. NF 부하 분석 → 로드 밸런싱\n3. UE 이동성 분석 → 핸드오버 최적화\n4. UE 통신 패턴 분석 → QoS 최적화\n5. 비정상 행동 탐지 → 보안\n6. 서비스 경험 분석 → SLA 관리\n\n**데이터 수집:**\n- AMF: UE 위치, 이동성 이벤트\n- SMF: 세션 관리 이벤트, QoS\n- UPF: 사용자 플레인 통계\n- OAM: 성능 카운터, 알람\n\n**활용 NF:**\n- PCF: 정책 결정에 분석 결과 활용\n- NSSF: 슬라이스 선택 최적화\n- AMF: UE 등록/이동성 결정\n\n(출처: 3GPP TS 23.288, TS 23.501)"
        },
        {
            "instruction": "LTE에서 VoLTE 호 설정 절차를 SIP 시그널링 기준으로 설명해주세요.",
            "output": "VoLTE 호 설정 절차 (SIP 기반):\n\n**1. 사전 조건:**\n- UE가 IMS PDN에 연결 (QCI 5 기본 베어러)\n- IMS 등록 완료 (P-CSCF, S-CSCF 할당)\n\n**2. 발신 절차:**\n\na) **SIP INVITE (발신 UE → P-CSCF → S-CSCF → 착신측)**\n   - SDP Offer: 코덱 (AMR-WB/AMR-NB), 대역폭 요구\n   - 미디어 정보: RTP 포트, IP 주소\n\nb) **Dedicated Bearer 설정 (VoLTE 음성용)**\n   - PCRF → P-GW: PCC Rule (QCI 1, GBR)\n   - P-GW → S-GW → eNB: Dedicated Bearer 설정\n   - QCI 1: 100ms 지연, GBR 보장\n\nc) **SIP 100 Trying → SIP 180 Ringing**\n   - 착신 UE 벨 울림\n   - Early Media (RBT) 전송 가능\n\nd) **SIP 200 OK (착신 UE 응답)**\n   - SDP Answer: 합의된 코덱 정보\n\ne) **SIP ACK (발신 → 착신)**\n   - 미디어 세션 확립\n   - RTP/RTCP로 음성 데이터 전송\n\n**3. 종료:**\n- SIP BYE → 200 OK\n- Dedicated Bearer 해제\n\n**4. SRVCC (Voice Continuity):**\n- VoLTE → CS 핸드오버 (LTE → 2G/3G)\n- MSC Server 연동\n\n(출처: 3GPP TS 23.228, TS 24.229, TS 23.216)"
        },
        {
            "instruction": "5G NR에서 Semi-Persistent Scheduling(SPS)의 동작 원리와 적용 사례를 설명하세요.",
            "output": "Semi-Persistent Scheduling (SPS):\n\n**개념:**\n- 주기적 트래픽에 대해 첫 스케줄링만 DCI로 하고, 이후는 자동 반복\n- Dynamic Scheduling과 Configured Grant의 중간 형태\n- DL SPS와 UL Configured Grant Type 2가 유사한 메커니즘\n\n**DL SPS 동작:**\n1. RRC로 SPS 파라미터 설정 (주기, HARQ 프로세스 등)\n2. DCI Format 1_0/1_1로 활성화 (CS-RNTI 사용)\n3. 설정된 주기마다 PDSCH 자원이 자동 할당\n4. DCI로 비활성화 가능\n\n**주요 파라미터:**\n- sps-ConfigIndex: SPS 설정 인덱스\n- periodicity: 전송 주기 (10, 20, 32, 40, 64, 80, 128, 160, 320, 640ms 등)\n- nrofHARQ-Processes: HARQ 프로세스 수\n- n1PUCCH-AN: ACK/NACK 자원\n\n**적용 사례:**\n- VoNR (Voice over NR): 20ms 주기 음성 패킷\n- IoT 주기적 센서 데이터\n- 산업 자동화 주기적 제어 메시지\n- 영상 스트리밍 (일정 비트레이트)\n\n**장점:**\n- PDCCH 오버헤드 감소\n- 스케줄링 지연 감소\n- 전력 소모 절감 (PDCCH 모니터링 감소)\n\n(출처: 3GPP TS 38.214, TS 38.321, TS 38.331)"
        },
        {
            "instruction": "GTP-U와 GTP-C 프로토콜의 차이점과 각각의 역할을 설명해주세요.",
            "output": "GTP-U vs GTP-C 프로토콜:\n\n**GTP-C (GTP Control Plane):**\n- 용도: 제어 플레인 시그널링\n- 5GC에서: GTPv2-C (S5/S8 인터페이스는 PFCP로 대체)\n- EPC에서: GTPv2-C (S11, S5/S8 인터페이스)\n- 기능:\n  - 세션 생성/수정/삭제\n  - 베어러 관리\n  - 경로 관리 (Echo Request/Response)\n  - Recovery 정보 교환\n- 포트: UDP 2123\n- TEID: 제어 터널 식별\n\n**GTP-U (GTP User Plane):**\n- 용도: 사용자 데이터 전송\n- 인터페이스: N3 (gNB↔UPF), N9 (UPF↔UPF), S1-U, S5/S8\n- 기능:\n  - IP 패킷 터널링 (캡슐화/역캡슐화)\n  - 순서 번호 관리\n  - Extension Header 지원\n- 포트: UDP 2152\n- TEID: 사용자 터널 식별\n\n**주요 차이점:**\n| 항목 | GTP-C | GTP-U |\n|------|-------|-------|\n| 목적 | 시그널링 | 데이터 전송 |\n| 버전 | GTPv2 | GTPv1-U |\n| 포트 | 2123 | 2152 |\n| 메시지 | Create/Modify/Delete Session | G-PDU, Echo, Error |\n| 신뢰성 | 재전송 타이머 | 상위 계층 의존 |\n\n(출처: 3GPP TS 29.281 (GTP-U), TS 29.274 (GTPv2-C))"
        },
        {
            "instruction": "5G NR에서 RRC Inactive 상태의 특징과 도입 목적을 설명해주세요.",
            "output": "RRC Inactive 상태:\n\n**개념:**\n- LTE에 없는 NR 전용 상태 (RRC_IDLE, RRC_CONNECTED 외 제3상태)\n- UE가 네트워크 연결을 유지하면서도 저전력 상태로 전환\n\n**특징:**\n- NAS 레벨: CM-CONNECTED 유지 (AMF와 연결 유지)\n- AS 레벨: RRC 연결 일시 중단 (Suspend)\n- UE Context가 gNB(Last Serving Cell)와 AMF에 보관\n- RNA(RAN-based Notification Area) 기반 이동성 관리\n\n**장점:**\n1. **빠른 연결 재개**: RRC Resume로 full connection 복원 (수십 ms)\n   - RRC_IDLE에서의 새 연결 설정 대비 훨씬 빠름\n2. **전력 절약**: RRC_CONNECTED 대비 낮은 전력 소비\n   - DRX보다 더 깊은 절전 (Extended DRX 가능)\n3. **시그널링 감소**: 빈번한 연결/해제 오버헤드 제거\n   - mMTC 시나리오에 적합\n4. **코어 네트워크 자원 절약**: AMF/SMF 부하 감소\n\n**RNA 관리:**\n- RNA 내 이동: 페이징 불필요\n- RNA 벗어남: RAN-level Notification Area Update\n- gNB간 UE Context 전달 (XnAP)\n\n**적용 시나리오:**\n- IoT 디바이스 (간헐적 소량 데이터)\n- 배경 앱 (메신저 push 대기)\n- 저전력 센서 네트워크\n\n(출처: 3GPP TS 38.300, TS 38.304, TS 38.331)"
        },
        {
            "instruction": "5G NR의 Numerology 개념과 각 μ 값에 따른 파라미터를 설명해주세요.",
            "output": "5G NR Numerology:\n\n**개념:**\n- SCS(Subcarrier Spacing)을 유연하게 설정하는 메커니즘\n- μ (mu) 값에 따라 SCS = 15 × 2^μ kHz\n- 다양한 주파수 대역과 서비스에 최적화\n\n**Numerology별 파라미터:**\n\n| μ | SCS | 슬롯/서브프레임 | 슬롯 길이 | 심볼 수/슬롯 | CP 길이 | 적용 대역 |\n|---|-----|----------------|-----------|-------------|---------|----------|\n| 0 | 15kHz | 1 | 1ms | 14 | 4.69μs | Sub-1GHz |\n| 1 | 30kHz | 2 | 0.5ms | 14 | 2.34μs | Sub-6GHz |\n| 2 | 60kHz | 4 | 0.25ms | 14 | 1.17μs | Sub-6/mmWave |\n| 3 | 120kHz | 8 | 0.125ms | 14 | 0.57μs | mmWave |\n| 4 | 240kHz | 16 | 62.5μs | 14 | 0.29μs | SSB only |\n\n**설계 원리:**\n- 높은 SCS → 짧은 심볼/슬롯 → 낮은 지연 (URLLC)\n- 낮은 SCS → 긴 CP → 넓은 셀 커버리지\n- mmWave: 높은 SCS로 위상 잡음(phase noise) 영향 완화\n\n**BWP와 Numerology:**\n- 하나의 BWP는 하나의 numerology만 사용\n- UE에 최대 4개 BWP 설정 (활성: 1개)\n- BWP 전환으로 numerology 변경 가능\n\n**Mini-slot:**\n- 2, 4, 7 OFDM 심볼 단위 전송\n- URLLC용 초저지연 스케줄링\n\n(출처: 3GPP TS 38.211, TS 38.300)"
        },
        {
            "instruction": "5G NR Massive MIMO와 기존 MIMO의 차이점을 설명하세요.",
            "output": "Massive MIMO vs 기존 MIMO:\n\n**기존 MIMO (LTE):**\n- 안테나 수: 2T2R ~ 8T8R\n- Transmission Mode: TM1~TM10\n- CRS(Cell-specific RS) 기반 채널 추정\n- 고정 빔 또는 코드북 기반 프리코딩\n- 최대 8 레이어\n\n**Massive MIMO (5G NR):**\n- 안테나 수: 32T32R ~ 64T64R (일반적), 최대 256개\n- 3D 빔포밍 (수평 + 수직)\n- CSI-RS 기반 채널 추정 (UE별 전용)\n- Type I/II 코드북 또는 비코드북 기반\n- 최대 16 레이어 (SU-MIMO)\n\n**핵심 차이점:**\n\n1. **빔포밍 차원:**\n   - 기존: 2D (수평면만)\n   - Massive: 3D (수평 + 수직 = 전방위 커버리지)\n\n2. **MU-MIMO 성능:**\n   - 기존: 제한적 (최대 4 UE 동시)\n   - Massive: 다수 UE 동시 서비스 (공간 다중화 이득)\n\n3. **채널 추정:**\n   - 기존: CRS 오버헤드 고정\n   - Massive: CSI-RS 유연 설정, 필요시만 전송\n\n4. **에너지 효율:**\n   - 집중된 빔으로 동일 커버리지를 낮은 전력으로 달성\n   - 간섭 억제 능력 향상\n\n5. **용량 이득:**\n   - Massive MIMO: 셀 용량 3~5배 향상\n   - 셀 경계 성능 대폭 개선\n\n(출처: 3GPP TS 38.214, TS 38.211)"
        },
        {
            "instruction": "PFCP(Packet Forwarding Control Protocol)의 역할과 주요 메시지를 설명해주세요.",
            "output": "PFCP (Packet Forwarding Control Protocol):\n\n**역할:**\n- 5GC에서 N4 인터페이스 (SMF ↔ UPF) 프로토콜\n- SMF가 UPF의 패킷 처리 규칙을 설치/수정/삭제\n- 3GPP TS 29.244에서 정의\n\n**주요 정보 요소 (IE):**\n\n1. **PDR (Packet Detection Rule):**\n   - 패킷 매칭 조건 (IP 필터, GTP TEID, SDF 필터)\n   - 매칭된 패킷에 적용할 FAR/QER/URR 연결\n\n2. **FAR (Forwarding Action Rule):**\n   - 패킷 전달 동작 (Forward, Drop, Buffer, Duplicate)\n   - Outer Header Creation (GTP-U 캡슐화)\n   - Destination Interface (N3, N6, N9)\n\n3. **QER (QoS Enforcement Rule):**\n   - QoS 적용 (MBR, GBR 제한)\n   - Gate Control (Open/Close)\n   - QFI (QoS Flow Identifier) 매핑\n\n4. **URR (Usage Reporting Rule):**\n   - 사용량 보고 (볼륨, 시간, 이벤트 기반)\n   - 과금 데이터 수집\n\n**주요 메시지:**\n- PFCP Session Establishment Request/Response\n- PFCP Session Modification Request/Response\n- PFCP Session Deletion Request/Response\n- PFCP Session Report Request/Response\n- PFCP Heartbeat Request/Response\n- PFCP Association Setup/Release\n\n**전송:**\n- UDP 포트 8805\n- Heartbeat로 연결 상태 모니터링\n- Recovery 타임스탬프로 노드 재시작 감지\n\n(출처: 3GPP TS 29.244)"
        },
        {
            "instruction": "5G NR에서 Carrier Aggregation과 Dual Connectivity의 차이점을 설명하세요.",
            "output": "Carrier Aggregation (CA) vs Dual Connectivity (DC):\n\n**Carrier Aggregation:**\n- 정의: 여러 Component Carrier(CC)를 결합하여 대역폭 확대\n- 제어: 단일 MAC 엔티티에서 모든 CC 제어\n- 스케줄링: 동일 gNB에서 통합 스케줄링\n- 지연: CC 간 tight synchronization 필요\n- 최대 CC: 16개 (NR), FR1+FR2 조합 가능\n- PCell + SCell 구조\n- 백홀: 필요 없음 (동일 노드)\n\n**Dual Connectivity:**\n- 정의: UE가 두 개의 기지국(MN+SN)에 동시 연결\n- 제어: 각 노드에 별도 MAC 엔티티\n- 스케줄링: 각 노드가 독립적으로 스케줄링\n- 구성:\n  - EN-DC: LTE(MN) + NR(SN) - NSA Option 3x\n  - NR-DC: NR(MN) + NR(SN) - SA\n  - NE-DC: NR(MN) + LTE(SN)\n- MCG (Master Cell Group) + SCG (Secondary Cell Group)\n- 백홀: Xn/X2 인터페이스 필요 (non-ideal 허용)\n\n**주요 차이점:**\n| 항목 | CA | DC |\n|------|-----|----|\n| 노드 수 | 단일 | 2개 |\n| MAC | 단일 | 이중 |\n| 동기화 | Tight | Loose |\n| PDCP | 공유 | Split/Duplicate 가능 |\n| 백홀 요구 | 없음 | 있음 |\n| 이득 | 대역폭 ↑ | 대역폭 ↑ + 다이버시티 |\n\n(출처: 3GPP TS 38.300, TS 37.340)"
        },
        {
            "instruction": "5G 보안에서 SUPI와 SUCI의 개념 및 개인정보 보호 메커니즘을 설명하세요.",
            "output": "SUPI와 SUCI - 5G 개인정보 보호:\n\n**SUPI (Subscription Permanent Identifier):**\n- 가입자의 영구 식별자\n- 형식: IMSI 또는 NAI (Network Access Identifier)\n- 홈 네트워크만 알 수 있음\n- 무선 구간에서 절대 평문 전송 안 됨\n\n**SUCI (Subscription Concealed Identifier):**\n- SUPI를 암호화한 임시 식별자\n- UE가 USIM의 홈 네트워크 공개키로 SUPI 암호화\n- ECIES (Elliptic Curve Integrated Encryption Scheme) 사용\n- Profile A: Curve25519 / Profile B: secp256r1\n\n**개인정보 보호 메커니즘:**\n\n1. **Initial Registration:**\n   - UE → AMF: SUCI 전송 (SUPI 은닉)\n   - AMF → AUSF → UDM/SIDF: SUCI 복호화\n   - SIDF(Subscription Identifier De-concealing Function)만 복호화 가능\n\n2. **이후 Registration:**\n   - 5G-GUTI (Globally Unique Temporary ID) 사용\n   - AMF가 주기적으로 5G-GUTI 재할당\n\n3. **4G 대비 개선:**\n   - LTE: IMSI가 평문 전송 가능 (IMSI Catcher 취약)\n   - 5G: SUCI로 항상 암호화 → IMSI Catcher 방어\n\n4. **Null Scheme:**\n   - 암호화 미적용 옵션 (테스트/특수 용도)\n   - 운영 네트워크에서는 사용 지양\n\n(출처: 3GPP TS 33.501, TS 23.003)"
        },
        {
            "instruction": "RIS(Reconfigurable Intelligent Surface)의 동작 원리와 6G에서의 활용 방안을 설명하세요.",
            "output": "RIS (Reconfigurable Intelligent Surface):\n\n**기본 원리:**\n- 다수의 수동 반사 소자(meta-atom)로 구성된 평면\n- 각 소자의 위상(phase shift)을 개별 제어\n- 입사 전자파를 원하는 방향으로 반사/굴절\n- 증폭 없이 수동적으로 동작 → 초저전력\n\n**동작 메커니즘:**\n1. 채널 추정: BS→RIS→UE 채널 정보 획득\n2. 위상 최적화: 수신 신호가 보강 간섭되도록 각 소자 위상 계산\n3. 위상 설정: PIN 다이오드/바랙터로 위상 조정\n4. 빔 형성: 스마트 반사를 통한 passive beamforming\n\n**6G 활용 방안:**\n\n1. **커버리지 확장:**\n   - mmWave/Sub-THz 사각지대 해소\n   - NLOS 환경에서 가상 LOS 경로 생성\n   - 건물 외벽/실내 설치로 비용 효율적 커버리지\n\n2. **간섭 관리:**\n   - 간섭 신호를 null 방향으로 반사\n   - 셀 경계 사용자 SINR 개선\n\n3. **물리적 보안:**\n   - 도청자 방향으로 신호 null 생성\n   - Physical Layer Security 강화\n\n4. **ISAC (통합 센싱/통신):**\n   - RIS로 반사된 신호를 센싱에 활용\n   - 환경 인식 + 통신 동시 수행\n\n5. **에너지 효율:**\n   - 증폭기 없이 동작 → 전력 소비 극소\n   - Green Communication 핵심 기술\n\n**도전 과제:**\n- 채널 추정 오버헤드 (수백~수천 소자)\n- 실시간 위상 제어 복잡도\n- 하드웨어 불완전성 (양자화, 결합 효과)\n\n(참고: 최신 arXiv 연구 및 ITU-R IMT-2030 비전)"
        },
    ]

    log.info(f"Generated {len(protocol_qa)} expert protocol Q&A pairs")
    return protocol_qa


def generate_arxiv_qa_from_text(text: str, filename: str) -> list[dict]:
    """Generate Q&A from arXiv paper text."""
    pairs = []

    # Extract title (usually in first few lines)
    lines = text.strip().split('\n')[:20]
    title = ""
    for line in lines:
        clean = line.strip()
        if len(clean) > 20 and len(clean) < 200 and not clean.startswith('arXiv'):
            title = clean
            break

    if not title:
        return []

    # Extract abstract
    abstract = ""
    abstract_start = text.lower().find("abstract")
    if abstract_start >= 0:
        abstract_end = text.lower().find("introduction", abstract_start)
        if abstract_end < 0:
            abstract_end = abstract_start + 2000
        abstract = text[abstract_start:abstract_end].strip()
        # Clean up
        abstract = re.sub(r'^abstract[:\s]*', '', abstract, flags=re.IGNORECASE).strip()

    if len(abstract) < 100:
        # Try first substantial paragraph
        for line in text.split('\n'):
            if len(line.strip()) > 200:
                abstract = line.strip()[:1000]
                break

    if not abstract:
        return []

    # Generate Q&A about the paper's topic
    q1 = f"'{title}'에 대해 설명해주세요. 이 연구의 주요 기여와 핵심 아이디어는 무엇인가요?"
    a1 = f"논문 '{title}'의 핵심 내용:\n\n{abstract[:800]}\n\n(출처: arXiv, {filename})"

    if len(a1) > 150:
        pairs.append({"instruction": q1, "output": a1})

    # Extract key sections for more Q&A
    sections = extract_sections(text[:10000])
    for section in sections[:3]:
        clean_title = re.sub(r'^\d+(?:\.\d+)*\s+', '', section["title"]).strip()
        if len(clean_title) > 5 and len(section["content"]) > 200:
            q = f"'{title}' 논문에서 {clean_title} 부분의 핵심 내용을 설명해주세요."
            a = f"{clean_title}에 대한 설명:\n\n{section['content'][:600]}\n\n(출처: arXiv, {filename})"
            pairs.append({"instruction": q, "output": a})

    return pairs


def ollama_generate_qa(chunk: str, source_ref: str, category: str) -> list[dict]:
    """Generate Q&A using Ollama (slower, for supplementary data)."""
    prompt = f"""통신 기술 Q&A 3쌍을 생성하세요.

분야: {category}
출처: {source_ref}

내용:
{chunk[:1500]}

JSON 배열로 출력: [{{"instruction": "질문", "output": "답변 (출처: {source_ref})"}}]"""

    try:
        resp = requests.post(
            OLLAMA_URL,
            json={
                "model": MODEL,
                "prompt": prompt,
                "stream": False,
                "options": {"temperature": 0.7, "num_predict": 2048},
            },
            timeout=180,
        )
        resp.raise_for_status()
        text = resp.json().get("response", "")
        json_match = re.search(r'\[[\s\S]*\]', text)
        if json_match:
            pairs = json.loads(json_match.group())
            valid = []
            for p in pairs:
                if isinstance(p, dict) and "instruction" in p and "output" in p:
                    if len(p["instruction"]) > 15 and len(p["output"]) > 30:
                        valid.append({"instruction": p["instruction"].strip(), "output": p["output"].strip()})
            return valid
    except Exception as e:
        log.warning(f"Ollama generation failed: {e}")
    return []


def main():
    log.info("=" * 60)
    log.info("Stage 1 v2: Fast Q&A Generation Pipeline")
    log.info("=" * 60)

    start_time = time.time()
    all_qa = []

    # Load document index
    index_path = EXTRACTED_DIR / "index.json"
    if not index_path.exists():
        log.error("index.json not found")
        sys.exit(1)

    with open(index_path) as f:
        index = json.load(f)
    log.info(f"Loaded {len(index)} documents")

    # ── Phase 1: Expert-crafted Protocol Q&A (~20 pairs) ────────
    log.info("\nPhase 1: Expert protocol Q&A...")
    protocol_qa = generate_protocol_qa()
    all_qa.extend(protocol_qa)
    log.info(f"Phase 1 complete: {len(protocol_qa)} pairs")

    # ── Phase 2: RF Calculation Q&A (~80 pairs) ─────────────────
    log.info("\nPhase 2: RF calculation Q&A...")
    rf_qa = generate_rf_calculation_qa()
    all_qa.extend(rf_qa)
    log.info(f"Phase 2 complete: {len(rf_qa)} pairs")

    # ── Phase 3: Document structure extraction (~3000-4000 pairs)─
    log.info("\nPhase 3: Document structure extraction...")
    doc_qa_count = 0

    # Sort: 3GPP first (most structured), then arXiv
    index.sort(key=lambda x: (0 if x["source"] == "3gpp" else 1, x.get("spec", "")))

    for doc_idx, doc in enumerate(index):
        filepath = doc["file"]
        source = doc["source"]
        spec = doc.get("spec", "")

        try:
            with open(filepath, "r", encoding="utf-8") as f:
                text = f.read()
        except Exception:
            continue

        if len(text) < 500:
            continue

        if source == "3gpp":
            # Extract sections and create Q&A
            sections = extract_sections(text)
            definitions = extract_definitions(text)

            section_pairs = []
            for section in sections[:15]:
                section_pairs.extend(create_qa_from_section(section, spec, source))

            def_pairs = create_qa_from_definitions(definitions, spec, source)
            comp_pairs = create_comparison_qa(sections, spec)

            doc_pairs = section_pairs + def_pairs + comp_pairs
            all_qa.extend(doc_pairs)
            doc_qa_count += len(doc_pairs)

        elif source == "arxiv":
            arxiv_pairs = generate_arxiv_qa_from_text(text, Path(filepath).name)
            all_qa.extend(arxiv_pairs)
            doc_qa_count += len(arxiv_pairs)

        if (doc_idx + 1) % 50 == 0:
            log.info(f"  Processed {doc_idx+1}/{len(index)} docs, {doc_qa_count} doc-based QA")

    log.info(f"Phase 3 complete: {doc_qa_count} pairs from documents")

    # ── Phase 4: Ollama augmentation (fill to 5000+) ────────────
    current_count = len(set(hashlib.md5(qa["instruction"].encode()).hexdigest() for qa in all_qa))
    log.info(f"\nPhase 4: Ollama augmentation (current unique: ~{current_count})...")

    if current_count < 5000:
        needed = 5500 - current_count
        log.info(f"Need ~{needed} more pairs from Ollama")

        # Select diverse chunks for Ollama generation
        ollama_chunks = []
        for doc in index:
            if len(ollama_chunks) * 3 >= needed:
                break

            try:
                with open(doc["file"], "r", encoding="utf-8") as f:
                    text = f.read()
            except Exception:
                continue

            spec = doc.get("spec", "")
            source = doc["source"]
            spec_info = SPEC_INFO.get(spec, (spec, source))
            category = spec_info[1] if isinstance(spec_info, tuple) else source

            chunks = chunk_text_simple(text)
            # Sample 2 chunks per doc
            sampled = random.sample(chunks, min(2, len(chunks)))
            for chunk in sampled:
                ollama_chunks.append((chunk, f"{source} {spec}".strip(), category))

        random.shuffle(ollama_chunks)
        ollama_chunks = ollama_chunks[:needed // 3 + 10]  # 3 QA per chunk

        log.info(f"Sending {len(ollama_chunks)} chunks to Ollama...")
        ollama_count = 0

        with ThreadPoolExecutor(max_workers=2) as executor:
            futures = {
                executor.submit(ollama_generate_qa, chunk, ref, cat): i
                for i, (chunk, ref, cat) in enumerate(ollama_chunks)
            }
            for future in as_completed(futures):
                try:
                    pairs = future.result()
                    all_qa.extend(pairs)
                    ollama_count += len(pairs)
                    if ollama_count % 30 == 0:
                        log.info(f"  Ollama progress: {ollama_count} pairs from {futures[future]+1} chunks")
                except Exception as e:
                    log.warning(f"Ollama future failed: {e}")

        log.info(f"Phase 4 complete: {ollama_count} pairs from Ollama")
    else:
        log.info("Phase 4 skipped: already have enough pairs")

    # ── Deduplicate & Save ──────────────────────────────────────
    seen = set()
    unique_qa = []
    for qa in all_qa:
        h = hashlib.md5(qa["instruction"].encode()).hexdigest()
        if h not in seen:
            seen.add(h)
            unique_qa.append(qa)

    # Shuffle for training
    random.seed(42)
    random.shuffle(unique_qa)

    log.info(f"\nTotal unique Q&A pairs: {len(unique_qa)} (from {len(all_qa)} raw)")

    # Save
    output_path = OUTPUT_DIR / "telecom_qa_dataset.jsonl"
    with open(output_path, "w", encoding="utf-8") as f:
        for qa in unique_qa:
            f.write(json.dumps(qa, ensure_ascii=False) + "\n")

    # Stats
    avg_inst = sum(len(q["instruction"]) for q in unique_qa) / max(len(unique_qa), 1)
    avg_out = sum(len(q["output"]) for q in unique_qa) / max(len(unique_qa), 1)
    total_elapsed = time.time() - start_time

    log.info("=" * 60)
    log.info("Q&A Generation Complete")
    log.info(f"  Total unique pairs: {len(unique_qa)}")
    log.info(f"  Avg instruction length: {avg_inst:.0f} chars")
    log.info(f"  Avg output length: {avg_out:.0f} chars")
    log.info(f"  Total time: {total_elapsed/60:.1f} minutes")
    log.info(f"  Output: {output_path}")
    log.info("=" * 60)

    return len(unique_qa)


def chunk_text_simple(text: str, size: int = 2000) -> list[str]:
    """Simple text chunking."""
    chunks = []
    words = text.split()
    current = []
    current_len = 0
    for word in words:
        current.append(word)
        current_len += len(word) + 1
        if current_len >= size:
            chunk = ' '.join(current)
            if len(chunk) > 300:
                chunks.append(chunk)
            current = []
            current_len = 0
    if current:
        chunk = ' '.join(current)
        if len(chunk) > 300:
            chunks.append(chunk)
    return chunks


if __name__ == "__main__":
    count = main()
    sys.exit(0 if count >= 5000 else 1)
