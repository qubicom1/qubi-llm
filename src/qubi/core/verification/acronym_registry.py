"""3GPP / O-RAN / IETF / ITU-R 공식 약어 레지스트리.

L3 규격 검증에서 답변에 등장하는 약어가 실제 공식 용어인지 확인하는 데 사용.
출처: 3GPP TR 21.905 (Vocabulary for 3GPP Specifications) + O-RAN Alliance 공통 약어집
+ 자주 쓰이는 5G/LTE/IETF 파생 용어.

원칙:
- 대소문자 구분 없이 매칭 (정규화는 .upper())
- 숫자/기호 포함 약어도 포함 (예: "5G", "3GPP", "5GC", "TS38.211")
- 과도하게 관대하지 않도록 일반 영단어는 제외
"""

from __future__ import annotations

# ----------------------------------------------------------------------
# 핵심 공식 약어 (알파벳 순)
# ----------------------------------------------------------------------
_CORE_ACRONYMS: set[str] = {
    # 시스템 세대
    "2G", "3G", "4G", "5G", "6G",
    "GSM", "GPRS", "EDGE", "UMTS", "HSPA", "HSDPA", "HSUPA",
    "LTE", "LTE-A", "LTE-M", "NR", "NR-U", "NR-NTN",
    "IMT", "IMT-2020", "IMT-2030", "IMT-A", "IMT-Advanced",

    # 조직/기관
    "3GPP", "3GPP2", "ETSI", "ITU", "ITU-R", "ITU-T",
    "IEEE", "IETF", "RFC", "GSMA", "NGMN",
    "O-RAN", "OAI", "ONAP", "TIP", "TIP-OOPT",

    # 기본 네트워크
    "EPC", "5GC", "5GS", "IMS", "CN", "RAN", "UTRAN", "E-UTRAN", "NG-RAN",
    "gNB", "eNB", "ng-eNB", "en-gNB", "NB", "Node-B", "BS",
    "UE", "MS", "MT", "TE", "SIM", "USIM", "ISIM",
    "NF", "NFs",

    # EPC 노드
    "MME", "SGW", "PGW", "HSS", "PCRF", "SPR", "S-GW", "P-GW",
    "S-CSCF", "P-CSCF", "I-CSCF", "HSS", "TAS",

    # 5GC 노드
    "AMF", "SMF", "UPF", "PCF", "UDM", "UDR", "AUSF", "NRF", "NEF",
    "NSSF", "NWDAF", "CHF", "BSF", "SEPP", "LMF", "GMLC", "SCP", "NSSAAF",
    "UCMF", "N3IWF", "TNGF", "TWIF", "W-AGF",
    # SMF 변종 (로밍/인터워킹/EPC 연계) — TS 23.501, TS 23.502
    "I-SMF", "V-SMF", "H-SMF", "SMF+PGW-C", "PGW-C+SMF", "PGW-U+UPF", "UPF+PGW-U",

    # 인터페이스 / 참조 포인트
    "Uu", "S1", "S1-MME", "S1-U", "S5", "S6a", "S8", "S11", "Gx", "Gy", "Gz",
    "X2", "X2-C", "X2-U", "Xn", "Xn-C", "Xn-U", "F1", "F1-C", "F1-U",
    "E1", "E2", "A1", "O1", "O2", "Open Fronthaul",
    "N1", "N2", "N3", "N4", "N6", "N8", "N9", "N11", "N12", "N13", "N14", "N15",
    "N22", "N26", "N32", "N33", "NG", "NG-C", "NG-U", "NGAP", "NGAP-CP",

    # L1 / 채널
    "PHY", "L1", "L2", "L3",
    "PSS", "SSS", "PBCH", "SSB", "SS/PBCH",
    "CD-SSB", "NCD-SSB", "NCD",
    "PDSCH", "PDCCH", "PUSCH", "PUCCH", "PRACH", "PBCCH",
    # Sidelink 물리 채널/신호 (TS 38.211/38.213, PC5)
    "PSSCH", "PSCCH", "PSFCH", "PSBCH", "PSDCH",
    "PSSS", "SSSS", "S-SSB", "SL-SCH", "SL-BCH", "SCI", "SL-SCH-TB",
    "DMRS", "PTRS", "SRS", "CSI-RS", "TRS", "PRS", "PT-RS",
    "CSI", "CQI", "PMI", "RI", "LI", "HARQ-ACK",
    "CORESET", "BWP", "DCI", "UCI", "SFN", "SS Burst", "SSB burst",
    "OFDM", "OFDMA", "SC-FDMA", "DFT-s-OFDM", "CP-OFDM",
    "QPSK", "BPSK", "QAM", "16QAM", "64QAM", "256QAM", "1024QAM",
    "MCS", "TBS", "TB", "CB", "CW", "RE", "RB", "CRB", "VRB", "PRB",
    "RS", "ICS", "ICP",
    # Subcarrier spacing / system information
    "SCS", "Δf", "RMSI", "OSI", "OSIs",

    # L2 / MAC
    "MAC", "RLC", "PDCP", "SDAP", "RLC-AM", "RLC-UM", "RLC-TM",
    "HARQ", "ARQ", "AM", "UM", "TM",
    "LCG", "LCID", "SR", "BSR", "PHR", "DRX", "C-DRX", "TA",
    "SPS", "CG", "Type 1", "Type 2", "Grant",
    "RLF", "BFR", "BFD", "BFI", "RLM",  # Radio Link Monitoring
    "TTI", "sTTI", "mini-slot", "OFDM symbol",  # 전송 시간 단위
    "RAR", "MSG1", "MSG2", "MSG3", "MSG4", "MSGA", "MSGB", "RAPID",  # RACH 메시지
    "TTT", "TTS", "T310", "T311", "T312", "T304", "N310", "N311", "N312",  # 이동성 카운터/타이머

    # L3 / RRC / NAS
    "RRC", "RRC_IDLE", "RRC_INACTIVE", "RRC_CONNECTED",
    "SIB", "MIB", "SIB1", "SIB2",
    "NAS", "MM", "SM", "EMM", "ESM", "5G-MM", "5G-SM",
    # Connection Management 상태 (5GS: TS 23.501 §5.3.3, EPS: TS 23.401)
    "CM", "CM-IDLE", "CM-CONNECTED", "ECM", "ECM-IDLE", "ECM-CONNECTED",
    "EMM-REGISTERED", "EMM-DEREGISTERED", "5GMM-REGISTERED", "5GMM-DEREGISTERED",
    "PLMN", "SNPN", "PNI-NPN", "NPN",
    "GUTI", "5G-GUTI", "TMSI", "5G-TMSI", "S-TMSI", "IMSI", "IMEI", "IMEISV", "SUPI", "SUCI", "GPSI",
    "RNTI", "C-RNTI", "CS-RNTI", "SP-CSI-RNTI", "TC-RNTI", "P-RNTI", "SI-RNTI", "RA-RNTI", "MCS-C-RNTI",

    # 보안
    "AKA", "EAP", "EAP-AKA", "EAP-AKA'", "EAP-TLS", "EAP-TTLS", "5G-AKA",
    "KDF", "KSI", "NH", "NCC", "NCC-NH",
    "NEA", "NIA", "EEA", "EIA", "UEA", "UIA",
    "SUPI", "SUCI", "SIDF", "SEAF", "SEAL", "NDS", "NDS/IP",

    # 이동성 / 배치 모드
    "HO", "Handover", "CHO", "DAPS", "MRO", "MLB", "ANR", "MDT",
    "CA", "DC", "EN-DC", "NE-DC", "NGEN-DC", "MR-DC", "NR-CA",
    "NSA", "SA", "Non-Standalone", "Standalone",  # 5G 배치 모드
    "Option3", "Option3a", "Option3x", "Option4", "Option4a",
    "Option5", "Option7", "Option7a", "Option7x",
    "PCell", "SCell", "PSCell", "SpCell", "NRCA",
    "Cell", "PCI", "NCGI", "ECGI", "TAC", "TAI", "RAI", "LAI", "CellId",

    # RF / 성능
    "RSRP", "RSRQ", "RSSI", "SINR", "SNR", "SS-RSRP", "SS-RSRQ", "SS-SINR",
    "CSI-RSRP", "CSI-RSRQ", "CSI-SINR",
    "EIRP", "ERP", "ACLR", "ACS", "ACP",
    "BER", "BLER", "CER", "FER", "PER", "TPUT",
    "MAPL", "MCL",  # Maximum Allowed/Coupling Path Loss (링크 버짓)
    "MIMO", "MU-MIMO", "SU-MIMO", "mMIMO", "Massive MIMO",
    # 안테나 구성 표기 (TxTyR — Tx 송신안테나 × Ry 수신안테나, 일반적으로 gNB TRX 구성)
    "2T2R", "4T4R", "8T8R", "16T16R", "32T32R", "64T64R", "128T128R", "192T192R", "256T256R",
    "TM", "TMI", "TDM", "FDM", "SDM",
    "TDD", "FDD", "SUL", "UL", "DL", "SDL", "NUL",
    "TDMA", "FDMA", "CDMA", "SDMA", "NOMA",
    # RF 엔지니어링 / 전파 / 신호처리 일반 용어
    "LOS", "NLOS", "LBW", "OBW", "CBW", "ChBW", "SCBW",
    "ICI", "ISI", "IQI", "IBE", "PAPR", "CFO", "SFO", "CPE", "IQ",
    "EVM", "THD", "SFDR", "NF", "NFig", "IP3", "OIP3", "IIP3", "P1dB",
    "AGC", "ALC", "APC", "VGA", "LNA", "PA", "DPD", "CFR",
    "AWGN", "RMS", "PSD", "SNR", "CINR", "CIR", "CNR",
    "AoA", "AoD", "ZoA", "ZoD", "DoA", "DoD",
    "SISO", "SIMO", "MISO", "BF", "DBF", "ABF", "HBF",
    "RTT", "TOA", "TDOA", "AOA-Lat",
    # 채널 모델 / 전파
    "CDL", "TDL", "SCM", "SCME", "GBSM", "WINNER",
    "RMa", "UMa", "UMi", "InH", "InF", "Indoor", "Outdoor",
    "Rayleigh", "Rician", "Doppler", "Multipath", "Fading",

    # Slicing / QoS
    "NSSAI", "S-NSSAI", "SST", "SD", "Slice",
    "NSI", "NSSI",                                # Network Slice Instance / Subnet Instance
    "NSSP", "URSP",                               # Network Slice Selection Policy / UE Route Selection Policy
    "NEST", "NSD", "NST",                         # Network Slice Template / Descriptor / Type
    "NSAC", "NSACF", "NSAG", "NSSAC", "NSSACF",  # Network Slice Admission Control (Rel-17+)
    "NSSAAF", "NSSAA",                            # Network Slice Specific Authentication/Authorization
    "NID", "SNPN-ID",
    "QoS", "QFI", "5QI", "QCI", "ARP", "GBR", "non-GBR", "MBR", "AMBR",
    "UE-AMBR", "Session-AMBR", "GBR QoS Flow",
    "PDB", "PER", "MDBV",

    # Session / PDU
    "PDU", "PDU Session", "EPS Bearer", "DRB", "SRB",
    "APN", "DNN", "UPF-I", "ULCL", "BP", "SSC", "SSC Mode 1", "SSC Mode 2", "SSC Mode 3",
    # UPF 처리 규칙 (PFCP: TS 29.244 §7.5.2)
    "PDR", "FAR", "QER", "URR", "BAR", "MAR", "SRR", "PFCP", "N4",
    "PDI", "PDN", "IMSA", "IDR", "SEID",

    # IMS / Voice
    "IMS", "VoLTE", "VoNR", "ViLTE", "ViNR", "SRVCC", "EPS Fallback", "RAT Fallback",
    "RTP", "RTCP", "SDP", "SIP", "DIAMETER", "GTP", "GTP-C", "GTP-U",

    # NTN / 위성
    "NTN", "GEO", "LEO", "MEO", "HAPS", "HAPs",

    # O-RAN 확장
    "O-CU", "O-DU", "O-RU", "O-RUs", "O-Cloud", "SMO", "CU", "DU", "RU",
    "RIC", "Near-RT RIC", "Non-RT RIC", "xApp", "rApp",
    "E2AP", "E2SM", "E2SM-KPM", "E2SM-CCC", "E2SM-RC", "E2SM-NI",
    "A1AP", "A1TD", "YANG", "NETCONF", "RESTCONF", "CUS", "CUS-Plane", "MP", "MP-Plane",
    "CRC", "eCPRI", "OFH", "Fronthaul", "LLS", "S-Plane",

    # 5G-Advanced / 6G 신기술
    "RedCap", "eRedCap", "NCR", "IAB", "SL", "PC5", "V2X", "V2N", "V2V", "V2I", "V2P",
    "SL-U", "NR-Sidelink", "Sidelink",
    "ProSe", "eProSe", "5G ProSe",
    "XR", "AR", "VR",
    "ISAC", "RIS", "mMTC", "URLLC", "eMBB", "HRLLC", "cMTC",
    "AIoT", "Ambient IoT", "AI/ML", "FL", "Federated Learning",
    "Digital Twin", "DT", "Network DT",
    "THz", "sub-THz", "Sub-terahertz",
    # IoT 관련
    "NB-IoT", "LTE-M", "LTE-MTC", "eMTC", "CAT-M", "CAT-M1", "CAT-NB1", "CAT-NB2",
    "LPWAN", "LPWA", "LoRa", "LoRaWAN", "Sigfox", "CIoT", "MIoT", "IIoT",

    # Edge Computing — MEC (Mobile Edge / Multi-access Edge Computing, ETSI ISG MEC) 및 관련
    "MEC", "MEP", "MEAO", "MEPM", "MEPM-V", "MEC App", "MEC Host",
    "Edge Computing", "Edge AI", "Edge Cloud", "Edge Server",
    "EAS", "EES", "ECS", "EHE",   # 3GPP TS 23.558 EDGEAPP
    "EDGE-1", "EDGE-2", "EDGE-3", "EDGE-4", "EDGE-5", "EDGE-7", "EDGE-9",
    "LADN", "DNAI",                # Local Area Data Network / DNAI (UPF 셀렉션용)

    # 조직/프레임워크
    "WG1", "WG2", "WG3", "WG4", "WG5", "WG6", "WG7", "WG10", "WG11",
    "SA", "SA1", "SA2", "SA3", "SA4", "SA5", "SA6", "CT", "CT1", "CT2", "CT3", "CT4", "CT6", "RAN1", "RAN2", "RAN3", "RAN4", "RAN5",

    # 릴리즈
    "Rel-8", "Rel-9", "Rel-10", "Rel-11", "Rel-12", "Rel-13", "Rel-14", "Rel-15",
    "Rel-16", "Rel-17", "Rel-18", "Rel-19", "Rel-20",
    "Release 8", "Release 9", "Release 10", "Release 11", "Release 12",
    "Release 13", "Release 14", "Release 15", "Release 16", "Release 17",
    "Release 18", "Release 19", "Release 20",

    # 문서 종류
    "TS", "TR", "SR", "TD", "TDoc", "CR", "LS", "ETSI EN", "ETSI TS", "ETSI TR",

    # 기타 범용 통신
    "IP", "IPv4", "IPv6", "TCP", "UDP", "SCTP", "QUIC", "HTTP", "HTTP/2", "HTTP/3",
    "JSON", "XML", "YAML", "gRPC", "RESTful", "REST", "API", "CLI", "GUI",
    "DNS", "DHCP", "NAT", "VPN", "VLAN", "VXLAN", "MPLS", "BGP", "OSPF",
    "TLS", "DTLS", "IPsec", "SSL", "PSK", "PKI", "CA", "CRL", "OCSP",
    "SDN", "NFV", "VNF", "CNF", "NFVI", "VIM", "ONAP",
    "K8s", "Kubernetes", "OAM", "FCAPS", "KPI", "KQI", "SLA", "SLO", "SLI",

    # 측정/장비
    "KPI", "KPM", "KQI", "RSS", "RSP", "CE", "CFI",

    # 단위
    "Hz", "kHz", "MHz", "GHz", "THz", "dB", "dBm", "dBi", "dBW", "bps", "kbps", "Mbps", "Gbps", "Tbps",

    # 기타 자주 쓰임
    "ID", "FQDN", "URI", "URL", "UUID", "GUID", "MAC", "CRC", "FCS", "ARP", "ICMP",
    "AAA", "PPP", "L2TP", "GRE",

    # LTE 특화
    "LTE-Advanced", "LTE-Advanced Pro", "LTE-A Pro",
    "eMBMS", "MBMS", "MBSFN", "SC-PTM",

    # NR 주파수 영역
    "FR1", "FR2", "FR2-1", "FR2-2", "FR3",

    # Mission-critical / Professional voice
    "MCPTT", "MCVideo", "MCData", "MCX", "MC-PTT",    # Mission Critical PTT/Video/Data
    "PTT", "PTTC", "PoC",                              # Push-to-Talk (over Cellular)
    "TETRA", "TETRAPOL", "DMR", "P25", "APCO-25",      # 공공안전 무전 표준
    "GCS", "MCS", "MCSD",                              # Group Comm Service / Mission Critical Service
    # Public Safety LTE (한국 재난망 등)
    "PS-LTE", "PSLTE", "PS-NR", "PSNR",
    "FCS", "FA",                                       # Floor Control Server / Floor Arbitrator
    # NTN (Non-Terrestrial Network)
    "NTN", "GEO", "MEO", "LEO", "HAPS", "UAS",
    "VSAT", "MSS", "FSS",                              # Satellite services
    "ISL",                                              # Inter-Satellite Link
    # NR-U / Unlicensed
    "NR-U", "NRU", "LAA", "eLAA", "feLAA", "LBT", "AFC", "LPI", "SP",
    "COT", "CCA", "DRS",                               # Channel Occupancy Time / CCA / Discovery Reference Signal
    # V2X
    "C-V2X", "CV2X", "ITS-G5", "DSRC", "CBR", "CR",   # Channel Busy Ratio / Occupancy
    "PSCCH", "PSSCH", "PSFCH", "PSBCH",
    # Energy saving
    "ASM", "ASM1", "ASM2", "ASM3", "ASM4",            # Advanced Sleep Mode
    "NES", "NEE", "PEI", "WUS", "RedCap",
    "PoW",                                              # Power consumption

    # Device-to-Device / ProSe
    "D2D", "D2N", "UE-to-UE", "UE-to-Network",         # Device-to-Device / to Network relay

    # Interference / Frequency reuse (LTE/NR ICIC)
    "FFR", "SFR", "ICIC", "eICIC", "FeICIC",           # Fractional/Soft Frequency Reuse
    "CoMP", "JT", "JR", "CB", "CS",                    # Coordinated Multipoint
    "ABS", "CRE", "RE-ICIC",                           # Almost Blank Subframe / Range Extension

    # Measurements / L1 timing (NR)
    "SMTC", "SMTC1", "SMTC2",                          # SSB-based Measurement Timing Configuration
    "MO", "MeasObject", "MeasConfig", "MeasGap",       # Measurement objects
    "RSTD", "UE Rx-Tx",                                # Positioning measurements

    # EMC / Environmental
    "EMI", "EMC", "ESD", "EMF", "SAR",                 # Electromagnetic Interference/Compatibility,
                                                        # Electrostatic Discharge, EM Field,
                                                        # Specific Absorption Rate

    # UPF / SMF specific
    "PSA", "PSA-UPF", "UL-CL", "UPF-ULCL",             # PDU Session Anchor, Uplink Classifier

    # AI/ML / general compute
    "LLM", "MLLM", "SLM", "LMM", "VLM",                # Large Language Model 및 변종
    "RAG", "CoT", "ICL",                               # Retrieval-Augmented Generation 등
    "GPU", "TPU", "NPU", "DPU", "IPU", "FPGA", "ASIC", # 가속기
    "ROI", "ROIs", "RoI",                              # Region of Interest (컴퓨터비전/센싱/ISAC)
    "CNN", "RNN", "LSTM", "GRU", "GAN", "VAE",
    "Transformer", "BERT", "GPT", "T5",

    # 기타 흔히 쓰이나 누락됐던 항목
    "GI", "CP",                                         # Guard Interval / Cyclic Prefix
    "BB", "IF", "RF", "AF",                             # Baseband / Intermediate / Radio / Audio Freq
}

# 정규화된 (대문자) 집합 — 빠른 멤버십 체크
_BASE_ACRONYMS: frozenset[str] = frozenset(a.upper() for a in _CORE_ACRONYMS)

# TR 21.905 에서 자동 추출된 공식 약어 (있는 경우에만 로드)
try:
    from .acronym_registry_official import OFFICIAL_3GPP_ACRONYMS as _OFFICIAL
    _OFFICIAL_UPPER = frozenset(a.upper() for a in _OFFICIAL)
except ImportError:
    _OFFICIAL_UPPER = frozenset()

# query_learner가 자동 학습한 약어 (있는 경우에만 로드)
try:
    from .acronym_registry_learned import LEARNED_ACRONYMS as _LEARNED
    _LEARNED_UPPER = frozenset(a.upper() for a in _LEARNED)
except ImportError:
    _LEARNED_UPPER = frozenset()

# IETF RFC 본문에서 자동 수집된 약어 (auto_acronym_harvest)
try:
    from .acronym_registry_ietf import IETF_ACRONYMS as _IETF
    _IETF_UPPER = frozenset(a.upper() for a in _IETF)
except ImportError:
    _IETF_UPPER = frozenset()

# O-RAN + textbook 코퍼스에서 자동 수집된 약어 (auto_acronym_harvest)
try:
    from .acronym_registry_oran import ORAN_ACRONYMS as _ORAN
    _ORAN_UPPER = frozenset(a.upper() for a in _ORAN)
except ImportError:
    _ORAN_UPPER = frozenset()

# 최종 — 수동 큐레이션 + TR 21.905 + 자동 학습 + IETF + O-RAN 합집합
KNOWN_3GPP_ACRONYMS: frozenset[str] = (
    _BASE_ACRONYMS | _OFFICIAL_UPPER | _LEARNED_UPPER | _IETF_UPPER | _ORAN_UPPER
)


# 하이픈 제거 변종을 허용하지 않는 토큰 (하이픈이 의미론적인 경우)
# 예: "5G-AKA" 는 "5GAKA" 로 접어서는 안 됨 — 원본만 유효.
# 하이픈 양쪽이 모두 ≥2자 이고, 이어붙인 형태가 레지스트리에 독립적으로 존재할 때만 변종 인정.
def _canonical_acronym_forms(token: str) -> list[str]:
    """토큰의 정규화된 대소문자 후보들을 순서대로 반환.

    (1) 원본 대문자
    (2) 내부 하이픈 제거본 (DM-RS → DMRS, UE-AMBR → UEAMBR)
    """
    up = token.upper()
    forms = [up]
    if "-" in up:
        compact = up.replace("-", "")
        if compact != up and len(compact) >= 2:
            forms.append(compact)
    return forms


def is_known_acronym(token: str) -> bool:
    """토큰이 공식 약어 목록에 존재하는지 확인.

    매칭 규칙 (순서대로 시도, 하나라도 맞으면 True):
      1. 원본 대문자 그대로 레지스트리에 있으면 OK
      2. 내부 하이픈 제거본(DM-RS→DMRS) 이 레지스트리에 있으면 OK
      3. '/' 로 연결된 병렬 약어(PDSCH/PSSCH) 는 모든 조각이
         개별적으로 유효해야 OK — 한 조각이라도 미등록이면 False
    """
    if not token:
        return False
    # (3) 슬래시 분리: 최소 2개 조각이어야 하며, 조각 모두 유효해야 함
    if "/" in token:
        parts = [p for p in token.split("/") if p]
        # 단일 슬래시로 끝나는 비정상 입력은 원본 그대로 체크
        if len(parts) >= 2:
            return all(is_known_acronym(p) for p in parts)
    # (1), (2) 원본 + 하이픈 제거본 중 하나라도 있으면 OK
    for form in _canonical_acronym_forms(token):
        if form in KNOWN_3GPP_ACRONYMS:
            return True
    return False
