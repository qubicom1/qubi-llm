#!/usr/bin/env python3
"""통신 교과서급 지식 요약 fixture 생성.

교과서/핸드북 수준의 전공 지식을 주제별 한 페이지 요약으로 작성하여
`data/raw/textbook/` 에 저장한다. 분야: RF 기초, 세대 비교, RAN/Core/Transport
아키텍처, 프로토콜 스택, 보안, KPI 계산.

각 문서는 doc_type="textbook", spec="텍스트북: <카테고리>" 로 인덱싱된다.
"""
from __future__ import annotations

from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]
OUT_DIR = PROJECT_ROOT / "data" / "raw" / "textbook"

DOCS: list[tuple[str, str, str]] = []
# 구조: (filename, category, content)

def add(cat: str, slug: str, title: str, body: str) -> None:
    fname = f"{cat}_{slug}.txt"
    content = f"# {title}\n\n**Category**: {cat}\n\n{body.strip()}\n"
    DOCS.append((fname, cat, content))


# ======================================================================
# RF 기초 (RF Fundamentals)
# ======================================================================
add("rf", "antenna_basics", "안테나 기초",
    """안테나는 전도성 도체를 통해 전자기 복사를 일으키는 변환기다. 핵심 파라미터:
- **이득(Gain)**: dBi 단위. 등방성(Isotropic) 대비 방사 집중도. 3dBi=2배, 10dBi=10배.
- **방사 패턴**: 안테나가 방출하는 전력의 각도 분포. 수평 HPBW(half-power beamwidth)와 수직 HPBW로 정의.
- **편파(Polarization)**: 수직, 수평, ±45° 슬랜트, 원형 편파. 5G massive MIMO는 ±45° 크로스폴.
- **반사손실/VSWR**: 임피던스 정합. VSWR ≤ 1.5, 반사손실 ≥ 14dB 권장.
- **프런트백비(F/B)**: 주/반대 방향 이득 비. 섹터 안테나 ≥ 25dB.

5G NR FR1 매크로 전형: 4T4R 18dBi, 65° H-HPBW, 6~10° V-HPBW. Massive MIMO 64T64R AAS는 2D 패널로 디지털 빔포밍 수행, 빔마다 25~28dBi 실효 이득 달성 가능.""")

add("rf", "propagation_models", "전파 전파 모델",
    """전파 손실 모델은 주파수·거리·환경에 따라 경로손실을 추정한다.
- **자유공간 (FSPL)**: L = 20log10(4πd/λ) [dB]. 기준 모델, 장애물 없음.
- **Okumura-Hata**: 도심/근교/시골 150~1500MHz. L = A + B·log10(d) - Hb 보정.
- **COST-231 Hata**: Hata 확장, 1500~2000MHz.
- **3GPP UMa/UMi/RMa**: TR 38.901 정의. 5G NR 표준. LoS/NLoS 분리, 차폐 shadow fading σ=4~8dB.
- **Close-In (CI)**: 참조거리 1m 기준 PL = PL(1m) + 10n·log10(d), n=2~4.
- **mmWave 특수**: 산소·강우 흡수(28GHz 0.04dB/km, 60GHz 15dB/km).

실무 계산: 3.5GHz FSPL(1km) = 103.3dB. 도심 UMa NLoS 1km ≈ 143dB (shadow fading 포함).""")

add("rf", "link_budget", "링크 버짓 (Link Budget)",
    """링크 버짓은 송신 ~ 수신 전력 흐름을 dB로 합산하여 최대 커버리지 또는 마진을 계산한다.

공식: RxPower = TxPower + Gtx - PathLoss - Shadow - BPL + Grx - CableLoss - NoiseFigure - SINRreq + ProcessingGain

전형 5G NR n78(3.5GHz) DL 매크로 예:
- TxPower: 46 dBm (40W)
- AntGain: 17 dBi (섹터 안테나)
- Cable: 0.5 dB
- PL UMa 1km: 130 dB
- BPL(건물): 10 dB (저층)
- Rx ant gain: 0 dBi (UE)
- Noise figure UE: 7 dB
- Thermal noise (100MHz): -94 dBm
- SINR req (64QAM): 18 dB
- Margin req: 10 dB (fast fading + 시스템)

DL 최대 거리 ≈ 1~2km 도심, 3~5km 근교.""")

add("rf", "channel_fading", "채널 페이딩",
    """무선 채널은 이동성·산란·반사로 시간·주파수·공간적 변동을 만든다.
- **대규모(Large-scale)**: 평균 경로손실 + shadow fading(log-normal σ=4~8dB).
- **소규모(Small-scale)**: 반 파장 단위 진폭 변동.
  - **Rayleigh**: LoS 없는 다중경로. 포락선 Rayleigh 분포.
  - **Rician**: 지배적 LoS + 산란. K-factor = LoS/NLoS 전력비.
  - **Nakagami-m**: 일반화. m=1은 Rayleigh, m→∞은 AWGN.
- **딜레이 스프레드(τ_rms)**: RMS 지연 확산. 도심 100ns, 산간 1us.
- **도플러 스프레드(f_d)**: 최대 f_d = v·fc/c. 100km/h, 3.5GHz → 324Hz.
- **Coherence BW** ≈ 1/(5·τ_rms), **Coherence Time** ≈ 1/(2·f_d).

5G NR OFDM 서브캐리어 간격 30kHz는 coherence BW를 감안해 선택.""")

add("rf", "noise_thermal", "열잡음과 잡음지수",
    """잡음 전력 N = kTB = -174 + 10log10(B) [dBm] (T=290K).
- 1Hz: -174 dBm
- 1kHz: -144 dBm
- 1MHz: -114 dBm
- 20MHz (LTE): -101 dBm
- 100MHz (5G NR): -94 dBm
- 400MHz (5G FR2): -88 dBm

**잡음지수(NF)**: 증폭기가 추가하는 잡음. NF = 10log10(SNR_in/SNR_out).
- UE (NR FR1): 7~9 dB
- UE (NR FR2): 10~13 dB
- gNB LNA: 2~4 dB
- Cascaded (Friis): F_total = F1 + (F2-1)/G1 + …

실효 잡음 NR 100MHz UE = -94 + 7 = -87 dBm.""")

add("rf", "mimo_principles", "MIMO 원리",
    """MIMO는 Nt개 송신 × Nr개 수신 안테나로 공간 도메인을 활용한다.
- **Diversity**: 같은 심볼 여러 경로로 전송. SINR 증가. Alamouti STBC 2x1/2x2.
- **Spatial Multiplexing**: 병렬 스트림 전송. 용량 min(Nt,Nr)배. Rank 개수에 비례.
- **Beamforming**: 공간 필터. DL precoding / UL combining. Digital/Analog/Hybrid.
- **SU-MIMO**: 단일 UE에 다중 레이어 (최대 8 레이어 NR).
- **MU-MIMO**: 다수 UE를 공간 분리. 셀 용량 Nt/L 배 (L=UE당 레이어).

5G Massive MIMO: 64T64R AAS → 셀 용량 2~5배, 수직 빔 분해능 도입. TDD reciprocity로 UL 기반 DL CSI 획득.""")

add("rf", "beamforming_types", "빔포밍 기법",
    """빔포밍은 안테나 가중치 벡터로 공간 선택성을 만든다.
- **Analog BF**: RF 위상 천이기로 단일 빔. 저비용, 1 RF체인 → 1빔.
- **Digital BF**: 기저대역 precoding. Nt개 RF체인 필요. 다중 빔/레이어.
- **Hybrid BF**: 디지털(저차원) + 아날로그 서브어레이. mmWave에서 효율적.
- **Codebook-based**: PMI (Precoding Matrix Indicator). DFT 기반 코드북.
- **Reciprocity-based**: TDD SRS로 UL CSI 획득 → DL 역변환.

5G NR FR1 Sub-6 매크로: 64T Digital BF. FR2 mmWave: Hybrid 8서브어레이 × 32 안테나.

SSB 빔 스위핑: gNB가 최대 8(FR1)/64(FR2) SSB 빔을 시분할로 방송하여 초기 접속 빔 선택.""")

add("rf", "ofdm_basics", "OFDM 기초",
    """OFDM은 광대역 신호를 직교 부반송파 N개로 분할하여 전송한다.
- **Subcarrier**: 간격 Δf (LTE 15kHz, NR 15/30/60/120/240 kHz).
- **심볼 길이**: T_symb = 1/Δf. CP 포함 (T_cp + T_symb). 30kHz → 33.3us 심볼 + 2.34us CP.
- **FFT size**: 100MHz BW + 30kHz SCS → 4096 FFT, 3276 활성 SC (273 RB).
- **RE (Resource Element)**: 1 SC × 1 심볼.
- **RB (Resource Block)**: 12 SC × 심볼.
- **Slot**: 14 심볼 × RB. 서브캐리어 간격에 따라 0.5~1ms.

CP 길이는 지연 확산 τ_rms 이상이어야 ISI 방지. NR normal CP 0.0724us(FR2) ~ 2.34us(FR1 30kHz).""")

add("rf", "coding_modulation", "채널 코딩과 변조",
    """- **변조**: QPSK(2bit/sym), 16QAM(4), 64QAM(6), 256QAM(8), 1024QAM(10, NR Rel-15+).
- **SINR 요구 (BLER 10%)**: QPSK 0dB, 16QAM 7dB, 64QAM 14dB, 256QAM 22dB.
- **채널 코딩**:
  - LDPC (NR DL/UL PDSCH/PUSCH): 짧은 블록 효율, 고처리율.
  - Polar (NR DCI/UCI): 제어 채널.
  - Turbo (LTE): Rel-8 이후.
- **코드율(R)**: 정보 비트/송신 비트. 0.1~0.93 범위. MCS 테이블이 코드율·변조 조합 정의.
- **HARQ**: ACK/NACK 기반 재전송. Chase combining 또는 IR(Incremental Redundancy).

NR 최대 스펙트럼 효율: 256QAM × R=0.93 × 4 layer ≈ 30 bit/s/Hz (이상적).""")

add("rf", "duplex_schemes", "FDD vs TDD",
    """- **FDD**: 송·수신 주파수 분리. 대칭 트래픽에 유리. 지연 낮음. 페어링 스펙트럼 필요.
- **TDD**: 동일 주파수, 시간 분할. 비대칭 트래픽 가능. DL/UL 비율 조정. 가드 시간/guard band 필요.

5G NR TDD 프레임 구조 (30kHz SCS):
- 슬롯 0.5ms, 서브프레임 1ms, 프레임 10ms.
- 일반 DDDSU 패턴: DL 3, Special 1, UL 1 (DL:UL 비 3:1).
- Special slot: 일부 DL 심볼 + 가드 + 일부 UL 심볼.

TDD는 DL 중심 트래픽(사용자 다운로드)에 최적. 주파수 reciprocity로 채널 추정 효율 업.""")

add("rf", "pathloss_indoor", "실내 전파와 BPL",
    """실내 침투 손실(BPL) + 내부 감쇠.
- **건물 외벽 손실 (Building Penetration Loss)**:
  - 일반 주택: 8~15 dB (Sub-6)
  - 콘크리트 오피스: 18~25 dB
  - 금속 복층 유리(최신 빌딩): 30~40 dB
  - mmWave(28GHz): +10~15 dB 추가
- **내부 벽 손실**: 드라이월 3~5 dB, 콘크리트 10~15 dB, 엘리베이터/계단 shaft 20 dB+.
- **층간 손실**: 15~20 dB/층 (주파수 의존).

결과: mmWave는 실내 커버리지 매우 제한적 → DAS, CBRS, WiFi, 5G indoor small cell 조합.""")

add("rf", "spectrum_bands", "주요 주파수 대역 (3GPP/ITU)",
    """**FR1 (Sub-6 GHz)**:
- n1 (2100MHz 페어링) — UMTS/LTE 공용
- n3 (1800MHz) — LTE B3
- n5 (850MHz) — 저대역 커버리지
- n7 (2600MHz) — 유럽 중대역
- n41 (2500MHz TDD) — 미국 Sprint, 중국 이통
- n78 (3500MHz TDD) — 한국 5G 주력, 유럽 C-band
- n79 (4700MHz TDD) — 일본/중국
- n28 (700MHz) — APAC 저대역

**FR2 (mmWave)**:
- n257 (28GHz) — 한국/미국 Verizon
- n258 (26GHz) — 유럽
- n260 (39GHz) — 미국 AT&T
- n261 (28GHz) — 미국 T-Mobile

**6G 후보**: Upper mid-band(7~15GHz) 논의 중.""")

add("rf", "interference_coordination", "간섭 관리 기법",
    """- **ICIC (LTE Rel-8)**: Relative Narrowband TX Power indicator. 셀 간 RB 할당 조율.
- **eICIC (Rel-10)**: ABS (Almost Blank Subframe) — macro가 일부 서브프레임 무송신 → pico 수신 개선.
- **FeICIC (Rel-11)**: 범위 확장 영역 CRS 간섭 완화.
- **CoMP**: JT(Joint Transmission), DPS(Dynamic Point Selection), CS/CB(Coordinated Scheduling/Beamforming).
- **NR IAB**: 셀 간 상호 보강 백홀.
- **Cell-free MIMO**: 다수 분산 AP가 한 UE를 협력 서비스.

KPI: IoT (Interference over Thermal) = (I+N)/N. 정상 셀 ≤ 3dB.""")

add("rf", "duplex_tdd_sync", "TDD 동기화 요구",
    """TDD 네트워크는 인접 셀 DL/UL 타이밍을 정밀 동기화해야 inter-cell interference를 방지한다.
- **위상 동기**: ±1.5us 이내 (5G TDD Macro 기준)
- **주파수 동기**: 50 ppb (parts per billion) 이내
- **동기 소스**: GNSS, PTP (IEEE 1588v2), SyncE
- **동기 홀드오버(holdover)**: GNSS 소실 시 내부 OCXO/Rubidium으로 4~24h 유지

비동기 시 발생:
- UL→DL 누설 간섭 → 인접 셀 UL 감도 저하
- 가드 서브프레임/심볼 부족 → 크로스링크 간섭(CLI)

O-RAN S-Plane에서 PTP G.8275.1 profile 권고.""")

add("rf", "carrier_aggregation", "Carrier Aggregation (CA)",
    """CA는 여러 주파수 캐리어를 하나의 UE에 집성하여 처리량을 증가시킨다.
- **Intra-band Contiguous**: 같은 대역 연속 블록.
- **Intra-band Non-contiguous**: 같은 대역 불연속.
- **Inter-band**: 서로 다른 대역(예: n78 + n28).
- **PCC (Primary Component Carrier)**: RRC 시그널링, 항상 활성.
- **SCC (Secondary)**: 데이터 전용, 필요 시 활성/비활성.

**NR CA 예시**: 4CA = 4×100MHz = 400MHz. 256QAM + 4 layer → 5Gbps DL 이론값.

**NR-DC (Dual Connectivity)**: UE가 2개 gNB 동시 연결. MCG(Master) + SCG(Secondary). 지연·속도·이동성 혜택.""")

# ======================================================================
# 세대 비교 (Generational Comparison)
# ======================================================================
add("gen", "2g_gsm", "2G (GSM) 개요",
    """GSM(1992-)은 TDMA/FDMA 기반 2G 셀룰러.
- **대역**: 900/1800/850/1900MHz.
- **채널**: 200kHz BW, 8 TDMA slot, 270.833 kbps.
- **음성 코덱**: FR 13kbps, EFR 12.2kbps, AMR.
- **데이터 확장**: GPRS(2.5G) 패킷 ~114kbps, EDGE(2.75G) 8PSK ~384kbps.
- **네트워크**: BTS — BSC — MSC/GMSC — HLR/VLR. SIM 기반 인증.
- **보안**: A3 인증, A5/1~A5/3 암호화.

단점: 회선 교환 음성 중심, 데이터 대역폭 극히 제한.""")

add("gen", "3g_umts", "3G (UMTS/HSPA)",
    """3G UMTS(2002-)는 WCDMA 기반.
- **RAT**: UTRAN. Node B — RNC — CN.
- **대역**: 2100MHz(Band1) 기본.
- **채널**: 5MHz CDMA, 3.84Mcps.
- **HSDPA/HSUPA**: HS-DSCH (DL 14Mbps), E-DCH (UL 5.76Mbps).
- **HSPA+**: 64QAM + 2x2 MIMO, DL 42Mbps.
- **패킷 구조**: RLC/MAC + PDCP + RRC. CS+PS 동시.
- **보안**: AKA (USIM). KASUMI (f8/f9).

LTE로 넘어가며 2020년대 sunset 진행.""")

add("gen", "4g_lte", "4G LTE 개요",
    """LTE(2010-)는 OFDMA DL + SC-FDMA UL.
- **대역폭**: 1.4/3/5/10/15/20MHz.
- **subcarrier**: 15kHz. 12SC × 14 심볼 = 1 RB (1ms).
- **변조**: QPSK~256QAM, MIMO 2x2/4x4/8x8.
- **Peak**: Rel-8 150Mbps(20MHz/2x2), Rel-13 LTE-A Pro 3Gbps(5CA/4x4/256QAM).
- **아키텍처**: eNB (eNodeB) + EPC(MME/S-GW/P-GW/HSS/PCRF).
- **프로토콜**: PDCP/RLC/MAC/PHY. NAS(EMM/ESM) + AS(RRC).
- **핸드오버**: X2 direct, 또는 S1 via MME.

LTE는 IP-only(VoLTE로 음성 IP화). VoLTE는 IMS에서 세션 제어.""")

add("gen", "5g_nr", "5G NR 개요",
    """NR(2019-)은 3GPP Rel-15~18 연속 확장.
- **3 usage scenario**: eMBB, URLLC, mMTC.
- **subcarrier**: 15/30/60/120/240kHz (μ=0~4).
- **BW**: FR1 5~100MHz, FR2 50~400MHz, FR2-2(52.6+GHz) 최대 2GHz.
- **변조**: QPSK~1024QAM(Rel-17).
- **Peak**: 20Gbps DL / 10Gbps UL (이론, 8x8 MIMO + 400MHz mmWave).
- **지연**: ≤1ms URLLC(air only).
- **아키텍처**: gNB (CU + DU + RU 분할 가능) + 5GC (AMF/SMF/UPF/UDM/PCF/AUSF 등).
- **슬라이싱**: 슬라이스별 S-NSSAI 격리.

NSA: LTE+NR(EN-DC). SA: 5GC 기반.""")

add("gen", "6g_vision", "6G 비전 (IMT-2030)",
    """ITU-R WP5D가 2023년 IMT-2030 framework 권고. 2030년 상용화 목표.
- **6 usage scenarios** (ITU-R M.2160): immersive communication, massive communication, hyper reliable low latency, AI & communication, integrated sensing & communication, ubiquitous connectivity.
- **기술 후보**: THz 대역(100+ GHz), sub-THz, cell-free MIMO, RIS (Reconfigurable Intelligent Surface), AI-native air interface, NTN 통합, ISAC, semantic comm.
- **성능 목표**: 1Tbps peak, 0.1ms latency, 10^-7 reliability, 1e8 connections/km², 센싱 분해능 cm.
- **3GPP**: Rel-19~21에서 "6G study" 시작, Rel-22부터 Normative. 2028+ IMT-2030 WRC-27 정의.

초기 시장: 산업 IoT, XR/metaverse, 원격 수술, 자율주행 V2X.""")

add("gen", "gen_comparison", "세대별 KPI 비교표",
    """| 세대 | 상용화 | Peak | Latency | 대역폭 | 특징 |
|------|--------|------|---------|--------|------|
| 1G (AMPS) | 1983 | - | - | 30kHz | 아날로그 FM |
| 2G (GSM) | 1992 | 270kbps | 500ms | 200kHz | 디지털 TDMA, SMS |
| 3G (UMTS) | 2002 | 2Mbps | 100ms | 5MHz | CDMA, 패킷 데이터 |
| 3.5G (HSPA) | 2007 | 42Mbps | 50ms | 5MHz | 64QAM+MIMO |
| 4G (LTE) | 2010 | 300Mbps | 10-50ms | 20MHz | OFDMA, IP-only |
| 4.5G (LTE-A) | 2013 | 3Gbps | 10ms | 20MHz x5 CA | 256QAM, CoMP |
| 5G NR | 2019 | 20Gbps | 1ms | 100MHz(FR1)/400MHz(FR2) | mmWave, 슬라이싱 |
| 6G IMT-2030 | 2030+ | 1Tbps | 0.1ms | THz 대역 | AI-native, ISAC |""")

add("gen", "lte_vs_nr", "LTE vs NR 주요 차이",
    """**공통점**: OFDM(A), IP-only, AES 암호화, IMS VoIP.

**차이점**:
- Subcarrier: LTE 15kHz 고정 / NR 15~240kHz 가변 (numerology μ).
- 슬롯: LTE 1ms 서브프레임 / NR 슬롯 14심볼 (SCS에 따라 0.0625~1ms).
- 변조: LTE 최대 256QAM / NR 1024QAM (Rel-17+).
- MIMO: LTE 8x8 SU / NR 32 layer DL(이론).
- 아키텍처: LTE EPC 분리형 / NR 5GC SBA.
- 분할: LTE eNB 단일체 / NR gNB CU/DU/RU 분할.
- 이동성: LTE X2 HO / NR Xn HO + CHO(Conditional) + DAPS HO.
- 슬라이싱: LTE 불가 / NR 기본.
- URLLC: LTE 제한적 / NR 기본 지원.

**마이그레이션**: NSA(EN-DC) → SA(5GC) 이행.""")

add("gen", "voice_evolution", "음성 진화: CS → VoLTE → VoNR",
    """- **CS**: GSM/UMTS 회선교환. GSM CSD, UMTS AMR.
- **CSFB**: Circuit-Switched Fallback. LTE UE가 음성 시 3G로 다운스위치.
- **VoLTE**: IMS 기반 VoIP. QCI=1 베어러. AMR-WB 지원, 음질 개선.
- **VoWiFi**: WiFi 위 IMS 등록. ePDG 경유.
- **SRVCC**: Single Radio VoLTE → UMTS 전환 (통화 중 커버리지 이탈).
- **VoNR (5G SA)**: 5QI=1 PDU Session. AMR-WB / EVS 코덱.
- **EPS Fallback**: 5G SA UE가 VoNR 미지원 시 VoLTE로 전환.

EVS (Enhanced Voice Services): 3GPP Rel-12. 5.9~128kbps, 32kHz 샘플링 SWB/FB.""")

# ======================================================================
# RAN 아키텍처
# ======================================================================
add("ran", "gnb_architecture", "gNB 아키텍처 (CU/DU/RU)",
    """5G NR gNB는 세 컴포넌트로 분할 가능:
- **CU (Central Unit)**: RRC, PDCP, SDAP. F1 인터페이스로 DU 제어. CU는 다시 CU-CP + CU-UP로 분리 가능 (E1 인터페이스).
- **DU (Distributed Unit)**: RLC, MAC, High-PHY. F1 인터페이스 상위로 CU와 통신.
- **RU (Radio Unit)**: Low-PHY, RF. 7-2x 분할 시 O-DU ↔ O-RU 는 Open FH.

**배치 시나리오**:
- 통합 gNB: 한 하드웨어에 모든 기능.
- CU-DU 분리: CU 중앙, DU 엣지(예: D-RAN).
- CU-DU-RU 분리: C-RAN 아키텍처.

**장점**: 자원 풀링(CU), 지연 최적화(DU 엣지), 원격 RF(RU).""")

add("ran", "split_options", "CU/DU 분할 옵션 (3GPP)",
    """3GPP TR 38.801 이 8가지 분할 옵션 정의:
- Option 1: RRC — PDCP 분할 (LTE Dual Connectivity와 유사)
- Option 2: PDCP-RLC 분할 ← **5G NR 표준**
- Option 3: RLC 상/하위 분할
- Option 4: RLC-MAC 분할
- Option 5: MAC 상/하위 분할
- Option 6: MAC-PHY 분할
- Option 7: PHY 상/하위 (7-1, 7-2, 7-3 세분)
- Option 8: PHY-RF 분할 (CPRI 레거시)

**O-RAN Fronthaul = Option 7-2x** (frequency-domain IQ, precoding 이후).

**F1 (Option 2)**: F1-C(SCTP) + F1-U(GTP-U). CU ↔ DU.""")

add("ran", "numerology_ran", "NR Numerology와 슬롯 구조",
    """NR numerology μ 에 따라 SCS와 슬롯 길이가 결정된다.
| μ | SCS (kHz) | 슬롯 길이 | 슬롯/서브프레임 | 용도 |
|---|-----------|-----------|-----------------|------|
| 0 | 15        | 1 ms      | 1               | FR1 레거시, 저지연 |
| 1 | 30        | 0.5 ms    | 2               | FR1 주력 (5G Mid-band) |
| 2 | 60        | 0.25 ms   | 4               | FR1 URLLC, FR2 |
| 3 | 120       | 0.125 ms  | 8               | FR2 mmWave |
| 4 | 240       | 0.0625 ms | 16              | FR2 SSB only |

슬롯 = 14 심볼. Normal CP 기본. Extended CP (60kHz only).""")

add("ran", "hetnet", "HetNet (Heterogeneous Network)",
    """HetNet은 매크로 + 스몰셀(pico/femto/relay) 조합.
- **Macro**: 고출력(43+dBm), 수 km 커버리지.
- **Pico**: 30dBm, 100~300m, 실외 핫스팟.
- **Femto/HeNB**: 20dBm, 실내 소형, 가정/기업.
- **Relay**: 무선 백홀 + 엑세스.
- **Small Cell**: 일반적 용어.

**기술적 과제**:
- Inter-cell interference (eICIC/FeICIC)
- Mobility management (ping-pong, HO failure)
- Load balancing
- 백홀 (fiber/wireless)

5G HetNet: macro(sub-6) + small cell(mmWave) = 커버리지 + 용량.""")

add("ran", "initial_access", "초기 접속 절차 (5G NR)",
    """UE가 셀에 접속하는 6단계:
1. **Cell Search**: SSB 탐색 → PCI 획득. PSS/SSS 동기.
2. **SIB 획득**: PBCH → MIB → SIB1 읽기. 셀 파라미터.
3. **RACH (PRACH)**: 랜덤 액세스 preamble 전송 (MSG1).
4. **RAR 수신**: gNB가 RA-RNTI로 응답 (MSG2). TA, UL grant 제공.
5. **MSG3**: UE가 RRC Setup Request 전송 (UE identity).
6. **Contention Resolution & RRC Setup**: MSG4. RRC_CONNECTED 진입.

4-step RACH: MSG1~4. 2-step RACH(Rel-16): MSGA(preamble+payload) / MSGB. 초기 접속 지연 단축.""")

add("ran", "paging", "페이징 (Paging)",
    """RRC_IDLE/INACTIVE UE를 깨우는 절차.
- **IDLE**: NAS 레이어 페이징 (AMF 트리거).
- **INACTIVE**: RAN 레이어 페이징 (Last Serving gNB 트리거).

**페이징 기회(PO)**:
- UE가 특정 서브프레임·슬롯에서만 감지.
- PF (Paging Frame) × PO 조합. UE-ID 기반 해시.

**DRX (Discontinuous Reception)**:
- IDLE DRX: 1.28s 기본.
- eDRX (확장 DRX): 최대 10485s (IoT).
- Connected DRX: 10ms~2.56s.

**에너지 절약**: eDRX + PSM(Power Saving Mode) → IoT UE 10년 배터리.""")

add("ran", "mobility_ho", "핸드오버 유형",
    """**Intra-RAT**: 같은 RAT 내.
- Intra-frequency HO: 같은 캐리어.
- Inter-frequency HO: 다른 캐리어, 측정 gap 필요.
- Intra-cell HO: 같은 셀 내 빔/BWP 변경.

**Inter-RAT HO**: LTE ↔ NR (EPS-5GS interworking).

**HO 유형**:
- Legacy HO: Measurement Report → HO Command → 신·구 셀 전환.
- **CHO (Conditional HO, Rel-16)**: 조건 충족 시 자율 전환. HO failure rate 감소.
- **DAPS HO (Rel-16)**: 송수신 이중 접속, 0ms 데이터 단절.

**이벤트 A1~A6**: A3 (neighbor becomes offset better than serving) 가 일반적 트리거.""")

add("ran", "bandwidth_parts", "BWP (Bandwidth Part)",
    """BWP는 NR에서 도입된 유연한 캐리어 서브셋.
- UE별 UL/DL BWP 최대 4개 구성, 1개 활성.
- 각 BWP는 자체 BW, SCS, CP, 시작 RB 가짐.
- **Initial BWP**: SIB1에서 정의, RACH 범위.
- **Active BWP**: DCI 스위치 또는 타이머.
- **Dedicated BWP**: RRC 전용.

**용도**:
- 에너지 절약: 좁은 BWP로 UE 전력 소모 감소.
- URLLC: 전용 좁은 BWP + 큰 SCS(60kHz).
- 동시 numerology 공존.

예: 100MHz 캐리어에 UE Active BWP 20MHz(일반) / 5MHz(저전력).""")

add("ran", "ssb_structure", "SSB (Synchronization Signal Block) 구조",
    """SSB = PSS + SSS + PBCH + DMRS. 240개 subcarrier × 4 OFDM 심볼.
- **PSS**: Symbol 0, 127 SC. 3개 시퀀스, NID^(2) 3종.
- **SSS**: Symbol 2, 127 SC. 336개 시퀀스, NID^(1) 336종.
- **PBCH**: Symbol 1,3 (240 SC) + Symbol 2 (48 SC 양측 부). MIB + 시스템 정보.
- **PBCH DMRS**: PBCH와 교차.

**PCI = 3×NID^(1) + NID^(2)**, 총 1008개.

**SSB 버스트**:
- FR1 <3GHz: 최대 4 SSB
- FR1 3~6GHz: 최대 8 SSB
- FR2 24~52.6GHz: 최대 64 SSB
- 각 SSB는 다른 아날로그 빔 (빔 스위핑).
- 주기: 5/10/20/40/80/160ms (기본 20ms).""")

add("ran", "scheduling", "DL/UL 스케줄링",
    """- **DL**: gNB가 DCI로 PDSCH 할당.
  - Dynamic: PDCCH DCI 0_1/1_1 per 슬롯.
  - SPS (Semi-Persistent Scheduling): 주기 할당, 저지연.
  - Configured Grant (CG): UL SPS 유사.

- **UL**: Grant-based(PDCCH) / Grant-free(Configured Grant).
- **Type 1 CG**: RRC로 전체 설정 (즉시 사용).
- **Type 2 CG**: RRC + DCI activation.

**MCS 테이블**:
- Table 5.1.3.1-1: QPSK~64QAM + 128QAM 제외.
- Table 5.1.3.1-2: 256QAM 포함.
- Table 5.1.3.1-3: Low spectral efficiency (URLLC).

CQI/SINR → MCS 매핑. BLER 10% 타겟.""")

add("ran", "ue_categories", "UE Category (NR)",
    """UE Capability는 피크 레이트/지원 기능을 결정.
- **NR UE Capability Info** (RRC TS 38.331).
- **Band combinations**: 지원 대역 조합.
- **Layer 수**: MIMO 레이어 max.
- **Modulation**: 256QAM / 1024QAM 지원 여부.
- **BW**: FR1 최대 100MHz, FR2 최대 400MHz.
- **Feature groups (FG)**: CA, NR-DC, 2-step RACH, SUL, BWP 개수 등.

**RedCap (Rel-17)**: 저복잡 UE. 1~2 RX, 20MHz max. 웨어러블/산업 센서용.

Capability는 AMF → gNB로 전달되어 스케줄링·베어러 결정에 활용.""")

# ======================================================================
# Core Network
# ======================================================================
add("core", "epc_nfs", "EPC 네트워크 기능 (LTE)",
    """- **MME**: Mobility Management. 인증, 페이징, NAS 제어.
- **S-GW**: Serving Gateway. 사용자 평면, S1-U 앵커.
- **P-GW**: Packet Gateway. APN, PCC 강제, IP 할당, 인터넷 게이트.
- **HSS**: Home Subscriber Server. 가입자 DB, 인증 벡터(AV).
- **PCRF**: Policy & Charging Rules. QoS/과금 정책.
- **PCEF**: P-GW 내장, 정책 집행.
- **MME-SGW 인터페이스**: S11 (GTP-C).
- **S-GW-P-GW**: S5/S8.
- **eNB-MME**: S1-MME (S1AP over SCTP).
- **eNB-S-GW**: S1-U (GTP-U).""")

add("core", "5gc_nfs", "5GC 네트워크 기능 (SBA)",
    """5G Core는 서비스 기반 아키텍처(SBA)로 NF를 HTTP/2+JSON으로 연결.
- **AMF** (Access and Mobility): 등록, 연결, 페이징. MME의 모빌리티 파트.
- **SMF** (Session Management): PDU 세션, IP 할당, UPF 제어.
- **UPF** (User Plane Function): 패킷 라우팅, QoS, CUPS 분리 사용자 평면.
- **UDM** (Unified Data Management): 가입자 데이터 계층. HSS 역할.
- **UDR** (Unified Data Repository): UDM 백엔드 저장소.
- **AUSF** (Authentication): 5G-AKA, EAP-AKA'.
- **PCF** (Policy Control): QoS rule, URSP.
- **NRF** (Network Repository): NF 디스커버리.
- **NEF** (Network Exposure): 외부 API 게이트.
- **NSSF** (Network Slice Selection): 슬라이스 선택.
- **SCP** (Service Communication Proxy): NF 간 라우팅, 부하 분산.""")

add("core", "pdu_session", "PDU Session (5G)",
    """LTE의 PDN Connection 에 해당. UE ↔ DN(Data Network) 터널.
- **3가지 타입**: IPv4, IPv6, Ethernet, Unstructured.
- **S-NSSAI**: 슬라이스 식별.
- **DNN**: Data Network Name. APN의 5G 버전.
- **SSC Mode**:
  - Mode 1: IP 앵커 유지 (이동성 보장).
  - Mode 2: IP 재할당 (Break-before-Make).
  - Mode 3: Make-before-Break.
- **QoS Flow**: 세션 내 세분. QFI로 식별. 5QI로 특성 정의.
- **UPF 선정**: SMF가 지역·용량·DNN 기반 선택.

Establishment procedure: TS 23.502 § 4.3.2.""")

add("core", "qos_5qi", "5QI 테이블과 QoS 특성",
    """5QI (5G QoS Identifier)는 고정 QoS 특성 매핑.
| 5QI | Priority | PDB | PER | Type | 용도 |
|-----|----------|-----|-----|------|------|
| 1   | 20       | 100ms | 10^-2 | GBR | Voice (VoNR) |
| 2   | 40       | 150ms | 10^-3 | GBR | Video |
| 3   | 30       | 50ms  | 10^-3 | GBR | Real-time gaming |
| 5   | 10       | 100ms | 10^-6 | Non-GBR | IMS Signaling |
| 7   | 70       | 100ms | 10^-3 | Non-GBR | Voice/video buffered |
| 8   | 80       | 300ms | 10^-6 | Non-GBR | TCP premium |
| 9   | 90       | 300ms | 10^-6 | Non-GBR | 인터넷 기본 |
| 82  | 19       | 10ms  | 10^-4 | Delay-Critical GBR | Discrete Automation |
| 83  | 22       | 10ms  | 10^-4 | Delay-Critical GBR | Process Automation |

TS 23.501 § 5.7.4.""")

add("core", "slicing", "Network Slicing (5G)",
    """Slicing은 하나의 물리 인프라에 논리적 전용 네트워크를 제공.
- **S-NSSAI**: Single Network Slice Selection Assistance Info = (SST + SD).
- **SST 표준값**:
  - 1: eMBB (향상 모바일 브로드밴드)
  - 2: URLLC (초신뢰 저지연)
  - 3: mIoT (massive IoT)
  - 4: V2X

**관리 차원**:
- 슬라이스별 AMF/SMF/UPF 선택 가능.
- 슬라이스별 QoS, 보안, 과금 정책.
- RAN 슬라이싱 (RRM policy), TN 슬라이싱 (flexE/VLAN), CN 슬라이싱.

**슬라이스 수명**: 설계 → 온보딩 → 배포 → 운영 → 철회. TMF 921/924 API 활용.""")

add("core", "sbi_api", "SBI와 HTTP/2 기반 API",
    """5GC NF 간 통신은 SBI (Service-Based Interface)로 통일.
- **프로토콜**: HTTP/2 + TLS + JSON (OAS 3.0 스키마).
- **포트**: 80/443 또는 31xxx 포트.
- **서비스 등록**: NRF에 Nnrf_NFManagement로 등록.
- **발견**: NFDiscoveryService 로 타 NF 검색.
- **인증**: OAuth 2.0 (5G-AKA 와 별도).

**예시 서비스**:
- Namf_Communication, Namf_EventExposure
- Nsmf_PDUSession, Nsmf_EventExposure
- Nudm_SubscriberDataManagement, Nudm_Authentication
- Nausf_UEAuthentication
- Npcf_SMPolicyControl

TS 29.500 series 가 상세 규격.""")

add("core", "n4_sbi_gtp", "N4/N3 인터페이스와 UPF",
    """- **N4** (SMF ↔ UPF): PFCP (Packet Forwarding Control Protocol, 3GPP TS 29.244). Rule 설치·수정·삭제.
- **N3** (gNB ↔ UPF): GTP-U over UDP. PDU Session 사용자 트래픽.
- **N9** (UPF ↔ UPF): 다중 UPF 체인 시 사용.
- **N6** (UPF ↔ DN): DN 연결 (IP/Ethernet).

UPF 핵심 기능:
- Packet Detection (PDI) → FAR/QER/BAR/URR 규칙 매칭.
- GTP-U 터널 종단.
- QoS enforcement (MBR/GBR).
- 사용량 리포팅 (Usage Reporting).
- LBO(Local Break-Out) for 엣지 컴퓨팅.""")

add("core", "roaming_5g", "5G 로밍 (Home Routed / LBO)",
    """- **LBO (Local Break-Out)**: 방문 PLMN의 UPF에서 인터넷 직접 브레이크아웃. 지연 짧음.
- **HR (Home Routed)**: 홈 PLMN UPF 경유. 홈 정책·과금 일관.
- **Hybrid**: 일부 트래픽 LBO, 일부 HR.

**N32 인터페이스**: vPLMN ↔ hPLMN 간 SBI.
- N32c: 컨트롤 (TLS, 능력 협상).
- N32f: Forward (JWS 서명으로 무결성).
- SEPP (Security Edge Protection Proxy) 가 N32 종단, 메시지 필터링·무결성.

**로밍 허브**: GSMA IPX, Diameter routing agent(4G 전환용).""")

add("core", "nas_protocol", "NAS 프로토콜 (5GMM/5GSM)",
    """NAS = UE ↔ AMF(5GMM) / UE ↔ SMF(5GSM) 간 시그널링.
- **5GMM (Mobility)**: 등록, 인증, 보안, 페이징, 이동성.
- **5GSM (Session)**: PDU Session 설정·변경·해제.

**주요 5GMM 상태**:
- 5GMM-DEREGISTERED / 5GMM-REGISTERED.
- 5GMM-IDLE / 5GMM-CONNECTED.

**주요 절차**:
- Registration (Initial/Mobility/Periodic).
- Service Request.
- De-registration.
- Authentication.
- Security Mode Command.

TS 24.501 이 5GMM/5GSM 규격.""")

# ======================================================================
# Transport
# ======================================================================
add("trans", "backhaul_fronthaul", "백홀 / 미드홀 / 프런트홀",
    """RAN 전송망 계층:
- **Fronthaul (FH)**: O-DU ↔ O-RU. 7-2x split, eCPRI over Ethernet.
- **Midhaul (MH)**: CU ↔ DU. F1 인터페이스. 1~10Gbps, 1~10ms.
- **Backhaul (BH)**: CU/gNB ↔ Core. N2/N3 GTP. 10+Gbps, 10~50ms.

**대역폭 요구**:
- Macro 5G 100MHz 64T64R FH: 25Gbps (7-2x 압축).
- CU↔DU F1: 1Gbps 수준.
- BH: peak cell × 0.5 (공유 효과 고려).

**매체**: Fiber 기본. 5G mmWave backhaul E-band (70/80GHz) 일부 활용.""")

add("trans", "ip_ran", "IP-RAN과 SR-MPLS",
    """현대 이동통신 백홀은 IP 기반 ring/mesh로 통합.
- **프로토콜**: IP + MPLS (LDP, RSVP-TE) + SR (Segment Routing).
- **L3VPN**: BGP/MPLS IP VPN (RFC 4364).
- **L2VPN**: EVPN (RFC 7432) + VPLS.
- **Clock sync**: PTP (G.8275.1 Telecom Profile) + SyncE.
- **TE**: Traffic Engineering — 지연·대역폭 경로 선택.

**SR-MPLS**: 노드당 segment ID. 복잡한 LDP 세션 제거. Fast reroute TI-LFA.

**SRv6**: SR over IPv6. SRH(Segment Routing Header) 사용. Ingress가 경로 프로그래밍.""")

add("trans", "transport_slicing", "Transport Network Slicing",
    """RAN/CN 슬라이싱 + 전송망 슬라이싱 결합.
- **FlexE**: OIF FlexE. 광학 계층에서 N×5Gbps 채널 분할. Hard isolation.
- **VLAN / VXLAN**: 논리 분리.
- **MPLS-TE / SR-TE Policy**: 경로 + SLO(지연, bandwidth) 정의.
- **Deterministic Networking (DetNet)**: IEEE 802.1 TSN + RFC 8655.

**목표**:
- Per-slice bandwidth 보장.
- Per-slice latency 보장.
- 독립 장애 격리.

IETF draft-ietf-teas-ietf-network-slices 프레임워크.""")

add("trans", "ptp_timing", "PTP 타이밍과 G.8275",
    """IEEE 1588v2 PTP = 네트워크 시계 동기화.
- **G.8275.1 (Full On-Path Support)**: 모든 중간 장치 BC(Boundary Clock)/TC(Transparent Clock).
- **G.8275.2 (Partial Support)**: 일부 장치만 PTP. 정확도 저하.

**노드 프로파일**:
- T-GM: Telecom Grandmaster. GNSS 기반 1차 기준.
- T-BC: Boundary Clock. 중간 장치 시간 중계.
- T-TSC: Time Slave Clock. 최종 수신 장치.

**정확도 목표**:
- Class A (LTE FDD): ±1.5us 셀 간.
- Class B (LTE TDD/5G TDD): ±1.5us.
- Class C (일부 5G feature): ±260ns.
- Class D (미래): <100ns.""")

add("trans", "optical_xhaul", "광 전송 (Optical xHaul)",
    """Fronthaul/Backhaul에 주로 쓰이는 광 기술:
- **Grey optics (NRZ)**: 10G SFP+, 25G SFP28. 단파/장파.
- **DWDM**: 40/80 파장 × 10G/100G/400G. C-band 1530~1565nm.
- **Tunable WDM**: 파장 가변 모듈.
- **PAM4**: 100G SFP-DD, 400G QSFP-DD.
- **OTN (G.709)**: SDH 후속. ODU/OCH 계층.
- **FlexO**: FlexE와 함께 유연 캐리어.

**거리 기준**:
- FH 1~10km (SMF).
- MH/BH 10~100km.
- Long-haul 100+km (DWDM + amplifier).

저가 전송 옵션: passive WDM(CWDM), active WDM.""")

# ======================================================================
# 프로토콜 스택 / 계층
# ======================================================================
add("proto", "phy_layer_nr", "NR PHY 계층",
    """PHY는 무선 인터페이스 최하위. 주요 채널/신호:
- **DL 채널**: PDSCH(데이터), PDCCH(제어), PBCH(브로드캐스트).
- **UL 채널**: PUSCH, PUCCH, PRACH.
- **DL 신호**: PSS, SSS, DMRS, CSI-RS, PT-RS.
- **UL 신호**: DMRS, SRS, PT-RS.

**프로세싱**: TB → LDPC 인코딩 → rate matching → 스크램블링 → 변조 → Layer mapping → Precoding → OFDM → RF.

**CSI (Channel State Info)**: CSI-RS 측정 → CQI/PMI/RI/LI 리포트.

**HARQ**: 최대 16 프로세스 (NR). Stop-and-wait per process.""")

add("proto", "mac_layer", "MAC 계층",
    """MAC은 논리채널 → 전송채널 매핑 + 스케줄링.
- **기능**: HARQ, 스케줄링, 로직/전송 채널 매핑, 다중화, BSR/PHR.
- **로직 채널**: BCCH/CCCH/DCCH/DTCH/PCCH.
- **전송 채널**: BCH, PCH, DL-SCH, UL-SCH, RACH.
- **MAC CE (Control Element)**:
  - Timing Advance Command
  - Power Headroom Report
  - Buffer Status Report
  - Activation/Deactivation of SCells/BWPs
  - DRX Command

**NR 차별점**: Sub-PRB 미할당, Sub-slot 스케줄링(URLLC).""")

add("proto", "rlc_modes", "RLC 모드",
    """RLC는 분할/결합 + 재전송.
- **TM (Transparent Mode)**: 헤더 없음. 시스템 정보 전용.
- **UM (Unacknowledged Mode)**: ARQ 없음. VoIP, 영상 스트리밍.
- **AM (Acknowledged Mode)**: ARQ 포함. TCP 데이터. 순서 보장.

**NR 차이**:
- LTE RLC와 유사하나 in-sequence delivery 부분 제거 (PDCP가 수행).
- RLC AM PDU 세그먼트 재전송 효율 개선.

Poll/Status report로 재전송 제어.""")

add("proto", "pdcp_features", "PDCP 기능",
    """PDCP는 사용자 평면 패킷 처리 계층:
- **헤더 압축**: ROHC (RObust Header Compression, RFC 3095/5795).
- **보안**: 암호화 (NEA0/1/2/3) + 무결성 (NIA).
- **순서 재정렬**: Out-of-order 수신 재정렬.
- **중복 검출**: PDCP SN 기반.
- **재전송**: AM 모드에서 재전송 지원 (HO 시 데이터 보존).
- **Duplication (Rel-15+)**: PDCP 중복 송신 via 2개 RLC (CA/DC), reliability 향상.

NR PDCP: 12/18-bit SN.""")

add("proto", "sdap_layer", "SDAP 계층 (NR Only)",
    """SDAP (Service Data Adaptation Protocol) = QoS flow ↔ DRB 매핑.
- UL/DL 각 방향 독립.
- **QFI (QoS Flow Identifier)**: 6-bit, SDAP 헤더에 포함.
- **DRB (Data Radio Bearer)**: gNB가 할당.
- **기본 매핑**: Default DRB 사용.
- **Reflective QoS Flow to DRB Mapping (RDI)**: 명시 DRB 추가 없이 gNB가 DL 규칙을 UL에 반사.
- **Reflective QoS (RQI)**: gNB → UE로 규칙 전달.

5G URLLC/슬라이싱이 SDAP 도입 동기.""")

add("proto", "rrc_states_nr", "RRC 상태 (NR)",
    """NR은 LTE 대비 새로운 INACTIVE 상태 추가.
- **RRC_IDLE**: NAS 컨텍스트만. 페이징 감지. UE 위치 tracking area 수준.
- **RRC_INACTIVE** (Rel-15 신규): RAN이 UE 컨텍스트 유지. 빠른 재개(Resume). RAN Notification Area에서 페이징.
- **RRC_CONNECTED**: 활성 연결.

**전이 절차**:
- Setup (IDLE → CONNECTED): MSG3 이후.
- Resume (INACTIVE → CONNECTED): RRC Resume.
- Release (CONNECTED → INACTIVE/IDLE): Release with suspend config.

INACTIVE 목적: UE 전력 절감 + 신호 부하 감소 (IoT/smartphone 모두).""")

add("proto", "ip_addressing", "IP 주소 체계 (통신)",
    """- **IPv4**: 32-bit. CIDR /8~/30. 공인 고갈.
- **IPv6**: 128-bit. RFC 8200. 16진 8그룹. /64 기본 LAN.
- **SLAAC (Stateless Address Autoconfiguration)**: RFC 4862.
- **DHCPv6**: RFC 8415.
- **IPv6 전환**: 464XLAT, DS-Lite, NAT64.
- **Subnet Mask**: 255.255.255.0 = /24.
- **Private IPv4**: 10/8, 172.16/12, 192.168/16 (RFC 1918).
- **ULA (IPv6)**: fc00::/7 (RFC 4193).

**5G UE IP 할당**: SMF가 UPF와 협력. IPv4/v6/Dual-stack 모두 지원.""")

# ======================================================================
# 보안
# ======================================================================
add("sec", "auth_3g_aka", "3G AKA 인증",
    """UMTS AKA (Authentication and Key Agreement) — RFC 3310 / TS 33.102.
- **USIM**: K(permanent key) 저장.
- **HLR**: AV(Authentication Vector) 5튜플 생성: RAND, XRES, CK, IK, AUTN.
- **Challenge-Response**: RAND 전달 → USIM RES 계산 → 네트워크 XRES 비교.
- **상호 인증**: AUTN 으로 네트워크 정당성 검증 (MAC, SQN 체크).
- **키 파생**: CK(암호화), IK(무결성).

결함: SIM 기반 의존. LTE/5G AKA 는 동일 원리 확장.""")

add("sec", "auth_5g", "5G 인증 (5G-AKA / EAP-AKA')",
    """5G는 두 인증 방식 지원:
- **5G-AKA**: 3GPP 고유. 3G AKA 확장. HXRES(서브스크라이버) / XRES 체크.
- **EAP-AKA'** (RFC 5448): EAP 프레임워크, 외부 서버 협력 가능.

**SUPI → SUCI**: 가입자 영구 식별자(SUPI)를 공개키 암호화한 임시 식별자(SUCI)로만 무선 구간 전송. IMSI catch 방지.

**키 계층**:
- K (USIM) → CK, IK → K_AUSF → K_SEAF → K_AMF → K_gNB → KRRCint/KRRCenc/KUPint/KUPenc.

**SEPP**: 홈/방문 PLMN 간 N32 보안 프록시.""")

add("sec", "encryption_integrity_algorithms", "암호/무결성 알고리즘",
    """3GPP 표준 알고리즘 (NEA/NIA = NR; EEA/EIA = LTE):
- **NEA0 / EEA0**: Null (테스트 전용).
- **NEA1 / EEA1 (SNOW 3G)**: SNOW 스트림 사이퍼.
- **NEA2 / EEA2 (AES-128)**: AES-CTR.
- **NEA3 / EEA3 (ZUC)**: 중국 알고리즘 ZUC.

**무결성**:
- NIA1/EIA1 (SNOW 3G-MAC), NIA2/EIA2 (AES-CMAC), NIA3/EIA3 (ZUC-MAC).

**사용 위치**:
- RRC: 무결성 + 선택적 암호화.
- UP (PDCP): 암호화 기본, 무결성 선택 (5G는 의무).
- NAS: 무결성 + 암호화.""")

add("sec", "security_gsmn", "GSMA NESAS 보안 평가",
    """NESAS (Network Equipment Security Assurance Scheme) = GSMA + 3GPP 공동.
- 벤더가 제품 개발·운영 프로세스를 평가받음.
- 표준: SCAS (Security Assurance Specification) TS 33.xxx 시리즈.
- 타겟: gNB, UPF, AMF, SMF 등 3GPP NF.

**평가 항목**:
- 코드 보안 개발 라이프사이클.
- 제3자 테스트 랩(NESAS-approved) 테스트.
- 취약점 관리 정책.
- 상용 기기 비교.

유럽/한국 일부 사업자는 NESAS 인증 제품만 도입.""")

add("sec", "zero_trust_ran", "Zero Trust와 RAN 보안",
    """Zero Trust = "Never trust, always verify". 기존 perimeter 보안 한계 인정.
- **Identity-centric**: 모든 엔터티(사용자/장치/NF)에 고유 identity.
- **Least privilege**: 최소 권한 RBAC.
- **Continuous verification**: 세션 내 재검증.
- **Micro-segmentation**: 네트워크 세분화.
- **Encrypt everywhere**: E2E + hop-by-hop.

**RAN 적용**:
- gNB → 5GC SBI mTLS.
- xApp/rApp 서명 검증 + runtime attestation.
- O-Cloud 노드 attestation (DICE/SPIFFE).
- SBI OAuth 2.0 scope-based access control.

NIST SP 800-207 이 Zero Trust Reference.""")

# ======================================================================
# KPI 계산
# ======================================================================
add("kpi", "throughput_calc", "처리량 계산 (Throughput)",
    """**이론 피크 DL (NR FR1 100MHz, 30kHz SCS)**:
- RB = 273, 서브캐리어 = 3276.
- 심볼/슬롯 = 14, 슬롯/ms = 2.
- **Resource Element/s**: 3276 × 14 × 2 × 1000 = 9.17M RE/s.
- 변조 256QAM = 8bit/RE.
- 코드율 0.93.
- Overhead (DMRS/CSI) 14%.
- MIMO 4 layer.

**Throughput** = 9.17M × 8 × 0.93 × (1-0.14) × 4 = **235 Mbps** (1 CC, 4 layer).
**8 layer + 4CA = 1880 Mbps**. 1024QAM 적용 시 × 10/8 = 2350 Mbps.

**실효 처리량**: 이론의 30~60% 범위 (셀 부하, SINR, 프레임 구조).""")

add("kpi", "latency_budget", "지연 버짓 분석",
    """NR URLLC 지연 예산 (air interface only):
- UE 프로세싱 + gNB 처리: ~0.3ms.
- Frame alignment: SCS 30kHz 0.25ms (1 슬롯).
- DCI + PDSCH + HARQ-ACK: ~0.5ms.
- HARQ RTT: 1~2 슬롯.

**총**:
- eMBB (FR1 30kHz): ~4ms air + 10ms 전송망 = ~14ms.
- URLLC (FR1 60kHz, mini-slot): 0.5ms air + 잔여.
- NR Rel-17 sub-slot + 2-symbol PDSCH: 0.1ms 가능.

**Beyond air**: backhaul 1~5ms, UPF 1~5ms, DN까지 20~50ms.

E2E <5ms 달성 위해: MEC(UPF edge) + URLLC + TSN.""")

add("kpi", "reliability_calc", "신뢰도 / BLER 계산",
    """**BLER = 실패 블록 / 전체 블록.**
- NR Peak (256QAM): BLER 10% 타겟.
- URLLC: BLER 10^-5 (100k에 1건).

**반복 전송**:
- 1회 BLER p → n회 BLER p^n.
- p=0.1, n=4 → 10^-4.

**PDCP 중복 (Rel-15)**: 2 RLC 경로. p_total = p1 × p2.

**HARQ + Diversity**: 일반 데이터 4 HARQ → 10^-3 수준.

**재전송 지연**: URLLC는 HARQ 1회 재전송 + 슬롯 구조 최적화(mini-slot)로 1ms 내.""")

add("kpi", "capacity_cell", "셀 용량 (Cell Capacity)",
    """**셀 용량** = ∑(active UE throughput). 스케줄러·간섭·RS overhead에 의존.
- **이론 상한**: Shannon C = B·log2(1+SNR).
- **실효**: 70~80% Shannon (MIMO/HARQ 고려).

**로드 지표**:
- PRB utilization (%): 사용 PRB / 총 PRB.
- CPU/DU utilization (%).
- RRC 연결 수.

**5G 매크로 100MHz 64T64R 전형**:
- DL 피크: 2.4 Gbps (MU-MIMO 포함).
- 실효 셀 용량: 1.5 Gbps.
- 활성 UE 100명 시 UE당 15 Mbps 평균.

**과밀**: 스케줄러 fairness + 슬라이스별 자원 예약으로 공정성 확보.""")

add("kpi", "handover_kpi", "핸드오버 KPI",
    """**핵심 지표**:
- **HO Success Rate**: 성공 / 시도. 목표 ≥ 99%.
- **HO Failure Rate**: 실패 / 시도. ≤ 1%.
- **HO Preparation Failure**: 준비 실패.
- **HO Execution Failure**: 실행 실패 (RLF, T310 expiry).
- **Ping-pong Rate**: T_ping < 5s 연속 HO 비율.

**지표 산출 (KPI TS 28.552)**:
- RA.HoPreparation.Failures
- RA.HoExecution.Failures.Total
- HO.InterRatTOVLTE.Success
- MC.HoTarget.Count

**개선 기법**:
- CHO/DAPS HO.
- A3 offset/hysteresis 튜닝.
- 셀 개별 오프셋(CIO) 조정.
- Load-based HO trigger.""")

# ======================================================================
# 고급 / 특화 주제
# ======================================================================
add("adv", "urllc", "URLLC 상세",
    """URLLC (Ultra-Reliable Low-Latency Communications):
- **요구**: 지연 ≤ 1ms + 신뢰도 10^-5 (TR 38.913).
- **기술**:
  - Mini-slot (2/4/7 symbols).
  - 60/120kHz SCS.
  - Grant-free UL (Configured Grant).
  - PDCP duplication via 2 RLC.
  - K1 단축 (HARQ ACK 지연 단축).
  - LCP priority pre-emption.
- **유스케이스**: 산업 자동화(DCS), 원격 수술, V2X 충돌 회피.

URLLC는 5G 차별화 시나리오. 주요 standalone 배포는 산업용 프라이빗 5G.""")

add("adv", "embb", "eMBB 상세",
    """eMBB (enhanced Mobile Broadband):
- **목표**: DL 20Gbps / UL 10Gbps 피크 (ITU-R IMT-2020).
- **사용자 경험 처리량**: DL 100Mbps / UL 50Mbps.
- **기술 핵심**:
  - Massive MIMO (64T64R+).
  - 대역폭 집성 (CA, DC).
  - 고차 변조 (256/1024QAM).
  - FR2 mmWave.
- **유스케이스**: 4K/8K 비디오, AR/VR, 모바일 게이밍, 핫스팟.

FR2 매크로 셀 커버리지 한계가 상용화 제약. FR1 C-band + FR2 hotspot 조합이 현실적.""")

add("adv", "mmtc", "mMTC 상세",
    """mMTC (massive Machine-Type Communications):
- **목표**: 1e6 devices/km² (IMT-2020).
- **기술**:
  - NB-IoT (Narrowband IoT): 200kHz BW, 26kbps peak.
  - LTE-M (eMTC): 1.4MHz BW, 1Mbps peak.
  - Rel-17 RedCap (NR-Light): 20MHz, 150Mbps.
- **에너지 절약**: eDRX(최대 10485s), PSM(Power Saving Mode).
- **배터리**: 10년 목표 (AA 2개).

**커버리지**: MCL (Maximum Coupling Loss) 164dB (NB-IoT Rel-13).

스마트 미터, 자산 추적, 환경 센서 등 LPWA 시장.""")

add("adv", "ntn_basics", "NTN (Non-Terrestrial Networks)",
    """NTN = 위성/HAPS/드론 통합 이동통신.
- **3GPP Rel-17 정의**: TR 38.821 (NR-NTN), TS 38.101-5 (RF).
- **오비트**:
  - LEO: 300~2000km. 5~20ms RTT. Starlink/OneWeb.
  - MEO: 8000~20000km. 100ms RTT. O3b.
  - GEO: 36000km. 540ms RTT.
- **과제**:
  - 긴 전파지연 → HARQ 타이머 확장.
  - 도플러 편이 → UE/위성 보정.
  - 빔 트래킹 → 셀 재구성.
- **이용**:
  - 배 ·비행기 연결.
  - 재난지 커버리지.
  - D2D-to-satellite (Rel-18 Study).""")

add("adv", "v2x_c", "C-V2X 요약",
    """C-V2X (Cellular V2X):
- **Rel-14 LTE-V2X**: PC5 sidelink(직접통신) + Uu(인프라).
- **Rel-16 NR V2X**: 저지연, 고신뢰. 그룹캐스트·유니캐스트.
- **모드**:
  - Mode 1: gNB 스케줄 (SL 자원 할당).
  - Mode 2: UE 자율 선택.
- **어플리케이션**:
  - Forward Collision Warning.
  - Cooperative Adaptive Cruise Control.
  - Intersection Movement Assist.
  - Platooning.
- **주파수**: ITS 대역 5.9GHz (미국), 일부 국가 시험 중.""")

add("adv", "positioning_5g", "5G 포지셔닝",
    """5G Rel-16 이후 sub-meter 정확도 포지셔닝.
- **측정 신호**:
  - DL-PRS (Positioning Reference Signal).
  - UL-SRS.
- **측정 방법**:
  - DL-TDOA: 다중 gNB PRS 수신 시각차.
  - UL-TDOA: UE SRS gNB 수신차.
  - Multi-RTT: 왕복 시간.
  - DL-AoD / UL-AoA.
  - E-CID (Enhanced Cell ID).
- **목표 정확도**:
  - Rel-16: 수평 3m (80%), 수직 3m.
  - Rel-17: 수평 1m 실내, 10cm 산업 IoT.
  - Rel-18: ±0.5m.

LCS 서버(5GC LMF)가 측정 집계 및 포지션 계산.""")

add("adv", "ran_energy_saving", "RAN 에너지 절약 기법",
    """- **Cell DTX**: UE 없을 때 간헐 송신.
- **Symbol Shutdown**: TDD 프레임 내 일부 심볼 PA off (10~30% 전력).
- **Carrier Shutdown**: 보조 캐리어 야간 종료.
- **Massive MIMO Port Thinning**: 64T → 16T 시간대별 전환.
- **Cell Sleep**: 전체 셀 off, 인접 셀이 커버리지 확장.
- **Advanced Sleep Modes (ASM)**:
  - ASM1: 심볼 단위 off (10us).
  - ASM2: 슬롯 (ms).
  - ASM3: 서브프레임 (10ms).
  - ASM4: 캐리어 (분).

**O-RAN rApp**: Non-RT RIC이 일간 트래픽 학습으로 정책 자동 생성.""")

# ======================================================================
# 저장
# ======================================================================
def main() -> int:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    written = 0
    by_cat: dict[str, int] = {}
    for fname, cat, content in DOCS:
        path = OUT_DIR / fname
        path.write_text(content, encoding="utf-8")
        written += 1
        by_cat[cat] = by_cat.get(cat, 0) + 1
    print(f"✓ Textbook fixtures written: {written} files → {OUT_DIR}")
    for cat, n in sorted(by_cat.items()):
        print(f"    {cat}: {n}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
