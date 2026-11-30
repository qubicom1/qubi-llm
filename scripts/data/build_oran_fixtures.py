#!/usr/bin/env python3
"""O-RAN Alliance 핵심 규격 요약 fixture 생성.

O-RAN WG1~WG11 + SMO + TIFG 주요 주제를 고품질 요약 문서로 작성하여
`data/raw/oran/`에 저장한다. 인덱싱 시 파일명 prefix(oran_wgN_*)로부터
spec 필드를 매핑하여 Milvus에 저장하고, RAG 검색 및 L3 검증에 활용한다.

기술적 사실만 작성. 세부 버전/섹션 번호는 변동성이 높으므로 상위 개념 위주로.
"""

from __future__ import annotations

from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]
OUT_DIR = PROJECT_ROOT / "data" / "raw" / "oran"


def doc(filename: str, title: str, content: str) -> tuple[str, str]:
    body = f"""# {title}

{content.strip()}
"""
    return filename, body


FIXTURES: list[tuple[str, str]] = []

# ======================================================================
# WG1 — Use Cases and Overall Architecture
# ======================================================================
FIXTURES.append(doc(
    "oran_wg1_architecture_overview.txt",
    "O-RAN 전체 아키텍처 개요 (WG1)",
    """
**Spec reference**: O-RAN.WG1.OAD (O-RAN Architecture Description)

O-RAN Alliance의 전체 아키텍처는 개방성(openness), 인텔리전스(intelligence), 가상화(virtualization)라는 세 가지 원칙 위에 구축된다. 핵심 구성 요소:

1. **Service Management and Orchestration (SMO)**: 전체 RAN 도메인의 관리·조정 프레임워크
2. **Non-RT RIC**: Non-Real-Time RAN Intelligent Controller. 시간 척도 >1초. SMO 내부에 위치.
3. **Near-RT RIC**: Near-Real-Time RAN Intelligent Controller. 시간 척도 10ms~1s.
4. **O-CU (O-RAN Central Unit)**: gNB-CU 기능. CU-CP와 CU-UP로 분리.
5. **O-DU (O-RAN Distributed Unit)**: gNB-DU 기능. High-PHY/MAC/RLC 담당.
6. **O-RU (O-RAN Radio Unit)**: Low-PHY/RF 담당.
7. **O-Cloud**: 가상화 인프라 (일반적으로 Kubernetes 기반).

주요 개방 인터페이스: A1 (Non-RT ↔ Near-RT RIC), E2 (Near-RT RIC ↔ O-CU/O-DU), O1 (SMO ↔ 관리 대상 NF), O2 (SMO ↔ O-Cloud), Open Fronthaul (O-DU ↔ O-RU, 7-2x split).

3GPP 아키텍처(TS 38.401, TS 38.410)와의 차이점은 RIC 도입과 Open FH 7-2x 분할 표준화이다.
""",
))

FIXTURES.append(doc(
    "oran_wg1_interfaces_summary.txt",
    "O-RAN 개방 인터페이스 요약 (WG1)",
    """
**Spec reference**: O-RAN.WG1.OAD

O-RAN은 3GPP가 명시하지 않은 RAN 내부 인터페이스를 개방한다.

| 인터페이스 | 위치 | 소관 WG | 목적 |
|------------|------|---------|------|
| A1         | Non-RT RIC ↔ Near-RT RIC | WG2 | Policy, Enrichment Information |
| E2         | Near-RT RIC ↔ O-CU/O-DU/O-eNB | WG3 | Control, Subscription, KPI Reporting |
| O1         | SMO ↔ O-RAN 관리 대상 NF | WG10 | FCAPS (Fault/Config/Accounting/Performance/Security) |
| O2         | SMO ↔ O-Cloud | WG6 | IMS(Infrastructure)와 DMS(Deployment) 관리 |
| Open FH (7-2x) | O-DU ↔ O-RU | WG4 | Low-PHY 분할 전송 (CUS-Plane/M-Plane/S-Plane) |
| Y1         | Near-RT RIC ↔ 소비자 | WG3 | RAN Analytics Information |

3GPP 인터페이스(F1/E1/Xn/NG)는 유지되며, O-RAN WG5가 프로파일을 정의한다.
""",
))

FIXTURES.append(doc(
    "oran_wg1_use_cases.txt",
    "O-RAN 대표 유스케이스 (WG1)",
    """
**Spec reference**: O-RAN.WG1.Use-Cases-Detailed-Specification

WG1은 RIC 기반 최적화의 레퍼런스 유스케이스를 정의한다.

1. **Traffic Steering**: QoS/부하 기반 셀 간 이동 유도. xApp/rApp이 A3 오프셋이나 CIO(Cell Individual Offset)를 동적으로 조정.
2. **QoE 최적화**: xApp이 비디오 스트리밍/AR 트래픽의 체감 품질을 모니터링하여 스케줄링 가중치 조정.
3. **Massive MIMO Beamforming Optimization**: rApp이 장기 트래픽 패턴으로 그리드 of beams 설정을 최적화.
4. **RAN Slicing SLA Assurance**: 슬라이스별 SLA 위반 감지와 자원 재할당.
5. **Energy Saving**: 셀 셧다운/심볼 셧다운/Cell DTX 조합.
6. **Anomaly Detection**: KPI 이상 탐지 → 자동 완화.
7. **V2X Handover Management**: 고속 이동 환경 핸드오버 최적화.
8. **NR-U Interference Coordination**: 비면허 대역 간섭 완화.

각 유스케이스는 필요한 E2 Service Model(KPM/RC/NI/CCC)과 A1 policy type을 명시한다.
""",
))

# ======================================================================
# WG2 — Non-RT RIC / A1
# ======================================================================
FIXTURES.append(doc(
    "oran_wg2_non_rt_ric.txt",
    "Non-RT RIC 아키텍처와 rApp (WG2)",
    """
**Spec reference**: O-RAN.WG2.Non-RT-RIC-ARCH

Non-RT RIC은 SMO 프레임워크 내부의 기능으로 1초 이상의 시간 척도에서 RAN 최적화를 수행한다. 주 구성 요소:

- **rApp Platform**: rApp의 수명주기 관리, 카탈로그, 배포
- **AI/ML Workflow**: 모델 학습, 검증, 배포, 모니터링 파이프라인
- **Enrichment Information (EI) Coordinator**: 외부 데이터(날씨, GIS, 사용자 프로필) 통합
- **A1 Policy Management Function (A1-PMF)**: Policy 생성/배포 및 Near-RT RIC으로 송신

rApp은 하나 이상의 A1 policy, O1 config change, 또는 R1 interface 호출로 결과를 산출한다. 대표 rApp:
- Traffic Steering Optimizer
- Energy Saving Optimizer
- Anomaly Detector
- RAN Slice SLA Manager

R1 인터페이스는 rApp과 Non-RT RIC 서비스(데이터, 관리) 간 API를 정의한다.
""",
))

FIXTURES.append(doc(
    "oran_wg2_a1_interface.txt",
    "A1 인터페이스 상세 (WG2)",
    """
**Spec reference**: O-RAN.WG2.A1AP, O-RAN.WG2.A1TD

A1은 Non-RT RIC과 Near-RT RIC 사이를 잇는 개방 인터페이스다. HTTPS + JSON 기반 REST API.

A1에는 세 가지 서비스가 있다.

1. **A1-P (Policy)**: Non-RT RIC → Near-RT RIC로 선언형 정책 배포. 예: "슬라이스 A의 PRB 할당량을 20% 이상 유지하라." Policy Type 과 Policy Instance 계층 구조.
2. **A1-EI (Enrichment Information)**: 외부에서 수집한 데이터를 Near-RT RIC이 소비하도록 제공. 예: 날씨, 이벤트 혼잡 예측.
3. **A1-ML**: AI/ML 모델 수명주기 관리. 모델 배포/갱신/철회.

Policy Type은 JSON Schema로 정의되며, Near-RT RIC은 수용 가능한 type을 선언한다. Policy 충돌 시 Near-RT RIC의 Conflict Mitigation 기능이 우선순위를 결정한다.
""",
))

FIXTURES.append(doc(
    "oran_wg2_rapp_framework.txt",
    "rApp 프레임워크와 R1 (WG2)",
    """
**Spec reference**: O-RAN.WG2.R1AP, O-RAN.WG2.R1-GAP

rApp은 Non-RT RIC 위에서 동작하는 비실시간 애플리케이션으로, 분 단위 이상의 주기로 RAN 최적화 로직을 수행한다. 주요 특징:

- **Lifecycle**: Onboard → Instantiate → Start → Update → Stop → Decommission
- **R1 Services**: data-management, AI/ML-workflow, A1-related, O1-related, registration/discovery
- **Catalog**: rApp 등록/발견을 위한 표준 카탈로그 API
- **Containerization**: 대부분 컨테이너(OCI 이미지)로 패키징, SMO O-Cloud 상에서 배포

rApp은 3GPP Management Interface(O1) 와 A1을 모두 활용할 수 있어, SMO-level 전역 최적화와 Near-RT 제어를 결합할 수 있다.
""",
))

# ======================================================================
# WG3 — Near-RT RIC / E2
# ======================================================================
FIXTURES.append(doc(
    "oran_wg3_near_rt_ric.txt",
    "Near-RT RIC 아키텍처와 xApp (WG3)",
    """
**Spec reference**: O-RAN.WG3.RICARCH

Near-RT RIC은 10ms~1s의 시간 척도에서 O-CU/O-DU(그리고 선택적으로 O-eNB)를 제어한다. 핵심 기능 구성:

- **xApp Subsystem**: xApp 등록, 생명주기, 메시지 라우팅
- **E2 Termination**: E2AP 연결 종결, ASN.1 디코딩
- **Subscription Management**: xApp의 E2 subscription 관리
- **Conflict Mitigation**: 여러 xApp이 같은 파라미터를 조작할 때 충돌 조정
- **Shared Data Layer (SDL)**: Redis 기반 키값 저장소, xApp 간 상태 공유
- **A1 Termination**: Non-RT RIC 정책 수신

xApp은 일반적으로 컨테이너로 배포되며, E2 subscription을 통해 KPI/이벤트를 수신하고 E2 CONTROL 또는 E2 POLICY 메시지로 제어한다.
""",
))

FIXTURES.append(doc(
    "oran_wg3_e2ap.txt",
    "E2AP 프로토콜 (WG3)",
    """
**Spec reference**: O-RAN.WG3.E2AP

E2AP(E2 Application Protocol)는 Near-RT RIC과 E2 노드(O-CU-CP/O-CU-UP/O-DU/O-eNB) 간의 ASN.1 기반 시그널링 프로토콜이다. SCTP over IP 위에서 동작.

**주요 절차(Elementary Procedures)**:
- **E2 Setup**: E2 노드가 Near-RT RIC에 연결하고 지원하는 RAN Function 목록 광고
- **RIC Subscription**: xApp이 특정 RAN Function의 이벤트/보고를 구독
- **RIC Indication**: E2 노드가 구독에 대한 보고 송신 (REPORT 또는 INSERT 스타일)
- **RIC Control**: xApp이 특정 동작을 지시 (policy 또는 action 명령)
- **RIC Service Update**: RAN Function 목록 변경 통지
- **Reset**: 비동기 상태 재동기화

모든 제어·보고 의미론은 E2SM(E2 Service Model)으로 분리되어 있어, E2AP는 전송 컨테이너만 담당한다.
""",
))

FIXTURES.append(doc(
    "oran_wg3_e2sm_kpm.txt",
    "E2SM-KPM 서비스 모델 (WG3)",
    """
**Spec reference**: O-RAN.WG3.E2SM-KPM

E2SM-KPM(Key Performance Measurement)은 E2 노드가 표준 KPI를 Near-RT RIC에 주기적으로 보고하기 위한 서비스 모델이다. REPORT 스타일만 지원(CONTROL 없음).

**보고 단위**: Cell, UE, slice, QoS flow, bearer.
**주요 KPI**: 3GPP TS 28.552 측정을 기반으로 한다.
- DRB.PrbUsedDl/Ul
- DRB.UEThpDl/Ul
- RRC.ConnMean
- RACH.Success
- HO.ExecSuccess / HO.PrepFailure
- QosFlow.PdcpPduVolumeDl/Ul

**보고 스타일**: 5종 정의 (주기적, 이벤트 트리거, 조건부 등).

xApp은 KPM subscription을 걸어 실시간 대시보드, ML 학습 데이터, 정책 결정 근거를 확보한다.
""",
))

FIXTURES.append(doc(
    "oran_wg3_e2sm_rc.txt",
    "E2SM-RC 서비스 모델 (WG3)",
    """
**Spec reference**: O-RAN.WG3.E2SM-RC

E2SM-RC(RAN Control)는 xApp이 RAN 제어 동작을 직접 수행할 수 있도록 하는 서비스 모델이다. REPORT + INSERT + CONTROL + POLICY 스타일 모두 지원.

**대표 제어 동작**:
- Handover 제어 (UE의 핸드오버 결정을 xApp이 재정의)
- QoS flow mapping 조정
- DRB QoS 파라미터 수정
- Dual Connectivity 설정
- RRC 상태 전이 제어
- Radio resource allocation policy 설정
- Traffic steering / slice-aware scheduling

제어 요청은 RIC Control Request로 전송되며 E2 노드는 RIC Control Acknowledge로 응답한다. 정책성 긴 시간 제어는 POLICY 스타일로 등록한다.
""",
))

FIXTURES.append(doc(
    "oran_wg3_e2sm_ni.txt",
    "E2SM-NI 서비스 모델 (WG3)",
    """
**Spec reference**: O-RAN.WG3.E2SM-NI

E2SM-NI(Network Interface)는 3GPP 표준 인터페이스(F1AP, E1AP, XnAP, NGAP, X2AP, S1AP)의 메시지 모니터링 및 기록을 위한 서비스 모델이다. REPORT + INSERT 스타일.

**용도**:
- xApp이 원시 3GPP 시그널링 메시지를 관찰하여 이상 탐지, 장애 분석 수행
- RRM 동작을 추론하기 위한 call trace 수집
- 표준 인터페이스 동작을 기반으로 한 AI/ML 학습 데이터 확보

메시지 필터링을 통해 특정 절차(예: Handover Request, PDU Session Resource Setup)만 선택적으로 구독 가능. 성능 영향을 피하기 위해 샘플링 설정이 중요하다.
""",
))

FIXTURES.append(doc(
    "oran_wg3_e2sm_ccc.txt",
    "E2SM-CCC 서비스 모델 (WG3)",
    """
**Spec reference**: O-RAN.WG3.E2SM-CCC

E2SM-CCC(Cell Configuration and Control)는 셀 단위 설정을 xApp이 조회·변경할 수 있도록 하는 서비스 모델이다. REPORT + CONTROL 스타일.

**주요 설정 대상**:
- O-CU-CP 측: Neighbor Cell Relation (NCRT), RRM Policy Ratio, 핸드오버 파라미터
- O-CU-UP 측: QoS flow 매핑, PDU session 리소스 프로파일
- O-DU 측: 셀 활성화/비활성화, NR carrier 파라미터, SSB 버스트 설정

O1 인터페이스가 비실시간/정적 설정을 담당하는 반면, E2SM-CCC는 초 단위로 셀 설정을 동적으로 조정한다. Traffic Steering, Energy Saving 유스케이스에서 자주 쓰인다.
""",
))

FIXTURES.append(doc(
    "oran_wg3_xapp_lifecycle.txt",
    "xApp 수명주기와 충돌 완화 (WG3)",
    """
**Spec reference**: O-RAN.WG3.RICARCH

xApp 수명주기: Onboard → Deploy → Register → Subscribe → Run → Unsubscribe → Undeploy.

**Onboarding**: xApp 설명자(descriptor)를 Near-RT RIC 또는 SMO 카탈로그에 등록. 컨테이너 이미지 + 메타데이터.

**Registration**: xApp은 기동 시 RIC framework에 자신을 등록하고, 처리할 수 있는 E2SM RAN Function과 A1 policy type을 신고한다.

**Conflict Mitigation**: 두 xApp이 같은 파라미터(예: HO A3 offset)를 동시에 조작하려 할 때, Conflict Mitigation Component(CMC)가 우선순위/정책/시간 분할 규칙으로 조정한다. 크게 **direct conflict**(같은 파라미터), **indirect conflict**(다른 파라미터지만 같은 KPI 영향), **implicit conflict**(상태 영향)으로 분류된다.

xApp SDK는 C++/Go/Python으로 제공되어 SDL, RMR(RIC Message Router), A1/E2 클라이언트 스텁을 포함한다.
""",
))

# ======================================================================
# WG4 — Open Fronthaul
# ======================================================================
FIXTURES.append(doc(
    "oran_wg4_open_fh_overview.txt",
    "Open Fronthaul 7-2x Split 개요 (WG4)",
    """
**Spec reference**: O-RAN.WG4.CUS, O-RAN.WG4.MP

Open Fronthaul은 O-DU와 O-RU 사이를 잇는 개방 인터페이스로, 3GPP Option 7-2x 분할을 채택한다. RF(Low-PHY) 처리는 O-RU가, 나머지 PHY/MAC/RLC/PDCP는 O-DU가 담당한다.

**7-2x 분할 장점 (vs CPRI)**:
- 대역폭 요구량이 낮음 (IQ 샘플의 frequency-domain 전송)
- 스펙트럼 효율(100MHz 5G NR)에도 10GbE~25GbE 링크로 충분
- 벤더 중립적 (Ethernet/eCPRI 기반)

**세 개의 전송 플레인**:
1. **CUS-Plane (C/U/S)**: Control-plane (비인 라인), User-plane (IQ 데이터), Synchronization-plane
2. **M-Plane**: Management (NETCONF/YANG)
3. **S-Plane**: 별도로 시간/주파수 동기화 (PTP/SyncE, IEEE 1588v2)

전송은 eCPRI 또는 IEEE 1914.3 RoE 위에 실린다.
""",
))

FIXTURES.append(doc(
    "oran_wg4_cus_plane.txt",
    "CUS-Plane 상세 (WG4)",
    """
**Spec reference**: O-RAN.WG4.CUS.0

CUS-Plane은 사용자 데이터와 실시간 제어의 전송 플레인이다. 프로토콜 스택: Ethernet/VLAN → eCPRI → O-RAN CUS 애플리케이션 레이어.

**U-Plane**: UL/DL IQ 샘플. frequency-domain 샘플로 전송되어 CPRI 대비 대역 절감.
**C-Plane**: 각 슬롯/심볼의 스케줄링 정보(Section Type 0/1/3/5/6 등)를 미리 전달. 슬롯 경계 이전에 도착해야 UL 수신 윈도우 설정 가능.
**S-Plane**: PTP sync 메시지(별도 논의, S-Plane 문서 참조).

**Category A/B**:
- Category A: O-RU는 간단 전처리만. precoding, beamforming weight 계산은 O-DU.
- Category B: O-RU가 channel filter, precoding, MU-MIMO weight의 일부를 수행.

**타이밍 요구**: T_12, T_34 등의 window 파라미터로 O-DU↔O-RU 간 전송/처리 지연 버짓을 정의한다. 100us 수준의 단방향 지연을 유지해야 한다.
""",
))

FIXTURES.append(doc(
    "oran_wg4_m_plane.txt",
    "M-Plane (Management) (WG4)",
    """
**Spec reference**: O-RAN.WG4.MP

M-Plane은 O-RU의 관리(FCAPS) 인터페이스로 NETCONF over SSH/TLS + YANG 모델을 사용한다.

**두 가지 아키텍처 모델**:
1. **Hierarchical**: SMO ↔ O-DU ↔ O-RU. O-DU가 중계.
2. **Hybrid**: SMO ↔ O-RU 직접 연결 (NETCONF 세션) + O-DU ↔ O-RU CUS-Plane.

**YANG 모델 카테고리**:
- `o-ran-hardware` — 하드웨어 인벤토리, 센서
- `o-ran-interfaces` — 물리/논리 인터페이스
- `o-ran-sync` — 동기화 상태
- `o-ran-uplane-conf` — U-Plane 구성
- `o-ran-performance-management` — 성능 관리
- `o-ran-fm` — Fault Management (Alarm)
- `o-ran-software-management` — 소프트웨어 이미지/활성화
- `o-ran-file-management` — 로그/리포트 업·다운로드

초기 연결 시 Call Home(NETCONF) 또는 DHCP 기반 절차가 사용된다.
""",
))

FIXTURES.append(doc(
    "oran_wg4_s_plane.txt",
    "S-Plane (Synchronization) (WG4)",
    """
**Spec reference**: O-RAN.WG4.CUS (S-Plane 부분)

S-Plane은 O-DU와 O-RU 간 주파수·위상 동기화를 담당한다. 5G TDD 셀은 일반적으로 ±1.5us 셀 간 위상 동기를 요구한다.

**주 사용 기술**:
- **PTP (IEEE 1588v2)**: Precision Time Protocol. G.8275.1/G.8275.2 Telecom Profile 사용.
- **SyncE (ITU-T G.8262)**: 물리 계층 주파수 동기화.
- **GNSS (GPS/GNSS)**: 1차 기준 클럭 (master clock).

**동기 구성 (LLS-Cx)**:
- **LLS-C1**: O-RU가 PTP GM(GrandMaster)으로부터 직접 동기.
- **LLS-C2**: O-DU가 Boundary Clock 역할, O-RU는 O-DU에서 동기 수신.
- **LLS-C3**: 네트워크 PRTC → 여러 BC 경유 O-RU.
- **LLS-C4**: O-RU 자체 GNSS.

**T-TSC/T-GM** 노드 프로파일을 준수해야 한다.
""",
))

FIXTURES.append(doc(
    "oran_wg4_lls_splits.txt",
    "Lower Layer Split 옵션 (WG4)",
    """
**Spec reference**: O-RAN.WG4.LLS-Usecases, O-RAN.WG4.CUS.0

O-RAN WG4가 표준화한 3GPP Option 7-2x 외에도 여러 LLS 변형이 존재한다.

- **Option 8 (CPRI)**: 완전 time-domain IQ. 대역폭 수십 Gbps. 레거시.
- **Option 7-3**: FFT/IFFT 이후 channel estimation 전. 7-2x보다 더 O-RU 쪽에 많은 기능.
- **Option 7-2x** (O-RAN 표준): precoding 이후 frequency-domain IQ. Category A/B로 세분.
- **Option 7-1**: LDPC 이후. O-RU가 거의 full PHY.
- **Option 6 (MAC-PHY)**: PHY 전체가 O-RU.

Option 선택 트레이드오프: O-RU 복잡도 vs 대역폭 vs 기능 유연성. O-RAN은 다중 벤더 상호운용성을 위해 7-2x를 채택.
""",
))

# ======================================================================
# WG5 — Architecture
# ======================================================================
FIXTURES.append(doc(
    "oran_wg5_open_f1_x2.txt",
    "Open F1/Xn/X2 인터페이스 프로파일 (WG5)",
    """
**Spec reference**: O-RAN.WG5.C.1-Profile

WG5는 3GPP 표준(F1AP TS 38.473, E1AP TS 38.463, XnAP TS 38.423, X2AP TS 36.423, NGAP TS 38.413)을 기반으로 **상호운용 프로파일**을 정의한다. 새로운 프로토콜을 만들지 않고 기존 3GPP 메시지 옵션 중 필수/선택 항목을 명시한다.

**프로파일 예시**:
- F1-C: O-CU-CP ↔ O-DU. RRC 전달, UE context 관리.
- F1-U: O-CU-UP ↔ O-DU. GTP-U 기반 사용자 데이터.
- E1: O-CU-CP ↔ O-CU-UP. 베어러 컨텍스트.
- Xn: gNB ↔ gNB. 핸드오버/이동성.

프로파일 문서는 기능 필수성, 메시지 필드 지원도, 특정 RAN 배포 모델(콜로케이션/비콜로케이션, 고속 HO)에 대한 제약을 다룬다.
""",
))

# ======================================================================
# WG6 — O-Cloud
# ======================================================================
FIXTURES.append(doc(
    "oran_wg6_ocloud_architecture.txt",
    "O-Cloud 아키텍처 (WG6)",
    """
**Spec reference**: O-RAN.WG6.CLDARCH

O-Cloud는 O-RAN 네트워크 기능(O-CU/O-DU/Near-RT RIC 등)을 호스팅하는 가상화 인프라다. 기본 가정:

- **Cloud-native**: Kubernetes(CNCF) 기반 컨테이너 오케스트레이션
- **Hardware abstraction**: CPU, GPU, FPGA, SmartNIC, TSN NIC 등 이기종 액셀러레이터 지원
- **Multi-tenancy**: 다수의 NF를 단일 클러스터에 공존 가능
- **Geographic distribution**: Edge(O-DU), Regional(O-CU/Near-RT RIC), Central(Non-RT RIC/SMO)

**Deployment Flavor**: Bare-metal K8s, VM 위 K8s, 혹은 특수 RAN 최적 Kubernetes 배포판(예: 실시간 kernel, SR-IOV, DPDK 지원).

**성능 요구**: O-DU는 10us 단위 결정론적 지연을 요구하므로 CPU 코어 고정(isolcpus), HugePages, PTP 하드웨어 타임스탬핑이 필수.
""",
))

FIXTURES.append(doc(
    "oran_wg6_o2_interface.txt",
    "O2 인터페이스 (WG6)",
    """
**Spec reference**: O-RAN.WG6.O2-GA&P

O2는 SMO와 O-Cloud를 잇는 인터페이스로 두 개의 서비스로 나뉜다.

1. **O2ims (Infrastructure Management Services)**:
   - 하드웨어 인벤토리, 자원 풀, 가용량 조회
   - 결함/성능 이벤트 구독
   - 배포 관리자에게 할당 가능한 자원 목록 제공

2. **O2dms (Deployment Management Services)**:
   - NF 패키지 onboarding, 배포, 업그레이드, 종료
   - Helm 차트 기반 배포 모델
   - Day-0/Day-1/Day-2 구성 단계

모두 RESTful HTTPS + JSON API로 정의된다. ETSI NFV MANO, K8s API, O-Cloud 특정 확장을 조합한 형태이다.
""",
))

FIXTURES.append(doc(
    "oran_wg6_cnf_containerization.txt",
    "CNF 컨테이너화와 RAN 최적화 (WG6)",
    """
**Spec reference**: O-RAN.WG6.ORCH-USE-CASES

O-RAN NF는 CNF(Cloud-Native Network Function) 형태로 컨테이너화된다. RAN 최적화 요구사항:

- **실시간 리눅스 커널**: PREEMPT_RT 혹은 low-latency 설정, O-DU 슬롯 경계 준수
- **CPU Pinning**: `taskset` 또는 K8s `cpuManagerPolicy=static`. 전용 코어에 L1/L2 스레드 고정
- **HugePages**: 2MB/1GB 페이지로 TLB 미스 감소
- **SR-IOV / DPDK**: 커널 네트워크 스택 우회, userspace packet processing
- **PTP Hardware Timestamping**: NIC 수준 타임스탬프 (IEEE 1588)
- **Accelerator Passthrough**: FEC(LDPC/Polar) 가속을 위한 FPGA/eASIC PCIe 장치 노출

대표 런타임: kubelet + containerd + multus + SR-IOV CNI + NUMA-aware scheduler.
""",
))

# ======================================================================
# WG7 — Hardware Reference
# ======================================================================
FIXTURES.append(doc(
    "oran_wg7_hw_reference.txt",
    "O-RAN 하드웨어 레퍼런스 디자인 (WG7)",
    """
**Spec reference**: O-RAN.WG7.IPC-HRD

WG7은 화이트박스 하드웨어 레퍼런스 디자인을 공개한다. 목적은 O-RU/O-DU 하드웨어의 벤더 중립성과 생산 비용 감소.

**대표 레퍼런스**:
- **Outdoor Macro O-RU**: 4T4R/8T8R/32T32R/64T64R Massive MIMO 라디오. 3.5GHz n77/n78, 28GHz n257/n258 지원.
- **Indoor Pico O-RU**: 2T2R 수준의 실내 소형 라디오.
- **Open Hardware White-box Server**: x86/ARM 기반 COTS 서버 + FPGA/eASIC 액셀러레이터 카드.

**모듈 분리**: Common Public Radio Module(CPRM), FPGA 기반 L1 가속, Baseband 카드, Power Module.

**OCP (Open Compute Project)** 디자인과 정합성을 유지하여 데이터센터급 운용성과 통합된다.
""",
))

# ======================================================================
# WG10 — OAM / O1
# ======================================================================
FIXTURES.append(doc(
    "oran_wg10_oam_architecture.txt",
    "O-RAN OAM 아키텍처 (WG10)",
    """
**Spec reference**: O-RAN.WG10.OAM-Architecture

WG10은 SMO 산하에서 관리 기능을 정의한다. FCAPS 카테고리:

- **Fault Management**: 알람 수집, 상관 분석, 근본 원인 분석
- **Configuration Management**: NETCONF 기반 구성 변경, Day-1 config
- **Accounting Management**: 자원 사용 기록
- **Performance Management**: KPI 수집(3GPP TS 28.552), 대시보드, 트렌드
- **Security Management**: 증명서 관리, 접근 제어, 감사

관리 대상: O-CU, O-DU, O-RU, Near-RT RIC, O-Cloud.

O1은 SMO ↔ NF 간 단일 관리 인터페이스 표준으로, NETCONF + YANG, VES(VNF Event Streaming) 이벤트 스트림, FTPES 파일 전송을 조합한다.
""",
))

FIXTURES.append(doc(
    "oran_wg10_o1_interface.txt",
    "O1 인터페이스 상세 (WG10)",
    """
**Spec reference**: O-RAN.WG10.O1-Interface

O1은 SMO와 모든 O-RAN 관리 대상 NF 사이의 통합 관리 인터페이스다.

**구성 요소**:
1. **NETCONF + YANG**: 설정 및 상태 조회. 3GPP SA5 YANG 모델(예: `_3gpp-nr-nrm-gnbfunction`) + O-RAN 확장 모델.
2. **VES (VNF Event Streaming)**: 실시간 이벤트/알람. HTTP JSON.
3. **File Management**: FTPES/SFTP 로 성능 파일, 추적 파일 업·다운로드.
4. **Heartbeat**: 주기적 생존 신호.

**3GPP vs O-RAN 관계**: 3GPP SA5가 정의한 TS 28.541(NRM), TS 28.552(성능 측정), TS 28.622(generic YANG)를 O1이 채택하고, O-RAN 고유 항목(예: xApp 관리, rApp 관리)을 확장한다.

O1은 FCAPS 전체를 지원하며, CM dynamic/static 구분, PM granularity period 설정, FM severity 수준 등을 표준화한다.
""",
))

# ======================================================================
# WG11 — Security
# ======================================================================
FIXTURES.append(doc(
    "oran_wg11_security_framework.txt",
    "O-RAN 보안 프레임워크 (WG11)",
    """
**Spec reference**: O-RAN.WG11.Security-Requirements-Specifications

WG11은 O-RAN 전반의 보안 위협 모델과 대응 요구사항을 정의한다.

**위협 카테고리**:
- 공급망 위협 (악성 펌웨어/라이브러리)
- 인터페이스 변조 (MITM on A1/E2/O1/O2/OFH)
- 미인증 xApp/rApp으로 인한 악성 정책
- 자원 격리 실패 (multi-tenant O-Cloud)
- DoS 공격 (E2AP flooding 등)

**핵심 요구사항**:
1. 모든 인터페이스는 상호 인증(mTLS 또는 IPSec) 기본
2. xApp/rApp은 서명된 이미지와 attestation 필요
3. 감사 로그 불변성 보장
4. RBAC(Role-Based Access Control) 강제
5. Key Management: 중앙 집중 PKI, 키 순환 주기 정의
6. Secure boot + measured boot

공격 표면이 3GPP 전통 RAN보다 넓기 때문에 Zero Trust 원칙이 권고된다.
""",
))

FIXTURES.append(doc(
    "oran_wg11_interface_security.txt",
    "O-RAN 인터페이스별 보안 (WG11)",
    """
**Spec reference**: O-RAN.WG11.Security-Protocols-Specifications

각 O-RAN 인터페이스의 기본 보안 방법:

| 인터페이스 | 보안 프로토콜 | 인증 |
|------------|---------------|------|
| A1         | TLS 1.2/1.3   | mTLS + OAuth2 (option) |
| E2         | IPSec 또는 DTLS | X.509 인증서 |
| O1         | TLS (NETCONF over SSH) | SSH key + 인증서 |
| O2         | TLS 1.2/1.3   | mTLS |
| Open FH M-Plane | SSH/TLS | 인증서 |
| Open FH CUS-Plane | MACsec (IEEE 802.1AE) 권고 | 프리셰어 키/인증서 |

**MACsec**: CUS-Plane은 실시간 저지연 요구로 IPSec 대신 L2 암호화 채택.

**인증서 배포**: EST(Enrollment over Secure Transport) 또는 CMPv2 기반 자동화 권고. 키 순환은 90일 이내 기본.
""",
))

FIXTURES.append(doc(
    "oran_wg11_zero_trust.txt",
    "O-RAN Zero Trust (WG11)",
    """
**Spec reference**: O-RAN.WG11.ZTA-TR

Zero Trust 원칙을 O-RAN에 적용:

1. **명시적 검증**: 모든 요청에 대해 신원/상태/컨텍스트 검증. 네트워크 위치만으로 신뢰하지 않는다.
2. **최소 권한**: xApp/rApp/관리자에게 필요한 최소 권한만 부여.
3. **침해 가정(Assume Breach)**: 내부도 외부처럼 설계. 세분화된 격리(namespace, CNI network policy).

**구현 요소**:
- Workload Identity (SPIFFE/SPIRE)
- Service Mesh (Istio/Linkerd) 으로 mTLS
- Runtime Attestation
- 인증된 SBOM(Software Bill of Materials)
- Continuous Monitoring, SIEM 연계

O-RAN ZTA는 기존 TLS/IPSec 보안에 추가로 런타임 관찰성(observability)과 동적 정책 집행을 요구한다.
""",
))

# ======================================================================
# SMO
# ======================================================================
FIXTURES.append(doc(
    "oran_smo_overview.txt",
    "SMO (Service Management and Orchestration) 개요",
    """
**Spec reference**: O-RAN.WG1.OAD, ONAP 기반

SMO는 전체 O-RAN 도메인을 관리·조정하는 최상위 프레임워크다. 주요 기능 블록:

- **Non-RT RIC**: AI/ML 기반 최적화 (별도 항목)
- **FCAPS Manager**: O1을 통한 RAN NF 관리
- **O-Cloud Manager**: O2를 통한 인프라 관리
- **Design Time Environment**: rApp 카탈로그, 정책 템플릿, 모델 저장소
- **Run Time Environment**: rApp 실행, 이벤트 처리, 워크플로 엔진

**레퍼런스 구현**: ONAP(Open Network Automation Platform)이 SMO 레퍼런스로 자주 참조된다. 하지만 SMO는 구현 독립적 프레임워크이며, 벤더 특정 구현이 가능하다.

**인터페이스**:
- O1 (RAN NF 관리)
- O2 (O-Cloud 관리)
- A1 (Near-RT RIC에 policy)
- R1 (rApp SDK/API)
""",
))

FIXTURES.append(doc(
    "oran_smo_rapp_deployment.txt",
    "SMO에서 rApp 배포 흐름",
    """
**Spec reference**: O-RAN.WG2.R1-GAP

rApp 배포는 SMO의 Design-time → Run-time 흐름을 따른다.

**Design-time**:
1. rApp 개발자가 컨테이너 이미지 + descriptor (CSAR/Helm chart) 작성
2. Catalog에 onboard
3. 정책 타입, 필요한 R1 서비스, 입력 데이터 스트림 선언

**Run-time**:
1. SMO Orchestrator가 카탈로그에서 rApp 선택
2. O2dms로 O-Cloud에 배포(Helm install)
3. rApp이 R1 registration 수행
4. A1-PMF, O1, AI/ML 서비스 권한 부여
5. rApp이 데이터 수집·정책 배포 시작

**업데이트**: Helm upgrade로 무중단 배포. Canary/Blue-Green 전략.

**모니터링**: VES 이벤트로 rApp 상태 보고, Prometheus/Grafana 통합 권고.
""",
))

# ======================================================================
# TIFG / Testing
# ======================================================================
FIXTURES.append(doc(
    "oran_tifg_testing.txt",
    "O-RAN TIFG와 OTIC 인증 (TIFG)",
    """
**Spec reference**: O-RAN.TIFG.*, OTIC 프로세스

**TIFG (Test and Integration Focus Group)**는 O-RAN 컴포넌트의 상호운용성 시험 스펙을 정의한다.

**OTIC (Open Testing and Integration Center)**는 벤더 독립 시험·인증 기관으로, 세계 여러 도시(예: 베를린, 서울, 도쿄, 신주, 달라스)에 설치되어 있다.

**시험 범위**:
- Conformance Test: 단일 컴포넌트가 스펙 준수 여부
- Interoperability Test (IOT): 이기종 벤더 간 인터페이스 테스트 (예: A벤더 O-DU + B벤더 O-RU)
- End-to-End Test: 전체 RAN 체인(UE ~ Core)
- Security Test: 취약점 스캔, fuzz testing

**Badge(인증마크)** 시스템: 각 인터페이스 별로 통과 여부를 명시하는 공식 배지를 부여한다. 사업자는 배지 보유 벤더만 선택 가능.
""",
))

# ======================================================================
# Cross-cutting / Advanced
# ======================================================================
FIXTURES.append(doc(
    "oran_fronthaul_timing_budget.txt",
    "Fronthaul Timing Budget 상세",
    """
**Spec reference**: O-RAN.WG4.CUS.0, IEEE 1914.1

Open Fronthaul 7-2x의 핵심 제약은 O-DU↔O-RU 왕복 지연이다.

**단방향 지연 한도(권고)**:
- Category A: 75~100us
- Category B: 유사 수준이나 O-RU 처리로 인해 타이트

**지연 기여 요소**:
- 광섬유 전파 지연 (5us/km)
- Ethernet 스위치 지연 (cut-through 스위치 필수)
- O-DU 송신 큐잉 지연
- O-RU 수신 버퍼/FFT 지연

**동기 요구**:
- ±1.5us 셀 간 위상 동기(5G TDD)
- G.8275.1 PTP 프로파일 준수
- GNSS-PRTC → BC chain에서 자릿수당 지터 평가

**IEEE 1914.1 Fronthaul Classification**: Class A/B/C 로 지연 제약 구분.

잘못된 timing window 설정은 UL 샘플 누락 → BLER 상승 → 처리량 저하로 이어진다.
""",
))

FIXTURES.append(doc(
    "oran_ric_control_loops.txt",
    "O-RAN Control Loop 계층",
    """
**Spec reference**: O-RAN.WG1.OAD

O-RAN은 3-tier control loop 구조를 채택한다.

1. **Non-RT Control Loop**: 분/시간 단위. rApp이 A1 policy 또는 O1 config로 영향을 준다. 예: 야간 셀 셧다운 스케줄.
2. **Near-RT Control Loop**: 10ms ~ 1s. xApp이 E2AP로 UE/셀 수준 제어. 예: 트래픽 스티어링.
3. **Real-Time Control Loop**: <10ms. O-CU/O-DU 내부 스케줄러. RIC 외부.

이 계층 분리는 "빠른 것은 로컬로, 느리고 전역적인 것은 중앙으로" 원칙이다. Non-RT는 대규모 데이터로 ML 학습, Near-RT는 경량 결정 모델로 실행, 실시간은 결정론적 scheduler가 담당.

설계 시 유스케이스의 반응 시간 요구를 먼저 결정하고 적절한 loop에 기능을 배치한다.
""",
))

FIXTURES.append(doc(
    "oran_massive_mimo_fh.txt",
    "Massive MIMO와 Open Fronthaul 대역폭",
    """
**Spec reference**: O-RAN.WG4.CUS.0

Massive MIMO O-RU의 fronthaul 대역폭은 RU 구성·분할 옵션에 따라 달라진다.

**예시 산출 (NR 100MHz, 64T64R, Category A, 7-2x)**:
- Layer 수 16, IQ 샘플 압축 9비트 I + 9비트 Q
- 약 20~25 Gbps (양방향 합산 전)

**7-2x Category B**: 더 많은 처리를 O-RU가 담당. 대역폭이 추가로 30~50% 감소 가능.

**CPRI 대비**: 64T64R CPRI는 100+ Gbps 수준이라 실용 불가. 7-2x의 존재 이유.

**eCPRI 압축 프로파일**: Block Float (BF) 9/12/14비트, u-law 압축, mod-compression 등. 압축율 vs 왜곡 trade-off.

**링크 선택**:
- 25GbE SFP28
- 50GbE QSFP28
- 100GbE QSFP-DD (8T8R 고차 MIMO 또는 다중 O-RU aggregation)

압축 프로파일은 O-DU/O-RU 간 M-Plane에서 협상된다.
""",
))

FIXTURES.append(doc(
    "oran_ai_ml_workflow.txt",
    "O-RAN AI/ML Workflow",
    """
**Spec reference**: O-RAN.WG2.AIMLworkflow

AI/ML 모델의 전체 수명주기를 SMO + Non-RT RIC에서 관리:

1. **Data Collection**: O1/VES + E2SM-KPM 스트림 → Data Lake
2. **Data Preparation**: 특성 추출, 레이블링, 품질 검사
3. **Training**: Non-RT RIC AI/ML 워크플로 프레임워크. 전형적으로 PyTorch/TensorFlow 기반.
4. **Validation**: A/B 테스트, offline replay
5. **Deployment**: 모델 이미지를 xApp 또는 rApp 컨테이너로 패키징
6. **Inference**: Near-RT RIC 에서 xApp 실행 (E2 이벤트 기반) 또는 rApp 에서 배치 추론
7. **Monitoring**: 모델 drift 탐지, 재학습 트리거
8. **Retirement**: 모델 버전 관리, rollback

**대표 적용**: Traffic steering 예측, 에너지 소비 예측, 장애 예측, 사용자 QoE 모델.

O-RAN은 AI/ML 인터페이스를 R1 서비스로 노출하여 rApp 간 모델 재사용을 장려한다.
""",
))

FIXTURES.append(doc(
    "oran_traffic_steering_rapp.txt",
    "Traffic Steering rApp + xApp 연계 예시",
    """
**Spec reference**: O-RAN.WG1.Use-Cases, O-RAN.WG3.E2SM-RC

Traffic Steering은 O-RAN 대표 유스케이스로 rApp과 xApp이 협력한다.

**rApp (Non-RT, 분 단위)**:
- 과거 2주 KPI를 분석하여 혼잡 지역 식별
- 혼잡 셀 군집에 대해 A3 오프셋/CIO 범위 정책 생성
- A1 policy로 Near-RT RIC에 배포

**xApp (Near-RT, 10ms~1s)**:
- A1 policy 수신
- E2SM-KPM으로 실시간 부하 모니터링
- 정책 범위 내에서 cell별 CIO 조정
- E2SM-RC 또는 E2SM-CCC로 O-CU/O-DU에 CONTROL 송신

**기대 효과**:
- 핸드오버 실패율 감소 (2~5%p)
- 셀 부하 분산 (표준편차 30% 감소)
- UE 처리량 개선 (edge user 15% 향상)

이 패턴은 "rApp이 정책 가드레일을 설정, xApp이 그 안에서 동작"의 전형이다.
""",
))

FIXTURES.append(doc(
    "oran_energy_saving_usecase.txt",
    "Energy Saving 유스케이스",
    """
**Spec reference**: O-RAN.WG1.Use-Cases, O-RAN.WG3.E2SM-CCC

Energy Saving은 탄소 감축 목표와 OPEX 절감을 위해 주목받는 유스케이스다.

**기법**:
1. **Carrier/Cell Shutdown**: 야간 저부하 시 secondary carrier(예: n78 보조 100MHz)를 끈다.
2. **Symbol Shutdown**: TDD 프레임 내 일부 심볼에서 PA를 끈다(10~30% 전력 절감).
3. **Cell DTX/DRX**: 셀 단위 DRX로 RF 활성 시간 단축.
4. **Massive MIMO Thinning**: 저부하 시 64T64R → 16T16R 전환.

**RIC 역할**:
- rApp: 전일 트래픽 패턴 학습, 셰이핑 정책 산출
- xApp: 실시간 부하 감시, 트래픽 증가 감지 시 복구

**제어 인터페이스**: E2SM-CCC로 셀 ON/OFF, E2SM-RC로 beam 설정 변경.

**주의**: PCI, NCR 상태를 일관성 있게 유지해야 복구 시 빠른 접속이 가능하다. 주변 셀에 커버리지 공백이 생기지 않도록 최소 커버리지 보장 필요.
""",
))

FIXTURES.append(doc(
    "oran_slice_sla_assurance.txt",
    "RAN Slicing SLA Assurance",
    """
**Spec reference**: O-RAN.WG1.Use-Cases, 3GPP TS 28.530

RAN slicing은 하나의 물리 RAN 위에 eMBB, URLLC, mMTC 등 논리적 슬라이스를 제공한다. O-RAN이 제공하는 부가가치:

**SLA 항목**:
- 보장 비트 레이트(GBR)
- 지연(one-way latency)
- 가용성 (99.99% 등)
- 최소 PRB 할당량

**Non-RT 최적화 (rApp)**:
- 슬라이스별 자원 예약 정책 산출 (RRM Policy Ratio)
- 역사적 SLA 위반 패턴 학습

**Near-RT 실행 (xApp)**:
- 슬라이스별 PRB 할당 모니터링 (E2SM-KPM)
- SLA 근접 시 슬라이스 가중치 조정 (E2SM-RC)
- 셀 부하 기반 동적 재할당

**인터페이스 연계**:
- O1: 슬라이스 구성 (TS 28.541 NRM)
- A1: 슬라이스 SLA 정책
- E2SM-CCC: 셀별 RRM policy ratio
""",
))

FIXTURES.append(doc(
    "oran_anomaly_detection_kpi.txt",
    "RIC 기반 Anomaly Detection",
    """
**Spec reference**: O-RAN.WG1.Use-Cases, O-RAN.WG3.E2SM-KPM

RIC은 AI/ML로 KPI 이상 탐지를 수행하여 장애의 사전 징후를 포착한다.

**전형적 KPI 대상**:
- PRB utilization
- HO 실패율
- RRC 연결 실패율 (RRCConnReqSucc)
- PDCP PDU drop ratio
- UL BLER
- RLF 발생률

**탐지 기법**:
- 시계열 이상 탐지 (LSTM, Transformer, Prophet)
- 다변량 이상 탐지 (Isolation Forest, Autoencoder)
- 변화점 탐지 (CUSUM, Bayesian Change-point)

**rApp 흐름**:
1. 과거 데이터로 baseline 학습
2. 실시간 KPI 입력 → anomaly score
3. 임계치 초과 시 티켓 자동 생성 (SMO/NMS 연계)
4. 가능한 경우 auto-remediation xApp 트리거

**False Positive 관리**: 임계치를 시간/요일/이벤트로 컨텍스트화(dynamic thresholding)하여 노이즈 감소.
""",
))

# ======================================================================
# 저장
# ======================================================================
def main() -> int:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    written = 0
    for filename, body in FIXTURES:
        path = OUT_DIR / filename
        path.write_text(body, encoding="utf-8")
        written += 1
    print(f"✓ O-RAN fixtures written: {written} files → {OUT_DIR}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
