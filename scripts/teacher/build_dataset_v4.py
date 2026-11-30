#!/usr/bin/env python3
"""QLoRA v4 학습 데이터셋 빌더.

목표: 100개 이상의 고품질 instruction-output 쌍 생성.

소스:
1. data/raw/3gpp_extra/ 의 신규 도메인 spec 파일 (MCPTT/NR-U/NTN/V2X/Energy)
   에서 큐레이션된 Q-A 쌍을 수동 작성 (사실은 spec 파싱 결과 기반).
2. data/training/auto_improvement/low_conf_*.jsonl 에서 최근 C/D 등급 쿼리 수집.
3. data/raw/textbook/ 일부 핵심 주제 재커버.

각 항목: {"instruction": "<질문>", "output": "<spec/근거 인용을 포함한 정답>"}

출력: data/training/telecom_qa_v4.jsonl
"""
from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
OUT_PATH = ROOT / "data" / "training" / "telecom_qa_v4.jsonl"

# v3 데이터 일부 인계 (regression 방지)
V3_PATH = ROOT / "data" / "training" / "telecom_qa_v3_longform.jsonl"

QA_PAIRS: list[dict] = []


def add(q: str, a: str) -> None:
    QA_PAIRS.append({"instruction": q.strip(), "output": a.strip()})


# ============================================================
# MCPTT / PS-LTE
# ============================================================
add("MCPTT의 정의와 표준 규격을 알려줘",
    """MCPTT (Mission Critical Push-to-Talk)는 3GPP 가 정의한 임무중요 음성통신 서비스입니다.
주요 표준 규격:
- TS 22.179: MCPTT 서비스 요구사항 (Stage 1)
- TS 23.379: MCPTT 아키텍처 (Stage 2)
- TS 24.379: MCPTT 호 제어 프로토콜 (Stage 3, SIP 기반)
- TS 24.380: MCPTT Floor Control 프로토콜 (RTCP APP 기반)
- TS 33.180: MCPTT 보안

핵심 KPI (TS 22.179):
- MCPTT Access Time: < 300 ms (Mission Critical Premium)
- End-to-End Access Time: < 1000 ms
- Mouth-to-Ear Latency: < 300 ms
- 단말 등록 시간: < 5 s

한국 재난안전통신망(PS-LTE)이 본 표준을 채택해 운영 중입니다.""")

add("MCPTT의 access time KPI 값을 구체적으로 알려줘",
    """MCPTT Access Time KPI 는 3GPP TS 22.179 §6.15 에 정의됩니다.

- **MCPTT Access Time (Mission Critical Premium)**: 300 ms 이하 (95% 사용자)
- **End-to-End Access Time**: 1000 ms 이하
- **Mouth-to-Ear Latency**: 300 ms 이하
- **Late Call Entry**: 150 ms 이하

여기서 Access Time 은 사용자가 PTT 버튼을 누른 순간부터 floor control 서버가 floor granted 응답을 보낼 때까지의 시간입니다. End-to-End 는 발화한 음성이 수신자 단말까지 도달하는 시간이며, mouth-to-ear 는 그 음성이 수신자 스피커로 출력되기까지의 시간입니다.""")

add("PS-LTE는 어떤 주파수 대역을 사용해?",
    """한국 재난안전통신망 PS-LTE 는 다음 주파수를 사용합니다:
- **Band 14 (B14)**: 700 MHz 대역 (UL 703–718 MHz / DL 758–773 MHz). 주력.
- **Band 5 (B5)**: 850 MHz 일부 보조망
- **Band 3 (B3)**: 1.8 GHz 일부 보조망

B14 는 미국 FirstNet 과 동일 대역으로 글로벌 PS 표준 호환성이 높습니다. KT 가 주관 사업자, SKT 와 LG U+ 가 컨소시엄에 참여합니다.""")

add("MCPTT floor control 의 동작 원리를 설명해줘",
    """MCPTT Floor Control 은 half-duplex push-to-talk 통신에서 동시에 한 명만 발화할 수 있도록 하는 메커니즘입니다 (TS 24.380).

핵심 메시지 (RTCP APP "MCPT"):
- Floor Request (101): 발화권 요청
- Floor Granted (102): 부여
- Floor Deny (103): 거부 (이유 코드 포함)
- Floor Release (104): 해제
- Floor Idle (105) / Floor Taken (106): 상태 알림
- Floor Revoke (107): 강제 해제 (preemption)

우선순위는 0~255 (낮을수록 높음). 0~50 은 emergency / imminent peril, 51~127 은 운영자 정의, 128~255 는 일반.

Off-Network (PC5 직접통신) 모드에서는 distributed arbitration 으로 동작하며 priority + UE-ID tiebreak 으로 충돌을 해결합니다.""")

# ============================================================
# NR-U / Unlicensed
# ============================================================
add("NR-U의 채널 접근 방식 4가지를 설명해줘",
    """NR-U (NR Unlicensed) 의 LBT (Listen Before Talk) 카테고리는 TR 38.889 §7.2 에 정의됩니다:

- **Cat 1**: LBT 없음. 이미 점유된 COT 내부의 짧은 gap 후 즉시 전송.
- **Cat 2**: 25 us 한 번 CCA. Sensing 만 수행 (random backoff 없음).
- **Cat 3**: Random backoff, **고정** Contention Window (CW).
- **Cat 4**: Random backoff, **가변** CW. NR-U DL/UL 데이터 전송 기본. CW 는 HARQ-NACK 비율에 따라 적응 (CW_min=15 → CW_max=1023, priority class 3 기준).

CCA 임계값은 5 GHz / 23 dBm EIRP/MHz 기준 −72 dBm. 5 GHz NR-U DL Cat 4 의 최대 COT 는 priority class 3/4 에서 8/10 ms.""")

add("NR-U는 어떤 주파수 대역에서 동작해?",
    """NR-U 는 다음 비면허 대역에서 동작합니다 (TR 38.889):

- **5 GHz**: 5150~5925 MHz. ETSI EN 301 893, FCC Part 15. 가장 일반적 동작 대역.
- **6 GHz**: 5925~7125 MHz. 미국 FCC 6E 대역. AFC (Automatic Frequency Coordination) 기반 SP (Standard Power) 또는 LPI (Low Power Indoor) 모드. Wi-Fi 6E 와 공존.
- **60 GHz**: 57~71 GHz mmWave 비면허. 짧은 도달거리.

Operation Mode:
- CA (Carrier Aggregation): licensed PCell + unlicensed SCell.
- DC (Dual Connectivity): licensed MCG + unlicensed SCG.
- SA (Standalone): 비면허 단독 (예: CBRS 3.5 GHz 미국).""")

# ============================================================
# NTN
# ============================================================
add("NTN의 시나리오별 지연을 알려줘",
    """NTN (Non-Terrestrial Network) 시나리오별 편도 propagation delay 는 TR 38.811 §4 에 정의됩니다:

| 시나리오 | 고도 | 편도 지연 | RTT |
|---|---|---|---|
| GEO (정지궤도) | 35,786 km | ~120 ms | ~240 ms |
| MEO | 7,000~25,000 km | ~25~85 ms | ~50~170 ms |
| LEO (저궤도) | 500~2,000 km | ~1.7~6.7 ms | ~3~13 ms |
| HAPS | 20 km | ~67 us | ~133 us |
| UAS | 0.1~10 km | ~33 us | ~70 us |

LEO 는 10 ms 미만 RTT 로 일반 NR HARQ 동작 가능. GEO 는 RTT 240 ms 로 HARQ disable 또는 process 수 확장 (32 process) 적용. TR 38.821 §7.3.6 참조.""")

add("LEO 위성에서 도플러 시프트는 얼마야?",
    """LEO 위성의 최대 도플러 시프트 (TR 38.811 §6.3):

- 위성 속도: 7.6 km/s (600 km LEO)
- S-band (2 GHz) 기준 최대 ±48 kHz
- Ka-band (20 GHz) 기준 최대 ±480 kHz

이는 NR 의 기본 SCS 15 kHz 로는 보상 부족 → SCS 30 kHz 또는 60 kHz 권장.

GEO 는 위성이 정지(상대정지)이므로 사용자 이동만 고려, 도플러 시프트는 1 kHz 미만으로 매우 작습니다.

NTN UE 는 GNSS fix 기반 도플러 사전/사후 보정을 수행하며, gNB 측에서도 common Doppler 보정이 가능합니다 (TR 38.821 §6.3).""")

add("NTN에서 HARQ 처리는 어떻게 달라?",
    """NTN HARQ RTT 는 지상 셀룰러 대비 매우 길어 다음 변경이 적용됩니다 (TR 38.821 §7.3.6):

- **LEO** RTT: ~30 ms (지상 8 ms 대비 4배)
- **GEO** RTT: ~540 ms (67배)

지상 NR 은 HARQ 8 ms RTT, 16 process 가정 → soft buffer 부족.

해결책 (Rel-17):
1. **HARQ disabling per process**: 특정 HARQ process 에서 ACK/NACK 비활성. RLC ARQ 가 신뢰성 담당.
2. **Process 수 확장**: NR 16 → NTN 최대 32 parallel HARQ processes. 동시에 더 많은 transmission in flight 유지.
3. **Earth-fixed cell** vs **Earth-moving cell** 모빌리티 구조 도입 — 셀 위치 고정 vs 빔 이동.""")

# ============================================================
# V2X
# ============================================================
add("NR V2X 와 LTE C-V2X의 차이점은?",
    """주요 차이점:

| 항목 | LTE C-V2X (PC5 Mode 4) | NR V2X (Rel-16+) |
|---|---|---|
| 표준 | TS 36.300, TS 36.213 | TR 38.885, TS 38.300 |
| 다중접속 | SC-FDMA | OFDMA |
| Sidelink Cast | Broadcast 만 | Unicast + Groupcast + Broadcast |
| HARQ Feedback | 없음 | PSFCH 기반 ACK/NACK |
| Latency | E2E 100 ms | E2E 3~10 ms |
| Reliability | 95~99% | 99.99~99.999% |
| 지원 대역 | 5.9 GHz (n47) | n38, n47, n79 |

NR V2X 는 advanced driving (E2E 3 ms, 99.999%) / extended sensors (1 Gbps) / remote driving (5 ms, 99.999%) 같은 신규 use case 를 지원합니다 (TS 22.186).""")

add("NR V2X의 sidelink resource allocation mode 를 설명해줘",
    """NR V2X 는 두 가지 sidelink 자원 할당 mode 를 정의합니다 (TR 38.885 §5):

**Mode 1 — gNB scheduled**:
- gNB 가 Uu DCI (DCI format 3_0/3_1) 로 sidelink 자원 할당.
- UE 는 SCI (Sidelink Control Info) 로 할당된 자원에서 PSCCH/PSSCH 전송.
- 인프라 커버리지 내에서 동작, 리소스 충돌 최소.

**Mode 2 — UE autonomous**:
- 2a: full sensing-based selection (energy + decoded SCI 기반 candidate set 결정).
- 2b: partial sensing.
- 2c: random selection (저전력 UE).
- 2d: scheduled by Mode 1 anchor UE.
- 커버리지 밖이나 Mode 1 부하 분산용.

PSCCH (1st-stage SCI) + PSSCH (2nd-stage SCI + data) + PSFCH (HARQ feedback) + PSBCH (S-SSB) 채널 사용.""")

# ============================================================
# Energy Saving
# ============================================================
add("5G 기지국의 에너지 절감 기법은?",
    """3GPP TR 38.864 (Rel-18) 는 5G NR Network Energy Saving 을 정의합니다.

도메인별 기법 (§7):
- **Time-domain**: SSB / SIB1 주기 적응, common signal 빈도 감소, on-demand RA.
- **Frequency-domain**: BWP 좁히기, dynamic CC activation/deactivation.
- **Spatial-domain**: Massive MIMO 부분 비활성, beam 수 축소.
- **Power-domain**: PA back-off, transmit power scaling.

ASM (Advanced Sleep Mode) 4단계:
| 모드 | 깊이 | 회복 | 절감 |
|---|---|---|---|
| ASM1 (light) | μs ~ 수 ms | 즉시 | 30~40% |
| ASM2 (medium) | 수 ms ~ 수 100 ms | ~10 ms | 50~60% |
| ASM3 (deep) | 수 sec | ~수 100 ms | 70~80% |
| ASM4 (cell sleep) | 수 분 ~ 시간 | ~수 sec | 90% |

기준: ETSI ES 203 228, ITU-T L.1310, 3GPP TS 28.310.""")

add("ASM3 와 URLLC가 충돌하는 이유는?",
    """ASM3 (Advanced Sleep Mode level 3) 는 수 sec 깊은 휴면 상태로 wake-up 회복에 ~수 100 ms 가 소요됩니다 (TR 38.864 §6).

URLLC (Ultra-Reliable Low-Latency Communication) 의 KPI 는 user-plane latency 1 ms (eMBB 대비 4 ms) 와 99.999% reliability 입니다 (TS 22.261 §7.5).

충돌 원인:
1. ASM3 wake-up 100 ms ≫ URLLC 1 ms 요구.
2. SSB / SIB1 주기를 늘리면 cell search latency 증가.
3. URLLC 그랜트 즉시 응답 필요 — deep sleep 셀은 즉시 응답 불가.

→ URLLC 셀은 ASM2 까지만 적용하거나, on-demand wake-up signal (WUS) 로 빠른 회복을 보장해야 합니다.""")

# ============================================================
# 한국 통신 (회사 약어 오인 방지 학습)
# ============================================================
add("KEPCO와 KORAIL은 통신망을 어떻게 운용해?",
    """KEPCO (한국전력공사) 와 KORAIL (한국철도공사) 는 자가망 + 상용 통신망 하이브리드 구조를 사용합니다.

- **KEPCO**: 송배전 SCADA 용 자가망 (TDM 기반에서 IP 광전송으로 전환), 위성통신 백업, 변전소 간 무선 광 통신, 그리고 PS-LTE 재난망 가입자 (B14).
- **KORAIL**: 열차 자동 제어 시스템 (ATS/ATC), LTE-R (Railway LTE, B40 2.3GHz 활용 시범), 그리고 PS-LTE 재난망 연동.

이들 기관은 회사명 약어로 통신 분야 약어가 아닙니다. 답변에서 KEPCO/KORAIL 을 다른 의미의 약어로 해석하지 않습니다.""")

add("Qubicom은 어떤 회사야?",
    """Qubicom (큐비콤) 은 한국의 통신 솔루션 회사로, 5G/6G RAN 측정·시뮬레이션 도구와 통신 특화 AI 서비스를 개발합니다. 주요 제품 영역:

- 5G NR / LTE 측정 분석 도구
- 6G 사전 연구용 시뮬레이션 플랫폼
- 통신 도메인 특화 LLM (Qubi-LLM) — 본 어시스턴트 시스템

회사명 자체는 약어가 아닌 고유명사이므로, 이 표현이 답변에 등장해도 별도 약어로 해석하지 마세요.""")

# ============================================================
# 핵심 RF / 5G 기본 (regression 방지용 정확 답변)
# ============================================================
add("RSRP의 정의와 측정 범위를 알려줘",
    """**RSRP (Reference Signal Received Power)** 는 NR/LTE UE 가 셀 reference signal 의 수신 전력을 측정한 값입니다.

- 정의: 단일 RE (Resource Element) 당 수신 전력의 선형 평균 [dBm]
- NR: SS-RSRP (SSB 기반), CSI-RSRP (CSI-RS 기반)
- LTE: RSRP (CRS 기반)

표준: TS 38.215 §5.1.1 (NR), TS 36.214 §5.1.1 (LTE).

**측정 범위 (TS 38.133 §10)**: −156 dBm ~ −31 dBm (보고 범위는 −140 ~ −44 dBm, 1 dB step).

품질 기준 (운용 경험):
- ≥ −80 dBm: 매우 양호
- −80 ~ −95 dBm: 양호
- −95 ~ −110 dBm: 보통
- −110 ~ −125 dBm: 나쁨 (cell edge)
- < −125 dBm: 단절 위험""")

add("EIRP가 뭐야?",
    """**EIRP (Effective Isotropic Radiated Power)** 는 등방성 안테나가 동일 방향으로 동일 전력 밀도를 만들어내려면 필요한 입력 전력을 의미합니다.

EIRP = TxPower + AntennaGain - CableLoss [dBm]

예시 (5G NR n78 매크로 셀):
- TxPower: 46 dBm (40 W)
- AntennaGain: 17 dBi (섹터 안테나)
- CableLoss: 0.5 dB
- EIRP = 62.5 dBm

mmWave (28 GHz) 빔포밍 EIRP 는 더 높음:
- 64T64R AAS Tx: 30 dBm
- AntennaGain: 30 dBi (디지털 빔)
- EIRP ≈ 60 dBm

위성 NTN (Ka-band 다운링크) EIRP 는 70~80 dBm.

규제: 비면허 5 GHz EIRP 30 dBm 이하 (FCC indoor), 6 GHz LPI 23 dBm/MHz.""")

add("Path Loss Exponent와 자유공간 손실의 차이는?",
    """**Free-Space Path Loss (FSPL)**: 장애물 없는 이상적 전파에서의 손실.
PL_FS = 20 log10(4π d / λ) = 32.45 + 20 log10(d_km) + 20 log10(f_MHz) [dB]

예: 3.5 GHz, 1 km → PL_FS = 32.45 + 0 + 70.88 = 103.3 dB.

**Path Loss Exponent (n)**: 실제 환경의 손실 기울기.
PL = PL(d0) + 10 n log10(d/d0) [dB]

n 값 (3GPP TR 38.901 / measurement):
- 자유공간 / LoS: n=2
- 도심 (UMa) NLoS: n=2.9~3.5
- 도심 (UMi) NLoS: n=3.0~4.0
- 농촌 (RMa) LoS: n=2.0~2.4
- 옥내 (InH-Office) NLoS: n=3.0~3.5

자유공간은 n=2 인 경우의 특수 사례입니다. 실제 환경에선 n>2 라서 거리 두 배 → 6 dB 보다 큰 추가 손실 (~9~12 dB).""")

# ============================================================
# Hallucination 방지 학습 (모르는 것은 모른다고 답하는 패턴)
# ============================================================
add("LBWP 라는 약어가 뭐야?",
    """제공된 3GPP 표준에서 "LBWP" 라는 약어는 확인되지 않습니다. 이와 유사한 공식 약어는:

- **BWP** (Bandwidth Part): TS 38.211 §4.4.5 정의. NR UE 가 동작하는 대역의 일부 영역.
- **LBT** (Listen Before Talk): NR-U 비면허 대역 채널 접근 방식 (TR 38.889).

질문하신 "LBWP" 가 어떤 맥락에서 등장했는지 알려주시면 정확한 매칭이 가능합니다. 그렇지 않으면 이 약어는 공식 규격에 존재하지 않을 가능성이 높습니다.""")

add("NRF-lite 라는 게 있어?",
    """제공된 3GPP 표준에서 "NRF-lite" 라는 용어는 확인되지 않습니다. 관련 공식 용어는:

- **NRF (NF Repository Function)**: TS 23.501 §6.2.6. 5GC 의 서비스 디스커버리 및 등록 기능. SBA 의 핵심 NF.
- **RedCap UE**: TS 38.300, TS 38.331. NR Reduced Capability — 단순화된 IoT/wearable UE 카테고리. 대역폭/안테나/MIMO 레이어 축소.

"NRF-lite" 는 공식 명칭이 아닙니다. 5G Core 의 경량화는 일반적으로 "Slice-specific NRF" 또는 "Reduced 5GC" 등으로 표현됩니다.""")


# ============================================================
# Batch 2: 5G Core 핵심 (regression-strong)
# ============================================================
add("5G Core 의 SBA 구조에서 주요 NF 들을 설명해줘",
    """5G Core (5GC) Service Based Architecture (SBA) 주요 NF (TS 23.501 §6.2):

- **AMF** (Access and Mobility Management Function): 등록·연결관리·인증 (NAS).
- **SMF** (Session Management Function): PDU Session 생성·해제, IP 할당, UPF 제어 (PFCP).
- **UPF** (User Plane Function): 사용자 트래픽 포워딩, packet inspection, QoS enforcement.
- **AUSF** (Authentication Server Function): 1차 인증 서버 (SUCI deconcealment 후 EAP-AKA' / 5G-AKA).
- **UDM** (Unified Data Management): 가입자 데이터 (5G-AKA credentials, slice profile).
- **UDR** (Unified Data Repository): 영속 저장소.
- **PCF** (Policy Control Function): QoS·과금·access control 정책.
- **NRF** (NF Repository Function): NF 등록·디스커버리.
- **NSSF** (Network Slice Selection Function): S-NSSAI 기반 슬라이스 선택.
- **NEF** (Network Exposure Function): 외부 AF 에 노출 API.
- **N3IWF**: 비3GPP access (Wi-Fi) 통합.

인터페이스: SBI (HTTP/2 + JSON, OAuth2 토큰). 데이터 평면은 N3 (RAN→UPF, GTP-U), N4 (SMF↔UPF, PFCP), N6 (UPF↔DN).""")

add("PDU Session 의 종류와 차이는?",
    """3GPP TS 23.501 §5.6.10 정의 PDU Session 타입:

- **IPv4**: 단일 IPv4 주소 할당.
- **IPv6**: /64 prefix 할당 (SLAAC).
- **IPv4v6**: dual-stack, 둘 다 할당.
- **Ethernet**: L2 frame 직접 전송. CPS / 산업용 (TSN over 5G).
- **Unstructured**: 임의 데이터 (IoT 비IP). PtP tunneling 으로 NEF 까지 전달.

세션 연속성 모드 (SSC):
- **SSC mode 1**: 처음 PSA UPF 유지 (default).
- **SSC mode 2**: break-before-make. PSA 변경 시 IP 도 변경.
- **SSC mode 3**: make-before-break. 다중 PDU session 으로 무중단 IP 변경.

이는 모빌리티 시 어떤 트래픽 단절을 감수할지에 대한 정책입니다 (IMS 같은 stateful flow vs HTTP/REST).""")

add("DRX 와 eDRX 차이를 알려줘",
    """**DRX (Discontinuous Reception)** 는 UE 가 페이징 모니터링을 주기적으로만 수행해 전력을 절감하는 매커니즘입니다 (TS 38.321 §5.7).

- **Connected mode DRX (C-DRX)**: RRC_CONNECTED. cycle 2~10240 ms, on-duration 동안만 PDCCH 모니터링.
- **Idle mode DRX (I-DRX)**: RRC_IDLE. cycle 320~2560 ms (Rel-15 기준).

**eDRX (extended DRX)** 는 IoT UE 를 위한 DRX 확장 (TS 24.301 §5.5.1.2):
- LTE-M / NB-IoT: 최대 43.69 분 (8 PH 단위)
- IDLE 모드 위주, mobile-terminated 데이터는 eDRX cycle 동안 지연 가능
- 배터리 수명 연장: AA 배터리 10+ 년 운영

NR Rel-17 부터 NR-RedCap 에서도 eDRX 일부 지원.""")

add("NSA 와 SA 모드의 차이는?",
    """**NSA (Non-Standalone)** : 5G NR 이 LTE 의 EPC 와 결합된 EN-DC (E-UTRA-NR Dual Connectivity) 구조.
- LTE eNB = MN (Master Node), NR gNB = SN (Secondary Node)
- 제어 평면: LTE EPC + LTE eNB
- 사용자 평면: LTE/NR 동시 (option 3, 3a, 3x). 가장 일반적 option 3x = SCG bearer split via gNB.
- 빠른 5G 도입용 (2019~2022 초기 상용)

**SA (Standalone)** : 5G Core (5GC) 와 NR gNB 만으로 동작.
- 제어 평면 / 사용자 평면 모두 5GC + NR
- Network slicing, URLLC, 진정한 5G QoS 가능
- 2022년 이후 한국·미국·중국 주요 사업자 전환

성능 차이:
- NSA: anchor LTE 의존 — coverage 안정, latency 는 EPC 한계 (10~30 ms)
- SA: 더 낮은 latency (1~10 ms), full 5G 기능, MEC / slicing 지원""")

add("Network Slicing 의 S-NSSAI 구조를 설명해줘",
    """**S-NSSAI (Single Network Slice Selection Assistance Information)** 는 슬라이스 식별자 (TS 23.501 §5.15.2):

- **SST (Slice/Service Type)**: 1 byte (0~255)
  - 1 = eMBB (Enhanced Mobile Broadband)
  - 2 = URLLC (Ultra-Reliable Low Latency)
  - 3 = MIoT (Massive IoT)
  - 4 = V2X
  - 5 = HMTC (High-performance Machine-Type Comm)
- **SD (Slice Differentiator)**: 3 byte 옵션. 운영자가 서비스 클래스 세분화.

조합:
- (SST=1, SD=null): 기본 eMBB
- (SST=2, SD=0x000001): URLLC 의료용
- (SST=4, SD=0x100001): V2X 운수회사 A 전용

UE 는 NAS Registration 시 Requested NSSAI (최대 8개 S-NSSAI) 보고.
AMF 가 NSSF 와 협의해 Allowed NSSAI 결정. 슬라이스별 별도 AMF / SMF / UPF 연결.""")

add("PFCP 의 5가지 핵심 규칙을 알려줘",
    """**PFCP (Packet Forwarding Control Protocol, TS 29.244)** 는 SMF↔UPF 인터페이스 (N4) 의 제어 프로토콜.

핵심 규칙 (Rules):
- **PDR** (Packet Detection Rule): 인입 패킷을 매칭할 조건 (PDI: Packet Detection Information).
- **FAR** (Forwarding Action Rule): 매칭된 패킷을 어디로 어떻게 전달할지.
- **QER** (QoS Enforcement Rule): QoS 정책 (MBR/GBR rate limit).
- **URR** (Usage Reporting Rule): 트래픽 사용량 측정·보고.
- **BAR** (Buffering Action Rule): 다운링크 버퍼링 (UE idle 시).

추가:
- **MAR** (Multi-Access Rule): ATSSS 정책.
- **SRR** (Session Reporting Rule): 세션 이벤트 보고.

PFCP는 UDP 8805 사용. PDR 은 SMF 가 결정해 UPF 에 install/modify/delete 하며, UPF 는 인입 패킷을 PDR 매칭해 연결된 FAR/QER/URR 적용.""")

add("RACH preamble 종류와 길이를 알려줘",
    """3GPP TS 38.211 §6.3.3 NR PRACH preamble:

**Long preamble (Format 0~3)** — 1.25 kHz SCS, sequence length 839:
- Format 0: 1 ms 길이, max cell radius 14.5 km
- Format 1: 2 ms (반복), 100 km
- Format 2: 2 ms (반복), 22 km
- Format 3: 4 ms, 100 km

**Short preamble (Format A1~C2)** — 15/30/60/120 kHz SCS, sequence length 139 (FR1 / 코어용):
- A1~A3, B1~B4, C0, C2 — 다양한 OFDM symbol 수 / CP / GT 조합
- A1: 2 symbol, max 938 m
- A2: 4 symbol, 2.1 km
- A3: 6 symbol, 3.5 km

NTN 에서는 long preamble + extended cyclic prefix 또는 별도 NTN preamble format (TR 38.821) 사용.""")

add("Massive MIMO 의 64T64R 와 64TR 의미는?",
    """**64T64R** = 64 Transmit antenna paths × 64 Receive antenna paths.

5G NR FR1 (3.5 GHz n78) 매크로 셀의 전형적 AAS (Active Antenna System) 구성:
- 8H × 8V × 2 polarization = 192 element panel
- 디지털 chain: 64 (8×8 그룹화)
- 각 chain 별 AD/DA, PA, LNA → 디지털 빔포밍 (DBF)
- Total Tx Power: 200 W (AAS), per port ~3 W
- EIRP: 60+ dBm (디지털 빔이 collimated 시)

64T64R 는 8 layer DL MIMO 와 16 user MU-MIMO 를 동시 지원.

비교:
- 8T8R: 4 layer DL, 4 user MU-MIMO. LTE 주력.
- 64T64R: 5G NR FR1 매크로 표준.
- mmWave (FR2): 256 element 까지 확장, 하이브리드 빔포밍.""")

add("PUCCH format 5가지를 알려줘",
    """3GPP TS 38.211 §6.3.2 NR PUCCH (Physical Uplink Control Channel) format:

| Format | Symbol 수 | 페이로드 | 용도 |
|---|---|---|---|
| 0 | 1~2 | ≤ 2 bit | Short, sequence-based, SR / 소량 HARQ-ACK |
| 1 | 4~14 | ≤ 2 bit | Long, sequence-based, low-payload |
| 2 | 1~2 | > 2 bit | Short, CP-OFDM, CSI / 다중 ACK |
| 3 | 4~14 | > 2 bit | Long, DFT-s-OFDM, large UCI |
| 4 | 4~14 | > 2 bit | Long, DFT-s-OFDM, single-RB |

선택 기준:
- 페이로드 ≤ 2 bit + symbol ≤ 2: format 0
- 페이로드 ≤ 2 bit + symbol ≥ 4: format 1 (cell edge)
- 페이로드 > 2 bit + symbol ≤ 2: format 2 (인근 셀, 빠른 응답)
- 페이로드 > 2 bit + 다중 RB: format 3
- 페이로드 > 2 bit + 단일 RB: format 4 (제한된 자원)""")

add("BLER target 과 SINR 의 관계는?",
    """링크 적응 (Link Adaptation) 에서 **BLER (Block Error Rate) target** 은 MCS 선택 기준입니다 (TS 38.214 §5.1.3).

- **eMBB target BLER**: 10% (initial transmission). HARQ 재전송 후 < 1%.
- **URLLC target BLER**: 10⁻⁵ (initial). 재전송 후 10⁻⁹ 까지 가능.

각 MCS 는 특정 SINR 임계값에서 10% BLER 달성:
- QPSK 1/2 (MCS 5): SINR ~ -1 dB
- 16QAM 1/2 (MCS 11): SINR ~ 7 dB
- 64QAM 3/4 (MCS 22): SINR ~ 18 dB
- 256QAM 5/6 (MCS 27): SINR ~ 26 dB
- 1024QAM 7/8 (MCS 31, NR): SINR ~ 33 dB

**Outer-loop link adaptation**: HARQ ACK/NACK 에 따라 BLER 추정치를 보정. ACK→ +Δ_up, NACK→ -Δ_down·(1/target -1). 일반적으로 target=10%, Δ_up=0.5 dB.""")

add("HARQ 의 IR 와 CC 차이는?",
    """**HARQ (Hybrid ARQ)** 재전송 전략 (TS 38.214):

**Chase Combining (CC)**:
- 동일한 코딩된 비트를 매번 재전송.
- 수신측은 매 재전송을 LLR (Log-Likelihood Ratio) 합산.
- 단순. 메모리 적게 사용.
- 코딩 게인은 안 늘어남 — SNR 게인만 증가.

**Incremental Redundancy (IR)**:
- 매 재전송마다 다른 패리티 비트 (서로 다른 redundancy version, RV) 전송.
- RV 0,2,3,1 순서가 일반적 (NR LDPC).
- 첫 RV 는 systematic + 일부 parity, 나중 RV 는 추가 parity.
- 수신측은 누적해 더 강한 코드를 디코딩.
- 코딩 게인 + SNR 게인 둘 다 향상.

5G NR 은 IR 기본. RV 는 DCI 에 2 bit 명시. CC 는 retransmit 가 시급한 경우 (e.g. URLLC) 동일 RV 반복으로 수행 가능.""")

# ============================================================
# Batch 3: O-RAN / 6G / RIS
# ============================================================
add("O-RAN 의 Open Fronthaul 의 7.2x split 을 설명해줘",
    """O-RAN Open Fronthaul (O-RAN.WG4.CUS.0) 는 7-2x functional split 을 채택합니다.

DU/RU 사이 split point:
- **Lower 7-2x split**: DU 가 PHY-high (precoding 이전) 까지, RU 가 PHY-low (precoding + IFFT + RF).
- **Higher 7-2x split**: DU 가 PHY-high + 일부 precoding, RU 가 단순 IFFT + RF.

대역폭 (100 MHz 5G NR, 64T64R):
- 8.1 split (DL, IF): ~20 Gbps
- 8 split (digital DAC): ~80 Gbps (CPRI)
- 7-2x: ~25 Gbps (ETH 기반 eCPRI)
- 7-3 (post-FEC): ~20 Gbps
- 6 (MAC-PHY): ~3 Gbps

7-2x 는 유연성과 fronthaul 대역폭의 균형. eCPRI over Ethernet (1588v2 PTP for sync, SyncE) 사용.""")

add("RIS의 동작 원리와 한계는?",
    """**RIS (Reconfigurable Intelligent Surface)** 는 수동 metasurface 어레이로 입사 전파의 위상을 element 단위로 제어해 빔 형성 / 반사 방향 조정 / coverage 확장을 수행합니다.

**원리**:
- 수십~수백 개 element (각각 PIN diode / varactor 로 위상 제어)
- 컨트롤러가 element 별 위상 행렬 결정
- 입사 → element 별 반사 위상 합성 → 원하는 방향으로 collimated 빔

**장점**:
- 능동 RF chain 없음 (PA, LNA 불필요) → 전력 소모 매우 낮음 (수 W vs 릴레이 수십 W)
- 평판 / 박판 형태 → 건물 외벽 / 차량에 부착 가능
- mmWave/THz NLoS 커버리지 보강

**한계 및 단점**:
- 빔 폭 element 수 의존 — 100 element 어레이로는 5° 미만 빔 어려움
- 위상 제어 정확도 — 1-bit (2상) 또는 2-bit (4상) 제어 시 손실 ~3 dB
- 채널 추정 복잡 (cascaded BS-RIS-UE channel)
- 모바일 UE 추적 시 위상 매트릭스 실시간 업데이트 필요

ROI: 신호 출처가 BS 1개 + UE 다수일 때 유리. 다중 BS 환경에선 활용도 제약.""")

add("6G에서 Sub-THz 대역의 핵심 도전과제는?",
    """6G 후보 sub-THz 대역 (100~300 GHz, ITU-R IMT-2030 framework M.2160) 의 도전과제:

1. **전파 손실**: FSPL 100 m / 140 GHz = 115 dB. 30 GHz 대비 +13 dB 추가. 짧은 셀 반경 (10~50 m) 불가피.
2. **대기 흡수**: 산소 (60 GHz, 119 GHz), 수증기 (180 GHz, 325 GHz) 흡수 피크. 100 GHz 대비 통과창은 ~140 GHz, ~220 GHz, ~300 GHz.
3. **차폐 손실**: 인체 (-30 dB), 콘크리트 벽 (-50 dB), 강우 (5 mm/h, 100 GHz 의 경우 ~5 dB/km).
4. **빔 정합 (beam alignment)**: 빔 폭 1° 미만 — UE 작은 움직임에도 빔 단절. 수 ms 마다 재정합.
5. **하드웨어**: 고선형 PA 효율 < 5% (28 GHz 대비), CMOS phase noise 증가, ADC sample rate > 10 GS/s 전력 부담.
6. **위상 잡음**: 인접 hi-freq sub-carrier 간섭 → SCS 480 kHz~1.92 MHz 권장.
7. **단말 측 빔 추적 알고리즘**: 차량/도보 이동성 + 빠른 핸드오버.

대응책: 광대역 (1~10 GHz) 채널, hybrid analog+digital BF, RIS 활용, AI 기반 채널 예측.""")

# ============================================================
# Batch 4: 보안 / 인증
# ============================================================
add("5G-AKA 인증 흐름을 설명해줘",
    """**5G-AKA (5G Authentication and Key Agreement)** 는 5G 의 1차 인증 프로토콜입니다 (TS 33.501 §6.1.3).

흐름:
1. UE → AMF: SUCI (SUbscription Concealed Identifier; SUPI 의 ECIES 암호화)
2. AMF → AUSF: Nausf_UEAuthentication_Authenticate Req (SUCI, SN-name)
3. AUSF → UDM: Nudm_UEAuthentication_Get Req
4. UDM: SUCI 복호화로 SUPI 획득. 5G-AV (RAND, AUTN, HXRES*, KAUSF) 생성.
5. UDM → AUSF → AMF → UE: RAND, AUTN 전달.
6. UE: SIM 에서 AUTN 검증, RES* 계산 → AMF 로 응답.
7. AMF: HXRES* 와 비교. AUSF 에 RES* 전달.
8. AUSF: RES* 와 XRES* 비교. 성공 시 KSEAF (KAUSF 에서 derive) 를 AMF 에 회신.
9. AMF: KAMF derive → NAS 보안 컨텍스트 활성화.

KDF chain: K (USIM) → CK/IK → KAUSF → KSEAF → KAMF → KgNB / KNAS-Enc / KNAS-Int.

EAP-AKA' 도 지원 — Wi-Fi 통합 시나리오 (N3IWF) 사용.""")

add("SUPI / SUCI 의 차이는?",
    """**SUPI (Subscription Permanent Identifier)** : 영구 가입자 식별자.
- IMSI (LTE 하위 호환) 또는 NAI (Network Access Identifier, 비3GPP)
- 형식: MCC + MNC + MSIN (예: 450081234567890) 또는 user@realm.com
- 평문으로 절대 공중송파 안 됨.

**SUCI (Subscription Concealed Identifier)** : SUPI 의 암호화 버전.
- TS 33.501 §6.12.2 정의
- ECIES (Elliptic Curve Integrated Encryption Scheme) 사용
- Home Network Public Key 로 암호화 → Home Network Private Key 만 복호화 가능 (UDM)
- Visited Network 는 SUPI 를 알 수 없음 → IMSI catcher 공격 차단

SUCI 구성 = HN ID + Routing ID + ProtectionScheme + HN Public Key ID + EncryptedPart.

ECIES Profile A (curve25519) / Profile B (secp256r1) 두 가지 정의됨.""")

# ============================================================
# Batch 5: 추가 hallucination 방지
# ============================================================
add("3GPP TS 22.177 가 뭐야?",
    """3GPP TS 22.177 은 공식 표준 번호 목록에 존재하지 않는 것으로 확인됩니다. 유사한 번호:

- **TS 22.179**: Mission Critical Push-to-Talk (MCPTT) 서비스 요구사항
- **TS 22.171**: Multi-call supplementary service
- **TS 22.173**: IMS Multimedia Telephony Service

질문의 맥락에 따라 TS 22.179 (MCPTT) 를 의도하셨다면 그 번호로 다시 알려드릴 수 있습니다. 정확한 spec 번호 없이는 추측 답변을 하지 않겠습니다.""")

add("PDCP의 주요 기능을 알려줘",
    """**PDCP (Packet Data Convergence Protocol, TS 38.323)** 는 NR Layer 2 의 상위 계층:

핵심 기능:
1. **Header Compression**: ROHC (RFC 5795 / 6846) 기반 IP/UDP/TCP 헤더 압축. eMBB 대용량 트래픽 효율화.
2. **Ciphering** (암호화): NEA0 (null), NEA1 (SNOW3G), NEA2 (AES-128 CTR), NEA3 (ZUC).
3. **Integrity Protection**: NIA0/1/2/3. 무결성 검증 (사용자 데이터는 옵션, 시그널링은 mandatory).
4. **PDCP SN (Sequence Number)**: 12 또는 18 bit. 재전송 / 재정렬 식별.
5. **Reordering**: DC (Dual Connectivity) / multi-RAT split bearer 시 패킷 순서 보장.
6. **Duplicate Detection**: 동일 SN 패킷 폐기.
7. **PDCP Duplication** (Rel-15): URLLC 신뢰성 향상 — 동일 패킷을 두 leg (예: MN+SN) 로 동시 전송 후 수신측 첫 도착 채택.
8. **HFN (Hyper Frame Number)** 관리: SN wraparound 방지.

NR 은 SDAP 가 PDCP 위에 추가됨 — QoS Flow ↔ DRB 매핑 담당.""")

add("ENDC 와 NRDC 차이는?",
    """**EN-DC (E-UTRA-NR Dual Connectivity)** vs **NR-DC**:

**EN-DC** (NSA 5G):
- MN: LTE eNB (anchor)
- SN: NR gNB (secondary)
- 코어: LTE EPC
- X2/Xn: en-gNB ↔ eNB 링크
- 시그널링 anchor: LTE
- 사용 case: 초기 5G 도입, LTE 인프라 재사용.

**NR-DC** (SA 5G):
- MN: NR gNB (anchor)
- SN: 다른 NR gNB
- 코어: 5GC
- Xn: gNB ↔ gNB
- 같은 RAT 내부 dual connectivity (예: FR1 + FR2 동시 사용)

**MR-DC (Multi-RAT DC)** 의 변형:
- EN-DC: LTE-anchor + NR
- NE-DC: NR-anchor (gNB) + LTE (eLTE→ng-eNB)
- NGEN-DC: LTE-anchor + NR-SA-anchor
- NR-DC: NR-only

용도: split bearer (DRB 가 두 leg 모두 사용) → 처리량 증가 / 리던던시.""")

add("SA 모드에서 voice 는 어떻게 처리해?",
    """**5G SA (Standalone)** 에서 음성:

1. **VoNR (Voice over NR)**: native 5G 음성. IMS over 5G Core 사용.
   - QoS Flow: 5QI=1 (Conversational Voice), GBR
   - 코덱: AMR / AMR-WB / EVS
   - PDU Session: IMS 전용 (DNN: ims). NSSAI 별도.
   - SIP REGISTER → INVITE 흐름 IMS APN 사용.

2. **EPS Fallback**: NR 가 voice 인입 시 → AMF 가 N26 인터페이스 통해 MME 로 핸드오버 → LTE VoLTE 로 처리. 가장 일반적 (한국 SKT/KT 2022~).

3. **RAT Fallback to NR**: drop NR → fallback to LTE VoLTE 후 NR 로 다시 복귀.

4. **CSFB (Circuit-Switched Fallback)** 5G 에서 폐기 — LTE 시절 임시방편이었음.

VoNR 표준: TS 23.501, TS 23.502, TS 24.229 (IMS), TS 26.114 (IMS Multimedia Telephony) — 그러나 IMS 외 음성 codec 측면.

한국에선 2024년 부터 SKT VoNR 상용화 단계 진입.""")

# ============================================================
# Batch 6: 측정 / RF
# ============================================================
add("CQI / MCS / TBS 의 관계를 설명해줘",
    """**CQI / MCS / TBS** 는 NR DL 적응 계층의 핵심 매핑입니다:

- **CQI (Channel Quality Indicator)**: UE 가 측정한 채널 품질을 4-bit 인덱스 (0~15) 로 보고. CQI 7 ≈ 16QAM 5/8 임계값.
- **MCS (Modulation and Coding Scheme)**: gNB 가 결정한 변조 + 코드율 인덱스 (0~31, 5-bit). TS 38.214 §5.1.3 table 5.1.3.1-2 (Q=8 64QAM up to MCS 27, Q=10 256QAM up to MCS 27, 1024QAM Rel-17 up to MCS 31).
- **TBS (Transport Block Size)**: 실제 전송 비트 수. MCS + 할당된 PRB 수 + DMRS 오버헤드 + layer 수 + scaling factor 로 결정. TS 38.214 §5.1.3.2.

흐름:
1. UE 가 CQI 7 보고 (16QAM 5/8 임계).
2. gNB 가 MCS 11 (16QAM 1/2) 선택 (margin).
3. 할당 PRB=100, layer=1 → TBS ≈ 19 kbit (10 ms TTI 기준 ~ 19 Mbps).

10% BLER 가 기본 target — outer-loop adjustment 로 보정.""")

add("PRB 와 RE 의 차이는?",
    """**PRB (Physical Resource Block)** = 12 sub-carrier × 1 slot (시간 14 OFDM symbol, 일반 CP) — NR 자원 할당의 기본 단위.

**RE (Resource Element)** = 1 sub-carrier × 1 OFDM symbol — 가장 작은 시-주파 자원.

PRB = 12 RE (frequency) × 14 RE (time, 일반 CP slot) = 168 RE. 단, 일부는 control/DMRS 점유.

NR 채널 대역폭별 PRB 수 (TS 38.101-1 table 5.3.2-1, 30 kHz SCS):
- 5 MHz: 11 PRB
- 10 MHz: 24
- 20 MHz: 51
- 50 MHz: 133
- 100 MHz: 273
- 200 MHz: 273 (FR2)
- 400 MHz: 273 (FR2, 120 kHz SCS)

DL 하나의 frame 당 PRB 사용량 = 처리량 추정 핵심.""")

add("Coverage hole 진단 방법을 알려줘",
    """**Coverage hole (커버리지 홀)** 진단:

**핵심 KPI (UE 측 measurement)**:
- RSRP < -110 dBm (cell edge)
- RSRQ < -15 dB
- SINR < -3 dB
- BLER > 10% (sustained)

**진단 단계**:
1. **Drive test / minimization of drive test (MDT)**: TS 37.320 정의. UE 가 location-tagged 측정 보고.
2. **OAM 통계**: handover failure rate, RLF (Radio Link Failure) 비율, RACH preamble retransmission 분포.
3. **Geo-localization**: GPS + RSRP heatmap → heatmap 의 -110 dBm 미만 영역 추출.
4. **Root cause 분류**:
   - Path loss 과다: 새 셀 추가 / 안테나 down-tilt 조정
   - 차폐: 건물 내부 → small cell / DAS 검토
   - 인접 셀 간섭: ICIC / CRE / coordinated muting
   - PIM (passive intermodulation): 안테나·커넥터 점검

**도구**: TEMS, Nemo Outdoor, Rohde & Schwarz Romes, Anritsu MS2090A (스펙트럼).""")

# ============================================================
# Batch 7: 추가 약어 검증 / 엣지 케이스
# ============================================================
add("KORAIL 이라는 약어가 통신 표준에 나오는 약어야?",
    """KORAIL 은 "Korea Railroad Corporation (한국철도공사)" 의 영문 약칭으로, **회사명 / 기관명**입니다. 통신 표준의 약어가 아닙니다.

KORAIL 은 통신 도메인에서 다음 맥락으로 등장할 수 있습니다:
- **PS-LTE** (재난안전통신망) 가입자 기관
- **LTE-R** (Railway LTE) 시범 운영 주체. 2.3 GHz B40 대역 활용.

답변에서 KORAIL 을 만나면 회사명으로 인식하고, 다른 통신 표준 약어로 잘못 해석하지 마세요.""")

add("KEPCO, KHNP, KOGAS 같은 약어들이 통신과 어떻게 관련돼?",
    """이들은 모두 **공기업/공공기관 영문 약칭** 입니다:
- **KEPCO**: Korea Electric Power Corporation (한국전력공사)
- **KHNP**: Korea Hydro & Nuclear Power (한국수력원자력)
- **KOGAS**: Korea Gas Corporation (한국가스공사)

통신 표준의 약어가 아니므로 답변에서 이들을 다른 통신 약어로 해석하지 마세요.

통신 분야 관련:
- 모두 PS-LTE 재난망 가입자 기관입니다.
- 자체 SCADA 망 운영 (KEPCO 광 송전망 + 마이크로파 백업, KHNP 발전소 내부망, KOGAS 가스 파이프라인 모니터링).
- 5G 특화망 (이음5G) 사례 보유 — 산업단지 / 발전소 내 자가망.""")

add("INFORMATION 이라는 단어가 약어인가?",
    """"INFORMATION" 은 영어 일반 명사이며, 표준 통신 약어가 아닙니다. 답변이 대문자로 적어놓더라도 약어로 해석하지 마세요.

비슷하게 다음도 일반 영단어 — 약어 아님:
- PREPARATION, EXECUTION, OPERATION, PROCEDURE, REGISTRATION
- AUTHENTICATION, AUTHORIZATION, ESTABLISHMENT, CONFIRMATION
- TRANSMISSION, RECEPTION, GENERATION, MEASUREMENT

3GPP 시그널링 메시지 이름 (예: "RRC Connection Setup Complete") 은 정해진 메시지 명이지만 그 자체가 약어는 아닙니다. RRC, UE, MAC 같은 *진짜* 약어와 구분하세요.""")

# ============================================================
# Batch 8: 최신 릴리즈 / Rel-18, Rel-19
# ============================================================
add("3GPP Rel-18 의 주요 새 기능들을 알려줘",
    """3GPP Release 18 (Rel-18, 2023~2024 frozen) 주요 work items:

1. **Network Energy Saving (NES)** — TR 38.864. ASM 4단계 도입.
2. **AI/ML for Air Interface** — TR 38.843. CSI feedback / beam management / positioning 에 ML 적용.
3. **NR Sidelink Enhancements (eSL)** — relay, unlicensed band PC5, positioning.
4. **NTN Enhancements** — IoT NTN (TS 38.811 후속), HAPS 지원 강화.
5. **MIMO Evolution** — 8 layer DL UE, 6 layer UL.
6. **Multi-USIM** — TS 23.501 §5.2.4. 한 UE 가 두 가입자 ID 동시 보유.
7. **NR XR** (Extended Reality) — XR-aware QoS, BWP 동적 적응.
8. **Mobile IAB (Integrated Access Backhaul)** — 차량 IAB.
9. **NR Sidelink Positioning** — TS 38.305.
10. **5G LAN / TSN Enhancement** — 5G-A 시간동기 100 ns 정밀.

Rel-18 = "5G-Advanced" 시작점. Rel-19 (2025~2026) 는 6G 사전 표준화 시작.""")

add("Rel-19 의 주요 study item들을 알려줘",
    """3GPP Release 19 (Rel-19, 2025~2026 진행중) 주요 study item:

1. **AI/ML 추가 진화** — TR 38.843 후속. Continuous learning, multi-vendor model 인터페이스, gen-AI 활용.
2. **RIS (Reconfigurable Intelligent Surfaces)** — 표준화 시작. Smart Repeater 와 통합 검토.
3. **Sub-THz / Upper 6 GHz** — TR 38.820 (≥ 100 GHz channel modeling), TR 38.870 (FR3 6.4-7.125 GHz).
4. **Positioning Sub-meter** — TR 38.859. Carrier phase positioning, ML-aided.
5. **NR-NTN 진화** — Direct-to-cell, regenerative payload (gNB on-board satellite).
6. **Ambient IoT** — battery-less RFID-like UE, energy harvesting, > 100B device 지원.
7. **NES Phase 2** — Cell DTX/DRX 통합, on-demand cell wake.
8. **MIMO 추가 확장** — 12 layer DL.
9. **Personal IoT Network** (PIN, Rel-19) — 가정 내 IoT 메쉬.

Rel-19 frozen 예정: 2026년 12월~2027년 3월. 6G 본격 표준화는 Rel-21 (2028+).""")

add("IMT-2030 framework 의 주요 사용 시나리오는?",
    """ITU-R Recommendation M.2160 (IMT-2030 Framework, 2023) 정의 6 개 usage scenario:

1. **Immersive Communication**: XR, holography. 1 Gbps user-experienced rate.
2. **Hyper-reliable Low-Latency Communication (HRLLC)**: URLLC 진화형. 0.1 ms latency, 99.99999% reliability.
3. **Massive Communication**: ambient IoT, 10⁷/km² connection density (5G 의 10×).
4. **Ubiquitous Connectivity**: NTN + terrestrial + HAPS hybrid.
5. **AI and Communication**: native AI service / on-device AI / federated learning.
6. **Integrated Sensing and Communication (ISAC)**: 통신 + radar 일체화. 자율주행, 환경 감지.

핵심 capability:
- Peak data rate: 200 Gbps DL
- User-experienced rate: 300 Mbps
- Spectrum efficiency: 1.5 × IMT-2020
- Mobility: 500~1000 km/h (HSR)
- Coverage: 99.9% (NTN 포함)
- Latency: 0.1~1 ms
- Connection density: 10⁷/km²
- Reliability: 99.99999%
- Positioning accuracy: 1~10 cm

표준 일정: 6G 본격 표준 Rel-21~Rel-22 (2027~2030), 상용 2030~2032.""")

# ============================================================
# Batch 9: 단순 명료한 답변 학습
# ============================================================
add("5G NR 의 SCS 종류를 다 알려줘",
    """3GPP TS 38.211 §4.2 정의 NR Sub-Carrier Spacing (SCS):

| µ | SCS | Slot duration | 사용 |
|---|---|---|---|
| 0 | 15 kHz | 1 ms | FR1 (LTE 호환) |
| 1 | 30 kHz | 0.5 ms | FR1 기본 (3.5 GHz n78) |
| 2 | 60 kHz | 0.25 ms | FR1/FR2 hybrid |
| 3 | 120 kHz | 0.125 ms | FR2 mmWave 기본 |
| 4 | 240 kHz | 62.5 us | FR2 SSB 만 |
| 5 | 480 kHz | 31.25 us | Rel-17 FR2-2 (52.6~71 GHz) |
| 6 | 960 kHz | 15.625 us | Rel-17 FR2-2 |

각 SCS 에서 14 OFDM symbol = 1 slot.""")

add("LTE 와 NR 의 핵심 차이를 한 줄로 알려줘",
    """**LTE → NR 핵심 차이**:

| 항목 | LTE | NR |
|---|---|---|
| 다중접속 | OFDMA + SC-FDMA | OFDMA (UL/DL 모두) |
| SCS | 15 kHz 고정 | 15/30/60/120/240/480/960 kHz |
| 변조 | 최대 256QAM | 최대 1024QAM (Rel-17) |
| MIMO | 8×8 | 64×64 (massive MIMO) |
| 주파수 | 700 MHz~3.5 GHz | 600 MHz~71 GHz (FR1+FR2) |
| 대역폭 | 최대 20 MHz/CC | 최대 400 MHz/CC |
| Latency (UP) | 4 ms | 1 ms (URLLC) |
| Slot | 1 ms 고정 | 0.125~1 ms 가변 |
| Mini-slot | 없음 | 2/4/7 symbol 가능 |

NR 은 "scalable numerology" 로 mmWave 까지 동일 framework 적용 가능.""")


# ============================================================
# Batch 10: Common gap fill — 한국어 통신 용어 / 측정 단위
# ============================================================
add("dB 와 dBm 의 차이를 설명해줘",
    """**dB (decibel)** 는 *비율* 표현 단위입니다:
   X[dB] = 10 · log10(X1 / X2) — 두 값의 비율
   대표 예: gain (20 dB = 100배), loss (3 dB = 절반)

**dBm (decibel-milliwatt)** 는 *절대* 전력 단위:
   X[dBm] = 10 · log10(X / 1 mW) — 1 mW 대비 절대 전력
   대표 값:
   - 0 dBm = 1 mW
   - 30 dBm = 1 W
   - 46 dBm = 40 W (5G 매크로 BS Tx)
   - −174 dBm = 1 Hz 열잡음 floor @ 290 K

**관계**: dBm = 10·log10(P[mW]/1) ; dBW = dBm − 30. 두 dBm 의 차는 dB 로 표현 가능.

요약: dB 는 비례 척도, dBm 은 절대 전력. RSRP 는 dBm, gain/loss 는 dB.""")

add("Throughput 의 단위 1 Gbps 와 1 GB/s 차이를 알려줘",
    """**1 Gbps** = 10⁹ bit/sec (giga-bit-per-second). 통신 / 네트워크 표준 단위.

**1 GB/s** = 10⁹ byte/sec = 8 × 10⁹ bit/sec = 8 Gbps. 컴퓨팅 / 스토리지 단위.

즉:
- 1 GB/s = 8 Gbps
- 1 Gbps = 0.125 GB/s = 125 MB/s

3GPP / IEEE 802 표준 throughput 보고는 **bit/sec** (bps, kbps, Mbps, Gbps) 가 표준. UE 가 5G 측정 시 "DL throughput 800 Mbps" 라고 쓰면 이것은 0.1 GB/s 입니다.

대문자 B 는 byte, 소문자 b 는 bit. 헷갈리지 마세요.""")

add("RACH preamble 충돌 시 어떻게 복구해?",
    """RACH preamble 충돌 (msg2 PDCCH 실패) 복구 (TS 38.321 §5.1):

흐름:
1. UE 가 ra-PreambleIndex 선택 (random 또는 dedicated).
2. PRACH 전송 → Random Access Response (RAR, msg2) 대기.
3. **ra-ResponseWindow** (10 ms) 내에 RAR 가 오지 않으면 → 재시도.
4. **PREAMBLE_TRANSMISSION_COUNTER** 1 증가.
5. **PREAMBLE_POWER_RAMPING_STEP** (2~6 dB) 만큼 전력 증가.
6. **preambleTransMax** (default 200) 도달 시 → RACH failure → RLF 트리거.

UE 측 백오프:
- msg2 의 BI (Backoff Indicator) 필드 0~1280 ms 범위 random delay.

NR 2-step RACH (Rel-16, TS 38.321 §5.1.1):
- msg1+msg3 = msgA, msg2+msg4 = msgB 로 단축 (RTT ~ 2 ms 절감).
- 충돌 시 fallback to 4-step.""")

add("RRC state 의 3가지를 알려줘",
    """3GPP TS 38.331 §4.2.1 NR RRC state:

1. **RRC_IDLE**:
   - DRX 사이클로 페이징 모니터링.
   - UE 컨텍스트 유지: gNB 측 없음, AMF 측 EPS bearer info 유지.
   - Cell selection / reselection.
   - 주기적 TAU (Tracking Area Update).

2. **RRC_INACTIVE** (NR 신규):
   - LTE 의 "suspend" 와 유사. UE 컨텍스트 gNB 에 유지 → 재진입 시 빠른 resume.
   - **RNA (RAN-based Notification Area)** 내 이동 자유, 페이징은 RAN.
   - 배터리 절약 + 빠른 wake-up 균형.

3. **RRC_CONNECTED**:
   - 활성 데이터 전송 / 시그널링.
   - UE-specific DRX (C-DRX) 설정.

전이:
- IDLE → CONNECTED: RRCSetup
- CONNECTED → INACTIVE: RRCRelease w/ suspendConfig
- INACTIVE → CONNECTED: RRCResume (RACH 후 빠른 복귀)
- INACTIVE → IDLE: RAN paging timeout / 명시적 release""")

add("MEC 의 정의와 5G 통합 방식은?",
    """**MEC (Multi-access Edge Computing)** : 통신 사업자 망의 edge (RAN ↔ core 사이) 에 컴퓨팅 자원을 배치해 application 을 실행하는 아키텍처. ETSI ISG MEC 가 표준 (ETSI GS MEC 003).

**5G 통합 방식 (TS 23.501 §5.13)**:
1. **Local Area Data Network (LADN)** : 특정 area 내에서만 활성화되는 DN. UE 가 해당 area 진입 시 PDU Session 활성.
2. **Uplink Classifier (UL CL)** : SMF 가 SMF/UPF 데이터 평면에 ULCL 삽입 → 특정 IP traffic 을 local UPF (MEC) 로 분기.
3. **Branching Point (BP)** : IPv6 환경의 multi-homed PDU session 분기.
4. **N6 LAN** : MEC application 이 동일 N6 네트워크에 위치.

지연:
- 일반 5GC: UE → RAN → core UPF → DN ≈ 10~20 ms
- MEC ULCL: UE → RAN → local UPF → MEC ≈ 1~5 ms

용도: 자율주행 V2X, AR/VR, 산업 IoT, CDN 캐싱.""")

add("LADN 과 MEC 의 차이는?",
    """**LADN (Local Area Data Network)** 은 5G 가입자가 특정 지리적 area (LADN service area) 안에 있을 때만 접근 가능한 DN 입니다 (TS 23.501 §5.6.5).

- 트리거: UE 가 LADN service area 진입 시 AMF 가 SMF 에 알림 → PDU Session 활성.
- 트래픽: 일반 PDU Session 처럼 N3 → UPF → N6 → DN.
- LADN 자체는 *목적지 네트워크* — DN 의 종류 중 하나.

**MEC (Multi-access Edge Computing)** 은 DN 이 어디에 *물리적으로* 위치하는지에 대한 개념입니다.

- MEC application 은 사업자 망의 edge (예: RU/DU 옆) 에서 실행.
- ULCL 또는 LADN 으로 트래픽을 MEC node 로 라우팅.

요약:
- LADN = "여기 있어야 접근 가능한 DN" (영역 기반)
- MEC = "여기에 있는 컴퓨팅 자원" (위치 기반)
- LADN 의 DN 이 MEC 일 수도 있지만, MEC 는 LADN 외에도 ULCL 로 접근 가능.""")

add("Random Access Procedure 의 4-step 과 2-step 차이를 알려줘",
    """3GPP TS 38.321 §5.1 NR Random Access:

**4-step RACH (NR 기본, LTE 호환)**:
1. **msg1** : UE → gNB. PRACH preamble (제한된 64 sequence 중 1개).
2. **msg2** : gNB → UE. RAR (Random Access Response) — TA, T-CRNTI, UL grant.
3. **msg3** : UE → gNB. RRC Setup Request 등 (msg2 의 grant 사용).
4. **msg4** : gNB → UE. Contention Resolution (msg3 의 echo).

총 RTT: 14~16 ms (preamble retry + RAR window + msg3 grant + msg4).

**2-step RACH (Rel-16+, TS 38.321 §5.1.1)**:
1. **msgA** : UE → gNB. PRACH preamble + PUSCH payload (msg1+msg3 결합).
2. **msgB** : gNB → UE. RAR + Contention Resolution (msg2+msg4 결합).

총 RTT: 4~6 ms. 단, PUSCH 자원이 미리 broadcast 되어야 함 → 점유율 부담.

용도:
- 4-step: 일반 access, 모든 시나리오.
- 2-step: small data UL (RedCap), low-latency, 간헐 데이터 (IoT).""")

add("PDCCH 와 PDSCH 의 차이는?",
    """3GPP TS 38.211 §7 정의 NR DL physical channels:

**PDCCH (Physical Downlink Control Channel)**:
- 페이로드: DCI (Downlink Control Information). UL/DL grant, slot format, paging, group-common signaling.
- 변조: QPSK 만.
- 코딩: Polar code (rate 1/8 ~ 1/2).
- CCE (Control Channel Element) = 6 REG = 72 RE 단위 aggregation level 1/2/4/8/16.
- CORESET (Control Resource Set) 안에서 search space 모니터링.

**PDSCH (Physical Downlink Shared Channel)**:
- 페이로드: 사용자 데이터 (TB) + RRC 시그널링 + paging payload.
- 변조: QPSK / 16QAM / 64QAM / 256QAM / 1024QAM.
- 코딩: LDPC.
- 자원: PRB 단위 할당 (PDCCH DCI 가 명시).
- DMRS (front-loaded + 추가 symbol 옵션) 로 채널 추정.

흐름: UE 는 PDCCH 모니터링 → DCI 파싱 → 지시된 PDSCH 자원에서 데이터 디코딩.""")

add("SRS 의 용도를 알려줘",
    """**SRS (Sounding Reference Signal, TS 38.211 §6.4.1.4)** 는 UL 채널 측정용 reference signal.

용도:
1. **UL CSI 추정**: gNB 가 UL channel response 측정 → frequency-selective MCS 선택.
2. **UL Beam Management**: SRS resource 별 beam 변경 → gNB 가 best UL beam 선택.
3. **DL CSI for TDD reciprocity**: TDD 에서 UL = DL 채널 동등성 활용 → gNB 가 SRS 로 DL 채널 추정 (digital BF precoder 결정).
4. **Positioning**: TS 38.305. UL-TDoA / UL-AoA 기반 위치 측정.
5. **Antenna switching**: UE 가 다중 안테나를 라운드로빈으로 SRS 송신 → gNB 가 best UL Tx antenna 선택.

설정:
- Periodic / aperiodic (DCI 트리거) / semi-persistent.
- Comb-2 / Comb-4 / Comb-8 (frequency-domain pattern).
- 1~14 OFDM symbol per slot, 일반적으로 last symbol.
- Rel-17 추가: 8 SRS port 지원, partial-band SRS.""")

add("BWP의 종류와 전환 방식은?",
    """**BWP (Bandwidth Part, TS 38.211 §4.4.5)** : NR UE 가 동작하는 대역의 부분집합 (PRB 그룹).

UE 별 최대 4개 BWP 정의 (DL 전용 BWP id 0~3, UL BWP id 0~3).

**종류**:
- **Initial BWP (BWP 0)**: 초기 셀 진입 시 SIB1 / RAR 수신용. SSB 가 포함된 영역.
- **Default BWP**: idle 같은 active BWP 부재 시 fallback.
- **First active BWP**: RRC 연결 후 첫 데이터 BWP.
- **Active BWP**: 현재 UE 가 데이터 송수신하는 BWP (한 번에 1개).

**전환 (BWP switch) 방식**:
1. **DCI-based**: PDCCH DCI format 0_1 / 1_1 의 BWP indicator 필드 (0~3) 로 즉시 전환. ~1~3 slot 지연.
2. **Timer-based**: bwp-InactivityTimer 만료 시 default BWP 로 자동 복귀.
3. **RRC-based**: RRCReconfiguration 으로 active BWP 변경.

용도:
- 전력 절감: 저부하 시 좁은 BWP 로 전환 → UE 측정 부담 감소.
- 다양한 SCS: 각 BWP 가 다른 numerology → 워크로드별 최적 SCS.""")

add("UPF 의 ULCL 와 BP 의 차이는?",
    """**ULCL (Uplink Classifier)** 와 **BP (Branching Point)** 는 모두 SMF 가 UPF 에 삽입하는 분기 노드 (TS 23.501 §5.6.4):

**ULCL**:
- UE 가 IPv4 PDU Session 사용 시.
- UE→DN 향 패킷의 *destination IP* 를 검사 → 일부는 local UPF, 나머지는 central UPF 로 분기.
- DL 향 패킷도 ULCL 가 한쪽 PSA 에서 받아 단일 N3 로 UE 에 전달.
- Single-homed PDU session.

**BP (Branching Point)**:
- UE 가 IPv6 PDU Session 사용 시.
- IPv6 prefix 가 다중 (multi-homed). 각 prefix 별 다른 UPF (PSA) 로 분기.
- UE 가 source address selection (RFC 6724) 으로 어느 prefix 를 사용할지 결정.

용도 (둘 다):
- 일부 traffic 을 MEC / LADN 으로 로컬 라우팅.
- Central UPF 부하 분산.

차이 핵심:
- ULCL: IP 기반 classifier (destination IP).
- BP: Source-routed multi-prefix.""")

add("5QI 표준값 5개를 알려줘",
    """3GPP TS 23.501 Table 5.7.4-1 의 표준 5QI 값:

| 5QI | 자원유형 | Priority | PDB | PER | 사용 |
|---|---|---|---|---|---|
| 1 | GBR | 20 | 100 ms | 10⁻² | Conversational Voice (VoNR) |
| 2 | GBR | 40 | 150 ms | 10⁻³ | Conversational Video (live) |
| 3 | GBR | 30 | 50 ms | 10⁻³ | Real-time gaming |
| 4 | GBR | 50 | 300 ms | 10⁻⁶ | Non-conversational video (buffered) |
| 5 | non-GBR | 10 | 100 ms | 10⁻⁶ | IMS 시그널링 |
| 6 | non-GBR | 60 | 300 ms | 10⁻⁶ | Buffered video (TCP) |
| 7 | non-GBR | 70 | 100 ms | 10⁻³ | Voice (TCP) |
| 8 | non-GBR | 80 | 300 ms | 10⁻⁶ | TCP (best effort) |
| 9 | non-GBR | 90 | 300 ms | 10⁻⁶ | TCP default |
| 79 | non-GBR | 65 | 50 ms | 10⁻² | V2X messaging |
| 82 | Delay-critical GBR | 19 | 10 ms | 10⁻⁴ | Discrete Automation |
| 83 | Delay-critical GBR | 22 | 10 ms | 10⁻⁴ | Discrete Automation |

Delay-critical GBR (82~85) 는 URLLC 용. PDB = Packet Delay Budget, PER = Packet Error Rate.""")

add("AS 와 NAS 의 차이는?",
    """**AS (Access Stratum)** 와 **NAS (Non-Access Stratum)** 는 3GPP 시그널링 평면의 양분:

**AS**:
- UE ↔ gNB 사이의 시그널링.
- RRC (Radio Resource Control) — TS 38.331.
- PDCP, RLC, MAC, PHY 모두 AS 계층.
- Air-interface 의존.
- gNB 가 종료 (terminate).

**NAS**:
- UE ↔ AMF 사이의 시그널링.
- 5GMM (5G Mobility Management) — Registration, paging, deregistration.
- 5GSM (5G Session Management) — PDU session establishment, modification.
- TS 24.501 정의.
- gNB 는 transparently 전달 (NAS PDU 를 RRC 메시지에 캡슐화).
- AMF 가 종료.

흐름 예: UE Registration
1. UE → gNB: RRC Setup Request (AS)
2. gNB → UE: RRC Setup (AS)
3. UE → gNB: RRC Setup Complete (AS) **+ NAS Registration Request (NAS)**
4. gNB → AMF: NGAP Initial UE Message (with NAS PDU)
5. ...AMF NAS 절차...""")

add("LTE 의 EPS Bearer 와 NR 의 QoS Flow 의 차이는?",
    """**LTE EPS Bearer** vs **NR QoS Flow**:

**LTE EPS Bearer (TS 23.401)**:
- E-RAB (E-UTRAN Radio Access Bearer) + S5 bearer = 1 EPS bearer.
- QCI (QoS Class Identifier) 가 bearer 단위에 부여.
- Bearer 1개 = QoS profile 1개. 서로 다른 QoS 는 별도 bearer.
- Bearer-level filtering (TFT).
- 최대 11 bearer per UE (default + 10 dedicated).

**NR QoS Flow (TS 23.501)**:
- PDU Session 1개 안에 QoS Flow 여러 개 존재.
- QFI (QoS Flow Identifier, 6-bit) 로 식별.
- 5QI (QoS profile) 가 flow 에 부여.
- DRB (Data Radio Bearer) 와 QoS Flow 간 매핑은 SDAP 가 담당 (TS 38.324).

**핵심 차이**:
- LTE: bearer = QoS = DRB. 1:1 매핑.
- NR: PDU Session > QoS Flow > DRB 의 3 층 구조. 더 유연.

장점 (NR):
- 동일 PDU session 안에 다른 QoS flow 를 추가/삭제 가능 (bearer 생성 없이).
- AF 가 dynamic policy 로 flow 추가 → 즉시 QoS 차별화.""")

add("CSI report 의 구성 요소를 알려줘",
    """**CSI (Channel State Information) report** 구성 (TS 38.214 §5.2):

1. **CRI (CSI-RS Resource Indicator)** — 다중 CSI-RS resource 중 best 선택.
2. **RI (Rank Indicator)** — 권장 layer 수 (1~8).
3. **PMI (Precoding Matrix Indicator)**:
   - Type I: 단일 panel codebook (PMI W1 + W2 분리, BF 도메인 지정).
   - Type II: dual-resolution, 다중 빔 가중치 (eMBB MU-MIMO 용 정밀 BF).
4. **CQI (Channel Quality Indicator)** — 4-bit 인덱스, 권장 MCS 추정.
5. **LI (Layer Indicator)** — best layer 인덱스.

보고 모드:
- Periodic (PUCCH, RRC 설정)
- Semi-persistent (DCI 활성화)
- Aperiodic (DCI 트리거, PUSCH)

설정 단위:
- CSI-ReportConfig (RRC) → CSI-MeasConfig + CSI-ResourceConfig + reportConfig.
- 측정 자원: CSI-RS, CSI-IM (interference measurement), SSB.

Rel-17/18 enhancement: AI/ML based CSI compression (TR 38.843), Type II port selection.""")

add("Beam Failure Recovery 절차를 설명해줘",
    """**BFR (Beam Failure Recovery)** : NR mmWave 환경에서 빔 단절 발생 시 신속 복구 (TS 38.213 §6, TS 38.321 §5.17).

**감지 (Detection)**:
- BFD-RS (Beam Failure Detection RS) 의 hypothetical PDCCH BLER 측정.
- 연속 N개 (default 10) 측정이 임계 (10% BLER) 초과 시 → beam failure instance.
- Q_in / Q_out 임계 통과 시 → 최종 beam failure 선언.

**복구 (Recovery)**:
1. UE 가 candidate beam (CSI-RS / SSB 중 RSRP > Q_in_LR) 식별.
2. UE → gNB: PRACH (별도 beam recovery PRACH resource).
3. gNB → UE: BFR Response (PDCCH C-RNTI on new beam).
4. UE 가 새 beam 으로 RRC 시그널링 재개.

**Timer**:
- beamFailureRecoveryTimer: 30 ms 내 회복 못하면 RLF 트리거.
- beamFailureInstanceMaxCount: 보통 10.

용도: FR2 (mmWave) 빔 단절 빈번한 환경에서 RLF 까지 가지 않고 빠르게 회복.""")

add("L1/L2 measurement gap 의 용도는?",
    """**Measurement Gap** : NR UE 가 다른 frequency / RAT 측정을 위해 서빙 셀 송수신을 일시 중지하는 구간 (TS 38.331).

**Per-UE Gap (gap per UE)**:
- mgrp (gap repetition period): 20/40/80/160 ms
- mgta (gap timing advance): 0~6 ms
- mgl (gap length): 1.5/3/3.5/4/5.5/6 ms
- 모든 carrier 의 측정에 사용.

**Per-FR Gap (Rel-16+)**:
- FR1 / FR2 별 별도 gap.
- 한 FR 측정 중에도 다른 FR 트래픽 유지.

**Gap 활용 측정**:
- Inter-frequency NR neighbor (다른 carrier).
- Inter-RAT (LTE EUTRA neighbor for HO).
- Layer 3 RSRP / RSRQ / SINR 측정 보고.

**Gap-less 측정 가능 케이스**:
- Same-frequency intra-cell beam 측정 (gap 불필요).
- Within active BWP same SCS 측정.

UE 의 NRRRC measurement object 가 어떤 gap 사용할지 결정.""")

add("NR Sidelink 의 SCI 두 stage 의 의미는?",
    """**NR V2X SCI (Sidelink Control Information, TS 38.212 §8.4)** 는 2-stage 구조:

**1st-stage SCI** (PSCCH 에 매핑):
- 작은 페이로드 (32~52 bit).
- 자원 할당 정보: time/frequency resource, MCS, periodicity, priority, reservation.
- Polar code, 16-bit CRC.
- 모든 UE 가 디코딩 (sensing 용).
- 다음 transmission 의 reserved resource 도 포함 → sensing-based selection 의 핵심.

**2nd-stage SCI** (PSSCH 에 매핑):
- 큰 페이로드 (35~70 bit).
- HARQ process ID, NDI, RV, source/destination ID, cast type 등.
- Format 2A (unicast/groupcast w/ HARQ-ACK), 2B (groupcast w/ NACK-only), 2C (TBS scaling).
- LDPC, Tx UE 자체 식별자 포함.
- 수신 UE 가 자기 destination ID 매칭 시만 PSSCH 디코딩.

용도:
- 1st-stage = "내가 전송한다" + "이 자원 예약" → 인접 UE 가 자기 자원 선택 시 회피.
- 2nd-stage = 실제 메시지 / HARQ 정보.""")

add("LTE 의 CA 와 NR 의 CA 차이는?",
    """**CA (Carrier Aggregation)** 비교:

**LTE CA (TS 36.300 §5.5)**:
- 최대 5 CC (Carrier Component), 100 MHz 종합.
- Rel-15 부터 32 CC (LAA 포함) 까지 확장.
- CC 는 Pcell + SCell. CC 별 별도 PHY.
- Inter-band / intra-band contiguous / non-contiguous 모두 지원.
- HARQ feedback: PUCCH 에 multiplex.

**NR CA (TS 38.300 §10.1)**:
- 최대 16 CC (Rel-15), 일반 전개 4 CC.
- BWP 와 결합 — CC 별 4 BWP, 활성 1 BWP.
- FR1 + FR2 mixed CA 가능 (FR1 anchor, FR2 SCell).
- SCell activation latency: ~5 ms.
- DC (Dual Connectivity) 와 결합한 CA + DC 도 가능.

**핵심 차이**:
- NR 은 BWP 와 결합 → 더 유연한 dynamic CC + BWP switching.
- NR 의 SCell 활성/비활성이 LTE 보다 빠름.
- Cross-carrier scheduling: LTE 와 NR 둘 다 지원.""")

add("LDPC 와 Polar code 의 차이는?",
    """NR 채널 코딩 (TS 38.212):

**LDPC (Low-Density Parity-Check)**:
- 사용처: 사용자 데이터 (TB) — PDSCH, PUSCH.
- 두 base graph (BG1: rate 1/3 starting, BG2: rate 1/5 starting).
- High throughput 친화 — 병렬 디코딩 효율.
- 큰 TB (>3840 bit) 에서 Shannon 한계 근접.

**Polar code**:
- 사용처: 제어 정보 — PBCH (32 bit MIB), PDCCH DCI, PUCCH (UCI).
- Successive Cancellation (SC) 또는 SCL (List) 디코더.
- 작은 정보 비트 (12~512) 에서 효율적.
- 짧은 코드워드 + 낮은 BLER target (10⁻³ for control) 적합.

**LTE 과의 차이**:
- LTE 데이터: Turbo code → NR LDPC 로 교체 (높은 throughput, 디코딩 속도).
- LTE 제어: TBCC (Tail-Biting Convolutional Code) → NR Polar 로 교체 (소형 페이로드 효율).
- LTE PBCH: TBCC + Repetition → NR PBCH: Polar.

선택 이유: 데이터는 large-block 친화 LDPC, 제어는 short-block 친화 Polar.""")


def load_jsonl(path: Path) -> list[dict]:
    out = []
    if not path.exists():
        return out
    with path.open(encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                obj = json.loads(line)
                if "instruction" in obj and "output" in obj and len(obj["output"]) > 50:
                    out.append({"instruction": obj["instruction"], "output": obj["output"]})
            except json.JSONDecodeError:
                continue
    return out


def main() -> None:
    # v3 데이터 인계 (regression 방지) — 기존 long-form 32개
    v3_data = load_jsonl(V3_PATH)
    print(f"v3 longform inherited: {len(v3_data)}")

    new_data = QA_PAIRS
    print(f"v4 hand-curated: {len(new_data)}")

    merged = new_data + v3_data
    print(f"Total: {len(merged)}")

    OUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    with OUT_PATH.open("w", encoding="utf-8") as f:
        for item in merged:
            f.write(json.dumps(item, ensure_ascii=False) + "\n")

    lengths = [len(d["output"]) for d in merged]
    print(f"output length: min={min(lengths)}, avg={sum(lengths)//len(lengths)}, max={max(lengths)}")
    print(f"Wrote: {OUT_PATH}")


if __name__ == "__main__":
    main()
