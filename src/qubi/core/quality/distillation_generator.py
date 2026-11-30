"""Knowledge Distillation용 대량 Q&A 질문 생성기.

20 카테고리 × 카테고리당 2,500 질문 = 50,000 질문.

생성 방식: 카테고리별 시드 리스트(topic × aspect × scenario)를 결정론적으로
조합해 슬롯 채우기. 각 질문은 SHA1 ID 로 dedup 되며 동일 시드 입력은 항상 동일
출력. 일별 셔플은 없음 — distillation 은 전체 풀을 처리하는 것이 목표.
"""

from __future__ import annotations

import hashlib
import itertools
import random
from dataclasses import dataclass

# ----------------------------------------------------------------------
# 20 카테고리
# ----------------------------------------------------------------------
CATEGORIES: list[str] = [
    "5G_NR_PHY",
    "5G_NR_L2",
    "5G_NR_RRC",
    "5G_Core",
    "5G_Signaling",
    "LTE",
    "EPC",
    "Transport_Network",
    "O-RAN",
    "RF_Engineering",
    "Antenna_Beamforming",
    "Energy_Saving",
    "Security",
    "KPI_Performance",
    "Troubleshooting",
    "Network_Slicing",
    "URLLC_eMBB_mMTC",
    "6G_Research",
    "Korean_Telecom_Ops",
    "Cross_Standards",
]

DIFFICULTIES = ("basic", "intermediate", "advanced")


@dataclass(frozen=True)
class DQuestion:
    qid: str
    text: str
    category: str
    difficulty: str


# ----------------------------------------------------------------------
# 카테고리별 시드 어휘 — (topic, aspect, scenario) 슬롯 입력
# ----------------------------------------------------------------------
# 한 카테고리당 약 2,500 고유 질문이 나오도록 시드 크기와 템플릿 수를 조정.
SEEDS: dict[str, dict[str, list[str]]] = {
    "5G_NR_PHY": {
        "topic": [
            "PRACH preamble", "SSB", "PBCH", "PDCCH CORESET", "PDSCH",
            "PUCCH format 0/1/2/3/4", "PUSCH", "DM-RS", "PT-RS", "SRS",
            "CSI-RS", "TRS", "Numerology(SCS)", "BWP", "OFDM symbol",
            "Slot/Mini-slot", "Frame structure", "CP (Cyclic Prefix)",
            "MCS Table 1/2/3", "Beam management", "Type I codebook",
            "Type II codebook", "URLLC PUSCH repetition", "HARQ-ACK codebook",
            "CSI feedback", "RACH 4-step", "RACH 2-step", "RA-RNTI",
            "TC-RNTI", "C-RNTI", "Search space (CSS/USS)", "Aggregation level",
            "Polar code", "LDPC code", "Rate matching", "TBS calculation",
        ],
        "aspect": [
            "정의", "구성 요소", "동작 절차", "주요 파라미터", "주파수 위치",
            "시간 도메인 매핑", "전력 제어", "스케줄링 규칙", "재전송 정책",
            "Spec 참조 (TS 38.211/212/213/214)", "초기 접속 단계 역할",
            "FR1 vs FR2 차이", "long vs short 차이", "필요 신호 처리",
            "구성 시그널링", "기본값", "L1/L2 측정", "MAC CE 와의 연계",
        ],
        "scenario": [
            "FR1 sub-6 도심", "FR2 mmWave 셀", "URLLC 전용 슬롯",
            "eMBB 일반 데이터", "동시 UE 다수", "이동 중인 UE",
            "Massive MIMO 64T64R", "초기 접속 절차", "셀 경계",
            "RACH congestion", "high-load eMBB 시간대", "셀 가장자리 UE",
        ],
    },
    "5G_NR_L2": {
        "topic": [
            "MAC PDU", "MAC subheader", "MAC CE", "Logical channel",
            "LCP (Logical Channel Prioritization)", "BSR", "PHR", "RLC TM/UM/AM",
            "RLC SDU segmentation", "RLC reassembly", "PDCP SN", "PDCP duplication",
            "PDCP discard timer", "PDCP integrity protection", "PDCP ciphering",
            "SDAP QFI mapping", "DRB", "SRB0/1/2/3", "Random Access Response",
            "Contention resolution", "Scheduling Request", "DL-SCH", "UL-SCH",
            "PCH", "BCCH", "DCCH", "DTCH", "Header compression (RoHC)",
        ],
        "aspect": [
            "정의", "구조", "필드 매핑", "동작 시퀀스", "트리거 조건",
            "스펙 참조 (TS 38.321/322/323)", "QoS 처리", "재전송 정책",
            "buffer 관리", "보안 적용 시점", "L2 latency 영향", "duplication 적용 시점",
        ],
        "scenario": [
            "DC (Dual Connectivity)", "CA (Carrier Aggregation)", "Handover",
            "RRC reconfiguration", "URLLC 짧은 패킷", "eMBB 대용량",
            "셀 변경", "초기 attach", "Bearer setup", "QoS flow 변경",
        ],
    },
    "5G_NR_RRC": {
        "topic": [
            "RRC_IDLE", "RRC_INACTIVE", "RRC_CONNECTED", "RRC Setup",
            "RRC Reconfiguration", "RRC Reestablishment", "RRC Release",
            "SIB1", "SIB2", "SIB3-9", "MIB", "PagingDRX", "Cell selection",
            "Cell reselection", "Conditional Handover (CHO)", "DAPS Handover",
            "MR-DC", "EN-DC", "NE-DC", "NGEN-DC", "UE Capability",
            "Measurement Report", "A1~A6 events", "Conditional Reconfiguration",
            "Master Information Block scheduling", "On-demand SI request",
        ],
        "aspect": [
            "상태 전이 트리거", "측정 설정", "보고 기준", "절차 시퀀스",
            "보안 활성화 시점", "스펙 참조 (TS 38.331)", "key derivation",
            "config 분리(CG/MCG)", "fallback 동작", "타임아웃 파라미터",
        ],
        "scenario": [
            "Inter-frequency HO", "Intra-frequency HO", "Inter-RAT NR→LTE",
            "Inter-RAT LTE→NR", "초기 접속", "셀 가장자리", "RLF 발생",
            "이동성 패턴 빠름", "VoNR 호 진행 중", "Slice 변경",
        ],
    },
    "5G_Core": {
        "topic": [
            "AMF", "SMF", "UPF", "PCF", "UDM", "AUSF", "NRF", "NEF", "NSSF",
            "BSF", "CHF", "5G-EIR", "UDR", "UDSF", "SEPP", "N1", "N2", "N3",
            "N4", "N6", "N7", "N8", "N9", "N10", "N11", "N12", "N13", "N14",
            "N15", "N22", "N32", "PDU Session", "QoS Flow", "5QI", "ARP",
            "GBR/Non-GBR", "Session Continuity (SSC) Mode", "Local Breakout",
            "DNN", "S-NSSAI", "GUTI/SUPI/SUCI/PEI",
        ],
        "aspect": [
            "역할 정의", "참조 인터페이스", "SBI Producer/Consumer", "주요 서비스 (Namf/Nsmf/...)",
            "스펙 참조 (TS 23.501/23.502/29.500)", "보안 컨텍스트", "OAuth2 적용 영역",
            "NF Discovery 절차", "장애 대응", "스케일링 모델", "지역 분산 배포",
        ],
        "scenario": [
            "Initial Registration", "PDU Session Establishment",
            "PDU Session Modification", "Service Request", "Handover",
            "Inter-AMF Mobility", "Inter-PLMN Roaming", "Slice 추가",
            "URSP Rule 적용", "AKMA 인증", "NSSAI 변경",
        ],
    },
    "5G_Signaling": {
        "topic": [
            "NGAP Initial Context Setup", "NGAP UE Context Release",
            "NGAP Handover Required/Request/Notify", "NGAP Path Switch",
            "NAS Registration Request", "NAS Authentication", "NAS Security Mode Command",
            "NAS PDU Session Establishment", "NAS DL/UL NAS Transport",
            "RRC Setup", "RRC Reconfiguration", "SBI HTTP/2 message",
            "PFCP Session Establishment", "PFCP Session Modification",
            "GTP-U PDU", "GTP-C v2 message", "Diameter S6a", "Diameter Rx",
        ],
        "aspect": [
            "메시지 구조", "필수/선택 IE", "성공/실패 케이스",
            "스펙 참조 (TS 38.413/24.501/29.244/29.281)",
            "신호 흐름 시퀀스", "에러 코드", "재시도 정책", "타이머",
        ],
        "scenario": [
            "초기 등록", "Handover", "Service Request", "Detach",
            "Bearer modification", "QoS 변경", "Slice 추가", "Inter-AMF",
            "Inter-RAT", "PSA 변경", "Emergency call",
        ],
    },
    "LTE": {
        "topic": [
            "EPS bearer", "Default bearer", "Dedicated bearer", "TAU",
            "RRC Connection Setup (LTE)", "RRC Connection Reestablishment",
            "PUCCH format 1/1a/1b/2/2a/3", "PDCCH DCI format 0/1A/2/2A/2C/4",
            "EPS Attach", "EPS Detach", "Handover X2", "Handover S1",
            "CA (Carrier Aggregation)", "EN-DC", "LAA", "eLAA", "feLAA",
            "MOCN/GWCN", "VoLTE QCI 1", "LTE-M", "NB-IoT", "Cat-M1/M2",
            "Cat-NB1/NB2", "PSM", "eDRX", "CIoT EPS optimization",
        ],
        "aspect": [
            "정의", "스펙 참조 (TS 36.211/213/300/331/413)", "주요 파라미터",
            "절차 시퀀스", "에러 케이스", "VoLTE 호환성", "IoT 옵션",
            "주파수 활용 (LAA)", "측정 보고", "5G interworking",
        ],
        "scenario": [
            "Attach 절차", "VoLTE 호 설정", "Handover X2", "Handover S1",
            "IRAT to NR", "IoT 디바이스 attach", "CA 2~5 carriers",
            "Roaming inbound", "VoLTE→VoNR fallback",
        ],
    },
    "EPC": {
        "topic": [
            "MME", "SGW", "PGW", "HSS", "PCRF", "S1-MME", "S1-U", "S5/S8",
            "S6a", "S11", "Gx", "Rx", "Gy/Gz", "GTPv2-C", "GTPv1-U",
            "GUTI/IMSI/IMEI", "TAI/TAC", "ECI/ECGI", "APN", "QCI", "ARP",
            "Diameter", "Charging Trigger Function", "Lawful Interception",
        ],
        "aspect": [
            "역할", "참조 인터페이스", "스펙 참조 (TS 23.401/29.272/29.274)",
            "메시지 흐름", "장애 시 fallback", "5GC 와의 interworking",
            "Charging 흐름", "Roaming 절차",
        ],
        "scenario": [
            "Attach", "Detach", "Handover X2", "Handover S1",
            "Bearer modification", "Roaming", "Emergency call",
            "VoLTE 호 설정", "PMIP 기반 흐름",
        ],
    },
    "Transport_Network": {
        "topic": [
            "Fronthaul (CPRI)", "Fronthaul (eCPRI)", "Open Fronthaul 7.2x",
            "Midhaul F1-U/F1-C", "Backhaul N3/N2",
            "MPLS-TP", "Segment Routing (SR-MPLS)", "SRv6", "SR-TE policy",
            "TSN (IEEE 802.1Qbv)", "TSN (IEEE 802.1CB)", "Ultra-low-latency",
            "Slice isolation in transport", "PTP (IEEE 1588v2)", "SyncE",
            "IEEE 802.1AS-Rev", "Boundary Clock", "Transparent Clock",
            "BFD", "ECMP", "QoS 8 class", "VLAN tagging", "MAC-sec",
            "DCN (Data Center Network)", "Spine-Leaf", "VXLAN", "EVPN-VXLAN",
        ],
        "aspect": [
            "정의", "주요 표준", "스펙 참조 (IEEE/IETF)", "QoS 매핑",
            "latency budget", "동기화 정확도", "보안 적용", "장애 복구 시간",
            "RAN 과의 연계", "사용 사례",
        ],
        "scenario": [
            "URLLC fronthaul", "eMBB backhaul", "Mobile-edge breakout",
            "Slice-aware transport", "ToE (Time-of-Event) 동기화",
            "Inter-site clock 동기화", "Fronthaul congestion",
        ],
    },
    "O-RAN": {
        "topic": [
            "O-CU", "O-DU", "O-RU", "O-Cloud", "Near-RT RIC", "Non-RT RIC",
            "SMO", "FH M-Plane", "FH U-Plane", "FH C-Plane", "FH S-Plane",
            "Open Fronthaul 7.2x", "E2 interface", "E2SM-KPM", "E2SM-RC",
            "E2SM-NI", "E2SM-CCC", "A1 interface", "A1 Policy", "A1 Enrichment",
            "O1 interface", "O2 interface", "xApp", "rApp", "WG1 use cases",
            "WG2 Non-RT RIC", "WG3 Near-RT RIC", "WG4 Open Fronthaul",
            "WG5 Open F1/W1/E1/X2/Xn", "WG6 Cloudification", "WG7 White-box HW",
            "WG8 Stack reference", "WG9 Open X-haul Transport", "WG10 OAM",
            "WG11 Security", "TIFG (Test and Integration Focus Group)",
            "CTI", "VES events", "3GPP YANG 모델", "ONAP 통합",
        ],
        "aspect": [
            "정의", "역할", "WG 분류", "스펙 문서 번호", "인터페이스 메시지",
            "보안 요구", "Conformance 시험", "Performance 시험", "Cloud-native",
            "AI/ML 통합", "수직 적용 사례",
        ],
        "scenario": [
            "Traffic Steering rApp", "QoS Prediction xApp", "Energy Saving rApp",
            "ANR xApp", "Massive MIMO Beamforming xApp", "RIC 배포",
            "Multi-vendor 통합", "Open Fronthaul Conformance", "SMO 통합",
        ],
    },
    "RF_Engineering": {
        "topic": [
            "RSRP", "RSRQ", "SINR", "SNR", "EIRP", "ERP", "Free Space Path Loss",
            "COST-231", "Okumura-Hata", "WINNER II", "TR 38.901 channel model",
            "Rayleigh fading", "Rician fading", "Doppler shift", "Multipath",
            "Delay spread", "Coherence bandwidth", "Coherence time",
            "Noise figure", "Thermal noise (kT)", "Receiver sensitivity",
            "EVM", "ACLR", "ACPR", "Spurious emission", "OOB emission",
            "Antenna gain", "HPBW", "Cross-polar isolation", "VSWR",
            "Return loss", "Insertion loss", "PA backoff", "PAPR",
            "Crest factor", "Digital pre-distortion (DPD)",
        ],
        "aspect": [
            "정의", "계산식", "측정 절차", "스펙 한계값",
            "주파수 의존성 (700MHz/2.6GHz/3.5GHz/28GHz)", "온도 영향",
            "안테나 패턴 의존성", "Cell edge 의 영향", "Backhaul 의 영향",
        ],
        "scenario": [
            "도심 매크로 셀", "도심 스몰셀", "교외 매크로", "실내 in-building",
            "지하철 터널", "FR2 mmWave 배포", "Massive MIMO 64T64R",
            "5G 단독 모드 (SA)", "Carrier Aggregation 3CC", "Beam tracking",
        ],
    },
    "Antenna_Beamforming": {
        "topic": [
            "ULA", "URA", "Cylindrical array", "MIMO 2x2", "MIMO 4x4",
            "Massive MIMO 32T32R", "Massive MIMO 64T64R", "Massive MIMO 128T128R",
            "Digital beamforming", "Analog beamforming", "Hybrid beamforming",
            "Codebook-based beamforming", "Non-codebook beamforming",
            "MU-MIMO", "SU-MIMO", "Beam refinement", "Beam tracking",
            "Beam recovery", "BFD (Beam Failure Detection)",
            "SSB-based beam sweep", "CSI-RS-based beam sweep",
            "MRT precoding", "ZF precoding", "RZF precoding", "MMSE precoding",
            "Wiener filter", "MVDR beamformer", "Generalized eigenvector beamformer",
            "Hadamard codebook", "DFT codebook", "Kronecker product codebook",
            "RIS (Reconfigurable Intelligent Surface)", "Holographic MIMO",
        ],
        "aspect": [
            "정의", "수학적 모델", "구현 방식", "복잡도", "Gain 한계",
            "Trade-off (gain vs side-lobe)", "측정 절차",
            "스펙 참조 (TS 38.214/38.901)", "Calibration 절차",
        ],
        "scenario": [
            "FR1 100MHz BWP", "FR2 400MHz BWP", "Massive MIMO 도심 매크로",
            "Cell-free 분산 안테나", "Indoor DAS", "Massive MU-MIMO 16층",
            "Beam failure 발생", "Multi-TRP", "Coordinated beamforming",
        ],
    },
    "Energy_Saving": {
        "topic": [
            "PSM", "eDRX", "C-DRX", "WUS", "GTS",
            "Symbol shutdown", "Channel shutdown", "Carrier shutdown",
            "Cell shutdown", "Network shutdown", "BS deep sleep",
            "Adaptive Sectorization Muting (ASM)", "Cell DTX/DRX",
            "AI-driven cell sleep", "SMO-driven cell sleep",
            "Active Antenna Unit (AAU) muting", "AAS muting",
            "Reduced bandwidth operation", "MIMO layer reduction",
            "TX antenna muting", "Power amplifier scaling",
            "Renewable BS (solar/wind)", "Battery backup hybrid",
            "Liquid cooling", "Free-air cooling",
            "Energy Efficiency (EE) per Mbps", "EE per Erlang",
        ],
        "aspect": [
            "정의", "동작 조건 (trigger/exit)", "Wake-up latency",
            "절전량 추정", "KPI 영향 (Throughput/Latency/HOSR)",
            "스펙 참조 (TR 38.864 / TS 28.310 / O-RAN NES)",
            "AI/ML 입력 피처", "에너지 모델", "Sleep state 계층",
            "단말 측 영향",
        ],
        "scenario": [
            "야간 저부하 시간대", "주말 부하 변동", "이벤트 후 시간대",
            "Sub-6 매크로 셀", "FR2 mmWave 스몰셀", "도심 핫스팟",
            "IoT 전용 셀", "스타디움 임시 배포", "Slice 별 적용",
        ],
    },
    "Security": {
        "topic": [
            "5G-AKA", "EAP-AKA'", "EAP-TLS", "KSEAF", "KAUSF", "KAMF",
            "KgNB", "KRRCenc", "KRRCint", "KUPenc", "KUPint",
            "SUPI", "SUCI", "PEI", "5G-GUTI", "Home Network Public Key",
            "Concealment scheme A/B", "NAS Security Mode Command",
            "AS Security Mode Command", "Integrity protection", "Ciphering",
            "NEA0/1/2/3", "NIA0/1/2/3",
            "SEPP", "PRINS", "TLS 1.3", "OAuth2", "JWT",
            "AKMA (Authentication and Key Management for Applications)",
            "GBA", "Slice-specific Authentication (NSSAA)",
            "Zero-trust", "mTLS for SBI", "Lawful Interception",
            "UE Capability privacy", "Anti-bidding-down",
            "Quantum-safe cryptography",
        ],
        "aspect": [
            "정의", "key derivation 절차", "스펙 참조 (TS 33.501)",
            "보안 위협 모델", "키 갱신 조건", "Authentication 시퀀스",
            "Inter-PLMN 보안", "O-RAN.WG11 권고 사항",
            "Compliance (FIPS/CC)", "수명 주기",
        ],
        "scenario": [
            "Initial Registration", "Inter-AMF Handover", "Inter-PLMN Roaming",
            "Slice Authentication", "AKMA 서비스 인증",
            "URLLC 보안 최소화 옵션", "Emergency call", "비인가 UE 차단",
            "SEPP downgrade attack 방어",
        ],
    },
    "KPI_Performance": {
        "topic": [
            "Accessibility (RRC Setup Success Rate)", "RRC Setup Time",
            "PDU Session Establishment Success Rate", "Service Drop Rate",
            "Handover Success Rate", "Handover Failure Rate",
            "HO ping-pong rate", "Cell Availability", "Cell Throughput (DL/UL)",
            "User Throughput Avg/P95/P5", "Spectral Efficiency",
            "Latency (E2E/Air-only)", "Jitter", "Packet Loss Rate",
            "BLER (PDSCH/PUSCH)", "Re-establishment Rate", "Paging Success Rate",
            "VoLTE/VoNR MOS", "Call Setup Time", "Drop Call Rate",
            "Energy Efficiency (EE)",
            "PRB Utilization", "CCE Utilization", "Active UE count",
            "RLC retransmission rate", "MAC HARQ retransmission rate",
        ],
        "aspect": [
            "정의", "측정 단위", "측정 주기", "스펙 참조 (TS 28.554/28.552)",
            "Counter 매핑 (Vendor)", "Threshold 설정 권고",
            "KPI 분석 흐름", "Drill-down 절차",
        ],
        "scenario": [
            "High-load cell", "Cell edge UE", "URLLC 슬라이스",
            "VoNR 호 분석", "Inter-RAT HO 분석", "Massive MIMO 셀",
            "Energy-saving 적용 후", "사용자 불만 사례 분석",
        ],
    },
    "Troubleshooting": {
        "topic": [
            "RACH 실패", "RACH msg2 missing", "RACH msg4 missing",
            "RRC Setup 실패", "RRC Reestablishment 실패", "HO 실패",
            "Inter-RAT HO 실패", "Attach 실패", "Authentication 실패",
            "PDU Session Establishment 실패", "Throughput 저하",
            "VoLTE/VoNR drop", "Latency spike", "Jitter 변동",
            "Packet loss burst", "Beam failure 빈발", "RLF 빈발",
            "PSA 변경 후 throughput 저하", "Slice 격리 실패",
            "URSP rule 미적용", "Roaming attach 실패",
            "N32 통신 실패", "AMF/SMF N11 timeout", "PFCP heartbeat 실패",
            "PRACH preamble collision", "PUCCH coverage hole",
            "PDCCH blocking", "MAC HARQ NACK 연쇄",
        ],
        "aspect": [
            "주요 원인 후보", "분석 절차", "로그 수집 포인트",
            "Counter 분석 흐름", "Trace 분석 흐름",
            "Drill-down 순서 (PHY→MAC→RLC→PDCP→RRC→NAS)",
            "Vendor 별 디버깅 도구", "Resolution 권고",
        ],
        "scenario": [
            "High-mobility 사용자", "도심 RACH congestion",
            "Inter-RAT 빈번 전환", "VoNR 진행 중", "MU-MIMO pairing",
            "Roaming inbound", "Slice 추가 후",
            "Beam recovery 후", "Carrier shutdown 후",
        ],
    },
    "Network_Slicing": {
        "topic": [
            "S-NSSAI", "SST", "SD", "Allowed/Configured/Default NSSAI",
            "NSSF", "Slice Differentiator", "URSP rule", "PDU Session per slice",
            "Slice instance lifecycle", "Slice template", "RAN slice",
            "Core slice", "Transport slice", "End-to-end slice",
            "Slice isolation (CP/UP)", "Slice-aware scheduler",
            "Slice QoS profile", "Slice charging", "Slice OAM",
            "NSSAA (Slice-specific Authentication)", "GST (Generic Slice Template)",
            "RAN scheduling weight per slice", "Network Slice Subnet Management",
        ],
        "aspect": [
            "정의", "스펙 참조 (TS 23.501/28.530/28.541)", "관리 모델 (3GPP/GSMA)",
            "할당 알고리즘", "보안 격리 요구", "QoS 매핑 절차",
            "수명 주기 관리", "Charging 매핑", "RAN/Core/Transport 분리",
        ],
        "scenario": [
            "eMBB 슬라이스", "URLLC 슬라이스", "mMTC 슬라이스",
            "Public Safety 슬라이스", "V2X 슬라이스",
            "Private Network 슬라이스", "Wholesale 모델",
            "Inter-PLMN 슬라이스 공유", "동시 다중 슬라이스 단말",
        ],
    },
    "URLLC_eMBB_mMTC": {
        "topic": [
            "Mini-slot scheduling", "PUSCH repetition Type A/B",
            "PDSCH repetition", "Configured Grant Type 1/2",
            "Semi-Persistent Scheduling", "Pre-emption indication",
            "Service-aware scheduling", "5QI 82/83 (URLLC)",
            "5QI 85 (URLLC critical)", "5QI 9 (eMBB)",
            "5QI 80 (low-latency eMBB)", "RedCap UE category",
            "RedCap PRACH/PUSCH/PDSCH 차이", "NR-Light", "ATSSS",
            "Industrial IoT", "AGV (Automated Guided Vehicle)",
            "Tactile Internet", "Cloud Robotics", "Massive sensor network",
            "Cat-M2", "Cat-NB2", "NR Cat-Light", "5G eRedCap",
        ],
        "aspect": [
            "정의", "타깃 KPI (latency/reliability/throughput)",
            "스펙 참조 (TS 38.214/38.331/22.104/22.261)",
            "스케줄링 우선순위", "에러 정정 메커니즘", "물리 자원 격리",
            "디바이스 카테고리", "Coverage Enhancement",
            "Power Saving 옵션",
        ],
        "scenario": [
            "공장 자동화", "원격 수술", "AR/VR 라이브 콘텐츠",
            "스마트 교통", "스마트 그리드 SCADA", "8K 라이브 방송",
            "센서 네트워크 1만개", "RedCap 웨어러블", "원격 운전",
        ],
    },
    "6G_Research": {
        "topic": [
            "IMT-2030 6가지 usage scenario", "Ubiquitous Connectivity",
            "Immersive Communication", "Massive Communication",
            "Hyper Reliable & Low-Latency Communication",
            "AI and Communication", "Integrated Sensing and Communication (ISAC)",
            "Sub-THz band (D-band)", "RIS (Reconfigurable Intelligent Surface)",
            "Holographic MIMO", "Cell-free Massive MIMO",
            "AI-Native Air Interface", "Joint Communication and Sensing (JCAS)",
            "Digital Twin Network", "Semantic Communication",
            "Network-controlled Repeater", "NTN integration",
            "Quantum-safe radio", "Distributed Ledger for Trust",
            "Battery-less IoT", "Backscatter communication",
            "Energy harvesting", "AI-driven Channel Coding",
            "End-to-End Learning Air Interface",
        ],
        "aspect": [
            "정의", "주요 표준화 트랙 (ITU-R/3GPP/IEEE)",
            "스펙·문서 참조", "Use case 매핑", "기술적 도전 과제",
            "예상 도입 시점", "Trade-off 분석", "AI/ML 의 역할",
            "5G 와의 차이",
        ],
        "scenario": [
            "Sub-THz 단거리 hotspot", "RIS 보조 NLOS 환경",
            "ISAC 자율주행 차량", "Cell-free 캠퍼스 배포",
            "AI native 빔포밍", "Digital Twin city operation",
            "NTN (LEO) 통합 단말", "공장 환경 deterministic",
            "원격 헬스케어 holographic", "Energy-harvesting sensor",
        ],
    },
    "Korean_Telecom_Ops": {
        "topic": [
            "이통3사 (SKT/KT/LG U+) 주파수 할당",
            "MSIT 주파수 정책", "5G 28GHz 회수 사례",
            "5G SA/NSA 전환 계획", "농어촌 5G 공동망",
            "정부 5G+ 핵심전략", "IITP 6G 연구개발",
            "ICT기금 신규 사업", "전파법 적용",
            "Qubi-LLM 플랫폼",
            "기간통신 사업자 등록 요건", "전파환경 측정",
            "공공안전망 (PS-LTE) 운영", "재난망 운영",
            "지하철·터널 in-building 솔루션",
            "스마트시티 통신 인프라", "스타디움 임시 셀 배포",
        ],
        "aspect": [
            "현황", "스펙 사항", "정책 배경", "관련 법규",
            "주요 KPI", "운영 절차", "사업 모델",
            "큐비콤의 역할", "한국 통신 환경 특화 고려사항",
        ],
        "scenario": [
            "신규 사업 기획", "RFP 응답", "사업 보고",
            "주파수 경매", "운영 최적화", "재난 상황 대응",
            "도심 핫스팟 배포", "농어촌 공동망", "IoT 서비스",
        ],
    },
    "Cross_Standards": {
        "topic": [
            "3GPP TS 38.211 ↔ O-RAN WG4 7.2x mapping",
            "3GPP TS 38.331 ↔ O-RAN WG5 F1AP mapping",
            "3GPP TS 23.501 ↔ O-RAN WG10 OAM",
            "3GPP TS 33.501 ↔ O-RAN WG11 Security",
            "IETF RFC 9000 (QUIC) ↔ 3GPP UPF",
            "IETF RFC 8200 (IPv6) ↔ 3GPP N3/N9",
            "IETF RFC 8402 (SR) ↔ Transport Slice",
            "IEEE 1588v2 ↔ 3GPP fronthaul timing",
            "IEEE 802.1Qbv (TSN) ↔ URLLC fronthaul",
            "ITU-R M.2160 ↔ IMT-2030 6G",
            "ITU-R M.2150 ↔ IMT-2020 5G",
            "ETSI MEC ↔ 3GPP UPF/EAS",
            "GSMA NG.116 GST ↔ 3GPP Slice Template",
            "3GPP TS 28.310 (Energy) ↔ O-RAN NES",
            "TR 38.864 ↔ 28.310 ↔ O-RAN.WG1.NES use cases",
            "3GPP NRF ↔ Service Mesh (Istio)",
            "ONAP ↔ O-RAN SMO",
            "TM Forum APIs ↔ 5G OAM",
        ],
        "aspect": [
            "매핑 관계", "Conformance 시험 차이",
            "용어 동기화", "버전 호환성",
            "Cross-WG 의존성", "표준 공백 (gap)",
            "구현 시 주의점",
        ],
        "scenario": [
            "Multi-vendor 통합", "Conformance 인증",
            "Open Fronthaul 7.2x 인증", "Slice E2E 시험",
            "5G→6G 마이그레이션", "5G interworking 평가",
            "Spec compliance audit",
        ],
    },
}


# ----------------------------------------------------------------------
# 템플릿 (한국어). slot: {topic}, {aspect}, {scenario}
# 각 카테고리 모두 동일한 베이스 템플릿 사용 — 카테고리 시드로 다양성 확보.
# ----------------------------------------------------------------------
TEMPLATES_BASIC: list[str] = [
    "{topic} 의 {aspect} 를 알려주세요.",
    "{topic} 가 무엇인지 {aspect} 관점에서 설명해주세요.",
    "{topic} 의 {aspect} 를 표준 스펙 기준으로 정리해주세요.",
    "{topic} 의 {aspect} 를 핵심만 짧게 설명해주세요.",
]

TEMPLATES_INTERMEDIATE: list[str] = [
    "{scenario} 환경에서 {topic} 의 {aspect} 가 어떻게 적용되나요?",
    "{topic} 의 {aspect} 에 대해 {scenario} 사례를 들어 설명해주세요.",
    "{scenario} 시나리오에서 {topic} 이(가) 동작할 때, {aspect} 는 어떻게 설계하나요?",
    "{topic} 의 {aspect} 와 관련된 트레이드오프를 {scenario} 환경에서 분석해주세요.",
    "{topic} 와(과) {scenario} 사이의 상호작용을 {aspect} 관점에서 설명해주세요.",
]

TEMPLATES_ADVANCED: list[str] = [
    "{scenario} 환경에서 {topic} 의 {aspect} 를 정량적으로 분석하고 설계 권장사항을 제시해주세요.",
    "{topic} 의 {aspect} 가 {scenario} 의 KPI 에 어떤 영향을 주는지 수식 또는 예시로 설명해주세요.",
    "{scenario} 사용 사례에서 {topic} 의 {aspect} 를 최적화하기 위한 알고리즘 또는 방법을 제안해주세요.",
    "{topic} 의 {aspect} 를 {scenario} 와 관련해 분석하고, 표준 한계와 구현 한계를 비교해주세요.",
]


# ----------------------------------------------------------------------
# Question ID
# ----------------------------------------------------------------------
def _make_qid(category: str, text: str) -> str:
    h = hashlib.sha1(f"{category}|{text}".encode("utf-8")).hexdigest()
    return f"dq_{h[:16]}"


def _difficulty_for(template_idx: int, templates_basic_n: int, templates_inter_n: int) -> str:
    if template_idx < templates_basic_n:
        return "basic"
    if template_idx < templates_basic_n + templates_inter_n:
        return "intermediate"
    return "advanced"


# ----------------------------------------------------------------------
# 카테고리당 N 개 질문 생성 (결정론적)
# ----------------------------------------------------------------------
def generate_for_category(category: str, n: int = 2500) -> list[DQuestion]:
    if category not in SEEDS:
        raise ValueError(f"Unknown category: {category}")
    seed = SEEDS[category]
    topics = seed["topic"]
    aspects = seed["aspect"]
    scenarios = seed["scenario"]

    all_templates = TEMPLATES_BASIC + TEMPLATES_INTERMEDIATE + TEMPLATES_ADVANCED
    n_basic = len(TEMPLATES_BASIC)
    n_inter = len(TEMPLATES_INTERMEDIATE)

    # 결정론적 셔플 (카테고리명 시드) — 동일 카테고리 반복 호출 시 동일 결과
    rng = random.Random(hashlib.sha1(category.encode()).digest())

    # basic: {topic} × {aspect} 만 사용 (scenario 불필요)
    # intermediate/advanced: {topic} × {aspect} × {scenario}
    candidates: list[tuple[int, str, str, str]] = []
    # basic 조합
    for ti in range(n_basic):
        for top in topics:
            for asp in aspects:
                candidates.append((ti, top, asp, ""))
    # intermediate/advanced 조합
    for ti in range(n_basic, len(all_templates)):
        for top in topics:
            for asp in aspects:
                for sc in scenarios:
                    candidates.append((ti, top, asp, sc))

    rng.shuffle(candidates)

    # 분포 목표: basic 30% + intermediate 45% + advanced 25%
    target_basic = int(n * 0.30)
    target_inter = int(n * 0.45)
    target_adv = n - target_basic - target_inter

    out: list[DQuestion] = []
    seen_qids: set[str] = set()
    counts = {"basic": 0, "intermediate": 0, "advanced": 0}
    targets = {"basic": target_basic, "intermediate": target_inter, "advanced": target_adv}

    for ti, top, asp, sc in candidates:
        if len(out) >= n:
            break
        tpl = all_templates[ti]
        diff = _difficulty_for(ti, n_basic, n_inter)
        if counts[diff] >= targets[diff]:
            continue
        if diff == "basic":
            text = tpl.format(topic=top, aspect=asp)
        else:
            text = tpl.format(topic=top, aspect=asp, scenario=sc)
        qid = _make_qid(category, text)
        if qid in seen_qids:
            continue
        seen_qids.add(qid)
        out.append(DQuestion(qid=qid, text=text, category=category, difficulty=diff))
        counts[diff] += 1

    # 분포 쿼터를 다 채우지 못해도 남은 후보로 채움
    if len(out) < n:
        for ti, top, asp, sc in candidates:
            if len(out) >= n:
                break
            tpl = all_templates[ti]
            diff = _difficulty_for(ti, n_basic, n_inter)
            text = tpl.format(topic=top, aspect=asp) if diff == "basic" else tpl.format(topic=top, aspect=asp, scenario=sc)
            qid = _make_qid(category, text)
            if qid in seen_qids:
                continue
            seen_qids.add(qid)
            out.append(DQuestion(qid=qid, text=text, category=category, difficulty=diff))
            counts[diff] += 1

    return out


def generate_all(per_category: int = 2500) -> list[DQuestion]:
    out: list[DQuestion] = []
    for cat in CATEGORIES:
        out.extend(generate_for_category(cat, per_category))
    return out


# ----------------------------------------------------------------------
# CLI: 통계 출력
# ----------------------------------------------------------------------
if __name__ == "__main__":
    import sys
    n = int(sys.argv[1]) if len(sys.argv) > 1 else 2500
    total = 0
    for cat in CATEGORIES:
        qs = generate_for_category(cat, n)
        diff_count = {"basic": 0, "intermediate": 0, "advanced": 0}
        for q in qs:
            diff_count[q.difficulty] += 1
        print(f"  {cat:25s} → {len(qs):5d} 질문 (basic {diff_count['basic']}, int {diff_count['intermediate']}, adv {diff_count['advanced']})")
        total += len(qs)
    print(f"\n총 {len(CATEGORIES)} 카테고리, {total} 질문")
    print("\n샘플 질문:")
    for q in generate_for_category(CATEGORIES[0], 5):
        print(f"  [{q.difficulty:12s}] {q.text}")
