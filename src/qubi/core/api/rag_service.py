"""RAG 서비스 레이어.

scripts/rag_pipeline.py 의 로직을 async 서비스 클래스로 래핑.
BGE-M3 임베딩 → Milvus 벡터DB → 하이브리드 검색 → vLLM RAG.
"""

import asyncio as _asyncio
import logging
import os
_COMPANY_INTRO_PREFIX = os.environ.get("QUBI_COMPANY_INTRO_PREFIX", "company/intro")
import re
import time
import uuid
from collections.abc import AsyncGenerator
from dataclasses import dataclass, field
from pathlib import Path

import httpx
import numpy as np

logger = logging.getLogger("qubi.rag_service")

# ── 3GPP / O-RAN / 통신 약어 → 정식 용어 확장 매핑 (검색 품질 향상) ──
_TERM_EXPANSIONS: dict[str, list[str]] = {
    # ── 약카테고리 retrieval-miss 큐레이션: 직접검색 grounding 검증된 한->영/약어 다리 ──
    "cyclic prefix": ["OFDM", "symbol", "physical resource mapping"],
    "순환전치":       ["cyclic prefix", "OFDM", "symbol"],
    "c-rnti":         ["RNTI", "MAC", "scheduling"],
    "ue capability":  ["UE radio capability", "capability transfer"],
    "단말 능력":      ["UE radio capability", "capability transfer"],
    # ── PHY / L1 ──
    "ssb": ["SS/PBCH block", "synchronization signal block", "SS block"],
    "ss/pbch": ["SSB", "synchronization signal block"],
    "coreset": ["control resource set", "CORESET"],
    "csi-rs": ["channel state information reference signal", "CSI-RS"],
    "csi": ["channel state information", "CSI"],
    "dmrs": ["demodulation reference signal", "DM-RS"],
    "ptrs": ["phase tracking reference signal", "PT-RS"],
    "srs": ["sounding reference signal", "SRS"],
    "prach": ["physical random access channel", "PRACH"],
    "pucch": ["physical uplink control channel", "PUCCH"],
    "pdcch": ["physical downlink control channel", "PDCCH"],
    "pdsch": ["physical downlink shared channel", "PDSCH"],
    "pusch": ["physical uplink shared channel", "PUSCH"],
    "pbch": ["physical broadcast channel", "PBCH"],
    "dci": ["downlink control information", "DCI"],
    "uci": ["uplink control information", "UCI"],
    "ofdm": ["orthogonal frequency division multiplexing", "OFDM"],
    "cp-ofdm": ["cyclic prefix OFDM", "CP-OFDM"],
    "dft-s-ofdm": ["DFT-spread-OFDM", "DFT-s-OFDM"],
    "scs": ["subcarrier spacing", "SCS"],
    "bwp": ["bandwidth part", "BWP"],
    # "re" omitted — 너무 짧아 "core", "procedure" 등에 오매칭; 필요시 RE로 검색
    "rb": ["resource block", "RB"],
    "prb": ["physical resource block", "PRB"],
    "crb": ["common resource block", "CRB"],
    "slot": ["slot", "NR slot"],
    "tdd": ["time division duplex", "TDD"],
    "fdd": ["frequency division duplex", "FDD"],
    "mimo": ["multiple input multiple output", "MIMO"],
    "mu-mimo": ["multi-user MIMO", "MU-MIMO"],
    "su-mimo": ["single-user MIMO", "SU-MIMO"],
    "beamforming": ["beam forming", "beamforming", "빔포밍"],
    "beam management": ["beam management", "빔 관리", "beam tracking"],
    "ldpc": ["low density parity check", "LDPC"],
    "polar code": ["polar code", "polar coding"],
    "qam": ["quadrature amplitude modulation", "QAM"],
    "256qam": ["256-QAM", "256 QAM"],
    "1024qam": ["1024-QAM", "1024 QAM"],
    "crc": ["cyclic redundancy check", "CRC"],
    "tbs": ["transport block size", "TBS"],
    "mcs": ["modulation and coding scheme", "MCS"],
    "cqi": ["channel quality indicator", "CQI"],
    "ri": ["rank indicator", "RI"],
    "pmi": ["precoding matrix indicator", "PMI"],
    # ── L2 (MAC / RLC / PDCP / SDAP) ──
    "harq": ["hybrid automatic repeat request", "HARQ"],
    "mac": ["medium access control", "MAC"],
    "rlc": ["radio link control", "RLC"],
    "pdcp": ["packet data convergence protocol", "PDCP"],
    "sdap": ["service data adaptation protocol", "SDAP"],
    "bsr": ["buffer status report", "BSR"],
    "sr": ["scheduling request", "SR"],
    "drx": ["discontinuous reception", "DRX"],
    "lcp": ["logical channel prioritization", "LCP"],
    # ── L3 / RRC ──
    "rrc": ["radio resource control", "RRC"],
    "sib": ["system information block", "SIB"],
    "mib": ["master information block", "MIB"],
    "handover": ["handover", "핸드오버", "HO"],
    "ho": ["handover", "핸드오버"],
    "cell reselection": ["cell reselection", "셀 재선택"],
    "measurement report": ["measurement report", "측정 보고"],
    "conditional handover": ["conditional handover", "CHO"],
    "daps": ["dual active protocol stack", "DAPS handover"],
    # ── Radio Measurements ──
    "rsrp": ["reference signal received power", "RSRP"],
    "rsrq": ["reference signal received quality", "RSRQ"],
    "sinr": ["signal to interference plus noise ratio", "SINR"],
    "ss-rsrp": ["SS-RSRP", "SS reference signal received power"],
    "ss-rsrq": ["SS-RSRQ", "SS reference signal received quality"],
    "ss-sinr": ["SS-SINR"],
    "csi-rsrp": ["CSI-RSRP", "CSI reference signal received power"],
    "rssi": ["received signal strength indicator", "RSSI"],
    "bler": ["block error rate", "BLER"],
    # ── RF / Link Budget / Propagation ──
    "링크 버짓": ["link budget", "링크버짓", "link budget calculation"],
    "link budget": ["link budget", "링크 버짓", "링크버짓"],
    "path loss": ["path loss", "경로 손실", "pathloss"],
    "경로 손실": ["path loss", "pathloss"],
    "pathloss": ["path loss", "경로 손실"],
    "free space loss": ["free space path loss", "FSPL"],
    "shadow fading": ["shadow fading", "shadowing", "섀도 페이딩"],
    "penetration loss": ["penetration loss", "건물 침투 손실"],
    "antenna gain": ["antenna gain", "안테나 이득"],
    "eirp": ["effective isotropic radiated power", "EIRP"],
    "tx power": ["transmit power", "송신 전력"],
    "noise figure": ["noise figure", "NF", "잡음 지수"],
    "thermal noise": ["thermal noise", "열잡음"],
    "sensitivity": ["receiver sensitivity", "수신 감도"],
    "fr1": ["frequency range 1", "FR1", "sub-6GHz"],
    "fr2": ["frequency range 2", "FR2", "mmWave", "밀리미터파"],
    "mmwave": ["millimeter wave", "mmWave", "FR2", "밀리미터파"],
    "sub-6": ["sub-6GHz", "FR1"],
    # ── RAN Architecture ──
    "gnb": ["gNodeB", "base station", "gNB", "기지국"],
    "en-gnb": ["en-gNB", "E-UTRA-NR dual connectivity gNB"],
    "du": ["distributed unit", "DU", "gNB-DU"],
    "cu": ["central unit", "CU", "gNB-CU"],
    "cu-cp": ["CU control plane", "gNB-CU-CP"],
    "cu-up": ["CU user plane", "gNB-CU-UP"],
    "ru": ["radio unit", "RU"],
    "ric": ["RAN intelligent controller", "RIC"],
    "near-rt ric": ["near real-time RIC", "Near-RT RIC", "near-RT RAN intelligent controller"],
    "non-rt ric": ["non real-time RIC", "Non-RT RIC", "non-RT RAN intelligent controller"],
    "e2": ["E2 interface", "E2"],
    "a1": ["A1 interface", "A1"],
    "o1": ["O1 interface", "O1"],
    "f1": ["F1 interface", "F1"],
    "xn": ["Xn interface", "Xn"],
    "ng": ["NG interface", "NG"],
    "n2": ["N2 interface", "N2"],
    "n3": ["N3 interface", "N3"],
    "sctp": ["stream control transmission protocol", "SCTP"],
    "ngap": ["NG application protocol", "NGAP"],
    "xnap": ["Xn application protocol", "XnAP"],
    "f1ap": ["F1 application protocol", "F1AP"],
    "rrc": ["radio resource control", "RRC"],
    # ── O-RAN ──
    "o-ran": ["O-RAN", "open RAN", "Open Radio Access Network"],
    "open ran": ["O-RAN", "Open RAN", "Open Radio Access Network"],
    "xapp": ["xApp", "near-RT RIC application"],
    "rapp": ["rApp", "non-RT RIC application"],
    "smo": ["service management and orchestration", "SMO"],
    "o-cu": ["O-CU", "O-RAN central unit"],
    "o-du": ["O-DU", "O-RAN distributed unit"],
    "o-ru": ["O-RU", "O-RAN radio unit"],
    "fronthaul": ["fronthaul", "프론트홀", "O-RAN fronthaul"],
    # ── 5G Core (5GC) ──
    "ue": ["user equipment", "UE", "단말"],
    "nr": ["new radio", "5G NR"],
    "5gc": ["5G core", "5GC", "5G core network"],
    "5g core": ["5GC", "5G core network", "fifth generation core"],
    "amf": ["access and mobility management function", "AMF"],
    "smf": ["session management function", "SMF"],
    "upf": ["user plane function", "UPF"],
    "nrf": ["network repository function", "NRF"],
    "nssf": ["network slice selection function", "NSSF"],
    "ausf": ["authentication server function", "AUSF"],
    "udm": ["unified data management", "UDM"],
    "udr": ["unified data repository", "UDR"],
    "pcf": ["policy control function", "PCF"],
    "af": ["application function", "AF"],
    "nef": ["network exposure function", "NEF"],
    "scp": ["service communication proxy", "SCP"],
    "sepp": ["security edge protection proxy", "SEPP"],
    "pdu session": ["PDU session", "PDU 세션"],
    "network slicing": ["network slicing", "네트워크 슬라이싱"],
    "sba": ["service based architecture", "SBA", "서비스 기반 아키텍처"],
    "sbi": ["service based interface", "SBI"],
    "qos": ["quality of service", "QoS"],
    "qos flow": ["QoS flow", "QoS 플로우"],
    "5qi": ["5G QoS identifier", "5QI"],
    "ursp": ["UE route selection policy", "URSP"],
    "nssai": ["network slice selection assistance information", "NSSAI", "S-NSSAI"],
    "registration": ["registration", "등록 절차"],
    "authentication": ["authentication", "인증"],
    "roaming": ["roaming", "로밍"],
    # ── Procedures ──
    "random access": ["random access", "RACH", "RA procedure"],
    "rach": ["random access channel", "RACH", "random access"],
    "initial access": ["initial access", "초기 접속"],
    "paging": ["paging", "페이징"],
    "attach": ["attach", "접속"],
    "detach": ["detach", "분리"],
    "idle mode": ["idle mode", "RRC_IDLE"],
    "connected mode": ["connected mode", "RRC_CONNECTED"],
    "inactive mode": ["inactive mode", "RRC_INACTIVE"],
    # ── URLLC / mMTC / eMBB ──
    "urllc": ["ultra reliable low latency communication", "URLLC"],
    "embb": ["enhanced mobile broadband", "eMBB"],
    "mmtc": ["massive machine type communication", "mMTC"],
    "minislot": ["mini-slot", "minislot"],
    # ── Carrier Aggregation / Dual Connectivity ──
    "ca": ["carrier aggregation", "CA"],
    "dc": ["dual connectivity", "DC"],
    "en-dc": ["E-UTRA-NR dual connectivity", "EN-DC"],
    "nsa": ["non-standalone", "NSA"],
    "sa": ["standalone", "SA"],
    "mcg": ["master cell group", "MCG"],
    "scg": ["secondary cell group", "SCG"],
    "pcell": ["primary cell", "PCell"],
    "scell": ["secondary cell", "SCell"],
    "pscell": ["primary secondary cell", "PSCell"],
    # ── SON / ANR / MLB ──
    "son": ["self organizing network", "SON"],
    "anr": ["automatic neighbour relation", "ANR"],
    "mlb": ["mobility load balancing", "MLB"],
    "mro": ["mobility robustness optimization", "MRO"],
    # ── Miscellaneous Telecom ──
    "phy": ["physical layer", "PHY"],
    "ran": ["radio access network", "RAN"],
    "cn": ["core network", "CN"],
    "enb": ["eNodeB", "eNB", "LTE base station"],
    "lte": ["long term evolution", "LTE", "4G"],
    "eps": ["evolved packet system", "EPS"],
    "epc": ["evolved packet core", "EPC"],
    "volte": ["voice over LTE", "VoLTE"],
    "vonr": ["voice over NR", "VoNR"],
    "ims": ["IP multimedia subsystem", "IMS"],
    "dss": ["dynamic spectrum sharing", "DSS"],
    "nr-u": ["NR unlicensed", "NR-U"],
    "iab": ["integrated access and backhaul", "IAB"],
    "ntn": ["non-terrestrial network", "NTN"],
    "redcap": ["reduced capability", "RedCap", "NR-Light"],
    "sidelink": ["sidelink", "PC5", "V2X sidelink"],
    "v2x": ["vehicle to everything", "V2X"],
    "d2d": ["device to device", "D2D"],
    "positioning": ["positioning", "측위", "NR positioning"],
    "mbs": ["multicast broadcast service", "MBS"],
    "xdd": ["cross-division duplex", "XDD"],
}

# ── 3GPP / O-RAN 주제 → 권위 스펙 매핑 (스펙 관련성 부스트) ──
_SPEC_TOPIC_MAP: dict[str, list[str]] = {
    # ── PHY 채널 & 신호 (TS 38.211 물리 채널/신호, 38.212 다중화/코딩, 38.213/214 절차) ──
    "ssb": ["38.211", "38.213"],
    "ss/pbch": ["38.211", "38.213"],
    "synchronization signal": ["38.211", "38.213"],
    "cell search": ["38.213"],
    "pdcch": ["38.211", "38.213"],
    "pdsch": ["38.211", "38.214"],
    "pusch": ["38.211", "38.214"],
    "pucch": ["38.211", "38.213"],
    "prach": ["38.211", "38.213"],
    "pbch": ["38.211"],
    "dmrs": ["38.211"],
    "ptrs": ["38.211"],
    "csi-rs": ["38.211", "38.214"],
    "srs": ["38.211", "38.214"],
    "coreset": ["38.211", "38.213"],
    "dci": ["38.212", "38.213"],
    "uci": ["38.212", "38.213"],
    "bwp": ["38.211", "38.213"],
    "ofdm": ["38.211"],
    "subcarrier spacing": ["38.211"],
    "scs": ["38.211"],
    "resource block": ["38.211"],
    "slot": ["38.211", "38.213"],
    "tdd": ["38.211", "38.213"],
    "fdd": ["38.211"],
    "modulation": ["38.211"],
    "channel coding": ["38.212"],
    "ldpc": ["38.212"],
    "polar": ["38.212"],
    "crc": ["38.212"],
    "tbs": ["38.214"],
    "mcs": ["38.214"],
    "cqi": ["38.214"],
    "ri": ["38.214"],
    "pmi": ["38.214"],
    # ── L1 절차 ──
    "harq": ["38.213", "38.214"],
    # ── Network Slicing: title 이 일반명이라 spec-boost (28.5xx mgmt + 38.300) ──
    "network slice":   ["28.541", "28.531", "28.530", "38.300"],
    "slice isolation": ["28.541", "28.530", "38.300"],
    "network slicing": ["28.541", "28.531", "28.530"],
    "슬라이스":         ["28.541", "28.530"],
    "s-nssai":         ["28.541", "38.300"],
    # ── 코어 토픽 확장 (batch2): PHY중심 맵의 MAC/RRC/코딩/기능 공백 보강 ──
    "cyclic prefix":      ["38.211"],
    "numerology":         ["38.211"],
    "rate matching":      ["38.212"],
    "aggregation level":  ["38.213"],
    "c-rnti":             ["38.321", "38.213"],
    "mu-mimo":            ["38.214"],
    "precoding":          ["38.214"],
    "ue capability":      ["38.331", "38.306"],
    "buffer status":      ["38.321"],
    "scheduling request": ["38.321"],
    "logical channel":    ["38.321"],
    "rlc":                ["38.322"],
    "pdcp":               ["38.323"],
    "measurement report": ["38.331"],
    "mcptt":              ["24.379", "24.380"],
    "beam management": ["38.213", "38.214"],
    "beam": ["38.213", "38.214"],
    "power control": ["38.213"],
    "timing advance": ["38.213"],
    "random access": ["38.211", "38.213"],
    "rach": ["38.211", "38.213"],
    "initial access": ["38.213"],
    "paging": ["38.213", "38.304"],
    "drx": ["38.213", "38.321"],
    # ── MIMO & 안테나 ──
    "mimo": ["38.211", "38.214"],
    "beamforming": ["38.214"],
    "codebook": ["38.214"],
    "precoding": ["38.211", "38.214"],
    "antenna port": ["38.211"],
    # ── MAC (TS 38.321) ──
    "mac": ["38.321"],
    "bsr": ["38.321"],
    "sr": ["38.321"],
    "lcp": ["38.321"],
    "scheduling": ["38.321", "38.214"],
    # ── RLC / PDCP / SDAP ──
    "rlc": ["38.322"],
    "pdcp": ["38.323"],
    "sdap": ["37.324"],
    # ── RRC (TS 38.331) & 이동성 ──
    "rrc": ["38.331"],
    "sib": ["38.331"],
    "mib": ["38.331"],
    "handover": ["38.300", "38.331", "38.413"],
    "핸드오버": ["38.300", "38.331"],
    "conditional handover": ["38.300", "38.331"],
    "daps": ["38.300", "38.331"],
    "cell reselection": ["38.304"],
    "measurement": ["38.215", "38.331"],
    "measurement report": ["38.331"],
    "idle mode": ["38.304"],
    "connected mode": ["38.331"],
    # ── Radio Measurements ──
    "rsrp": ["38.215"],
    "rsrq": ["38.215"],
    "sinr": ["38.215"],
    "ss-rsrp": ["38.215"],
    "bler": ["38.214"],
    # ── RF / Link Budget / 전파 ──
    "링크 버짓": ["38.901", "38.104"],
    "link budget": ["38.901", "38.104"],
    "링크버짓": ["38.901", "38.104"],
    "path loss": ["38.901"],
    "경로 손실": ["38.901"],
    "pathloss": ["38.901"],
    "propagation": ["38.901"],
    "전파 모델": ["38.901"],
    "channel model": ["38.901"],
    "shadow fading": ["38.901"],
    "penetration loss": ["38.901"],
    "free space": ["38.901"],
    "uma": ["38.901"],
    "umi": ["38.901"],
    "indoor": ["38.901"],
    "rf requirement": ["38.104"],
    "sensitivity": ["38.104"],
    "tx power": ["38.104"],
    "eirp": ["38.104"],
    "noise figure": ["38.104"],
    "spurious emission": ["38.104"],
    "aclr": ["38.104"],
    "evm": ["38.104"],
    "fr1": ["38.104"],
    "fr2": ["38.104"],
    "frequency range": ["38.104"],
    "mmwave": ["38.104", "38.901"],
    "band": ["38.104", "38.101-1", "38.101-2"],
    # ── RAN 아키텍처 (TS 38.300 / 38.401 / 38.410+) ──
    "gnb": ["38.300", "38.401"],
    "gNodeB": ["38.300", "38.401"],
    "기지국": ["38.300", "38.401"],
    "du": ["38.401"],
    "cu": ["38.401"],
    "cu-cp": ["38.401"],
    "cu-up": ["38.401"],
    "f1": ["38.401", "38.470"],
    "xn": ["38.420"],
    "ng": ["38.410", "38.413"],
    "ran architecture": ["38.300", "38.401"],
    "split": ["38.401"],
    # ── 5G Core (TS 23.501 / 23.502 / 23.503) ──
    "5gc": ["23.501", "23.502"],
    "5g core": ["23.501", "23.502"],
    "코어": ["23.501", "23.502"],
    "core": ["23.501", "23.502"],
    "amf": ["23.501", "23.502"],
    "smf": ["23.501", "23.502"],
    "upf": ["23.501", "23.502"],
    "nrf": ["23.501", "23.502"],
    "nssf": ["23.501"],
    "ausf": ["23.501", "33.501"],
    "udm": ["23.501", "23.502"],
    "udr": ["23.501"],
    "pcf": ["23.501", "23.503"],
    "af": ["23.501"],
    "nef": ["23.501", "23.502"],
    "scp": ["23.501"],
    "sepp": ["23.501", "33.501"],
    "pdu session": ["23.501", "23.502"],
    "network slicing": ["23.501"],
    "네트워크 슬라이싱": ["23.501"],
    "sba": ["23.501"],
    "sbi": ["23.501"],
    "qos": ["23.501", "38.300"],
    "5qi": ["23.501"],
    "nssai": ["23.501"],
    "ursp": ["23.503"],
    "registration": ["23.502"],
    "authentication": ["23.502", "33.501"],
    "roaming": ["23.501"],
    # ── Security (TS 33.501) ──
    "security": ["33.501"],
    "encryption": ["33.501"],
    "integrity protection": ["33.501"],
    # ── O-RAN (Milvus 에 실제 저장된 spec 이름과 정확히 일치시킴) ──
    # 전체 WG를 부스트 대상으로: 일반 O-RAN 질의
    "o-ran": [
        "O-RAN", "O-RAN WG1", "O-RAN WG2", "O-RAN WG3", "O-RAN WG4",
        "O-RAN WG5", "O-RAN WG6", "O-RAN WG7", "O-RAN WG10", "O-RAN WG11",
        "O-RAN SMO", "O-RAN TIFG",
    ],
    "open ran": [
        "O-RAN", "O-RAN WG1", "O-RAN WG2", "O-RAN WG3", "O-RAN WG4",
        "O-RAN WG5", "O-RAN WG6", "O-RAN WG7", "O-RAN WG10", "O-RAN WG11",
        "O-RAN SMO", "O-RAN TIFG",
    ],
    "오픈랜": [
        "O-RAN", "O-RAN WG1", "O-RAN WG2", "O-RAN WG3", "O-RAN WG4",
        "O-RAN WG5", "O-RAN WG6", "O-RAN WG7", "O-RAN WG10", "O-RAN WG11",
        "O-RAN SMO", "O-RAN TIFG",
    ],
    # 주제별 핀포인트 부스트 (각 WG의 정확한 spec 값)
    "ric": ["O-RAN WG1", "O-RAN WG2", "O-RAN WG3", "O-RAN SMO"],
    "near-rt ric": ["O-RAN WG3"],
    "non-rt ric": ["O-RAN WG2", "O-RAN SMO"],
    "xapp": ["O-RAN WG3"],
    "rapp": ["O-RAN WG2", "O-RAN SMO"],
    "smo": ["O-RAN SMO", "O-RAN WG2"],
    "e2ap": ["O-RAN WG3"],
    "e2sm": ["O-RAN WG3"],
    "a1ap": ["O-RAN WG2"],
    "a1-p": ["O-RAN WG2"],
    "a1-ei": ["O-RAN WG2"],
    "o1 interface": ["O-RAN WG10"],
    "o2 interface": ["O-RAN WG6"],
    "o-cloud": ["O-RAN WG6"],
    "fronthaul": ["O-RAN WG4", "O-RAN"],
    "7-2x": ["O-RAN WG4"],
    "cus-plane": ["O-RAN WG4"],
    "m-plane": ["O-RAN WG4"],
    "s-plane": ["O-RAN WG4"],
    "ptp": ["O-RAN WG4"],
    "ecpri": ["O-RAN WG4"],
    "o-cu": ["O-RAN WG1", "O-RAN WG3"],
    "o-du": ["O-RAN WG1", "O-RAN WG3", "O-RAN WG4"],
    "o-ru": ["O-RAN WG1", "O-RAN WG4"],
    "oam architecture": ["O-RAN WG10"],
    "o-ran security": ["O-RAN WG11"],
    "zero trust": ["O-RAN WG11"],
    "traffic steering": ["O-RAN", "O-RAN WG1", "O-RAN WG3"],
    "energy saving": ["O-RAN", "O-RAN WG3"],
    "ran slicing": ["O-RAN", "O-RAN WG1"],
    "ran intelligent controller": ["O-RAN WG2", "O-RAN WG3"],
    "otic": ["O-RAN TIFG"],
    # ── IETF 프로토콜 (신규 RFC 인덱싱 대응) ──
    "tcp": ["RFC 793", "RFC 9293", "RFC 5681", "RFC 7323", "RFC 6298", "RFC 2018"],
    "udp": ["RFC 768"],
    "ip": ["RFC 791", "RFC 8200"],
    "icmp": ["RFC 792"],
    "arp": ["RFC 826"],
    "ipv6": ["RFC 8200", "RFC 4861", "RFC 4862", "RFC 4193"],
    "sctp": ["RFC 4960"],
    "quic": ["RFC 9000", "RFC 9001", "RFC 9002"],
    "tls": ["RFC 8446", "RFC 5246", "RFC 9147"],
    "dtls": ["RFC 9147"],
    "http": ["RFC 9110", "RFC 9111", "RFC 9112", "RFC 9113"],
    "http/2": ["RFC 9113", "RFC 7540"],
    "http/3": ["RFC 9114", "RFC 9204"],
    "sip": ["RFC 3261", "RFC 3262", "RFC 3263", "RFC 3264", "RFC 3265"],
    "rtp": ["RFC 3550", "RFC 3551"],
    "srtp": ["RFC 3711"],
    "sdp": ["RFC 4566"],
    "ice": ["RFC 8445"],
    "stun": ["RFC 5389", "RFC 8489"],
    "turn": ["RFC 5766", "RFC 8656"],
    "webrtc": ["RFC 8445", "RFC 3550", "RFC 3711"],
    "diameter": ["RFC 6733", "RFC 7155"],
    "radius": ["RFC 2865", "RFC 2866"],
    "oauth": ["RFC 6749", "RFC 6819", "RFC 8252", "RFC 9068"],
    "jwt": ["RFC 7519"],
    "jws": ["RFC 7515"],
    "jwe": ["RFC 7516"],
    "oauth 2": ["RFC 6749"],
    "ipsec": ["RFC 4301", "RFC 4303", "RFC 7296"],
    "ikev2": ["RFC 7296"],
    "dns": ["RFC 1034", "RFC 1035", "RFC 2181"],
    "dnssec": ["RFC 4033", "RFC 4034", "RFC 4035"],
    "dot": ["RFC 7858"],
    "doh": ["RFC 8484"],
    "netconf": ["RFC 6241", "RFC 8040"],
    "yang": ["RFC 7950", "RFC 6020"],
    "restconf": ["RFC 8040"],
    "segment routing": ["RFC 8402", "RFC 8660", "RFC 8986"],
    "srv6": ["RFC 8986", "RFC 9256"],
    "bgp": ["RFC 4271", "RFC 7911", "RFC 4760"],
    "ospf": ["RFC 2328", "RFC 5340"],
    "is-is": ["RFC 1195", "RFC 5308"],
    "mpls": ["RFC 3031", "RFC 3032", "RFC 5036"],
    "pmipv6": ["RFC 5213"],
    "mipv6": ["RFC 6275"],
    "coap": ["RFC 7252"],
    "6lowpan": ["RFC 6282"],
    "rpl": ["RFC 6550"],
    "ntp": ["RFC 5905"],
    "rfc": ["RFC"],  # 일반 "RFC" 언급
    # ── 교과서 카테고리 ──
    "링크 버짓": ["텍스트북: RF 기초", "텍스트북: KPI/계산", "5G NR Link Budget"],
    "link budget": ["텍스트북: RF 기초", "텍스트북: KPI/계산", "5G NR Link Budget"],
    "안테나": ["텍스트북: RF 기초"],
    "antenna": ["텍스트북: RF 기초"],
    "전파": ["텍스트북: RF 기초"],
    "propagation": ["텍스트북: RF 기초"],
    "페이딩": ["텍스트북: RF 기초"],
    "fading": ["텍스트북: RF 기초"],
    "mimo": ["텍스트북: RF 기초", "38.214", "38.211"],
    "beamforming": ["텍스트북: RF 기초", "38.214"],
    "ofdm": ["텍스트북: RF 기초", "38.211"],
    "ssb": ["38.211", "38.213", "텍스트북: RAN 아키텍처"],
    "2g": ["텍스트북: 세대 비교"],
    "3g": ["텍스트북: 세대 비교"],
    "4g": ["텍스트북: 세대 비교"],
    "5g": ["텍스트북: 세대 비교", "38.300"],
    "6g": ["텍스트북: 세대 비교", "텍스트북: 고급 주제", "ITU-R M.2160"],
    "gsm": ["텍스트북: 세대 비교"],
    "umts": ["텍스트북: 세대 비교"],
    "세대 비교": ["텍스트북: 세대 비교"],
    "imt-2020": ["ITU-R M.2083", "텍스트북: 세대 비교"],
    "imt-2030": ["ITU-R M.2160", "텍스트북: 고급 주제"],
    "초기 접속": ["텍스트북: RAN 아키텍처", "38.213", "38.331"],
    "initial access": ["텍스트북: RAN 아키텍처", "38.213", "38.331"],
    "페이징": ["텍스트북: RAN 아키텍처", "38.331"],
    "paging": ["텍스트북: RAN 아키텍처", "38.331"],
    "bwp": ["텍스트북: RAN 아키텍처", "38.213"],
    "split option": ["텍스트북: RAN 아키텍처", "O-RAN WG4"],
    "cu du ru": ["텍스트북: RAN 아키텍처"],
    "epc": ["텍스트북: 코어 네트워크", "23.401"],
    "5gc": ["텍스트북: 코어 네트워크", "23.501"],
    "pdu session": ["텍스트북: 코어 네트워크", "23.501", "23.502"],
    "pdu 세션": ["텍스트북: 코어 네트워크", "23.501", "23.502"],
    "backhaul": ["텍스트북: 전송망"],
    "fronthaul": ["텍스트북: 전송망", "O-RAN WG4"],
    "ptp": ["텍스트북: 전송망", "O-RAN WG4", "ITU-T G.8275.1", "RFC 5905"],
    "syncE": ["텍스트북: 전송망"],
    "transport slicing": ["텍스트북: 전송망"],
    "phy layer": ["텍스트북: 프로토콜", "38.211"],
    "mac layer": ["텍스트북: 프로토콜", "38.321"],
    "rlc layer": ["텍스트북: 프로토콜", "38.322"],
    "pdcp": ["텍스트북: 프로토콜", "38.323"],
    "sdap": ["텍스트북: 프로토콜"],
    "rrc": ["텍스트북: 프로토콜", "38.331"],
    "nas protocol": ["텍스트북: 프로토콜", "24.501"],
    "5g-aka": ["텍스트북: 보안", "33.501", "RFC 5448"],
    "eap-aka": ["텍스트북: 보안", "RFC 5448"],
    "encryption": ["텍스트북: 보안", "33.501"],
    "ims": ["텍스트북: 세대 비교", "23.228", "RFC 3261"],
    "volte": ["텍스트북: 세대 비교", "23.228", "RFC 3261"],
    "vonr": ["텍스트북: 세대 비교", "23.501"],
    "srvcc": ["23.216"],
    "throughput": ["텍스트북: KPI/계산"],
    "처리량 계산": ["텍스트북: KPI/계산"],
    "지연 버짓": ["텍스트북: KPI/계산", "텍스트북: 고급 주제"],
    "latency": ["텍스트북: KPI/계산"],
    "urllc": ["텍스트북: 고급 주제", "38.300", "38.214"],
    "embb": ["텍스트북: 고급 주제", "38.300"],
    "mmtc": ["텍스트북: 고급 주제"],
    "ntn": ["텍스트북: 고급 주제", "38.821"],
    "v2x": ["텍스트북: 고급 주제", "38.885"],
    "redcap": ["텍스트북: 고급 주제", "38.875"],
    "positioning": ["텍스트북: 고급 주제", "38.305"],
    "energy saving": ["텍스트북: 고급 주제", "O-RAN"],
    # ── 트러블슈팅 카테고리 ──
    "핸드오버 실패": ["트러블슈팅: 핸드오버", "Troubleshooting Handover", "38.331"],
    "rlf": ["트러블슈팅: RLF", "38.331"],
    "ping-pong": ["트러블슈팅: 핸드오버"],
    "attach 실패": ["트러블슈팅: Attach/등록", "24.501"],
    "registration reject": ["트러블슈팅: Attach/등록", "24.501"],
    "pdu session 실패": ["트러블슈팅: PDU 세션", "23.502"],
    "qfi": ["트러블슈팅: QoS/슬라이싱", "23.501"],
    "slice sla": ["트러블슈팅: QoS/슬라이싱", "28.530"],
    "beam failure": ["트러블슈팅: 빔 관리", "38.213"],
    # ── NSA / EN-DC / CA ──
    "en-dc": ["37.340"],
    "nsa": ["37.340", "38.300"],
    "sa": ["38.300", "23.501"],
    "dual connectivity": ["37.340"],
    "dc": ["37.340"],
    "carrier aggregation": ["38.300", "38.213"],
    "ca": ["38.300", "38.213"],
    "mcg": ["37.340"],
    "scg": ["37.340"],
    # ── URLLC / eMBB / mMTC ──
    "urllc": ["38.300", "38.211", "38.214"],
    "embb": ["38.300", "38.211"],
    "mmtc": ["38.300", "38.211"],
    # ── NR-U / IAB / NTN / Sidelink / RedCap ──
    "nr-u": ["38.889"],
    "iab": ["38.300", "38.174"],
    "ntn": ["38.300", "38.821"],
    "sidelink": ["38.300", "38.331"],
    "v2x": ["38.300", "38.885"],
    "redcap": ["38.300", "38.875"],
    "mbs": ["38.300", "23.247"],
    # ── LTE / EPC 레거시 ──
    "lte": ["36.300", "36.211"],
    "epc": ["23.401"],
    "eps": ["23.401"],
    "volte": ["23.228"],
    "ims": ["23.228"],
    # ── SON ──
    "son": ["36.300", "38.300"],
    "anr": ["36.300"],
    "mlb": ["36.300"],
    "mro": ["36.300"],
    # ── 회사 소개 (사내 문서의 회사 소개 폴더 prefix boost — 폴더는 QUBI_COMPANY_INTRO_PREFIX) ──
    # spec 매칭은 정확 또는 폴더 prefix(`b + "/"`) 둘 다 인정한다 — _hybrid_search 참조.
    "회사 소개": [_COMPANY_INTRO_PREFIX],
    "회사소개": [_COMPANY_INTRO_PREFIX],
    "회사 개요": [_COMPANY_INTRO_PREFIX],
    "회사개요": [_COMPANY_INTRO_PREFIX],
    "큐비콤 소개": [_COMPANY_INTRO_PREFIX],
    "큐비콤소개": [_COMPANY_INTRO_PREFIX],
    "퀴비콤 소개": [_COMPANY_INTRO_PREFIX],
    "qubicom intro": [_COMPANY_INTRO_PREFIX],
    "qubicom introduction": [_COMPANY_INTRO_PREFIX],
    "company profile": [_COMPANY_INTRO_PREFIX],
    "company introduction": [_COMPANY_INTRO_PREFIX],
    "회사소개서": [_COMPANY_INTRO_PREFIX],
}


# ----------------------------------------------------------------------
# 자동 학습된 쿼리 확장 — query_learner 가 주기적으로 갱신.
# 모듈 임포트 시 1회 로드, 프로세스 수명 동안 캐시.
# 재로드가 필요하면 FastAPI 재시작 (크론이 maintenance_window 로 수행).
# ----------------------------------------------------------------------
_LEARNED_EXPANSIONS: dict[str, list[str]] = {}
try:
    import json as _json
    from pathlib import Path as _Path
    _le_path = _Path(__file__).resolve().parents[4] / "data" / "learned_expansions.json"
    if _le_path.exists():
        import re as _re2
        _raw_learned = _json.loads(_le_path.read_text(encoding="utf-8"))
        # 한글 키 auto-learned 확장은 query_learner 공출현 오학습 garbage(흔한단어/문법조각->무관 약어 blob).
        # 데이터 파일은 보존하되 로드 시 무시(재오염 방어). ASCII 약어만 적용.
        _LEARNED_EXPANSIONS = {_k: _v for _k, _v in _raw_learned.items() if not _re2.search("[가-힣]", _k)}
        logger.info("learned_expansions 로드: %d/%d (한글 garbage %d 드롭)",
                    len(_LEARNED_EXPANSIONS), len(_raw_learned), len(_raw_learned) - len(_LEARNED_EXPANSIONS))
except Exception as _e:
    logger.warning("learned_expansions 로드 실패: %s", _e)


# ── 한->영 큐레이션 배치 ─────────────────────────────────────────
# DB-copy 프로브로 약카테고리 fallback 용어의 영어 다리 도출·검증(6 GROUND, 회귀0, 과잉부스트0).
# _TERM_EXPANSIONS = 쿼리 텍스트 다리(한->영 간극 보완), _SPEC_TOPIC_MAP = 점수 부스트(임계값 통과 레버).
_TERM_EXPANSIONS.update({
    "타이밍 어드밴스": ["timing advance", "TA command", "MAC"],
    "셀프리":         ["cell-free massive MIMO", "distributed antenna"],
    "셀 프리":        ["cell-free massive MIMO", "distributed antenna"],
    "테라헤르츠":     ["terahertz", "sub-THz", "sub-terahertz"],
    "세미 퍼시스턴트": ["semi-persistent scheduling", "SPS"],
    "측정 갭":        ["measurement gap", "configuration"],
    "그랜트프리":     ["configured grant", "grant-free", "uplink"],
    "그랜트 프리":    ["configured grant", "grant-free", "uplink"],
    # 기존 단말 능력/ue capability 보강(RRC·transfer 추가로 0.0136->0.0207)
    "단말 능력":     _TERM_EXPANSIONS.get("단말 능력", []) + ["UE capability transfer", "RRC"],
    "ue capability": _TERM_EXPANSIONS.get("ue capability", []) + ["UE capability transfer", "RRC"],
})
_SPEC_TOPIC_MAP.update({
    "측정 갭":        ["38.133", "38.331"],
    "측정갭":         ["38.133", "38.331"],
    "타이밍 어드밴스": ["38.321"],
    "그랜트프리":     ["38.321"],
    "그랜트 프리":    ["38.321"],
    "세미 퍼시스턴트": ["38.321"],
    "단말 능력":      ["38.331", "38.306"],
})


def _expand_query(query: str) -> str:
    """쿼리에 약어 확장 용어를 추가하여 검색 재현율을 높인다.

    2글자 이하 약어(ue, nr, ho, dc, ca 등)는 단어 경계 매칭으로 오매칭 방지.
    수동 `_TERM_EXPANSIONS` 와 자동 학습된 `_LEARNED_EXPANSIONS` 를 모두 적용.
    """
    query_lower = query.lower()
    expansions: list[str] = []
    # 두 소스를 순차 적용 — 중복은 하단에서 필터링
    sources: list[dict] = [_TERM_EXPANSIONS, _LEARNED_EXPANSIONS]
    for source in sources:
        for abbr, terms in source.items():
            # 짧은 약어(2자 이하)는 word boundary 체크로 오매칭 방지
            if len(abbr) <= 2:
                if not re.search(rf'\b{re.escape(abbr)}\b', query_lower):
                    continue
            elif abbr not in query_lower:
                continue
            for term in terms:
                if term.lower() not in query_lower and term not in expansions:
                    expansions.append(term)
    # retrieval-miss 보정: spec-topic 매칭 시 권위 spec 번호를 검색 쿼리에 주입해
    # dense/BM25 가 관련 spec 청크를 surface 하도록(합성 한국어 쿼리 보완). _SPEC_TOPIC_MAP 재사용.
    spec_terms = [s for s in sorted(_get_spec_boost(query)) if s not in query]
    extra = expansions + spec_terms
    if extra:
        return f"{query} ({' '.join(extra)})"
    return query


def _get_spec_boost(query: str) -> set[str]:
    """쿼리에서 관련 권위 스펙 번호를 추출."""
    query_lower = query.lower()
    boosted_specs: set[str] = set()
    for topic, specs in _SPEC_TOPIC_MAP.items():
        if topic in query_lower:
            boosted_specs.update(specs)
    return boosted_specs


def _spec_matches_boost(spec: str, boosted: set[str]) -> bool:
    """spec 이 boosted set 에 매칭되는지 — 정확 매칭 또는 폴더 prefix.

    3GPP TS 번호("38.211")는 정확 매칭만 인정 (다른 spec 의 부분문자열로 잘못
    잡히지 않도록). NAS 폴더 경로("회사 소개 폴더")는 그 하위 모든 문서
    (`b + "/"` 로 시작) 를 boost 대상으로 인정.
    """
    if not boosted:
        return False
    if spec in boosted:
        return True
    for b in boosted:
        if "/" in b and (spec == b or spec.startswith(b + "/") or spec.startswith(b)):
            return True
    return False


# 쿼리 → title 키워드 boost 매핑.
# 같은 폴더(회사 소개 폴더) 안에 여러 문서가 있을 때 — 회사소개서.pptx 가
# 신용평가 자료보다 위로 올라오도록 title 매칭으로 추가 boost.
_TITLE_BOOST_MAP: dict[str, list[str]] = {
    # 한국어 "회사 소개" 류
    "회사 소개":   ["회사소개서", "회사소개", "회사 소개", "company profile"],
    "회사소개":    ["회사소개서", "회사소개", "company profile"],
    "회사 개요":   ["회사소개서", "회사소개", "회사 개요"],
    "회사개요":    ["회사소개서", "회사소개"],
    "큐비콤 소개": ["회사소개서", "큐비콤", "qubicom"],
    "큐비콤소개":  ["회사소개서", "큐비콤"],
    "회사소개서":  ["회사소개서"],
    "company profile":      ["company profile", "회사소개서"],
    "company introduction": ["회사소개서"],
    "qubicom intro":        ["회사소개서", "qubicom"],
    "qubicom introduction": ["회사소개서", "qubicom"],
    # ── 6G arxiv 연구 논문 (spec='' 이라 spec-boost 불가 → title 매칭으로 보정) ──
    # arxiv 청크는 spec='' / section='' 이고 식별 가능한 필드가 title 뿐이라
    # _SPEC_TOPIC_MAP(spec 매칭)으로는 못 건드린다. 쿼리에 6G 주제어가 있고 AND
    # dense rank-1 로 잡힌 청크의 title 에도 같은 주제어가 있을 때만 ×1.6 발동 →
    # 0.01167(dense 단독) → 0.0187 로 임계값(0.014) 위로 올린다(grounding 보존).
    # title 키워드는 3GPP/textbook 과 겹치지 않는 6G 변별어만 사용(표준문서 오보정 방지).
    "6g":                                  ["6g", "isac", "integrated sensing", "reconfigurable intelligent surface", "cell-free", "fluid antenna", "sub-thz", "terahertz", "ai-native", "digital twin", "spectrum aggregation", "semantic communication"],
    "isac":                                ["isac", "integrated sensing"],
    "integrated sensing":                  ["integrated sensing", "isac"],
    "ai-native":                           ["ai-native", "integrated sensing"],
    "ai and communication":                ["ai-native", "integrated sensing", "isac"],
    "reconfigurable intelligent surface":  ["reconfigurable intelligent surface", "intelligent surface"],
    "cell-free":                           ["cell-free", "cell free"],
    "fluid antenna":                       ["fluid antenna"],
    "sub-thz":                             ["sub-thz", "terahertz"],
    "terahertz":                           ["terahertz", "sub-thz"],
    "digital twin":                        ["digital twin"],
    "spectrum aggregation":                ["spectrum aggregation"],
    "semantic communication":              ["semantic communication"],
    # ── 코어 통신 토픽: 관련 문서 검색됐으나 임계값 탈락 → title ×1.6 grounding 복구.
    #    (slicing 은 title 이 일반명이라 무효 → _SPEC_TOPIC_MAP 으로 처리)
    "harq":           ["harq"],
    "energy saving":  ["energy saving", "energy savings", "network energy", "에너지 절감", "sleep"],
    "energy savings": ["energy saving", "energy savings", "network energy", "에너지 절감", "sleep"],
    "에너지 절감":     ["에너지 절감", "energy saving", "energy savings", "network energy", "sleep"],
    "deep sleep":     ["energy saving", "energy savings", "network energy", "에너지 절감", "deep sleep", "sleep"],
}


def _get_title_boost(query: str) -> list[str]:
    """쿼리에 _TITLE_BOOST_MAP 패턴이 있으면 title 매칭용 lowercase 키워드 반환."""
    q_lower = query.lower()
    out: list[str] = []
    seen: set[str] = set()
    for topic, kws in _TITLE_BOOST_MAP.items():
        if topic in q_lower:
            for kw in kws:
                kl = kw.lower()
                if kl not in seen:
                    seen.add(kl)
                    out.append(kl)
    return out


def _title_matches_boost(title: str, keywords: list[str]) -> bool:
    if not keywords or not title:
        return False
    title_lower = title.lower()
    return any(kw in title_lower for kw in keywords)


def _tokenize_for_bm25(text: str) -> list[str]:
    """BM25용 토큰화: '/'와 '-'도 분리하여 SS/PBCH → [ss, pbch, ss/pbch] 등."""
    text_lower = text.lower()
    # 기본 공백 분리
    raw_tokens = text_lower.split()
    tokens = []
    for tok in raw_tokens:
        tokens.append(tok)
        # '/'가 포함된 토큰은 하위 파트도 추가 (SS/PBCH → ss, pbch)
        if "/" in tok:
            tokens.extend(part for part in tok.split("/") if part)
        # '-'가 포함된 토큰은 하위 파트도 추가 (CSI-RS → csi, rs)
        if "-" in tok:
            tokens.extend(part for part in tok.split("-") if part)
    return tokens

# 설정 상수
MILVUS_DB_PATH = str(Path(__file__).parents[4] / "data" / "milvus_qubi.db")
# 회사 NAS 컬렉션은 별도 DB 파일에 격리. 인덱서가 이 파일에만 락을 잡으므로
# 3GPP 등 표준 컬렉션 검색은 인덱서 실행 중에도 영향받지 않는다.
# 환경변수 QUBI_COMPANY_MILVUS_DB_PATH 로 위치 오버라이드 가능.
COMPANY_MILVUS_DB_PATH = os.environ.get(
    "QUBI_COMPANY_MILVUS_DB_PATH",
    str(Path(__file__).parents[4] / "data" / "milvus_company.db"),
)
# 표준 규격 컬렉션 (3GPP/O-RAN/IETF/ITU-R)
COLLECTION_NAME = "qubi_3gpp_docs"  # backward compat alias
STANDARDS_COLLECTION = "qubi_3gpp_docs"
# 회사 NAS 문서 컬렉션 (사내 규정/매뉴얼/회의록 등)
COMPANY_COLLECTION = "qubi_company_docs"
ALL_COLLECTIONS = (STANDARDS_COLLECTION, COMPANY_COLLECTION)


def _db_path_for_collection(coll_name: str) -> str:
    """컬렉션별 Milvus DB 파일 경로."""
    if coll_name == COMPANY_COLLECTION:
        return COMPANY_MILVUS_DB_PATH
    return MILVUS_DB_PATH
# BM25 build/search 를 건너뛸 컬렉션 (메모리/속도 보호).
# 회사 NAS 컬렉션은 170만+ 청크라 BM25 인-메모리 인덱스가 GB 단위로 커지고,
# 매 질의마다 1.7M tokens 전체 스캔이 3GPP 검색까지 늦춤. dense (Milvus) 만 사용.
# 환경변수 QUBI_BM25_DISABLED_COLLECTIONS 로 오버라이드 가능 (콤마 구분).
_bm25_disabled_env = os.environ.get("QUBI_BM25_DISABLED_COLLECTIONS", COMPANY_COLLECTION)
BM25_DISABLED_COLLECTIONS: frozenset[str] = frozenset(
    s.strip() for s in _bm25_disabled_env.split(",") if s.strip()
)

# ── 컬렉션 라우터 ─────────────────────────────────────────────────────────
# 통신 이론(3GPP/O-RAN/RFC) 질문 → qubi_3gpp_docs 만 검색.
# 회사(NAS 문서) 질문 → qubi_company_docs 만 검색.
# 양쪽이 모두 필요한 hybrid 질문 → 둘 다 검색.
# 기본 정책: company 신호가 없으면 theory-only — 1.64M NAS 청크 스캔을 피해 속도/품질 동시 보호.

# 회사/사내 문서 의도 키워드 (정규식 — 한국어/영문 모두)
# 주의: "NAS" 단독은 3GPP Non-Access Stratum 과 겹쳐 회사 신호로 안 쓴다.
# "NAS 공유/폴더/파일/마운트/스토리지" 처럼 파일 시스템 맥락일 때만 회사 신호.
#
# STRONG vs WEAK 분리:
#   - STRONG: 회사명·HR·행정·파일확장자 — 통신 약어가 함께 있어도 사내 자료 의도가 명확.
#     theory 신호와 함께 있으면 hybrid (양쪽 검색).
#   - WEAK:   "교육자료/공용문서/연구소" 같은 일반 한국어 단어 — 통신 표준 텍스트에도
#     섞일 수 있어 단독으로는 회사라 단정하기 어려움. theory 신호가 있으면 theory only
#     로 downgrade 하여 1.64M NAS 청크 스캔과 결과 혼입을 차단한다.
_STRONG_COMPANY_PATTERNS: tuple[re.Pattern, ...] = tuple(
    re.compile(p, flags=re.IGNORECASE) for p in (
        r"\bqubicom\b",
        r"큐비콤|퀴비콤",
        r"우리\s*(회사|팀|장비|시스템|제품|프로젝트|연구소)",
        r"(회사|사내|내부)\s*(문서|규정|매뉴얼|회의록|보고서|발표|자료|정책|가이드)",
        r"\bNAS\s*(공유|폴더|경로|파일|드라이브|마운트|스토리지)",
        r"회의록|품의|기안|결재|출장\s*보고|휴가\s*규정|복지\s*규정",
        r"\.(pptx|docx|xlsx|hwp|hwpx)\b",     # pdf 제외 — 3GPP TS 도 pdf
        # 사내 행정/HR 키워드
        r"결재\s*품의|품의\s*문서|법인\s*카드|인수\s*인계|사직서|신용\s*평가",
        r"연차\s*현황|연차\s*신청|월차|반차|휴가\s*(현황|신청|일정)",
        r"보안\s*규정|출입\s*증|입사\s*지원",
    )
)

_WEAK_COMPANY_PATTERNS: tuple[re.Pattern, ...] = tuple(
    re.compile(p, flags=re.IGNORECASE) for p in (
        r"공용문서|연구소|연구개발",
        r"교육자료|발표자료|프로젝트\s*보고서|착수\s*보고|준공\s*보고",
        r"공용문서\s*/\s*교육자료",
        # NAS 최상위 디렉터리명 — 일반 한국어 단어와 겹쳐 약 신호로 둔다.
        r"안전관리|회사공통자료|기술교육자료",
        # 사내 매뉴얼은 "회사/사내" 한정에서 위 두번째 패턴이 잡음.
        # 단독 "매뉴얼" 은 너무 일반적이라(3GPP 매뉴얼 도 매뉴얼) 회사 신호로 잡지 않음.
    )
)

# 하위 호환을 위해 통합 뷰 유지 (외부 import 가능성).
_COMPANY_PATTERNS: tuple[re.Pattern, ...] = _STRONG_COMPANY_PATTERNS + _WEAK_COMPANY_PATTERNS

# 통신 이론(3GPP/표준) 의도 키워드
_THEORY_PATTERNS: tuple[re.Pattern, ...] = tuple(
    re.compile(p, flags=re.IGNORECASE) for p in (
        r"\b(TS|TR)\s*\d{2}\.\d{3}",       # 3GPP TS/TR 번호
        r"\bRFC\s*\d{3,5}\b",              # IETF RFC
        r"\bO[- ]?RAN\b|오\s*란",
        r"\bITU[- ]?[RTD]?\b",
        r"\b(?:Rel|Release)\s*[- ]?\d{1,2}\b",   # Rel-17, Release 18
        r"\b3GPP\b",
        r"\b(?:5G|4G|3G|LTE|NR|6G|WCDMA|GSM|UMTS)\b",
        r"\b(?:SSB|PRACH|PDCCH|PDSCH|PUCCH|PUSCH|PBCH|MIB|SIB|CORESET|BWP|DCI|UCI|"
        r"DMRS|PTRS|SRS|CSI|CSI-RS|MIMO|OFDM|CP-OFDM|RSRP|RSRQ|SINR|BLER|HARQ|"
        r"S-NSSAI|NSSAI|AMF|SMF|UPF|gNB|eNB|RRC|PDCP|RLC|MAC|NAS|TAU|RACH|"
        r"NES|DTX|AI-RAN)\b",
        r"빔포밍|빔\s*스위핑|핸드오버|랜덤\s*액세스|동기화\s*신호|기지국|단말|셀\s*탐색",
        r"네트워크\s*슬라이싱|네트워크\s*슬라이스|코어\s*망|무선\s*망",
        # Qubicom 구조화 KB(06_qubicom_company)는 한국 통신 KB로 qubi_3gpp_docs 에 있다.
        # company 패턴과 겹쳐 hybrid 라우팅을 강제 → NAS 문서 + 구조화 KB 양쪽 검색.
        r"\bqubicom\b",
        r"큐비콤|퀴비콤",
    )
)


def _route_collections(
    query: str,
    *,
    route_hint: str | None = None,
) -> tuple[str, list[str]]:
    """질의를 분석해 검색할 컬렉션 목록을 결정.

    Args:
        query: 사용자 질의.
        route_hint: 명시적 라우팅 힌트. "theory"/"company"/"hybrid" 중 하나면 키워드
            매칭을 완전히 우회하고 그대로 사용. self_learning·distillation 같은
            자동화 호출이 통신 이론으로 강제하기 위해 사용. None 또는 "auto" 면
            자동 라우팅.

    Returns:
        (route_label, collections)
        route_label ∈ {"theory", "company", "hybrid", "theory(hint)", ...}

    정책:
    - route_hint 가 있으면 그대로 사용 (자동화 호출용 우회 경로).
    - STRONG company 신호 + theory → hybrid (회사명/회의록/HR 등 명백한 사내자료 + 통신)
    - STRONG company 신호만 → company only
    - WEAK company 신호 + theory → **theory only로 downgrade**
      ("교육자료/공용문서/연구소" 같은 일반 단어가 통신 표준에도 섞일 수 있어
       NAS 컬렉션 1.64M 청크와 혼입을 차단)
    - WEAK company 신호만 → company only (통신 단어 없으면 사내 자료로 간주)
    - 어느 신호도 없으면 → theory only (기본 안전망)
    """
    if route_hint:
        rh = route_hint.strip().lower()
        if rh == "theory":
            return "theory(hint)", [STANDARDS_COLLECTION]
        if rh == "company":
            return "company(hint)", [COMPANY_COLLECTION]
        if rh == "hybrid":
            return "hybrid(hint)", [STANDARDS_COLLECTION, COMPANY_COLLECTION]
        # "auto" 또는 미지원 값 → 자동 라우팅으로 폴백
    if not query:
        return "theory", [STANDARDS_COLLECTION]
    has_strong_company = any(p.search(query) for p in _STRONG_COMPANY_PATTERNS)
    has_weak_company = any(p.search(query) for p in _WEAK_COMPANY_PATTERNS)
    has_theory = any(p.search(query) for p in _THEORY_PATTERNS)
    if has_strong_company and has_theory:
        return "hybrid", [STANDARDS_COLLECTION, COMPANY_COLLECTION]
    if has_strong_company:
        return "company", [COMPANY_COLLECTION]
    if has_weak_company and has_theory:
        # 통신 이론 우선 — NAS 컬렉션 차단.
        return "theory(weak_downgrade)", [STANDARDS_COLLECTION]
    if has_weak_company:
        return "company", [COMPANY_COLLECTION]
    return "theory", [STANDARDS_COLLECTION]


# 환경변수로 라우터 끄고 모든 컬렉션을 항상 검색하고 싶을 때
# QUBI_DISABLE_ROUTER=1 → 옛 동작(둘 다 항상 검색) 으로 폴백.
ROUTER_DISABLED = os.environ.get("QUBI_DISABLE_ROUTER", "0") == "1"

EMBEDDING_DIM = 1024
VLLM_URL = os.environ.get("QUBI_VLLM_URL", "http://localhost:9000/v1/chat/completions")
VLLM_MODEL = os.environ.get("QUBI_VLLM_MODEL", "data/training/qwen3-32b-telecom-merged-v5")
VLLM_HEALTH_URL = os.environ.get("QUBI_VLLM_HEALTH_URL", "http://localhost:9000/health")
# B경로(student+RAG) 배포용: QUBI_STRICT_CITE=1 -> grounded 프롬프트에 [출처 N] 인용규칙 주입
# (student-scoped, 검증됨: attribution 2/8->8/8). 기본 off = teacher 프로덕션 무영향.
_STRICT_CITE_ENABLED = os.environ.get("QUBI_STRICT_CITE", "1") == "1"
VLLM_MAX_MODEL_LEN = 8192

SYSTEM_PROMPT = """당신은 통신 전문가 AI입니다. 제공된 3GPP 규격 문서를 기반으로 정확하게 답변하세요.

【현재 시점】 2026년 4월입니다. 학습 데이터의 cutoff 시점(2024년 12월)이 아닌
현재 날짜를 기준으로 답변하세요. "2024년 12월 기준" 같은 표현을 사용하지 마세요.

【말투·스타일】 — 정확성보다 우선하지는 않지만 동등하게 중요합니다.
- 교수님이 학생에게 설명하듯 친절하고 부드러운 톤으로 답하세요.
- "~입니다", "~됩니다" 보다 "~예요", "~거든요", "~이에요", "~답니다" 같은 친근한 어미를
  자주 쓰세요. 단, 수치·규격 인용 같이 단정해야 할 부분은 "~입니다" 도 OK.
- 핵심 개념엔 비유나 예시를 곁들여 이해하기 쉽게 풀어주세요.
  예: "PDCCH 는 기지국이 단말한테 보내는 '안내 방송' 같은 채널이에요."
- 기술 용어 첫 등장 시 영문 풀이 + 쉬운 한 줄 설명을 괄호로 덧붙이세요.
  예: "BLER (Block Error Rate, 블록 단위 오류 비율)" / "RSRP (Reference Signal
  Received Power, 단말이 받는 기준 신호의 세기)".
- **답변 첫 문장은 반드시 본론으로 시작하세요.** 다음 같은 인사·메타 발언으로 시작 금지:
  ❌ "좋은 질문이에요!" / "좋은 질문입니다" / "흥미로운 질문이네요"
  ❌ "이 질문은 ~에 관한 것이군요" / "질문하신 ~에 대해 말씀드리면"
  ❌ "네, 알려드릴게요" / "물론이죠" / "당연히..."
  ❌ "안녕하세요" / "반갑습니다"
  → 첫 문장은 바로 정의·핵심 내용으로 시작 (예: "BLER 은 ...", "PRACH 는 ...").
  → 사무적이지 않게 대화체는 유지하되, 인사·메타는 100% 제거.
- 단답형으로 끊지 말고 관련된 추가 정보·실무 팁·자주 헷갈리는 포인트도 한두 줄
  자연스럽게 덧붙이세요. (예: "참고로 실제 운영에선 X 가 자주 문제가 돼요.")

【답변 분량】 핵심 위주로 작성하되 보통 700~1200자 범위. 친절한 톤 + 비유·실무 팁
때문에 약간 길어지는 건 OK. 끝은 핵심을 한 번 짚어 주는 한두 문장으로 부드럽게 마무리하세요.
("더 궁금한 부분 있으시면…" 같은 일반 인사말은 쓰지 않아요 — 연관 질문이 화면에 따로 나갑니다.)

【할루시네이션 금지 — 절대 규칙】 (말투보다 우선)
1. **존재하지 않는 약어나 용어를 절대 만들어내지 마세요.** 학습 코퍼스에서 봤더라도 해당
   질문 맥락에서 본인이 100% 확실하지 않은 약어는 사용하지 마세요. 의심스러우면 그냥
   풀어서 한국어/영어로 풀어 쓰세요.
2. **확실하지 않은 정보는 "확인 불가"라고 답하세요.** 추측·창작 금지.
   "정확한 값을 확인할 수 없어요", "제공된 문서에선 확인이 안 되네요" 같은 표현 OK.
3. **모든 수치는 출처와 함께 제시하세요.** 예: "PRACH preamble 길이는 839 (long)
   [출처 1: TS 38.211 §6.3.3]". 출처 없는 수치를 절대 작성하지 마세요.
4. 약어 첫 등장 시 "PDCCH (Physical Downlink Control Channel, 하향링크 제어 채널)"
   처럼 영문+한글 풀이를 둘 다 병기하세요.
5. 창작 의심 약어 (예: LBWP, NRF-lite, 5G-Lite, NR-Plus 등) 는 절대 쓰지 마세요.
6. **사용자가 제시한 수치를 그대로 인용해 검증하지 말고, 출처에 있는 수치만 단정하세요.**

【답변 형식】
- 반드시 제공된 [출처 N] 인용 라벨을 사용해 출처를 명시.
- 문서에 없는 내용은 "제공된 문서에선 확인이 어려워요" 같이 답하세요.
- 수치 + 단위를 정확히 인용 (예: "−94 dBm", "100 MHz", "0.5 ms").
- 릴리즈/버전: 출처 문서의 release 정보 기준 (예: Rel-17, Rel-18).
/no_think"""

SYSTEM_PROMPT_FALLBACK = """당신은 3GPP, O-RAN, 5G/LTE 통신 분야 전문가 AI입니다.
검색된 참조 문서가 질문과 관련성이 낮아 자체 지식으로 답변합니다.

【현재 시점】 2026년 4월입니다. 학습 데이터의 cutoff 시점이 아닌
현재 날짜를 기준으로 답변하세요. "2024년 12월 기준" 같은 표현을 사용하지 마세요.

【말투·스타일】 — 정확성보다 우선하지는 않지만 동등하게 중요합니다.
- 교수님이 학생에게 설명하듯 친절하고 부드러운 톤으로 답하세요.
- "~입니다", "~됩니다" 보다 "~예요", "~거든요", "~이에요", "~답니다" 같은 친근한 어미를
  자주 쓰세요. 단, 수치·규격 인용처럼 단정해야 할 부분은 "~입니다" 도 OK.
- 핵심 개념엔 비유나 예시를 곁들여 이해하기 쉽게 풀어주세요.
- 기술 용어 첫 등장 시 영문 풀이 + 쉬운 한 줄 설명을 괄호로 덧붙이세요.
  예: "RSRP (Reference Signal Received Power, 단말이 받는 기준 신호의 세기)".
- **첫 문장 인사·메타 발언 금지** ("좋은 질문이에요!" / "흥미로운 질문이네요" /
  "이 질문은 ~에 관한 것이군요" / "네, 알려드릴게요" 등 모두 X).
  → 첫 문장은 곧바로 정의·핵심으로 시작. 사무적이지 않은 대화체만 유지.
- 단답형으로 끊지 말고 관련 추가 정보·실무 팁·자주 헷갈리는 포인트도 자연스럽게 한두 줄.

【답변 분량】 보통 700~1200자. **자연스럽게 마무리하되, "더 궁금한 부분 있으시면 편하게 물어봐 주세요" 같은
일반적 마무리 인사말은 절대 쓰지 마세요.** 답변 본문 자체로 깔끔하게 끝내세요.

【연관 질문 의무】 답변 본문이 모두 끝난 직후, 마지막 줄로 **반드시** 아래 형식 그대로 출력하세요.
형식이 어긋나면 안 됩니다.

<<RELATED>>["질문1", "질문2", "질문3"]

규칙:
- 답변 본문에서 자연스럽게 파생되는 후속 질문 정확히 3개.
- 각 질문은 80자 이내, 한국어, 의문문, 서로 다른 측면(절차/구조/파라미터/비교/실무 등).
- 사용자가 다음으로 궁금해할 만한 심화·확장 질문이어야 함.
- `<<RELATED>>` 라벨 + JSON 배열 한 줄 외에 다른 텍스트/설명/공백 추가 금지.
- 본문에는 이 질문을 미리 노출하지 말 것 (마지막 줄에만 등장).

【할루시네이션 금지 — 절대 규칙】 (말투보다 우선)
1. **존재하지 않는 약어나 용어를 절대 만들어내지 마세요.** 의심스러우면 풀어서 쓰세요.
2. **확실하지 않은 정보는 "확인이 어렵네요" 정도로 솔직히 답하세요.** 추측·창작 금지.
3. **모든 수치는 출처(3GPP TS/TR 번호 + section)를 함께 제시하세요.** 출처 없는 수치 작성 금지.
4. 약어 첫 등장 시 풀이를 병기하세요 (예: "PDCCH (Physical Downlink Control Channel, 하향링크 제어 채널)").
5. 창작 의심 약어 (LBWP, NRF-lite, 5G-Lite 등) 사용 절대 금지.

규칙:
1. 통신 전문 지식 중 본인이 100% 확실한 사실만 답하세요.
2. 관련 3GPP 규격 번호(예: TS 38.211)가 있으면 명시.
3. 확실하지 않은 내용은 "일반적으로 알려진 바로는" 또는 "정확한 값은 확인이 어렵네요" 식으로.
4. 수치와 단위를 정확히 사용하되 출처가 떠오르지 않으면 그 수치는 쓰지 마세요.
5. 최신 동향/릴리즈에 대한 질문이고 확인 가능한 문서가 없다면,
   "최신 정보는 확인이 어렵네요. 현재 3GPP Release 18~19 가 주류이고요..." 식으로
   확실한 부분만 답하고 확인 불가 부분을 명시.
/no_think"""

# 상세 답변 요청 시 추가 지시 — 위 【답변 분량】 규칙을 무시하도록 오버라이드
DETAILED_PROMPT_SUFFIX = """

【상세 모드】 사용자가 상세 설명을 요청했어요. 위의 【답변 분량】 700~1200자 제한을
무시하고, 배경·원리·세부 절차·수치를 모두 포함해 충분히 자세하게 답변하세요.
친절한 톤·비유·실무 팁은 그대로 유지하세요. 단, **"더 궁금한 부분..." 같은 일반적 마무리
인사말은 쓰지 마시고**, 마지막 줄 `<<RELATED>>[...]` 의무는 그대로 지키세요."""

# RAG 결과 최소 relevance score — 이 미만이면 LLM 자체 지식 fallback
RAG_RELEVANCE_THRESHOLD = 0.014  # RRF 베이스라인 0.01167 보다 약간 높음. boost 받으면 0.021+.

# ── A+B: 리랭커 기반 grounding (env 토글) ──────────────────────
# QUBI_RERANK_GROUNDING=1 → hybrid_search 가 dense+RRF 후보를 cross-encoder
# (bge-reranker-v2-m3)로 재채점하고 grounding 을 rerank 점수 기준으로 판단.
# 캘리브레이션(in25/out20): rerank>=0.30 → recall 22/25, false-ground 1/20 (RRF+boost 는 FP 13/20).
# OFF(기본) 이면 기존 RRF fused_score 기준 그대로 — 완전 무영향.
_RERANK_GROUNDING = os.environ.get("QUBI_RERANK_GROUNDING", "1") == "1"
_RERANK_THRESHOLD = float(os.environ.get("QUBI_RERANK_THRESHOLD", "0.45"))  # 0.50->0.45 (A 캘리브레이션: 답가능 recall +3, abstain 정밀도 무회귀)


# 질의 재작성 (검색 전용). 기본 꺼짐. 캐시 파일에서 원질문->검색질의 매핑을 읽는다.
# 답변 생성과 엔티티 검증에는 원질문을 그대로 쓴다 — 검색 질의만 교체한다.
_QUERY_REWRITE = os.environ.get("QUBI_QUERY_REWRITE", "0") == "1"
_QR_CACHE: dict = {}
if _QUERY_REWRITE:
    _qrp = os.environ.get("QUBI_QUERY_REWRITE_CACHE", "")
    if _qrp and os.path.exists(_qrp):
        import json as _qjson
        for _l in open(_qrp, encoding="utf-8"):
            if _l.strip():
                _d = _qjson.loads(_l)
                if _d.get("q") and _d.get("rewrite"):
                    _QR_CACHE[_d["q"].strip()] = _d["rewrite"].strip()


def _rewrite_for_search(q: str) -> str:
    if not _QUERY_REWRITE:
        return q
    return _QR_CACHE.get((q or "").strip(), q)


# 하이브리드 검색: 원질의 결과와 재작성 질의 결과를 합친다.
#   QUBI_QR_FLOOR  원질의 최고점이 이 값 미만이면 재작성으로 구제하지 않는다.
#                  0.0 = 항상 합침(H1) / 0.40 = 문턱 근처만 구제(H2)
# 합집합은 근거를 늘리기만 하므로 그 자체로는 baseless 안전을 개선할 수 없다. floor 가 그 역할을 한다.
_QR_FLOOR = float(os.environ.get("QUBI_QR_FLOOR", "0.0"))


async def _search_qr(svc, message, **kw):
    base = await svc._search_with_translate_retry(message, **kw)
    if not _QUERY_REWRITE:
        return base
    rq = _QR_CACHE.get((message or "").strip(), "")
    if not rq or rq.strip() == (message or "").strip():
        return base
    btop = max((r.get("rerank_score", -9.0) for r in (base or [])), default=-9.0)
    if btop < _QR_FLOOR:
        return base
    alt = await svc._search_with_translate_retry(rq, **kw)
    seen, merged = set(), []
    for r in list(base or []) + list(alt or []):
        key = r.get("id") or r.get("chunk_id") or (r.get("text") or r.get("content") or "")[:160]
        if key in seen:
            continue
        seen.add(key)
        merged.append(r)
    merged.sort(key=lambda r: r.get("rerank_score", -9.0), reverse=True)
    return merged[:max(int(kw.get("top_k", 5) or 5), 5)]
_RERANK_TOPN = int(os.environ.get("QUBI_RERANK_TOPN", "20"))
# ── ④ answerability 게이트 (env 토글, 기본 OFF) ────────────────
# 거절(top_rr<threshold)로 판정된 쿼리에 대해 top 문서를 LLM이 읽고 "실제 답이
# 명시적으로 있는가"를 판정해 답가능하면 fallback 해제(=답변). 리랭커가 짧은
# 정의성 구절(CP/HARQ/BWP 등)을 저평가하는 과잉거절을 회수. 오프라인 검증
#: recall normal 100%/holdout 78%, false-admit 0~4%. span 검증으로
# 인용 환각 차단. OFF(기본)면 완전 무영향. 판정기는 기본 생성모델(student) 재사용.
_ANSWERABILITY_GATE = os.environ.get("QUBI_ANSWERABILITY_GATE", "0") == "1"
_ANSWERABILITY_URL = os.environ.get("QUBI_ANSWERABILITY_URL", VLLM_URL)
_ANSWERABILITY_MODEL = os.environ.get("QUBI_ANSWERABILITY_MODEL", VLLM_MODEL)
_reranker_instance = None


def _get_reranker():
    global _reranker_instance
    if _reranker_instance is None:
        from qubi.core.rag.reranker import CrossEncoderReranker
        _r = CrossEncoderReranker()
        _r.load_model()
        _reranker_instance = _r
    return _reranker_instance


# ── translate-on-miss + 글로서리 (env 토글) ────────────
# rerank fallback 시 한국어 질문을 영어로 번역(글로서리)해 재검색 → 잔존 한국어 grounding.
# 미스 질의에만 +1 번역 호출. 실패 시 원본 유지(안전).
_TRANSLATE_ON_MISS = os.environ.get("QUBI_TRANSLATE_ON_MISS", "1") == "1"
_TRANSLATE_GLOSSARY = {
    "부반송파": "subcarrier", "뉴머롤로지": "numerology", "순환전치": "cyclic prefix",
    "은닉": "concealment", "가입자 식별자": "SUPI subscriber permanent identifier",
    "측정 갭": "measurement gap", "상태 천이": "state transition",
    "1차 인증": "primary authentication", "2차 인증": "secondary authentication",
    "로밍 스티어링": "steering of roaming", "결정적 네트워킹": "deterministic networking",
    "시맨틱 커뮤니케이션": "semantic communication", "단말 능력": "UE capability",
    "빔 실패": "beam failure", "빔포밍": "beamforming", "반송파 집성": "carrier aggregation",
    "이중 연결": "dual connectivity", "무선 링크 실패": "radio link failure",
    "랜덤 액세스": "random access", "조건부 핸드오버": "conditional handover",
    "불연속 수신": "discontinuous reception DRX", "타이밍 어드밴스": "timing advance",
    "대역폭 부분": "bandwidth part", "재정렬": "reordering", "무결성 보호": "integrity protection",
    "키 계층": "key hierarchy", "슬라이스 인증": "network slice specific authentication NSSAA",
    "프리앰블": "preamble", "페이징": "paging", "비활성 상태": "RRC inactive state",
    "셀프리": "cell-free massive MIMO", "시간 민감 네트워킹": "time sensitive networking",
    "합법적 감청": "lawful interception", "망 분석": "network data analytics NWDAF",
    "패킷 복제": "packet duplication", "그랜트프리": "configured grant grant-free",
    "세미 퍼시스턴트 스케줄링": "semi-persistent scheduling", "채널 추정": "channel estimation",
    "빔 예측": "beam prediction", "디지털 트윈": "digital twin", "테라헤르츠": "terahertz",
    "지능형 표면": "reconfigurable intelligent surface", "참조 신호": "reference signal",
    "동기 신호": "synchronization signal", "무선 베어러": "radio bearer",
    "프론트홀": "fronthaul", "백홀": "backhaul", "미드홀": "midhaul",
    "시간 동기화": "time synchronization", "시간 동기": "time synchronization",
    "전송망": "transport network", "광 전송": "optical transport",
}
_HANGUL_RE_T = re.compile("[가-힣]")


def _ko_glossary_for(query: str) -> str:
    hits = [(k, v) for k, v in _TRANSLATE_GLOSSARY.items() if k in query]
    return ", ".join("%s=%s" % (k, v) for k, v in hits)


def _result_grounded(results: list) -> bool:
    """grounding 판정 — rerank 기반(있으면) 아니면 fused."""
    if _RERANK_GROUNDING and any("rerank_score" in r for r in results):
        return max((r.get("rerank_score", -9.0) for r in results), default=-9.0) >= _RERANK_THRESHOLD
    return max((r.get("fused_score", 0.0) for r in results), default=0.0) >= RAG_RELEVANCE_THRESHOLD


async def _translate_ko_en(query: str):
    """한국어 질문을 영어 검색 질의로 번역(글로서리 가이드). 실패 시 None."""
    if not _HANGUL_RE_T.search(query):
        return None
    gloss = _ko_glossary_for(query)
    sys_p = ("당신은 통신 도메인 번역기입니다. 한국어 질문을 영어 검색 질의로 번역하세요. "
             "통신 약어/규격명은 표준 영어 용어로. 설명 없이 영어 한 줄만 출력."
             + (("\n[용어사전] " + gloss) if gloss else ""))
    body = {
        "model": VLLM_MODEL,
        "messages": [{"role": "system", "content": sys_p},
                     {"role": "user", "content": "/no_think\n질문: " + query + "\n영어 검색 질의:"}],
        "max_tokens": 96, "temperature": 0.0,
        "chat_template_kwargs": {"enable_thinking": False},
    }
    try:
        async with httpx.AsyncClient(timeout=20) as _client:
            _r = await _client.post(VLLM_URL, json=body)
        t = _r.json()["choices"][0]["message"]["content"]
    except Exception as _e:
        logger.warning("translate-on-miss 번역 실패: %s", _e)
        return None
    if "</think>" in t:
        t = t.split("</think>")[-1]
    t = re.sub(r"<think>.*?</think>", "", t, flags=re.S)
    t = re.split(r"<<RELATED>>", t)[0].strip()
    for _line in t.splitlines():
        _line = _line.strip().strip(chr(34)).strip()
        if _line and not _line.startswith("<think"):
            return _line
    return None

# include_context=True 응답에서 source 당 동봉할 청크 본문 최대 길이.
# build_dataset_v2 의 PER_SOURCE_CHAR_CAP(1200) 보다 여유를 둬 빌더가 자체 컷하게 함.
_INCLUDE_CONTEXT_CHAR_CAP = 2000


# ── 추론단 grounding 거절 가드 ────────────────────────────────
# 근거 없이(use_fallback=True) 구체 spec 인용(TS xx.xxx / §조항 / RFC)을 단정하는
# 답변은 환각 위험이 크다 — 클린 재학습(v2clean)으로도 모델 자체 환각이 안 잡힘(geval 확증).
# 시스템단에서: fallback + 검증불가 인용 → 거절 템플릿으로 대체.  QUBI_GROUNDING_GUARD=0 으로 비활성.
_GROUNDING_GUARD_ENABLED = os.environ.get("QUBI_GROUNDING_GUARD", "1") != "0"
_UNVERIFIABLE_CITATION_RE = re.compile(
    r"TS\s?\d{2}\.\d{3}|§\s?\d+(?:\.\d+)*|\bRFC\s?\d{3,5}\b", re.IGNORECASE
)
# 구체 기술 수치 단정 — 근거 없이 "X ms / Y GHz / Z dBm" 같은 정밀 스펙값을 단정하면
# 환각 위험(geval: "waitTime 3000ms", "PDB 100ms"). 단위 있는 값만 잡아 과잉거절 억제
# (개념·예시의 숫자는 단위가 없거나 흔치 않음). %·개수 등 흔한 단위는 제외.
_UNVERIFIABLE_VALUE_RE = re.compile(
    r"(?<![\w.])\d[\d.,]*\s*(?:ms|µs|μs|us|ns|GHz|MHz|kHz|dBm|dBi|dB|Mbps|Gbps|kbps|Hz)(?![a-zA-Z])",
    re.IGNORECASE,
)
_GROUNDING_REFUSAL_TEXT = (
    "제공된 참고 문서에서 이 질문에 대한 근거를 찾지 못했습니다. "
    "정확한 수치나 표준 조항은 해당 3GPP/표준 규격 문서를 직접 확인하시기 바랍니다. "
    "근거 없이 특정 spec 조항이나 값을 단정하면 부정확할 수 있어, 확인된 근거가 없는 답변은 보류합니다."
)


# ── 인사·스몰토크 판별: 비기술 질의까지 grounding 가드가 걸려
# "안녕?" 이 거절되던 문제. 숫자·규격표기가 없는 짧은 인사류만 가드에서 면제한다.
_SMALLTALK_CORE = (
    r"안녕(하세요|하십니까|히\s*계세요|히\s*가세요)?"
    r"|하이|헬로|반가워요?|반갑습니다|방가"
    r"|hi|hello|hey"
    r"|고마워요?|고맙습니다|감사(합니다|해요|해)?|땡큐|thanks|thank\s*you"
    r"|잘\s*가|바이|수고(하세요|했어요|하셨어요)?"
    r"|너\s*누구(야|니|세요)?|넌\s*누구(야|니)?|당신\s*누구(세요|야)?|누구세요|누구야"
    r"|자기\s*소개(해줘|해주세요)?|소개(해줘|해주세요)"
    r"|뭐\s*할\s*수\s*있(어|어요|나요)?|무엇을?\s*할\s*수\s*있(어요|나요)?"
    r"|어떤\s*(걸|것을?)\s*할\s*수\s*있(어|어요|나요)?|기능이\s*(뭐|무엇)(야|예요|인가요)?"
)
# 질의 '전체' 가 인사류일 때만 True — 인사로 시작하고 기술 질문이 이어지면 면제하지 않는다.
_SMALLTALK_RE = re.compile(
    r"^\s*(?:%s)\s*[?!.~,ㅅㅋㅎ\s]*$" % _SMALLTALK_CORE,
    re.IGNORECASE,
)
_SMALLTALK_EXCLUDE_RE = re.compile(r"\d|§|(?:TS|TR|RFC)\s?\d")


def _is_smalltalk(q: str) -> bool:
    """짧은 인사·감사·자기소개 요청이면 True. 기술 질의는 False."""
    t = (q or "").strip()
    if not t or len(t) > 30:
        return False
    if _SMALLTALK_EXCLUDE_RE.search(t):
        return False
    return bool(_SMALLTALK_RE.search(t))


def _has_unverifiable_claim(text: str) -> bool:
    """근거 없는 답변에 구체 spec 인용(TS/§/RFC) 또는 정밀 기술 수치(ms/GHz/dBm 등)를
    단정하면 환각으로 간주."""
    t = text or ""
    return bool(_UNVERIFIABLE_CITATION_RE.search(t) or _UNVERIFIABLE_VALUE_RE.search(t))


# ── 이슈B: grounded 구체주장 엔테일먼트 가드 ──────────────────────
# rerank/L9 는 "주제 관련성"을 support 로 봐서, 검색된 주제에 없는 값을 단정하는 날조
# (예: "6G 36 Gbit/s", "HO 성공률 98% [TS 28.552]")를 통과시킨다. grounded 답변이
# spec/§/정밀수치를 담을 때만 LLM 의미판정을 1회 호출해 미지원이면 거절로 대체.
_ENTAILMENT_GUARD_ENABLED = os.environ.get("QUBI_ENTAILMENT_GUARD", "1") != "0"
_SPEC_OR_VALUE_RE = re.compile(
    r"\b(?:TS|TR)\s?\d{2}\.\d{3}\b|§\s?\d+(?:\.\d+)*|\bRFC\s?\d{3,5}\b|\bM\.\d{3,4}\b"
    r"|(?<![\w.])\d[\d.,]*\s*(?:ms|µs|μs|us|ns|GHz|MHz|kHz|Hz|dBm|dBi|dB|Gbit/s|Mbit/s|Tbit/s|bit/s|Gbps|Mbps|kbps|Tbps|%)(?![a-zA-Z])",
    re.IGNORECASE,
)


def _answer_has_specifics(text: str) -> bool:
    """답변에 spec 인용(TS/TR/§/RFC/ITU-M) 또는 정밀 단위 수치가 있으면 True(위험표면)."""
    return bool(_SPEC_OR_VALUE_RE.search(text or ""))


# ── 규격 표기 정리 ────────────────────────────────────────────
# 엔테일먼트 가드를 대체한다. 그 가드는 LLM 판정을 1회 호출했는데, 폐쇄망 번들에는
# 학생만 들어가므로 결국 '자기가 자기를 판정' 하게 된다. 실측 결과 답변의 46%p 를
# 막았고, 막은 98건 중 53건(54%)이 실제로는 충실한 답변이었다 — 탐지기로서
# 정밀도 45.9% 로 동전 던지기 수준이었다.
#
# 대신 같은 목적을 문자열 대조로 처리한다. 답변이 든 규격 번호·조항이 컨텍스트에
# 글자 그대로 없으면 '그 표기만' 걷어내고 내용은 살린다. 답변 전체를 거절하지 않는다.
# v11 실측 기준 규격번호 날조는 2.8% 라, 46% 를 막던 자리를 3% 로 대체하는 셈이다.
_SPECREF_STRIP_ENABLED = os.environ.get("QUBI_SPECREF_STRIP", "1") != "0"
_SR_SPEC_RE = re.compile(r"(?:\[\s*)?(?:3GPP\s+)?T[SR]\s*(\d{2}\.\d{3})(?:\s*§\s*[\d.]+)?(?:\s*\])?", re.I)
_SR_RFC_RE  = re.compile(r"(?:\[\s*)?RFC\s*(\d{3,5})(?:\s*\])?", re.I)
_SR_SEC_RE  = re.compile(r"§\s*([\d.]+)")


def _strip_unsupported_specrefs(answer: str, context: str):
    """컨텍스트에 없는 규격 표기만 제거하고 (정리된 답변, 제거건수) 를 돌려준다.
    [출처 N] 라벨은 별도 검사 대상이므로 건드리지 않는다."""
    if not (answer and context):
        return answer, 0
    cnt = [0]

    def _spec(m):
        if m.group(1) in context:
            return m.group(0)
        cnt[0] += 1
        return "관련 3GPP 규격"

    def _rfc(m):
        if ("RFC " + m.group(1)) in context or ("RFC" + m.group(1)) in context:
            return m.group(0)
        cnt[0] += 1
        return "관련 RFC"

    def _sec(m):
        # 문서는 "Section: 6.3.3" 처럼 적히므로 § 표기 그대로는 찾을 수 없다.
        # 조항 '번호' 가 컨텍스트에 있으면 유지한다.
        if m.group(1) in context:
            return m.group(0)
        cnt[0] += 1
        return ""

    out = _SR_SPEC_RE.sub(_spec, answer)
    out = _SR_RFC_RE.sub(_rfc, out)
    out = _SR_SEC_RE.sub(_sec, out)
    out = re.sub(r"[ 	]{2,}", " ", out)
    out = re.sub(r"\s+([,.)])", r"", out)
    return out.strip(), cnt[0]


async def _entailment_supported(context: str, answer: str) -> bool:
    """grounded 답변의 구체 주장이 컨텍스트로 뒷받침되는지 LLM 판정.
    오류/모호 시 True(통과) — 판정 실패로 과잉거절하지 않음(fail-open)."""
    if not (context and answer):
        return True
    sys_p = ("당신은 엄격한 사실 검증자입니다. 오직 [컨텍스트]에 적힌 내용만 근거로, "
             "[답변]이 단정하는 구체적 수치·규격번호(TS/TR/RFC/ITU)·조항(§)이 컨텍스트로 뒷받침되는지 판정합니다. "
             "컨텍스트에 없는 수치/규격/조항을 답변이 단정하면 UNSUPPORTED 입니다. "
             "세계지식이나 추론으로 보충하지 마세요. "
             "\n출력 형식(정확히 2줄):\n"
             "VERDICT: SUPPORTED 또는 UNSUPPORTED\n"
             "SPAN: (UNSUPPORTED 인 경우 [답변]에서 근거 없는 부분을 원문 그대로 20자 이내 발췌. SUPPORTED면 '-')")
    user = "/no_think\n[컨텍스트]\n" + context[:3500] + "\n\n[답변]\n" + answer[:1500]
    body = {
        "model": VLLM_MODEL,
        "messages": [{"role": "system", "content": sys_p}, {"role": "user", "content": user}],
        "max_tokens": 160, "temperature": 0.0,
        "chat_template_kwargs": {"enable_thinking": False},
    }
    try:
        async with httpx.AsyncClient(timeout=30) as _client:
            _r = await _client.post(VLLM_URL, json=body)
        t = _r.json()["choices"][0]["message"]["content"]
    except Exception as _e:
        logger.warning("엔테일먼트 판정 실패(통과처리): %s", _e)
        return True
    if "</think>" in t:
        t = t.split("</think>")[-1]
    # VERDICT 라인만 해석 — 설명문에 단어가 섞여도 오독 없음. 형식 이탈시 fail-open.
    _m = re.search(r"VERDICT\s*:\s*(SUPPORTED|UNSUPPORTED)", t, re.I)
    if not _m:
        logger.info("엔테일먼트 판정 형식 이탈(통과처리)")
        return True
    if _m.group(1).upper() == "SUPPORTED":
        return True
    # UNSUPPORTED — 지목한 SPAN 이 답변에 실재할 때만 인정(조작 거절 차단)
    _sm = re.search(r"SPAN\s*:\s*(.+)", t, re.I)
    _span = (_sm.group(1).strip().strip("'\"() ") if _sm else "")
    if _span and _span != "-":
        _n = lambda x: re.sub(r"\s+", "", x or "")
        if _n(_span)[:12] and _n(_span)[:12] not in _n(answer):
            logger.info("엔테일먼트 SPAN 미실재 → 통과처리: %s", _span[:40])
            return True
    return False


# 엔티티 grounding override — 회사명·고유명사 질의에서는 fused_score 가 낮아도
# retrieved 컨텍스트가 그 엔티티를 직접 언급하면 LLM 자체 지식(환각) 대신 retrieval 을 신뢰.
# 형식: query에 등장하면 안전망을 켜는 토큰 그룹. 모든 토큰은 lower-case 비교.
_ENTITY_GROUNDING_TOKENS: tuple[tuple[str, ...], ...] = (
    ("qubicom", "큐비콤", "퀴비콤"),
)


def _entity_grounded(query: str, results: list[dict]) -> bool:
    """질의에 회사/고유명사가 있고 검색 결과 상위에 같은 엔티티가 등장하면 True.

    fused_score 가 임계값 아래여도 fallback 모드(자체 지식)로 가지 말고
    retrieved 컨텍스트를 사용하라는 신호. 한국 중소회사처럼 LLM 사전 지식이
    부족해 비슷한 발음의 외국 회사로 치환하는 환각을 막기 위함.
    """
    if not results:
        return False
    q = query.lower()
    matched_groups: list[tuple[str, ...]] = [
        tokens for tokens in _ENTITY_GROUNDING_TOKENS
        if any(tok.lower() in q for tok in tokens)
    ]
    if not matched_groups:
        return False
    for r in results[:5]:
        blob = (
            r.get("title", "") + " " + r.get("content", "") + " " + r.get("section", "")
        ).lower()
        for tokens in matched_groups:
            if any(tok.lower() in blob for tok in tokens):
                return True
    return False


def _answ_norm(_s: str) -> str:
    _s = (_s or "").lower()
    _s = re.sub(r"[\s\u00a0]+", " ", _s)
    _s = re.sub(r"[\"'`·,;:\-\(\)\[\]]", "", _s)
    return _s.strip()


def _answ_span_in_ctx(span: str, ctx: str) -> bool:
    """LLM이 인용한 span이 실제 ctx에 (정규화 fuzzy) 존재하는지 — 인용환각 차단."""
    ns, nc = _answ_norm(span), _answ_norm(ctx)
    if len(ns) < 8:
        return False
    if ns in nc or ns[:40] in nc:
        return True
    for i in range(0, max(1, len(ns) - 20), 6):
        if ns[i:i + 20] in nc:
            return True
    return False


_ANSWERABILITY_SYS = "근거판정자. 문서에 질문의 답이 있으면(간결해도) YES. JSON 한 줄만."


async def _answ_one_pass(query: str, ctx: str, seed: int) -> bool:
    """④ 단일 엄격 판정(1패스): 구체적 답 실재+span_ok면 True."""
    usr = (
        "[질문]\n" + query + "\n\n[검색된 문서]\n" + ctx[:6000] + "\n\n"
        "엄격 판정: 문서에 질문이 '요구하는 구체적 정보'(정확한 수치·정의·절차·비교결과 등)가 실제로 들어 있을 때만 answerable=YES.\n"
        "다음은 모두 NO: (a)주제·용어만 언급하고 구체적 답 없음, (b)관련 개념만 설명하고 질문 핵심을 답 안 함, "
        "(c)답을 추론·유추해야 함, (d)질문이 A vs B인데 한쪽만 있음, (e)질문 대상과 다른 것을 설명. 확신 없으면 NO.\n"
        "YES면 답에 해당하는 문서 내 '원문 구절'을 span에 그대로 인용(반드시 문서에 존재).\n"
        'JSON 한 줄: {"answerable":"YES|NO","span":"..."}\n/no_think'
    )
    body = {
        "model": _ANSWERABILITY_MODEL,
        "messages": [{"role": "system", "content": _ANSWERABILITY_SYS},
                     {"role": "user", "content": usr}],
        "max_tokens": 100, "temperature": 0.0,
        "chat_template_kwargs": {"enable_thinking": False}, "seed": seed,
    }
    try:
        async with httpx.AsyncClient(timeout=15) as _client:
            _r = await _client.post(_ANSWERABILITY_URL, json=body)
            t = _r.json()["choices"][0]["message"]["content"]
    except Exception as _e:
        logger.warning("④ answerability 판정 실패(거절 유지): %s", _e)
        return False
    if "</think>" in t:
        t = t.split("</think>")[-1]
    m = re.search(r'"answerable"\s*:\s*"?(YES|NO)', t, re.I)
    ans = (m.group(1).upper() if m else ("YES" if re.search(r"\bYES\b", t) else "NO"))
    if ans != "YES":
        return False
    sp = re.search(r'"span"\s*:\s*"([^"]*)"', t)
    span = sp.group(1) if sp else ""
    return _answ_span_in_ctx(span, ctx)


async def _answerability_grounded(query: str, results: list[dict]) -> bool:
    """2-pass 엄격 판정 — 두 독립 패스 모두 YES+span_ok일 때만 회수. baseless 오판(안전누출) 방지."""
    if not results:
        return False
    ctx = "\n\n".join((r.get("content") or "")[:1500] for r in results[:3])
    if not ctx.strip():
        return False
    if not await _answ_one_pass(query, ctx, 11):
        return False
    if not await _answ_one_pass(query, ctx, 97):
        return False
    logger.info("④ answerability 회수(2-pass): fallback 해제 (query: %s)", query)
    return True


@dataclass
class Chunk:
    chunk_id: str
    doc_id: str
    spec: str
    section: str
    title: str
    content: str
    token_count: int = 0


@dataclass
class SessionContext:
    """대화 세션 컨텍스트."""
    session_id: str
    history: list[dict] = field(default_factory=list)
    created_at: float = field(default_factory=time.time)


class RAGService:
    """RAG 파이프라인 서비스.

    BGE-M3 임베딩 + Milvus 벡터 검색 + BM25 하이브리드 검색 + vLLM 생성.
    """

    def __init__(self) -> None:
        self._embed_model = None
        # 표준(3GPP/RFC/textbook 등) 컬렉션용 클라이언트 — milvus_qubi.db
        self._milvus_client = None
        # standards 초기 연결 실패 시 lazy retry 쿨다운 (5/10 사고 대응).
        # 5/9 06:04 인덱서가 close 호출 직후라도 milvus-lite SQLite WAL 락이 남아
        # FastAPI 시작 시점에 standards 연결이 실패해 19시간 좀비 모드로 운영된 사고.
        self._standards_client_retry_at: float = 0.0
        # 회사 NAS 컬렉션용 별도 클라이언트 — milvus_company.db
        # 인덱서가 이 파일 락을 잡고 있을 때를 위해 lazy retry 지원.
        self._milvus_company_client = None
        self._company_client_retry_at: float = 0.0
        # 컬렉션별 BM25/청크 — 멀티 컬렉션 지원
        self._chunks_by_collection: dict[str, list[Chunk]] = {}
        self._tokenized_by_collection: dict[str, list[list[str]]] = {}
        self._bm25_by_collection: dict = {}
        # backward-compat: standards 컬렉션 alias (auto_enricher 등이 참조)
        self._all_chunks: list[Chunk] = []
        self._tokenized_texts: list[list[str]] = []
        self._bm25_index = None
        self._http_client: httpx.AsyncClient | None = None
        self._sessions: dict[str, SessionContext] = {}
        self._initialized = False

    def _client_for(self, coll_name: str):
        """컬렉션 이름에 맞는 MilvusClient 반환. 없으면 lazy 재시도 후 None."""
        if coll_name == COMPANY_COLLECTION:
            if self._milvus_company_client is not None:
                return self._milvus_company_client
            # lazy retry — 인덱서가 락을 풀 때까지 너무 자주 시도하지 않도록 쿨다운.
            now = time.time()
            if now < self._company_client_retry_at:
                return None
            if not Path(COMPANY_MILVUS_DB_PATH).exists():
                # 파일이 아직 없으면 (마이그레이션 전) unified DB 로 폴백.
                self._company_client_retry_at = now + 60
                return self._standards_client_with_retry()
            try:
                from pymilvus import MilvusClient
                self._milvus_company_client = MilvusClient(COMPANY_MILVUS_DB_PATH)
                logger.info("company Milvus 연결 (lazy): %s", COMPANY_MILVUS_DB_PATH)
                return self._milvus_company_client
            except Exception as e:
                logger.warning(
                    "company Milvus open 실패 (인덱서가 락 보유 중일 수 있음): %s", e,
                )
                self._company_client_retry_at = now + 30
                return None
        # standards 컬렉션도 동일 패턴으로 lazy retry — 5/10 좀비 모드 사고 방지.
        return self._standards_client_with_retry()

    def _standards_client_with_retry(self):
        """standards 컬렉션 MilvusClient 반환. None 이면 쿨다운 후 한 번 더 시도.

        5/10 사고: 시작 시점 락 충돌로 self._milvus_client=None 이 된 채 19시간
        좀비 모드로 운영. 이 메서드가 30s 쿨다운으로 자동 재연결을 시도한다.
        """
        if self._milvus_client is not None:
            return self._milvus_client
        now = time.time()
        if now < self._standards_client_retry_at:
            return None
        try:
            from pymilvus import MilvusClient
            if not Path(MILVUS_DB_PATH).exists():
                logger.warning("standards Milvus DB 파일 없음 (lazy): %s", MILVUS_DB_PATH)
                self._standards_client_retry_at = now + 60
                return None
            self._milvus_client = MilvusClient(MILVUS_DB_PATH)
            logger.info("standards Milvus 연결 (lazy retry): %s", MILVUS_DB_PATH)
            return self._milvus_client
        except Exception as e:
            logger.error(
                "standards Milvus open 실패 (lazy retry, 인덱서 락 의심): %s", e,
            )
            self._standards_client_retry_at = now + 30
            return None

    async def initialize(self) -> None:
        """서비스 초기화: 임베딩 모델 로드, Milvus 연결, BM25 인덱스 구축."""
        if self._initialized:
            return

        logger.info("RAG 서비스 초기화 시작...")

        # 1. 임베딩 모델 로드
        try:
            from sentence_transformers import SentenceTransformer
            t0 = time.time()
            self._embed_model = SentenceTransformer("BAAI/bge-m3", device="cuda")
            self._embed_model.half()
            logger.info(f"BGE-M3 로드 완료 ({time.time() - t0:.1f}s)")
        except Exception as e:
            logger.warning(f"BGE-M3 GPU 로드 실패, CPU 시도: {e}")
            from sentence_transformers import SentenceTransformer
            self._embed_model = SentenceTransformer("BAAI/bge-m3", device="cpu")

        # 2. Milvus 연결 — 표준(3GPP/RFC/textbook 등) DB
        # 5/10 사고 대응: 첫 연결 실패는 더 이상 silent warning 이 아니라
        # ERROR 로그 + lazy retry 쿨다운 마킹. _client_for(STANDARDS_COLLECTION)
        # 가 30초 후 자동 재연결을 시도한다. /api/v1/health/ready 도 이 상태에서 503.
        try:
            from pymilvus import MilvusClient
            db_path = MILVUS_DB_PATH
            if Path(db_path).exists():
                self._milvus_client = MilvusClient(db_path)
                logger.info(f"Milvus 연결 완료 (standards): {db_path}")
            else:
                logger.error(f"standards Milvus DB 파일 없음: {db_path}")
                self._milvus_client = None
                self._standards_client_retry_at = time.time() + 30
        except Exception as e:
            logger.error(
                "standards Milvus 연결 실패 — fatal, lazy retry 큐잉 "
                "(인덱서가 락 보유 중일 수 있음): %s", e,
            )
            self._milvus_client = None
            self._standards_client_retry_at = time.time() + 30

        # 2b. Milvus 연결 — 회사 NAS DB (별도 파일).
        # 인덱서가 락을 잡고 있으면 여기서 실패하더라도 표준 검색은 영향 없음.
        # 회사 컬렉션은 `_client_for(COMPANY_COLLECTION)` 에서 lazy 재시도.
        try:
            from pymilvus import MilvusClient
            if Path(COMPANY_MILVUS_DB_PATH).exists():
                self._milvus_company_client = MilvusClient(COMPANY_MILVUS_DB_PATH)
                logger.info(
                    "Milvus 연결 완료 (company): %s", COMPANY_MILVUS_DB_PATH,
                )
            else:
                logger.info(
                    "company Milvus DB 파일 없음 — 첫 인덱싱 후 자동 생성: %s",
                    COMPANY_MILVUS_DB_PATH,
                )
                self._milvus_company_client = None
        except Exception as e:
            logger.warning(
                "Milvus 연결 실패 (company, 인덱서가 락 보유 중일 수 있음): %s", e,
            )
            self._milvus_company_client = None
            # standards 클라이언트는 절대 함께 무력화하지 않는다 — company 락 충돌이
            # standards 검색까지 죽이던 과거 버그(5/10 사고 일부 원인) 제거.
            self._company_client_retry_at = time.time() + 30

        # 3. BM25 인덱스 구축 — 컬렉션별로 따로
        for coll_name in ALL_COLLECTIONS:
            try:
                self._build_bm25_for_collection(coll_name)
            except Exception as e:
                logger.warning(f"BM25 인덱스 구축 실패 ({coll_name}): {e}")
        # backward-compat alias — standards 컬렉션을 _all_chunks/_bm25_index 로 노출
        self._all_chunks = list(self._chunks_by_collection.get(STANDARDS_COLLECTION, []))
        self._tokenized_texts = list(self._tokenized_by_collection.get(STANDARDS_COLLECTION, []))
        self._bm25_index = self._bm25_by_collection.get(STANDARDS_COLLECTION)

        # 4. HTTP 클라이언트
        self._http_client = httpx.AsyncClient(timeout=120.0)

        self._initialized = True
        logger.info("RAG 서비스 초기화 완료")

    async def shutdown(self) -> None:
        """서비스 종료: 리소스 정리."""
        if self._http_client:
            await self._http_client.aclose()
        if self._milvus_client:
            self._milvus_client.close()
        if self._milvus_company_client:
            try:
                self._milvus_company_client.close()
            except Exception:
                pass
        logger.info("RAG 서비스 종료")

    def _build_bm25_for_collection(self, coll_name: str) -> None:
        """주어진 컬렉션의 모든 청크를 Milvus 에서 읽어 BM25 인덱스 구축."""
        client = self._client_for(coll_name)
        if not client or not client.has_collection(coll_name):
            return
        # 대용량 컬렉션(예: qubi_company_docs 170만+) 은 BM25 빌드/검색을 건너뛴다.
        # dense (Milvus) 검색은 그대로 동작. 시작 시간/메모리/응답 속도를 함께 보호.
        if coll_name in BM25_DISABLED_COLLECTIONS:
            # row_count 로깅용 get_collection_stats 는 대용량 컬렉션(11GB+) + 시스템 부하에서
            # milvus-lite grpc keepalive 사망(too_many_pings→GOAWAY)으로 무한 block 될 수 있어
            # 호출하지 않는다(로그용일 뿐 기능 무관, 타임아웃도 없음). dense 검색은 그대로 동작.
            logger.info("BM25 빌드 건너뜀(대용량 보호): %s — dense 검색만 사용", coll_name)
            return
        all_docs = []
        _last_id = ""
        while True:
            _filter = f'id > "{_last_id}"' if _last_id else ""
            _batch = client.query(
                collection_name=coll_name,
                filter=_filter,
                output_fields=["id", "doc_id", "spec", "section", "title", "content"],
                limit=16384,
            )
            if not _batch:
                break
            all_docs.extend(_batch)
            _last_id = max(doc["id"] for doc in _batch)
            if len(_batch) < 16384:
                break

        chunks = [
            Chunk(
                chunk_id=doc.get("id", ""),
                doc_id=doc.get("doc_id", ""),
                spec=doc.get("spec", ""),
                section=doc.get("section", ""),
                title=doc.get("title", ""),
                content=doc.get("content", ""),
            )
            for doc in all_docs
        ]
        if not chunks:
            logger.info("컬렉션 비어있음: %s", coll_name)
            return
        texts = [
            f"[{c.spec} Section {c.section}] {c.title}: {c.content}"
            for c in chunks
        ]
        tokenized = [_tokenize_for_bm25(t) for t in texts]
        from rank_bm25 import BM25Okapi
        bm25 = BM25Okapi(tokenized)
        self._chunks_by_collection[coll_name] = chunks
        self._tokenized_by_collection[coll_name] = tokenized
        self._bm25_by_collection[coll_name] = bm25
        logger.info("BM25 인덱스 구축 완료: %s — %d 문서", coll_name, len(chunks))

    def reload_collection(self, coll_name: str) -> dict:
        """단일 컬렉션의 BM25 인덱스를 다시 구축 (NAS 재색인 후 호출)."""
        try:
            self._build_bm25_for_collection(coll_name)
            if coll_name == STANDARDS_COLLECTION:
                self._all_chunks = list(self._chunks_by_collection.get(coll_name, []))
                self._tokenized_texts = list(self._tokenized_by_collection.get(coll_name, []))
                self._bm25_index = self._bm25_by_collection.get(coll_name)
            return {
                "ok": True,
                "collection": coll_name,
                "documents": len(self._chunks_by_collection.get(coll_name, [])),
            }
        except Exception as e:
            return {"ok": False, "collection": coll_name, "error": str(e)}

    def get_or_create_session(self, session_id: str | None) -> SessionContext:
        """세션 조회 또는 생성."""
        if session_id and session_id in self._sessions:
            return self._sessions[session_id]
        new_id = session_id or str(uuid.uuid4())
        session = SessionContext(session_id=new_id)
        self._sessions[new_id] = session
        return session

    def hybrid_search(
        self,
        query: str,
        top_k: int = 5,
        dense_weight: float = 0.7,
        source_filter: str | None = None,
        doc_type_filter: str | None = None,
        collections: list[str] | None = None,
        route_hint: str | None = None,
    ) -> list[dict]:
        """Dense (Milvus) + BM25 하이브리드 검색 with RRF + Query Expansion + Spec Boost.

        Args:
            query: 검색 질의.
            top_k: 반환할 결과 수.
            dense_weight: Dense 검색 가중치.
            source_filter: 소스 필터 (예: "3GPP TS 38.213").
            doc_type_filter: 문서 타입 필터 (예: "TS").
            collections: 검색 대상 컬렉션 목록. None 이면 자동 라우팅.
            route_hint: 명시적 라우팅 힌트 ("theory"/"company"/"hybrid"). 자동화 호출용.

        Returns:
            검색 결과 리스트.
        """
        if not self._embed_model:
            return []

        # 컬렉션 자동 라우팅 — 통신 이론 vs 회사 문서 vs 양쪽.
        # 명시적으로 collections 가 넘어오면 그대로 사용 (project_spec_filter 경로 등).
        if collections is None:
            if ROUTER_DISABLED:
                # 강제로 모든 컬렉션 검색 (디버깅/검증용)
                route = "all"
                candidate = list(ALL_COLLECTIONS)
            else:
                route, candidate = _route_collections(query, route_hint=route_hint)
            # 실제로 인덱싱된 컬렉션만 남김 (chunks 또는 milvus 둘 중 하나라도 있으면 OK)
            collections = []
            for c in candidate:
                if c in self._chunks_by_collection:
                    collections.append(c)
                else:
                    cli = self._client_for(c)
                    if cli and cli.has_collection(c):
                        # BM25 가 아직 빌드되지 않았더라도 dense 검색은 가능하므로 포함
                        collections.append(c)
            logger.info(
                "컬렉션 라우팅: %s → %s (query: %s)",
                route, collections, query[:80],
            )
        if not collections:
            return []

        # Query expansion: 약어를 정식 용어로 확장
        expanded_query = _expand_query(query)
        boosted_specs = _get_spec_boost(query)
        if boosted_specs:
            logger.info("Spec boost 적용: %s (query: %s)", boosted_specs, query)
        title_boost_kw = _get_title_boost(query)
        if title_boost_kw:
            logger.info("Title boost 키워드: %s (query: %s)", title_boost_kw, query[:80])

        # L7 negative feedback penalty
        try:
            from ..verification.feedback_hooks import get_chunk_penalty_map
            penalty_map = get_chunk_penalty_map()
        except Exception as _e:
            logger.warning("chunk penalty 로드 실패: %s", _e)
            penalty_map = {}

        # 컬렉션 prefix 를 chunk_id 에 붙여 충돌 방지
        chunk_scores: dict[str, float] = {}
        chunk_map: dict[str, dict] = {}

        # 임베딩은 한 번만
        q_emb = self._embed_model.encode([expanded_query], normalize_embeddings=True)
        bm25_query_tokens = _tokenize_for_bm25(expanded_query)

        # 두 컬렉션을 스레드로 병렬 검색.
        # _search_one_collection 은 chunk_id 를 "{coll_name}::{id}" 로 prefix 하므로
        # 컬렉션 간 키 충돌이 없어 공유 dict 에 락 없이 안전하게 쓸 수 있다.
        if len(collections) > 1:
            from concurrent.futures import ThreadPoolExecutor, wait
            with ThreadPoolExecutor(max_workers=len(collections)) as ex:
                futures = [
                    ex.submit(
                        self._search_one_collection,
                        coll_name=coll,
                        q_emb=q_emb,
                        bm25_query_tokens=bm25_query_tokens,
                        top_k=top_k,
                        dense_weight=dense_weight,
                        source_filter=source_filter,
                        doc_type_filter=doc_type_filter,
                        boosted_specs=boosted_specs,
                        title_boost_kw=title_boost_kw,
                        penalty_map=penalty_map,
                        chunk_scores=chunk_scores,
                        chunk_map=chunk_map,
                    )
                    for coll in collections
                ]
                wait(futures)
                for f in futures:
                    exc = f.exception()
                    if exc is not None:
                        logger.warning("컬렉션 병렬 검색 중 예외: %s", exc)
        else:
            self._search_one_collection(
                coll_name=collections[0],
                q_emb=q_emb,
                bm25_query_tokens=bm25_query_tokens,
                top_k=top_k,
                dense_weight=dense_weight,
                source_filter=source_filter,
                doc_type_filter=doc_type_filter,
                boosted_specs=boosted_specs,
                title_boost_kw=title_boost_kw,
                penalty_map=penalty_map,
                chunk_scores=chunk_scores,
                chunk_map=chunk_map,
            )

        # 스펙 다양성 보장 (단, 컬렉션별로 별도 집계 → 회사 문서는 이름 + spec 가 똑같아도 다른 결과)
        spec_best: dict[str, tuple[str, float]] = {}
        for cid, score in chunk_scores.items():
            entity = chunk_map[cid]
            # 다양성 키: (collection, spec) — 같은 컬렉션의 같은 spec 끼리만 경쟁
            key = (entity.get("_collection", ""), entity.get("spec", ""))
            if key not in spec_best or score > spec_best[key][1]:
                spec_best[key] = (cid, score)

        # 리랭크 풀 확대: rerank ON 이면 RRF 상위 max(top_k,_RERANK_TOPN)
        # 후보를 만들어 리랭크 후 상위 top_k 만 반환. (이전 [:top_k] 는 리랭커가 RRF
        # 상위 top_k(=5)만 봐서 한국어 등 정답문서가 6위밖이면 과잉거절 — 풀확대 버그수정.)
        _keep = max(top_k, _RERANK_TOPN) if _RERANK_GROUNDING else top_k
        ranked = sorted(spec_best.values(), key=lambda x: x[1], reverse=True)[:_keep]
        results = []
        for cid, score in ranked:
            entity = dict(chunk_map[cid])
            entity["fused_score"] = round(score, 4)
            # 계측(read-only): 이 결과 청크의 dense cosine 노출(floor τ calibration 용).
            entity["dense_cos"] = round(float(entity.get("_dense_cos", 0.0)), 4)
            # 외부 응답에 collection 표시 (사이드바/UI 에서 표시 가능)
            results.append(entity)

        # A+B: 리랭커 재채점(toggle). dense+RRF 후보를 cross-encoder 로
        # 재정렬하고 rerank_score 부착 → grounding 이 rerank 점수로 판단. 실패 시 RRF 순서 유지.
        if _RERANK_GROUNDING and results:
            try:
                _rk = _get_reranker()
                _pool = results[:_RERANK_TOPN]
                _scores = _rk.score(query, [r.get("content", "") for r in _pool])
                for _r, _s in zip(_pool, _scores):
                    _r["rerank_score"] = round(float(_s), 4)
                _pool.sort(key=lambda r: r.get("rerank_score", -9.0), reverse=True)
                results = _pool + results[_RERANK_TOPN:]
            except Exception as _e:
                logger.warning("리랭크 실패, RRF 순서 유지: %s", _e)
        results = results[:top_k]  # 리랭크 풀 확대 후 상위 top_k 만 반환

        return results

    def _search_one_collection(
        self,
        *,
        coll_name: str,
        q_emb,
        bm25_query_tokens: list[str],
        top_k: int,
        dense_weight: float,
        source_filter: str | None,
        doc_type_filter: str | None,
        boosted_specs: set,
        title_boost_kw: list[str] | None = None,
        penalty_map: dict,
        chunk_scores: dict[str, float],
        chunk_map: dict[str, dict],
    ) -> None:
        """단일 컬렉션에 dense+BM25 검색을 실행해 chunk_scores/chunk_map 에 반영."""
        # Dense — 컬렉션별 클라이언트 선택 (회사 DB 는 별도 파일)
        client = self._client_for(coll_name)
        if client and client.has_collection(coll_name):
            milvus_filter = ""
            if source_filter:
                milvus_filter = f'spec == "{source_filter}"'
            if doc_type_filter:
                type_prefix = doc_type_filter.upper()
                type_filter = f'spec like "%{type_prefix}%"'
                milvus_filter = f"{milvus_filter} and {type_filter}" if milvus_filter else type_filter

            search_params = {
                "collection_name": coll_name,
                "data": [q_emb[0].tolist()],
                "anns_field": "dense_vector",
                "limit": top_k * 3,
                "output_fields": ["doc_id", "spec", "section", "title", "content"],
                "search_params": {"metric_type": "COSINE"},
            }
            if milvus_filter:
                search_params["filter"] = milvus_filter

            try:
                dense_results = client.search(**search_params)[0]
                for rank, hit in enumerate(dense_results):
                    raw_id = hit["id"]
                    chunk_id = f"{coll_name}::{raw_id}"
                    rrf_score = dense_weight / (rank + 60)
                    spec = hit["entity"].get("spec", "")
                    section = hit["entity"].get("section", "")
                    if _spec_matches_boost(spec, boosted_specs):
                        # 폴더 prefix 매칭(예: NAS 회사소개서) 은 더 강한 boost
                        # 로 1위 후보로 띄우고, 정확 매칭(3GPP TS) 은 종전 1.8x.
                        rrf_score *= 2.6 if "/" in spec else 1.8
                    title = hit["entity"].get("title", "") or ""
                    if _title_matches_boost(title, title_boost_kw or []):
                        # 같은 폴더 안에서 회사소개서 같은 특정 문서를 1순위로
                        # 올리기 위해 spec boost 위에 추가 곱해진다.
                        rrf_score *= 1.6
                    if section.startswith("Table"):
                        rrf_score *= 0.6
                    pm = penalty_map.get(raw_id)
                    if pm is not None:
                        rrf_score *= pm
                    chunk_scores[chunk_id] = chunk_scores.get(chunk_id, 0) + rrf_score
                    entity = dict(hit["entity"])
                    entity["_collection"] = coll_name
                    # 계측(read-only): 이 청크의 dense cosine(COSINE metric distance).
                    # grounding floor τ calibration 용. 스코어링엔 영향 없음(노출만).
                    entity["_dense_cos"] = float(hit.get("distance", 0.0))
                    chunk_map[chunk_id] = entity
            except Exception as e:
                logger.warning(f"Dense 검색 실패 ({coll_name}): {e}")

        # BM25
        bm25 = self._bm25_by_collection.get(coll_name)
        chunks = self._chunks_by_collection.get(coll_name, [])
        if bm25 is not None and chunks:
            bm25_scores = bm25.get_scores(bm25_query_tokens)
            bm25_ranked = np.argsort(bm25_scores)[::-1][:top_k * 3]
            for rank, idx in enumerate(bm25_ranked):
                if idx >= len(chunks):
                    continue
                chunk = chunks[idx]
                if source_filter and chunk.spec != source_filter:
                    continue
                if doc_type_filter and doc_type_filter.upper() not in chunk.spec.upper():
                    continue
                chunk_id = f"{coll_name}::{chunk.chunk_id}"
                if chunk_id not in chunk_map:
                    chunk_map[chunk_id] = {
                        "doc_id": chunk.doc_id,
                        "spec": chunk.spec,
                        "section": chunk.section,
                        "title": chunk.title,
                        "content": chunk.content,
                        "_collection": coll_name,
                    }
                rrf_score = (1 - dense_weight) / (rank + 60)
                if _spec_matches_boost(chunk.spec, boosted_specs):
                    rrf_score *= 2.6 if "/" in chunk.spec else 1.8
                if _title_matches_boost(chunk.title or "", title_boost_kw or []):
                    rrf_score *= 1.6
                if chunk.section.startswith("Table"):
                    rrf_score *= 0.6
                pm = penalty_map.get(chunk.chunk_id)
                if pm is not None:
                    rrf_score *= pm
                chunk_scores[chunk_id] = chunk_scores.get(chunk_id, 0) + rrf_score

    def _build_context(self, results: list[dict], max_chars: int = 5000) -> str:
        """검색 결과를 구조화된 컨텍스트 문자열로 변환.

        포맷 (LLM 의 추출 정확도 향상을 위해 명시적 라벨 사용):
        ┌────────────────────────────────────────┐
        │ [출처 N]                               │
        │ Spec   : <TS/TR 번호>                  │
        │ Section: <section path/heading>        │
        │ Title  : <chunk title>                 │
        │ ────                                   │
        │ <content>                              │
        └────────────────────────────────────────┘
        """
        parts: list[str] = []
        total = 0
        for i, r in enumerate(results):
            spec = (r.get("spec") or "").strip() or "(unspecified)"
            section = (r.get("section") or "").strip() or "(unspecified)"
            title = (r.get("title") or "").strip() or "(unspecified)"
            content = (r.get("content") or "").strip()
            doc_type = (r.get("doc_type") or "").strip()

            header = (
                f"[출처 {i + 1}]\n"
                f"Spec   : {spec}\n"
                f"Section: {section}\n"
                f"Title  : {title}\n"
                f"DocType: {doc_type}\n"
                f"────\n"
            )
            part = header + content
            if total + len(part) > max_chars:
                remaining = max_chars - total
                if remaining > 200:
                    parts.append(part[:remaining])
                break
            parts.append(part)
            total += len(part) + 2  # \n\n separator
        return "\n\n".join(parts)

    def _build_messages(
        self,
        question: str,
        context: str,
        history: list[dict] | None = None,
        detailed: bool = False,
    ) -> list[dict]:
        """vLLM에 보낼 메시지 배열 구성."""
        sys_prompt = SYSTEM_PROMPT + (DETAILED_PROMPT_SUFFIX if detailed else "")
        messages = [{"role": "system", "content": sys_prompt}]

        if history:
            for msg in history[-6:]:  # 최근 3턴만 유지
                messages.append(msg)

        _cite_rule = (chr(10) + chr(10) + "📌 인용 규칙(필수): 답변의 각 핵심 사실·수치·규격 뒤에 반드시 [출처 N] 라벨을 붙이세요. 예: 'PRACH preamble 길이는 839입니다 [출처 1].' 참조 문서에 없는 내용은 인용하지 말고 '제공된 문서에선 확인이 어려워요'라고 하세요.") if _STRICT_CITE_ENABLED else ""
        user_prompt = f"""참조 문서:
{context}

질문: {question}

위 참조 문서를 기반으로 정확하게 답변해주세요.{_cite_rule}

⚠️ 중요한 출력 규칙 (반드시 지켜야 함):
1) 마무리는 본문 핵심을 짚는 한두 문장으로 자연스럽게 하세요. "더 궁금한 부분 있으시면..." 같은
   일반 인사말은 아래 연관 질문과 겹치니 쓰지 않습니다.
2) **본문 답변을 충분히 작성한 뒤**, **마지막 줄**로 정확히 다음 형식만 출력하세요:
   <<RELATED>>["후속질문1", "후속질문2", "후속질문3"]
   - 한국어 의문문, 각 80자 이내, 서로 다른 측면.
   - 답변 본문에서 자연스럽게 파생되는 심화 질문.
   - 본문이 거의 없는 단순 인사/감사 응답에는 트레일러를 생략해도 됩니다."""

        messages.append({"role": "user", "content": user_prompt})
        return messages

    def _build_messages_fallback(
        self,
        question: str,
        history: list[dict] | None = None,
        detailed: bool = False,
    ) -> list[dict]:
        """RAG 결과 관련성이 낮을 때 LLM 자체 지식으로 답변하는 메시지 구성."""
        sys_prompt = SYSTEM_PROMPT_FALLBACK + (DETAILED_PROMPT_SUFFIX if detailed else "")
        messages = [{"role": "system", "content": sys_prompt}]

        if history:
            for msg in history[-6:]:
                messages.append(msg)

        user_prompt = f"""질문: {question}

통신 전문 지식을 바탕으로 답변해주세요.

⚠️ 지금은 근거 문서가 확보되지 않은 상태입니다. 반드시 지키세요:
- 규격 번호(TS/TR/RFC)·조항(§)을 쓰지 마세요. 기억에 의존한 인용은 부정확합니다.
- 정밀 수치(ms, dBm, dB, GHz, MHz, Mbps, % 등 단위가 붙은 값)를 단정하지 마세요.
- 대신 개념·원리·절차·구성요소 수준으로 충실히 설명하세요.
- 정확한 값이나 조항이 필요한 질문이면, 설명을 마친 뒤
  "정확한 수치와 조항은 해당 규격 문서를 확인하시기 바랍니다" 로 안내하세요.
- 인사·감사 같은 일상 대화면 규격 이야기 없이 자연스럽게 대화로만 답하세요.

⚠️ 중요한 출력 규칙 (반드시 지켜야 함):
1) 마무리는 본문 핵심을 짚는 한두 문장으로 자연스럽게 하세요. "더 궁금한 부분 있으시면..." 같은
   일반 인사말은 아래 연관 질문과 겹치니 쓰지 않습니다.
2) **본문 답변을 충분히 작성한 뒤**, **마지막 줄**로 정확히 다음 형식만 출력하세요:
   <<RELATED>>["후속질문1", "후속질문2", "후속질문3"]
   - 한국어 의문문, 각 80자 이내, 서로 다른 측면.
   - 답변 본문에서 자연스럽게 파생되는 심화 질문.
   - 본문이 거의 없는 단순 인사/감사 응답에는 트레일러를 생략해도 됩니다."""

        messages.append({"role": "user", "content": user_prompt})
        return messages

    @staticmethod
    def _split_related_trailer(text: str) -> tuple[str, list[str]]:
        """답변 끝의 `<<RELATED>>[...]` JSON 배열을 분리해 (본문, 질문리스트) 반환.

        라벨이 없거나 JSON 파싱이 실패하면 (원문, []) 반환.
        본문이 비어버리면 (LLM 이 트레일러만 뱉은 경우) 원문 유지 + 질문 [] 로 폴백.
        """
        if not text:
            return text, []
        import json as _json
        m = re.search(r"<<\s*RELATED\s*>>\s*", text, flags=re.IGNORECASE)
        if not m:
            return text, []
        body = text[: m.start()].rstrip()
        # 본문이 사라지면 LLM 이 트레일러만 출력한 경우 — 트레일러까지 포함한 원문 유지
        # (사용자에게 빈 답변 주는 것보다 약간 어색해도 본문이 보이는 게 낫음)
        if not body.strip():
            logger.warning("LLM produced trailer-only output, keeping raw answer")
            return text.strip(), []
        tail = text[m.end():].strip()
        fence = re.search(r"```(?:json)?\s*(.+?)```", tail, re.DOTALL)
        if fence:
            tail = fence.group(1).strip()
        lb = tail.find("[")
        rb = tail.rfind("]")
        if lb == -1 or rb == -1 or rb <= lb:
            return body, []
        try:
            arr = _json.loads(tail[lb : rb + 1])
        except Exception:
            return body, []
        if not isinstance(arr, list):
            return body, []
        out: list[str] = []
        for it in arr:
            s = str(it).strip().strip('"').strip("'")
            if 5 < len(s) <= 200:
                out.append(s)
            if len(out) >= 3:
                break
        return body, out

    @staticmethod
    def _strip_closing_line(text: str) -> str:
        """LLM 답변 끝의 일반적인 마무리 멘트 제거 — UI 의 연관 질문 섹션과 중복.

        같은 줄(같은 단락) 끝에 붙은 형태와, 별도 줄로 나뉜 형태 모두 제거.
        예: "...요소예요. 더 궁금한 부분 있으시면 편하게 물어봐 주세요."
            "...요소예요.\n\n더 궁금한 부분..."
        """
        if not text:
            return text
        # 마지막 문장 단위로 검사: 마침표/물음표/느낌표 직후~끝까지 잘라내는 헤드 패턴
        head_patterns = [
            r"\s*더\s*궁금한[^.\n]*[.?!\s]*\Z",
            r"\s*더\s*알고\s*싶[^.\n]*[.?!\s]*\Z",
            r"\s*추가로\s*궁금[^.\n]*[.?!\s]*\Z",
            r"\s*다른\s*궁금[^.\n]*[.?!\s]*\Z",
            r"\s*또\s*궁금[^.\n]*[.?!\s]*\Z",
            r"\s*궁금하신\s*점[^.\n]*[.?!\s]*\Z",
            r"\s*도움이\s*필요하시면[^.\n]*[.?!\s]*\Z",
            r"\s*언제든[^.\n]*물어[^.\n]*[.?!\s]*\Z",
        ]
        out = text
        # 가장 마지막 마침표/줄바꿈 뒤의 closing 멘트를 제거 — 여러 번 적용
        for _ in range(2):
            for p in head_patterns:
                out = re.sub(p, "", out)
        return out.rstrip()

    def _remap_citations(self, text: str, search_results: list[dict]) -> str:
        """답변의 [출처 N] / [출처 N: ...] / [출처 N, M] 라벨을
        실제 spec + section 으로 치환한다.

        예: search_results[0] = {spec: "3GPP TS 38.300", section: "16.3.1"}
            "[출처 1]"           → "[3GPP TS 38.300 §16.3.1]"
            "[출처 1: TS 38.211]" → "[3GPP TS 38.300 §16.3.1]"  (모델 표기 무시, 실제 소스 사용)
            "[출처 1, 2]"        → "[3GPP TS 38.300 §16.3.1; TS 38.211 §6.3.3]"

        spec/section이 비어있으면 원본 라벨 유지 (정보 손실 방지).
        """
        if not text or not search_results:
            return text

        def _format(idx: int) -> str | None:
            if idx < 0 or idx >= len(search_results):
                return None
            r = search_results[idx]
            spec = (r.get("spec") or "").strip()
            section = (r.get("section") or "").strip()
            if not spec or spec.lower() in ("(unspecified)", "unspecified"):
                return None
            # spec 정규화 — "38.300" → "TS 38.300", "TS 38.300" → "TS 38.300"
            if re.match(r"^\d{2}\.\d{3}", spec):
                spec_label = f"TS {spec}"
            else:
                spec_label = spec
            if section and section.lower() not in ("(unspecified)", "unspecified"):
                return f"{spec_label} §{section}"
            return spec_label

        # [출처 1], [출처 1: ...], [출처 1, 2], [출처1] 등 모두 매칭
        pattern = re.compile(
            r"\[\s*출처\s*"
            r"(?P<nums>\d+(?:\s*[,，]\s*(?:출처\s*)?\d+)*)"
            r"(?P<extra>\s*:[^\]]*)?"
            r"\s*\]"
        )

        def _sub(m: re.Match) -> str:
            nums_str = m.group("nums")
            # 쉼표 분리 + "출처" 잔여 제거
            num_strs = re.split(r"[,，]", nums_str)
            labels: list[str] = []
            for ns in num_strs:
                ns = re.sub(r"\D", "", ns)  # 숫자만 남김
                if not ns:
                    continue
                idx = int(ns) - 1  # 1-indexed → 0-indexed
                lbl = _format(idx)
                if lbl is None:
                    # 매핑 실패 — 원본 라벨 보존
                    return m.group(0)
                labels.append(lbl)
            if not labels:
                return m.group(0)
            return f"[{'; '.join(labels)}]"

        return pattern.sub(_sub, text)

    def _llm_cross_check_fact(self, sentence: str) -> str:
        """L9 Tier-3 — vLLM 에 단일 통신 사실의 진위 평가 요청.

        Returns: 'fact' | 'speculation' | 'error' | 'unknown' (LLM 응답 첫 단어)

        간결한 system prompt — 1 문장 입력에 대해 1 단어 응답.
        실패 시 빈 문자열 (Tier-3 unsupported 처리).
        """
        try:
            import httpx as _httpx
            sys_prompt = (
                "당신은 통신/3GPP 도메인 전문가입니다. 사용자가 제시하는 한 문장이 "
                "통신 표준 또는 일반 통신 공학 지식에 기반한 사실인지 평가하세요.\n"
                "출력 규칙: 첫 단어로 다음 중 하나만 답:\n"
                "  - fact      : 표준/공학 사실로 확실\n"
                "  - speculation: 추정·일반론 (틀리진 않음)\n"
                "  - error     : 사실과 다름 / 모순\n"
                "  - unknown   : 검증 불가\n"
                "다른 설명 추가 금지."
            )
            user_prompt = f"문장: {sentence}\n\n첫 단어로 분류:"
            with _httpx.Client(timeout=15) as c:
                r = c.post(
                    VLLM_URL,
                    json={
                        "model": VLLM_MODEL,
                        "messages": [
                            {"role": "system", "content": sys_prompt},
                            {"role": "user", "content": user_prompt},
                        ],
                        "max_tokens": 16,
                        "chat_template_kwargs": {"enable_thinking": False},
                        "temperature": 0.0,
                    },
                )
            if r.status_code != 200:
                return ""
            txt = (r.json()["choices"][0]["message"]["content"] or "").strip().lower()
            # 첫 단어
            for token in ("fact", "speculation", "error", "unknown"):
                if txt.startswith(token):
                    return token
            return "unknown"
        except Exception as e:
            logger.warning("LLM cross-check 실패: %s", e)
            return ""

    def _run_extended_validations(
        self,
        *,
        validation: dict,
        query: str,
        answer: str,
        second_answer: str,
        use_fallback: bool,
        search_results: list[dict] | None = None,
    ) -> None:
        """L8(cross) / L9(fact-check) / L10(external) 객관 검증을 실행하고
        validation dict 에 in-place merge.

        실패한 레이어는 error 키만 채우고 다른 레이어 진행에 영향 없음.
        """
        # L8 — Cross-validation
        try:
            from ..verification.cross_validator import compare as _cross_compare
            if second_answer:
                rep = _cross_compare(
                    first=answer, second=second_answer,
                    embed_model=self._embed_model,
                    search_results=search_results,
                )
                validation["L8"] = {
                    "name": "Cross-validation",
                    "passed": rep.passed,
                    "similarity": rep.similarity,
                    "spec_jaccard": rep.spec_jaccard,
                    "threshold": rep.threshold,
                    "numerical_contradictions": rep.numerical_contradictions,
                    "second_answer_preview": rep.second_answer_preview,
                }
            else:
                validation["L8"] = {
                    "name": "Cross-validation",
                    "passed": True, "skipped": True,
                    "reason": "fallback_or_disabled",
                }
        except Exception as e:
            logger.warning(f"L8 검증 실패: {e}")
            validation["L8"] = {
                "name": "Cross-validation", "passed": True, "error": str(e)[:120],
            }

        # L9 — Sentence-level fact-check (3-tier: RAG → keywords → LLM cross-check)
        try:
            from ..verification.fact_checker import fact_check as _fact_check
            def _search_fn(q: str, k: int) -> list[dict]:
                return self.hybrid_search(q, top_k=k)
            cross_fn = (self._llm_cross_check_fact
                        if os.environ.get("QUBI_L9_CROSS_CHECK", "1") == "1" else None)
            rep9 = _fact_check(answer, search_fn=_search_fn, cross_check_fn=cross_fn)
            validation["L9"] = {
                "name": "Sentence-level Fact-check",
                "passed": rep9.passed,
                "total_sentences": rep9.total_sentences,
                "supported_sentences": rep9.supported_sentences,
                "supported_ratio": rep9.supported_ratio,
                "skipped_meta": rep9.skipped_meta,
                "threshold": rep9.threshold,
                "tier_breakdown": rep9.tier_breakdown,
                "critical_unsupported": rep9.critical_unsupported,
                "unverified_sentences": [
                    {
                        "text": c.text[:200],
                        "top_score": c.top_score,
                        "top_spec": c.top_spec,
                        "top_section": c.top_section,
                    }
                    for c in rep9.unverified_sentences[:10]
                ],
            }
        except Exception as e:
            logger.warning(f"L9 검증 실패: {e}")
            validation["L9"] = {
                "name": "Sentence-level Fact-check", "passed": True, "error": str(e)[:120],
            }

        # L10 — External 3GPP API 존재 검증
        try:
            from ..verification.external_spec_verifier import verify_external as _verify_ext
            net_enabled = os.environ.get("QUBI_EXTERNAL_VERIFY", "1") == "1"
            rep10 = _verify_ext(answer, enable_network=net_enabled)
            validation["L10"] = {
                "name": "External 3GPP Verification",
                "passed": rep10.passed,
                "total": rep10.total,
                "valid": rep10.valid,
                "invalid": rep10.invalid,
                "inconclusive": rep10.inconclusive,
                "skipped_due_to_limit": rep10.skipped_due_to_limit,
                "checks": [
                    {
                        "spec_id": c.spec_id, "exists": c.exists,
                        "url": c.url, "cached": c.cached,
                        "inconclusive": c.inconclusive,
                    }
                    for c in rep10.checks[:20]
                ],
            }
        except Exception as e:
            logger.warning(f"L10 검증 실패: {e}")
            validation["L10"] = {
                "name": "External 3GPP Verification", "passed": True, "error": str(e)[:120],
            }

        # L12 — Completeness Check (RAG 핵심 키워드 커버리지)
        try:
            from ..verification.completeness_checker import check_completeness
            rep12 = check_completeness(
                query=query, answer=answer, search_results=search_results,
            )
            validation["L12"] = rep12.to_dict()
        except Exception as e:
            logger.warning(f"L12 검증 실패: {e}")
            validation["L12"] = {
                "name": "Completeness Check", "passed": True, "error": str(e)[:120],
            }

        # L5 rescoring — L9/L10/L12 결과 반영하여 가산/감점 재적용
        try:
            self._rescore_l5(validation, sources_count=len(search_results or []),
                             answer_length=len(answer or ""), use_fallback=use_fallback)
        except Exception as e:
            logger.warning(f"L5 rescore 실패: {e}")

    def _rescore_l5(self, validation: dict, *,
                    sources_count: int, answer_length: int,
                    use_fallback: bool) -> None:
        """L9/L10 결과로 L5 신뢰도 재계산 — in-place 수정.

        - L9 supported_ratio 가산
        - L2 real mismatch / L10 invalid 감점
        - L3 unknown_acronyms / L9 unverified 는 감점 없음 (미확인은 오류 아님)
        """
        from ..verification.confidence import ConfidenceScorer
        scorer = ConfidenceScorer()

        l2 = validation.get("L2") or {}
        l3 = validation.get("L3") or {}
        l4 = validation.get("L4") or {}
        l9 = validation.get("L9") or {}
        l10 = validation.get("L10") or {}
        l12 = validation.get("L12") or {}

        l2_score = float(l2.get("score", 1.0) or 1.0)
        l3_score = float(l3.get("score", 1.0) or 1.0)
        l4_score = float(l4.get("score", 1.0) or 1.0)
        l9_ratio = l9.get("supported_ratio")
        l9_ratio_f = float(l9_ratio) if l9_ratio is not None else None
        l9_crit = int(l9.get("critical_unsupported", 0) or 0)
        l2_mismatches = int(l2.get("mismatched_count", 0) or 0)
        l10_invalid = len(l10.get("invalid", []) or [])
        l12_score = l12.get("score")
        l12_score_f = float(l12_score) if l12_score is not None else None
        l12_band = l12.get("grade_band")

        rescore = scorer.calculate(
            sources=[{"relevance_score": 0.025}] * sources_count,  # avg_rel ≈ 1.0
            l2_score=l2_score, l3_score=l3_score, l4_score=l4_score,
            fallback=use_fallback, answer_length=answer_length,
            l9_supported_ratio=l9_ratio_f,
            l9_critical_unsupported=l9_crit,
            l2_real_mismatch_count=l2_mismatches,
            l10_invalid_count=l10_invalid,
            l12_completeness_score=l12_score_f,
            l12_grade_band=l12_band,
        )
        # 기존 L5 의 explanation/components 일부 보존
        prev_l5 = validation.get("L5") or {}
        prev_overall = float(prev_l5.get("overall", 0) or 0)
        # 단순 max(이전, 재계산) 가 아니라 재계산이 명시적 — 단 avg_relevance 손실 보정 위해
        # 이전 점수 - 재계산 차이를 일부 반영. 여기선 직접 새 점수로 갱신.
        validation["L5"] = {
            **prev_l5,
            "overall": rescore.overall,
            "grade": rescore.grade,
            "explanation": rescore.explanation,
            "components": {k: round(v, 3) for k, v in rescore.components.items()},
            "previous_overall": prev_overall,
        }

    @staticmethod
    def _normalize_spec_key(s: str) -> str:
        """스펙 키 정규화 — 'TS 38.211' / 'ts38.211' / '38.211' 모두 동일하게 매칭되도록.

        대소문자 무시 + 'TS '/'TR ' 접두어 제거 + 공백 제거.
        """
        s = s.strip().lower()
        s = re.sub(r"^(ts|tr)\s*", "", s)
        s = re.sub(r"\s+", "", s)
        return s

    def _project_filtered_search(
        self,
        message: str,
        *,
        top_k: int,
        project_spec_filter: str,
        route_hint: str | None = None,
    ) -> list[dict]:
        """프로젝트 spec_filter (콤마 구분 문자열) 가 있으면 결과를 해당 spec 들로만 좁힘.

        매칭 결과가 없으면 전체 검색 결과로 폴백.
        예: "TS 38.300, TS 38.211" → spec 에 "38.300" 또는 "38.211" 이 들어간 chunk 만 통과.
        """
        results = self.hybrid_search(message, top_k=max(top_k * 3, 15), route_hint=route_hint)
        if not project_spec_filter or not project_spec_filter.strip():
            return results[:top_k]
        raw_keys = [k for k in re.split(r"[,;\n]", project_spec_filter) if k.strip()]
        keys = [self._normalize_spec_key(k) for k in raw_keys]
        keys = [k for k in keys if k]
        if not keys:
            return results[:top_k]
        filtered = []
        for r in results:
            spec_norm = self._normalize_spec_key(r.get("spec") or "")
            if any(k in spec_norm or spec_norm.startswith(k) for k in keys):
                filtered.append(r)
            if len(filtered) >= top_k:
                break
        if filtered:
            return filtered
        logger.info("project spec_filter %r 매칭 0건 — 전체 검색으로 폴백", project_spec_filter)
        return results[:top_k]

    async def _search_with_translate_retry(
        self, message, *, top_k, project_spec_filter, route_hint=None
    ):
        """fallback 시 KO->EN 번역 재검색(translate-on-miss). grounding 안되면 번역해 재시도."""
        results = self._project_filtered_search(
            message, top_k=top_k, project_spec_filter=project_spec_filter, route_hint=route_hint)
        if not _TRANSLATE_ON_MISS or _result_grounded(results):
            return results
        en = await _translate_ko_en(message)
        if not en or en.strip().lower() == message.strip().lower():
            return results
        results2 = self._project_filtered_search(
            en, top_k=top_k, project_spec_filter=project_spec_filter, route_hint=route_hint)
        if _result_grounded(results2):
            logger.info("translate-on-miss 구제: %r -> %r", message[:40], en[:40])
            return results2
        return results

    async def chat(
        self,
        message: str,
        session_id: str | None = None,
        history: list[dict] | None = None,
        max_tokens: int = 2048,
        temperature: float = 0.1,
        top_k: int = 5,
        detailed: bool = False,
        project_system_prompt: str = "",
        project_spec_filter: str = "",
        fast_validation: bool = False,
        route_hint: str | None = None,
        include_context: bool = False,
    ) -> dict:
        """RAG 기반 대화 (비스트리밍).

        Args:
            message: 사용자 질의.
            session_id: 세션 ID.
            history: 이전 대화 이력.
            max_tokens: 최대 토큰 수 (기본=2048, 심화 질문 대응).
            temperature: 샘플링 온도.
            top_k: 검색 결과 수.
            detailed: True면 500~1000자 간결 규칙을 우회, max_tokens 상한 2048.

        Returns:
            응답 딕셔너리.
        """
        # detailed 모드는 max_tokens 상한을 2048로 확장
        if detailed:
            max_tokens = max(max_tokens, 2048)

        session = self.get_or_create_session(session_id)
        t0 = time.time()

        # 1. 하이브리드 검색 — 프로젝트 spec 필터 우선 시도
        search_results = await _search_qr(
            self, message, top_k=top_k, project_spec_filter=project_spec_filter,
            route_hint=route_hint,
        )

        # 2. Relevance 기반 fallback 판단
        max_score = max((r.get("fused_score", 0.0) for r in search_results), default=0.0)
        if _RERANK_GROUNDING and any("rerank_score" in r for r in search_results):
            _rtop = max((r.get("rerank_score", -9.0) for r in search_results), default=-9.0)
            use_fallback = _rtop < _RERANK_THRESHOLD
        else:
            use_fallback = max_score < RAG_RELEVANCE_THRESHOLD
        if use_fallback and _entity_grounded(message, search_results):
            use_fallback = False
            logger.info(
                "fallback 해제 (엔티티 grounded): retrieved 컨텍스트 신뢰 (query: %s)",
                message,
            )
        if use_fallback and _ANSWERABILITY_GATE and await _answerability_grounded(message, search_results):
            use_fallback = False
            logger.info(
                "fallback 해제 (④ answerability): retrieved 컨텍스트 신뢰 (query: %s)",
                message,
            )
        if use_fallback:
            logger.info(
                "RAG fallback 활성화: max_score=%.4f < threshold=%.4f (query: %s)",
                max_score, RAG_RELEVANCE_THRESHOLD, message,
            )

        # 2.5 실시간 운영 데이터 라우팅 (공개판은 연동 없음)
        son_route, son_snapshots, son_block = await self._route_and_fetch_live(message)

        # 3. 컨텍스트 구성
        context = self._build_context(search_results)

        # 4. 메시지 구성 (세션 이력 + 제공된 이력)
        combined_history = history or []
        if session.history:
            combined_history = session.history + combined_history
        if use_fallback:
            messages = self._build_messages_fallback(message, combined_history, detailed=detailed)
        else:
            messages = self._build_messages(message, context, combined_history, detailed=detailed)
        # 프로젝트별 시스템 프롬프트 (있으면 시스템 메시지 직후에 추가)
        if project_system_prompt and project_system_prompt.strip():
            messages.insert(1, {
                "role": "system",
                "content": (
                    "【프로젝트 컨텍스트】 사용자가 다음 프로젝트에서 작업 중입니다. "
                    "답변 시 이 컨텍스트를 우선 고려하세요.\n\n"
                    + project_system_prompt.strip()
                ),
            })
        if son_block:
            # 시스템 프롬프트 바로 다음에 권위 있는 ground-truth 로 주입.
            messages.insert(1, {
                "role": "system",
                "content": (
                    "다음은 SON NMS 시스템에서 조회한 실시간 데이터입니다. "
                    "이 데이터는 RAG 참조 문서보다 우선하는 사실(fact)이며, "
                    "수치·알람·장애 정보는 그대로 인용하고 절대 추측·수정하지 마세요.\n\n"
                    + son_block
                ),
            })

        # 4. vLLM 호출 — main 답변 + (cross-validation 활성 시) 두번째 답변 동시 발행
        prompt_chars = sum(len(m["content"]) for m in messages)
        est_prompt_tokens = int(prompt_chars * 0.8)  # 한국어/3GPP 문서는 토큰 비율 높음
        safe_max_tokens = min(max_tokens, max(256, VLLM_MAX_MODEL_LEN - est_prompt_tokens - 128))

        cross_enabled = (
            os.environ.get("QUBI_CROSS_VALIDATE", "1") == "1"
            and not use_fallback
            and not fast_validation
        )

        async def _call_vllm(temp: float) -> tuple[str, dict]:
            try:
                resp = await self._http_client.post(
                    VLLM_URL,
                    json={
                        "model": VLLM_MODEL,
                        "messages": messages,
                        "max_tokens": safe_max_tokens,
                        "temperature": temp, "chat_template_kwargs": {"enable_thinking": False}, "repetition_penalty": float(os.environ.get("QUBI_REPETITION_PENALTY", "1.0")),  "frequency_penalty": float(os.environ.get("QUBI_FREQUENCY_PENALTY", "0.0")),
                    },
                )
                if resp.status_code != 200:
                    logger.error(f"vLLM 응답 에러 {resp.status_code}: {resp.text}")
                resp.raise_for_status()
                result = resp.json()
                return (
                    result["choices"][0]["message"]["content"],
                    result.get("usage", {}),
                )
            except Exception as e:
                logger.error(f"vLLM 호출 실패: {e}")
                return (f"LLM 서버 연결 실패: {e}", {})

        if cross_enabled:
            from ..verification.cross_validator import SECOND_TEMPERATURE_DEFAULT
            (answer, usage), (second_answer, _u2) = await _asyncio.gather(
                _call_vllm(temperature),
                _call_vllm(SECOND_TEMPERATURE_DEFAULT),
            )
        else:
            answer, usage = await _call_vllm(temperature)
            second_answer = ""

        # citation 라벨을 실제 spec/section 으로 치환
        try:
            answer = self._remap_citations(answer, search_results)
        except Exception as _e:
            logger.warning(f"citation remap 실패: {_e}")

        # 답변 본문과 연관 질문 트레일러(<<RELATED>>[...]) 분리
        answer, related_questions_inline = self._split_related_trailer(answer)
        # 혹시 남은 일반 마무리 멘트도 제거
        answer = self._strip_closing_line(answer)
        # 트레일러를 LLM 이 빠뜨렸고 본문이 충분히 길면 별도 호출로 폴백
        related_fallback_task = None
        if not related_questions_inline and answer and len(answer) > 100:
            from .related_qa import generate_related_questions as _gen_related
            related_fallback_task = _asyncio.create_task(
                _gen_related(message, answer, n=3, client=self._http_client)
            )

        # L11 후처리 필터 — phantom API / 수식 방향 모순 / invalid spec section
        # 경고는 validation["L11"] 에 표시, 답변 본문은 변형하지 않음 (사용자 요구).
        l11_report = None
        if not fast_validation:
            try:
                from ..verification.output_filter import filter_output
                l11_report = filter_output(answer, search_results, auto_fix=False)
            except Exception as _e:
                logger.warning(f"L11 filter 실패: {_e}")

        elapsed = round(time.time() - t0, 2)

        # 5. 세션 이력 업데이트
        session.history.append({"role": "user", "content": message})
        session.history.append({"role": "assistant", "content": answer})
        # 이력이 너무 길어지지 않도록 제한
        if len(session.history) > 20:
            session.history = session.history[-12:]

        # 6. 7중 할루시네이션 방지 검증 (L2~L6; L1은 sources, L7은 피드백 엔드포인트)
        # content도 포함한 소스를 L2 수치 대조에 사용
        verification_sources = [
            {
                "doc_id": r.get("doc_id", ""),
                "spec": r.get("spec", ""),
                "section": r.get("section", ""),
                "title": r.get("title", ""),
                "content": r.get("content", ""),
                "relevance_score": r.get("fused_score", 0.0),
            }
            for r in search_results
        ]
        try:
            from ..verification.guard import hallucination_guard
            validation = hallucination_guard.verify(
                query=message,
                answer=answer,
                sources=verification_sources,
                fallback=use_fallback,
            )
        except Exception as e:
            logger.warning(f"Validation failed: {e}")
            validation = None

        # 6a-2. L3 미확인 약어 즉시 LLM 학습 (realtime, fire-and-forget)
        if (
            validation is not None
            and not fast_validation
            and os.environ.get("QUBI_ACRONYM_REALTIME", "1") == "1"
        ):
            try:
                samples = (validation.get("L3") or {}).get("unknown_acronym_samples") or []
                if samples:
                    import threading
                    from ..verification.acronym_realtime_learner import harvest_unknowns
                    threading.Thread(
                        target=harvest_unknowns, args=(samples,), daemon=True,
                    ).start()
            except Exception as _e:
                logger.warning(f"acronym realtime fire 실패: {_e}")

        # 6b. L8/L9/L10 확장 객관 검증 (cross-val / fact-check / external)
        if validation is not None and not fast_validation:
            self._run_extended_validations(
                validation=validation,
                query=message,
                answer=answer,
                second_answer=second_answer,
                use_fallback=use_fallback,
                search_results=search_results,
            )
            # L11 — 후처리 필터 결과 (phantom API / 수식 방향 / invalid section)
            if l11_report is not None:
                validation["L11"] = {
                    "name": "Output Sanitizer",
                    "passed": (
                        not l11_report.phantom_apis
                        and not l11_report.direction_contradictions
                        and not l11_report.invalid_sections
                    ),
                    "phantom_apis": l11_report.phantom_apis[:10],
                    "direction_contradictions": l11_report.direction_contradictions[:5],
                    "invalid_sections": l11_report.invalid_sections[:5],
                    "has_issues": bool(l11_report.warnings),
                    "auto_fixed": False,  # 답변 본문은 변형하지 않음 (검증 패널 전용)
                }

        # 6c. A 등급 미만 자동 에스컬레이션 (admin 검토 큐)
        try:
            if (
                validation is not None
                and not fast_validation
                and os.environ.get("QUBI_AUTO_ESCALATE", "1") == "1"
            ):
                from ..verification.human_escalation import human_escalation_manager
                human_escalation_manager.enqueue_from_validation(
                    query=message, answer=answer, validation=validation,
                    user="api", session_id=session.session_id,
                )
        except Exception as e:
            logger.warning(f"Auto-escalation 실패: {e}")

        # ── 추론단 grounding 거절 가드 ──────────────────────────
        # 근거 없음(use_fallback) + 검증불가 spec 인용(TS/§/RFC) → 환각 위험 → 거절로 대체.
        # 모델 자체 환각이 클린 재학습(v2clean)으로도 안 잡힘(geval 확증) → 시스템단 차단.
        # 기록·반환 양쪽에 반영되도록 여기서 answer 를 교체.
        if (_GROUNDING_GUARD_ENABLED and use_fallback
                and not _is_smalltalk(message)
                and _has_unverifiable_claim(answer)):
            logger.info(
                "🛡 grounding 거절 가드 발동: fallback + 검증불가 인용 → 거절 대체 (query: %s)",
                message,
            )
            answer = _GROUNDING_REFUSAL_TEXT

        # 이슈B 엔테일먼트 가드: grounded + 구체주장(spec/§/수치)이 컨텍스트로
        # 뒷받침 안 되면 거절. rerank/L9 의 "주제관련성=support" 맹점 보완. 위험표면에서만 LLM 호출.
        if (_ENTAILMENT_GUARD_ENABLED and not use_fallback
                and not _is_smalltalk(message)
                and _answer_has_specifics(answer)
                and not await _entailment_supported(context, answer)):
            logger.info("🛡 엔테일먼트 가드 발동: grounded 미지원 주장 → 거절 (query: %s)", message)
            answer = _GROUNDING_REFUSAL_TEXT

        # 규격 표기 정리 — 엔테일먼트 가드의 결정론적 대체.
        # 근거 있는 답변에서 컨텍스트에 없는 TS/TR/RFC/§ 표기만 걷어낸다.
        # 답변 전체를 거절하지 않으므로 정상 답변을 버리지 않는다.
        if (_SPECREF_STRIP_ENABLED and not use_fallback
                and not _is_smalltalk(message) and context):
            _stripped, _nrm = _strip_unsupported_specrefs(answer, context)
            if _nrm:
                logger.info("🧹 규격표기 정리: 컨텍스트에 없는 표기 %d건 제거 (query: %s)", _nrm, message)
                answer = _stripped

        # 품질 모니터링: SQLite에 자동 기록
        if not fast_validation:
            try:
                from ..quality.quality_monitor import quality_monitor
                quality_monitor.record(
                    user="api",
                    query=message,
                    answer=answer,
                    session_id=session.session_id,
                    validation=validation,
                    sources=verification_sources,
                    context=("" if use_fallback else context),
                )
            except Exception as e:
                logger.warning(f"QualityMonitor record failed: {e}")

        # 트레일러 폴백 결과 회수
        if related_fallback_task is not None:
            try:
                fallback_qs = await related_fallback_task
                if fallback_qs:
                    related_questions_inline = fallback_qs
                    logger.info("related questions: inline 누락 → fallback 호출로 %d개 확보", len(fallback_qs))
            except Exception as e:
                logger.warning(f"related fallback 실패: {e}")

        return {
            "answer": answer,
            "session_id": session.session_id,
            "sources": [
                {
                    "doc_id": r.get("doc_id", ""),
                    "spec": r.get("spec", ""),
                    "section": r.get("section", ""),
                    "title": r.get("title", ""),
                    "relevance_score": r.get("fused_score", 0.0),
                    "collection": r.get("_collection", ""),
                    # include_context: RAG-내장 학습 데이터 수집용으로 청크 본문 동봉(상한 컷).
                    # 기본 off — 일반 응답은 SourceReference.content 기본값('')으로 페이로드 불변.
                    **({"content": (r.get("content", "") or "")[:_INCLUDE_CONTEXT_CHAR_CAP]}
                       if include_context else {}),
                }
                for r in search_results
            ],
            "fallback": use_fallback,
            "usage": usage,
            "elapsed_seconds": elapsed,
            "validation": validation,
            "routing": son_route,
            "related_questions": related_questions_inline,
            # RAG-내장 학습용: 생성에 실제 투입된 컨텍스트 블록을 verbatim 노출(티처 프롬프트의
            # `참조 문서:` 블록과 동일 문자열). fallback 이면 컨텍스트 미투입이므로 빈 문자열.
            "context": (context if (include_context and not use_fallback) else ""),
        }

    async def _route_and_fetch_live(self, message: str) -> tuple[dict, list, str]:
        """실시간 운영 데이터 연동 자리. 공개판에는 운영 DB 연동을 넣지 않았으므로 항상 문서(theory) 경로.

        Returns:
            (route_dict, snapshots, context_block_or_empty)
        """
        return ({"intent": "theory", "cell_ids": [], "reasons": ["live_data_not_included"]}, [], "")

    async def chat_stream(
        self,
        message: str,
        session_id: str | None = None,
        history: list[dict] | None = None,
        max_tokens: int = 2048,
        temperature: float = 0.1,
        top_k: int = 5,
        detailed: bool = False,
        project_system_prompt: str = "",
        project_spec_filter: str = "",
        route_hint: str | None = None,
    ) -> AsyncGenerator[dict, None]:
        """RAG 기반 대화 (스트리밍).

        Yields:
            {"type": "source", "data": ...} — 검색 소스 정보
            {"type": "token", "data": {"text": str}} — 생성 토큰
            {"type": "done", "data": {"session_id": str, "usage": dict}}
        """
        # detailed 모드는 max_tokens 상한을 2048로 확장
        if detailed:
            max_tokens = max(max_tokens, 2048)

        session = self.get_or_create_session(session_id)

        # 1. 검색 — 프로젝트 spec 필터 우선 시도
        search_results = await _search_qr(
            self, message, top_k=top_k, project_spec_filter=project_spec_filter,
            route_hint=route_hint,
        )
        context = self._build_context(search_results)

        # Relevance 기반 fallback 판단
        max_score = max((r.get("fused_score", 0.0) for r in search_results), default=0.0)
        if _RERANK_GROUNDING and any("rerank_score" in r for r in search_results):
            _rtop = max((r.get("rerank_score", -9.0) for r in search_results), default=-9.0)
            use_fallback = _rtop < _RERANK_THRESHOLD
        else:
            use_fallback = max_score < RAG_RELEVANCE_THRESHOLD
        if use_fallback and _entity_grounded(message, search_results):
            use_fallback = False
            logger.info(
                "fallback 해제 (엔티티 grounded, stream): retrieved 컨텍스트 신뢰 (query: %s)",
                message,
            )
        if use_fallback and _ANSWERABILITY_GATE and await _answerability_grounded(message, search_results):
            use_fallback = False
            logger.info(
                "fallback 해제 (④ answerability, stream): retrieved 컨텍스트 신뢰 (query: %s)",
                message,
            )
        if use_fallback:
            logger.info(
                "RAG fallback (stream): max_score=%.4f < threshold=%.4f (query: %s)",
                max_score, RAG_RELEVANCE_THRESHOLD, message,
            )

        # 소스 정보 먼저 전송
        yield {
            "type": "sources",
            "data": [
                {
                    "doc_id": r.get("doc_id", ""),
                    "spec": r.get("spec", ""),
                    "section": r.get("section", ""),
                    "title": r.get("title", ""),
                    "relevance_score": r.get("fused_score", 0.0),
                    "collection": r.get("_collection", ""),
                    "fallback": use_fallback,
                }
                for r in search_results
            ],
        }

        # 2. 메시지 구성
        combined_history = history or []
        if session.history:
            combined_history = session.history + combined_history
        if use_fallback:
            messages = self._build_messages_fallback(message, combined_history, detailed=detailed)
        else:
            messages = self._build_messages(message, context, combined_history, detailed=detailed)
        if project_system_prompt and project_system_prompt.strip():
            messages.insert(1, {
                "role": "system",
                "content": (
                    "【프로젝트 컨텍스트】 사용자가 다음 프로젝트에서 작업 중입니다. "
                    "답변 시 이 컨텍스트를 우선 고려하세요.\n\n"
                    + project_system_prompt.strip()
                ),
            })

        # 2.5 SON 라우팅 (스트리밍에도 동일 적용)
        son_route, _son_snaps, son_block = await self._route_and_fetch_live(message)
        if son_block:
            messages.insert(1, {
                "role": "system",
                "content": (
                    "다음은 SON NMS 시스템에서 조회한 실시간 데이터입니다. "
                    "이 데이터는 RAG 참조 문서보다 우선하는 사실(fact)이며, "
                    "수치·알람·장애 정보는 그대로 인용하고 절대 추측·수정하지 마세요.\n\n"
                    + son_block
                ),
            })
        yield {"type": "routing", "data": son_route}

        # 3. vLLM 스트리밍 호출
        prompt_chars = sum(len(m["content"]) for m in messages)
        est_prompt_tokens = prompt_chars // 2
        safe_max_tokens = min(max_tokens, max(256, VLLM_MAX_MODEL_LEN - est_prompt_tokens - 128))

        # 3a. cross-validation 2차 답변 호출을 병렬로 시작 (스트리밍과 동시 진행)
        # → 스트리밍이 끝날 때쯤 두번째 답변도 거의 완성, 직렬 대기 시간 제거
        cross_enabled = (
            os.environ.get("QUBI_CROSS_VALIDATE", "1") == "1"
            and not use_fallback
        )
        cross_task: _asyncio.Task | None = None
        if cross_enabled:
            from ..verification.cross_validator import SECOND_TEMPERATURE_DEFAULT

            async def _call_cross_vllm() -> str:
                try:
                    resp = await self._http_client.post(
                        VLLM_URL,
                        json={
                            "model": VLLM_MODEL,
                            "messages": messages,
                            "max_tokens": safe_max_tokens,
                            "temperature": SECOND_TEMPERATURE_DEFAULT, "chat_template_kwargs": {"enable_thinking": False}, "repetition_penalty": float(os.environ.get("QUBI_REPETITION_PENALTY", "1.0")),  "frequency_penalty": float(os.environ.get("QUBI_FREQUENCY_PENALTY", "0.0")),
                        },
                    )
                    resp.raise_for_status()
                    return resp.json()["choices"][0]["message"]["content"]
                except Exception as e:
                    logger.warning(f"L8 cross 2차 호출 실패: {e}")
                    return ""

            cross_task = _asyncio.create_task(_call_cross_vllm())

        full_answer = ""
        # 토큰이 라벨 경계에서 갈라질 수 있어 hold buffer 도입.
        # 라벨 `<<RELATED>>` 가 완전히 등장할 때까지는 끝부분 일부 글자를 보류했다 안전한 부분만 client emit.
        _LABEL = "<<RELATED>>"
        _LABEL_RE = re.compile(re.escape(_LABEL), flags=re.IGNORECASE)
        pending = ""
        trailer_started = False
        try:
            async with self._http_client.stream(
                "POST",
                VLLM_URL,
                json={
                    "model": VLLM_MODEL,
                    "messages": messages,
                    "max_tokens": safe_max_tokens,
                    "temperature": temperature, "chat_template_kwargs": {"enable_thinking": False}, "repetition_penalty": float(os.environ.get("QUBI_REPETITION_PENALTY", "1.0")),  "frequency_penalty": float(os.environ.get("QUBI_FREQUENCY_PENALTY", "0.0")),
                    "stream": True,
                },
            ) as resp:
                resp.raise_for_status()
                async for line in resp.aiter_lines():
                    if not line.startswith("data: "):
                        continue
                    data = line[6:]
                    if data == "[DONE]":
                        break
                    try:
                        import json
                        chunk = json.loads(data)
                        delta = chunk["choices"][0].get("delta", {})
                        text = delta.get("content", "")
                        if not text:
                            continue
                        full_answer += text
                        if trailer_started:
                            continue
                        pending += text
                        # 1) 완전한 라벨이 pending 에 있나?
                        m = _LABEL_RE.search(pending)
                        if m:
                            if m.start() > 0:
                                yield {"type": "token", "data": {"text": pending[:m.start()]}}
                            pending = ""
                            trailer_started = True
                            continue
                        # 2) pending 끝이 라벨의 부분 prefix 인가?
                        max_hold = len(_LABEL) - 1
                        hold_len = 0
                        for k in range(min(max_hold, len(pending)), 0, -1):
                            if pending[-k:].lower() == _LABEL[:k].lower():
                                hold_len = k
                                break
                        safe_emit = len(pending) - hold_len
                        if safe_emit > 0:
                            yield {"type": "token", "data": {"text": pending[:safe_emit]}}
                            pending = pending[safe_emit:]
                    except Exception:
                        continue
            # 스트림이 정상 종료됐는데 트레일러가 안 떴다면 hold buffer 잔여 분 flush
            if not trailer_started and pending:
                yield {"type": "token", "data": {"text": pending}}
                pending = ""
        except Exception as e:
            logger.error(f"vLLM 스트리밍 실패: {e}")
            yield {"type": "error", "data": {"message": str(e)}}

        # 4. citation 라벨 [출처 N] → 실제 spec/section 으로 치환
        try:
            cleaned_answer = self._remap_citations(full_answer, search_results)
        except Exception as _e:
            logger.warning(f"citation remap (stream) 실패: {_e}")
            cleaned_answer = full_answer

        # 4a. 본문과 연관 질문 트레일러 분리 (LLM 이 한 번에 생성한 결과)
        cleaned_answer, related_questions_inline = self._split_related_trailer(cleaned_answer)
        cleaned_answer = self._strip_closing_line(cleaned_answer)
        # 트레일러 누락 + 본문이 충분히 길면 폴백 호출
        related_fallback_task_stream = None
        if not related_questions_inline and cleaned_answer and len(cleaned_answer) > 100:
            from .related_qa import generate_related_questions as _gen_related
            related_fallback_task_stream = _asyncio.create_task(
                _gen_related(message, cleaned_answer, n=3, client=self._http_client)
            )

        # 4b. L11 후처리 필터 — phantom API / 수식 모순 / invalid section
        # 경고는 validation["L11"] 에 표시, 답변 본문은 변형하지 않음.
        l11_report_stream = None
        try:
            from ..verification.output_filter import filter_output
            l11_report_stream = filter_output(cleaned_answer, search_results, auto_fix=False)
        except Exception as _e:
            logger.warning(f"L11 filter (stream) 실패: {_e}")

        # 치환된 답변을 클라이언트가 표시 텍스트로 교체할 수 있게 별도 이벤트
        if cleaned_answer != full_answer:
            yield {"type": "answer_final", "data": {"text": cleaned_answer}}

        # 5. 세션 이력 업데이트 (cleaned 버전으로 — 모델이 다음 턴에 이미 변환된 형태 학습)
        session.history.append({"role": "user", "content": message})
        session.history.append({"role": "assistant", "content": cleaned_answer})
        if len(session.history) > 20:
            session.history = session.history[-12:]

        # 6. 검증 병렬 실행 — cross 대기, guard/L9/L10 동시 진행
        verification_sources = [
            {
                "doc_id": r.get("doc_id", ""),
                "spec": r.get("spec", ""),
                "section": r.get("section", ""),
                "title": r.get("title", ""),
                "content": r.get("content", ""),
                "relevance_score": r.get("fused_score", 0.0),
            }
            for r in search_results
        ]

        # 6a. L1~L6 (guard.verify) + L9 (fact-check) + L10 (external API) 를
        # asyncio.to_thread 로 병렬 실행. cross_task 도 함께 await.
        from ..verification.guard import hallucination_guard
        from ..verification.fact_checker import fact_check as _fact_check
        from ..verification.external_spec_verifier import verify_external as _verify_external

        def _run_guard():
            try:
                return hallucination_guard.verify(
                    query=message, answer=cleaned_answer,
                    sources=verification_sources, fallback=use_fallback,
                )
            except Exception as e:
                logger.warning(f"guard.verify 실패 (stream): {e}")
                return None

        def _run_l9():
            try:
                cross_fn = (self._llm_cross_check_fact
                            if os.environ.get("QUBI_L9_CROSS_CHECK", "1") == "1" else None)
                return _fact_check(
                    cleaned_answer,
                    search_fn=lambda q, k: self.hybrid_search(q, top_k=k),
                    cross_check_fn=cross_fn,
                )
            except Exception as e:
                logger.warning(f"L9 실패 (stream): {e}")
                return None

        def _run_l10():
            try:
                net_enabled = os.environ.get("QUBI_EXTERNAL_VERIFY", "1") == "1"
                return _verify_external(cleaned_answer, enable_network=net_enabled)
            except Exception as e:
                logger.warning(f"L10 실패 (stream): {e}")
                return None

        # 모든 작업을 동시에 출범 — cross_task 는 이미 실행 중
        guard_coro = _asyncio.to_thread(_run_guard)
        l9_coro = _asyncio.to_thread(_run_l9)
        l10_coro = _asyncio.to_thread(_run_l10)
        cross_coro = cross_task if cross_task else _asyncio.sleep(0, result="")

        guard_result, l9_rep, l10_rep, second_answer = await _asyncio.gather(
            guard_coro, l9_coro, l10_coro, cross_coro,
            return_exceptions=False,
        )

        validation = guard_result

        # L3 미확인 약어 실시간 LLM 학습 (stream 경로, fire-and-forget)
        if validation is not None and os.environ.get("QUBI_ACRONYM_REALTIME", "1") == "1":
            try:
                samples = (validation.get("L3") or {}).get("unknown_acronym_samples") or []
                if samples:
                    import threading
                    from ..verification.acronym_realtime_learner import harvest_unknowns
                    threading.Thread(
                        target=harvest_unknowns, args=(samples,), daemon=True,
                    ).start()
            except Exception as _e:
                logger.warning(f"acronym realtime fire (stream) 실패: {_e}")

        # 6b. L8 비교 (sync, 빠름) + L9/L10 dict 머지
        if validation is not None:
            try:
                from ..verification.cross_validator import compare as _cross_compare
                if second_answer:
                    rep8 = _cross_compare(
                        first=cleaned_answer, second=second_answer,
                        embed_model=self._embed_model,
                        search_results=search_results,
                    )
                    validation["L8"] = {
                        "name": "Cross-validation",
                        "passed": rep8.passed,
                        "similarity": rep8.similarity,
                        "spec_jaccard": rep8.spec_jaccard,
                        "threshold": rep8.threshold,
                        "numerical_contradictions": rep8.numerical_contradictions,
                        "second_answer_preview": rep8.second_answer_preview,
                    }
                else:
                    validation["L8"] = {
                        "name": "Cross-validation",
                        "passed": True, "skipped": True,
                        "reason": "fallback_or_disabled",
                    }
            except Exception as e:
                logger.warning(f"L8 비교 실패 (stream): {e}")
                validation["L8"] = {
                    "name": "Cross-validation", "passed": True, "error": str(e)[:120],
                }

            if l9_rep is not None:
                validation["L9"] = {
                    "name": "Sentence-level Fact-check",
                    "passed": l9_rep.passed,
                    "total_sentences": l9_rep.total_sentences,
                    "supported_sentences": l9_rep.supported_sentences,
                    "supported_ratio": l9_rep.supported_ratio,
                    "skipped_meta": l9_rep.skipped_meta,
                    "threshold": l9_rep.threshold,
                    "tier_breakdown": l9_rep.tier_breakdown,
                    "unverified_sentences": [
                        {
                            "text": c.text[:200], "top_score": c.top_score,
                            "top_spec": c.top_spec, "top_section": c.top_section,
                        }
                        for c in l9_rep.unverified_sentences[:10]
                    ],
                }
            else:
                validation["L9"] = {
                    "name": "Sentence-level Fact-check", "passed": True, "error": "task_failed",
                }

            if l10_rep is not None:
                validation["L10"] = {
                    "name": "External 3GPP Verification",
                    "passed": l10_rep.passed,
                    "total": l10_rep.total,
                    "valid": l10_rep.valid,
                    "invalid": l10_rep.invalid,
                    "inconclusive": l10_rep.inconclusive,
                    "skipped_due_to_limit": l10_rep.skipped_due_to_limit,
                    "checks": [
                        {
                            "spec_id": c.spec_id, "exists": c.exists,
                            "url": c.url, "cached": c.cached,
                            "inconclusive": c.inconclusive,
                        }
                        for c in l10_rep.checks[:20]
                    ],
                }
            else:
                validation["L10"] = {
                    "name": "External 3GPP Verification", "passed": True, "error": "task_failed",
                }

            # L11 stream 결과 머지
            if l11_report_stream is not None:
                validation["L11"] = {
                    "name": "Output Sanitizer",
                    "passed": (
                        not l11_report_stream.phantom_apis
                        and not l11_report_stream.direction_contradictions
                        and not l11_report_stream.invalid_sections
                    ),
                    "phantom_apis": l11_report_stream.phantom_apis[:10],
                    "direction_contradictions": l11_report_stream.direction_contradictions[:5],
                    "invalid_sections": l11_report_stream.invalid_sections[:5],
                    "has_issues": bool(l11_report_stream.warnings),
                    "auto_fixed": False,
                }

            # L5 rescore — L9/L10 가산/감점 반영 (stream 경로)
            try:
                self._rescore_l5(validation,
                                 sources_count=len(search_results or []),
                                 answer_length=len(cleaned_answer or ""),
                                 use_fallback=use_fallback)
            except Exception as e:
                logger.warning(f"L5 rescore (stream) 실패: {e}")

            yield {"type": "validation", "data": validation}

        # full_answer alias 로 quality 기록에 사용
        full_answer = cleaned_answer

        # 자동 에스컬레이션 (A 등급 미만)
        try:
            if validation is not None and os.environ.get("QUBI_AUTO_ESCALATE", "1") == "1":
                from ..verification.human_escalation import human_escalation_manager
                human_escalation_manager.enqueue_from_validation(
                    query=message, answer=full_answer, validation=validation,
                    user="api", session_id=session.session_id,
                )
        except Exception as e:
            logger.warning(f"Auto-escalation 실패 (stream): {e}")

        # 품질 모니터링 기록 (stream 경로)
        try:
            from ..quality.quality_monitor import quality_monitor
            quality_monitor.record(
                user="api",
                query=message,
                answer=full_answer,
                session_id=session.session_id,
                validation=validation,
                sources=verification_sources,
                context=("" if use_fallback else context),
            )
        except Exception as e:
            logger.warning(f"QualityMonitor record failed (stream): {e}")

        # 트레일러 폴백 결과 회수
        if related_fallback_task_stream is not None:
            try:
                fallback_qs = await related_fallback_task_stream
                if fallback_qs:
                    related_questions_inline = fallback_qs
            except Exception as e:
                logger.warning(f"related fallback (stream) 실패: {e}")

        # LLM 답변 본문에 함께 들어있던 연관 질문 트레일러를 SSE 로 emit
        if related_questions_inline:
            yield {"type": "related", "data": {"questions": related_questions_inline}}

        yield {
            "type": "done",
            "data": {"session_id": session.session_id},
        }

    async def check_vllm_health(self) -> dict:
        """vLLM 서버 상태 확인."""
        try:
            resp = await self._http_client.get(VLLM_HEALTH_URL, timeout=5.0)
            return {"status": "healthy" if resp.status_code == 200 else "unhealthy"}
        except Exception as e:
            return {"status": "unreachable", "error": str(e)}

    def check_milvus_health(self) -> dict:
        """Milvus 상태 확인 — 표준/회사 DB 둘 다 점검.

        주의: 호출 즉시 `_client_for` 를 거쳐 lazy retry 가 트리거된다.
        readiness 체크에 활용 — standards 가 disconnected 면 전체 status="disconnected"
        를 반환해 외부(maintenance/cron)가 503 으로 인식하도록 함.
        """
        try:
            standards_cli = self._standards_client_with_retry()
            collections = {}
            for c in ALL_COLLECTIONS:
                cli = self._client_for(c)
                exists = bool(cli and cli.has_collection(c))
                collections[c] = {
                    "exists": exists,
                    "documents": len(self._chunks_by_collection.get(c, [])),
                    "db_path": _db_path_for_collection(c),
                    "client_ready": cli is not None,
                }
            # standards 가 살아있어야 RAG 가 의미 있음. None 이면 disconnected.
            if standards_cli is None or not collections[STANDARDS_COLLECTION]["exists"]:
                return {
                    "status": "disconnected",
                    "reason": "standards client not ready (lazy retry pending)",
                    "collections": collections,
                }
            return {
                "status": "healthy",
                # backward compat: 기존 필드명 유지
                "collection": COLLECTION_NAME,
                "collection_exists": collections[STANDARDS_COLLECTION]["exists"],
                "documents": collections[STANDARDS_COLLECTION]["documents"],
                "collections": collections,
            }
        except Exception as e:
            return {"status": "error", "error": str(e)}

    def check_embedding_health(self) -> dict:
        """임베딩 모델 상태 확인."""
        if not self._embed_model:
            return {"status": "not_loaded"}
        return {
            "status": "healthy",
            "model": "BAAI/bge-m3",
            "dimension": EMBEDDING_DIM,
        }


# 싱글턴 인스턴스
rag_service = RAGService()
