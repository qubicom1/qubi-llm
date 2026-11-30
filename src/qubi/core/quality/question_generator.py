"""자가 학습용 질문 자동 생성기.

9 카테고리 × 5 질문/일 × 3 난이도 = 카테고리당 매일 5문제, 총 45문제.
- 기초(basic): 정의/용어/숫자 조회
- 중급(intermediate): 절차/관계/맥락
- 심화(advanced): 트레이드오프/계산/디자인

질문 풀은 정적으로 큐레이션 — 매일 날짜 시드로 셔플하여 동일 풀 내에서
일별 다른 5문제 선택. 카테고리별 분포: 2 basic + 2 intermediate + 1 advanced.
"""

from __future__ import annotations

import datetime
import hashlib
import random
from dataclasses import dataclass


# ----------------------------------------------------------------------
# 카테고리별 질문 풀 (각 12+ 문제, 난이도 분류)
# ----------------------------------------------------------------------
@dataclass
class QuestionTemplate:
    text: str
    category: str
    difficulty: str  # basic | intermediate | advanced


def _tpl(text: str, category: str, difficulty: str) -> QuestionTemplate:
    return QuestionTemplate(text=text, category=category, difficulty=difficulty)


CATEGORIES = [
    "5G_NR", "5G_Core", "O-RAN", "RF",
    "LTE", "6G", "Troubleshooting", "Security", "Energy",
]

QUESTION_POOL: list[QuestionTemplate] = [
    # ── 5G NR ─────────────────────────────────────────────
    _tpl("PRACH preamble 길이 (long/short)는 각각 어떻게 됩니까?", "5G_NR", "basic"),
    _tpl("SSB의 구성 요소(PSS/SSS/PBCH)와 각 역할은?", "5G_NR", "basic"),
    _tpl("BWP(Bandwidth Part)의 정의와 사용 목적은?", "5G_NR", "basic"),
    _tpl("PDCCH의 CORESET와 search space 차이는?", "5G_NR", "basic"),
    _tpl("Numerology(SCS) 옵션과 각각의 슬롯 길이는?", "5G_NR", "intermediate"),
    _tpl("RACH 4-step과 2-step 절차의 차이와 사용 조건은?", "5G_NR", "intermediate"),
    _tpl("HARQ DL/UL 절차의 RV 시퀀스는 어떻게 결정되나요?", "5G_NR", "intermediate"),
    _tpl("CSI-RS 보고에서 Type I와 Type II codebook 차이는?", "5G_NR", "intermediate"),
    _tpl("Conditional Handover와 일반 HO의 latency 차이는?", "5G_NR", "advanced"),
    _tpl("FR2 빔포밍에서 SSB 64개 max sweep 시간 예산을 계산해주세요.", "5G_NR", "advanced"),
    _tpl("Massive MIMO 64T64R에서 hybrid precoding을 적용할 때의 트레이드오프는?", "5G_NR", "advanced"),
    _tpl("URLLC와 eMBB가 동일 셀에서 자원을 공유할 때 PUSCH preemption 절차는?", "5G_NR", "advanced"),

    # ── 5G Core ───────────────────────────────────────────
    _tpl("AMF, SMF, UPF의 각 역할은?", "5G_Core", "basic"),
    _tpl("PDU Session 의 정의와 종류는?", "5G_Core", "basic"),
    _tpl("S-NSSAI는 무엇이고 어떤 필드로 구성되나요?", "5G_Core", "basic"),
    _tpl("NRF의 역할과 NF Discovery 절차는?", "5G_Core", "basic"),
    _tpl("UE Registration (Initial Registration) 절차의 핵심 단계는?", "5G_Core", "intermediate"),
    _tpl("PDU Session Establishment 절차에서 SMF/UPF 사이의 N4 시그널링은?", "5G_Core", "intermediate"),
    _tpl("NSSF의 슬라이스 선택 알고리즘 입력은 어떤 정보들인가요?", "5G_Core", "intermediate"),
    _tpl("UE 가 등록 시 Allowed NSSAI를 받는 과정에서 AMF/NSSF 의 협상은?", "5G_Core", "intermediate"),
    _tpl("Inter-AMF Mobility 시 N14 인터페이스 역할과 SUPI/GUTI 처리는?", "5G_Core", "advanced"),
    _tpl("EPC 와 5GC 간 inter-RAT mobility (interworking N26 vs SBA) 비교?", "5G_Core", "advanced"),
    _tpl("Network Slice Isolation 을 위한 CP/UP 분리 디자인 권장 사항은?", "5G_Core", "advanced"),
    _tpl("URSP rule 우선순위와 PCF/SMF/UE 간 동기화 절차는?", "5G_Core", "advanced"),

    # ── O-RAN ─────────────────────────────────────────────
    _tpl("O-RAN 의 O-CU, O-DU, O-RU 분리 역할은?", "O-RAN", "basic"),
    _tpl("Open Fronthaul (7.2x) 인터페이스의 용도는?", "O-RAN", "basic"),
    _tpl("Near-RT RIC vs Non-RT RIC 차이는?", "O-RAN", "basic"),
    _tpl("E2 인터페이스에서 KPM 과 RC 의 차이는?", "O-RAN", "basic"),
    _tpl("xApp 과 rApp 의 정의·배포 위치는?", "O-RAN", "intermediate"),
    _tpl("A1 인터페이스의 정책(Policy)과 enrichment 정보 차이는?", "O-RAN", "intermediate"),
    _tpl("E2SM-KPM 과 E2SM-RC service model 의 차이는?", "O-RAN", "intermediate"),
    _tpl("SMO 의 NRTRIC, FCAPS 매핑과 ONAP 통합 방식은?", "O-RAN", "intermediate"),
    _tpl("Open Fronthaul Cooperative Transport Interface (CTI) 의 정합성 요구는?", "O-RAN", "advanced"),
    _tpl("O-RAN.WG11 보안 명세에서 mTLS 와 OAuth2 사용 영역은?", "O-RAN", "advanced"),
    _tpl("O-Cloud 환경에서 CNF 의 lifecycle 관리와 SMO 연동은?", "O-RAN", "advanced"),
    _tpl("AI/ML 기반 traffic steering rApp 의 RIC 배포 패턴은?", "O-RAN", "advanced"),

    # ── RF ────────────────────────────────────────────────
    _tpl("RSRP, RSRQ, SINR 의 정의와 계산식은?", "RF", "basic"),
    _tpl("EIRP 의 정의와 계산식은?", "RF", "basic"),
    _tpl("Free Space Path Loss 공식과 3.5GHz/1km 예시 값은?", "RF", "basic"),
    _tpl("Noise Figure (NF) 와 thermal noise 관계는?", "RF", "basic"),
    _tpl("3.5GHz n78 100MHz 도심 매크로 링크 버짓 계산 예를 보여주세요.", "RF", "intermediate"),
    _tpl("COST-231 모델로 도심 환경 path loss 계산 절차는?", "RF", "intermediate"),
    _tpl("Antenna Pattern 에서 HPBW 와 array factor 관계는?", "RF", "intermediate"),
    _tpl("RSRP 와 SS-RSRP 차이는?", "RF", "intermediate"),
    _tpl("Shannon capacity 한계에서 SINR 20dB, 100MHz 일 때 이론 처리량은?", "RF", "advanced"),
    _tpl("3.5GHz vs 28GHz 대역의 커버리지·penetration loss 차이는?", "RF", "advanced"),
    _tpl("MVDR 빔포머 가중치 식과 자유도 한계는?", "RF", "advanced"),
    _tpl("Massive MIMO 64T64R 의 sum-rate gain 이론적 한계는?", "RF", "advanced"),

    # ── LTE ───────────────────────────────────────────────
    _tpl("LTE PUCCH format 1, 2, 3의 용도 차이는?", "LTE", "basic"),
    _tpl("LTE 의 EPS bearer 구조와 default/dedicated 차이는?", "LTE", "basic"),
    _tpl("S1AP 의 INITIAL CONTEXT SETUP 절차는?", "LTE", "basic"),
    _tpl("LTE attach 절차의 핵심 단계 5가지는?", "LTE", "basic"),
    _tpl("LTE-A Carrier Aggregation 의 PCC/SCC 와 cross-carrier scheduling 차이는?", "LTE", "intermediate"),
    _tpl("LTE-NR Dual Connectivity (EN-DC) 의 X2 시그널링은?", "LTE", "intermediate"),
    _tpl("VoLTE 의 SIP Invite ↔ EPS bearer 매핑 절차는?", "LTE", "intermediate"),
    _tpl("LTE Handover X2 vs S1 차이와 trigger 조건은?", "LTE", "intermediate"),
    _tpl("LTE-M 과 NB-IoT 의 coverage enhancement 메커니즘 차이는?", "LTE", "advanced"),
    _tpl("Rel-13 LAA 의 LBT 절차와 NR-U 와의 차이는?", "LTE", "advanced"),
    _tpl("MOCN/GWCN 인 RAN 공유 시 PLMN 처리 절차는?", "LTE", "advanced"),
    _tpl("FeMTC + eDRX + PSM 조합 시 IoT UE 배터리 최적화 계산은?", "LTE", "advanced"),

    # ── 6G ────────────────────────────────────────────────
    _tpl("IMT-2030 6G 비전의 6가지 usage scenario 는?", "6G", "basic"),
    _tpl("RIS (Reconfigurable Intelligent Surface) 의 정의와 활용 시나리오는?", "6G", "basic"),
    _tpl("ISAC (Integrated Sensing and Communication) 의 개념은?", "6G", "basic"),
    _tpl("Sub-THz / D-band 주파수 후보의 정의와 범위는?", "6G", "basic"),
    _tpl("Cell-free massive MIMO 의 동작 원리와 장점은?", "6G", "intermediate"),
    _tpl("AI Native Air Interface 의 정의와 후보 기술은?", "6G", "intermediate"),
    _tpl("Holographic MIMO 와 기존 mMIMO 의 차이는?", "6G", "intermediate"),
    _tpl("Digital Twin Network 의 활용 사례와 데이터 모델은?", "6G", "intermediate"),
    _tpl("Sub-THz 환경에서 atmospheric absorption 영향과 빔포밍 요구는?", "6G", "advanced"),
    _tpl("ISAC 채널 모델에서 sensing 과 통신 자원의 공유 디자인 트레이드오프는?", "6G", "advanced"),
    _tpl("RIS 와 active relay 의 capacity 비교 (passive vs amplify-and-forward)?", "6G", "advanced"),
    _tpl("AI/ML 기반 channel estimation 의 데이터셋·로밍 일관성 문제는?", "6G", "advanced"),

    # ── Troubleshooting ───────────────────────────────────
    _tpl("RACH 실패 (msg2 missing) 의 가능한 원인 5가지는?", "Troubleshooting", "basic"),
    _tpl("RLF (Radio Link Failure) 의 trigger 조건은?", "Troubleshooting", "basic"),
    _tpl("UE attach 실패 시 SIM/NAS/RAN 단계별 점검 순서는?", "Troubleshooting", "basic"),
    _tpl("Handover ping-pong 의 정의와 일반 해결 방안은?", "Troubleshooting", "basic"),
    _tpl("핸드오버 실패 (HOF) 의 root cause 분석 절차는?", "Troubleshooting", "intermediate"),
    _tpl("Throughput 저하 시 PHY/MAC/RLC/Network 단계별 진단 절차는?", "Troubleshooting", "intermediate"),
    _tpl("Inter-RAT NR→LTE fallback 시 빈번한 실패의 원인 후보는?", "Troubleshooting", "intermediate"),
    _tpl("URLLC E2E latency 가 spec 미달인 경우 진단 흐름은?", "Troubleshooting", "intermediate"),
    _tpl("VoNR 호 설정 중 SIP 100/180/200 흐름이 안 보일 때 진단 단계는?", "Troubleshooting", "advanced"),
    _tpl("AMF/SMF 간 N11 시그널링 timeout 의 가능한 원인 5가지는?", "Troubleshooting", "advanced"),
    _tpl("Massive MIMO 셀에서 MU-MIMO pairing 실패가 빈발할 때 분석 흐름은?", "Troubleshooting", "advanced"),
    _tpl("Inter-PLMN roaming 시 N32 통신 실패 디버깅 절차는?", "Troubleshooting", "advanced"),

    # ── Security ──────────────────────────────────────────
    _tpl("5G-AKA 의 인증 절차 핵심 단계는?", "Security", "basic"),
    _tpl("KSEAF, KAUSF, KAMF 키 hierarchy 는?", "Security", "basic"),
    _tpl("SUPI 와 SUCI 의 차이는?", "Security", "basic"),
    _tpl("EAP-AKA' 와 5G-AKA 의 차이는?", "Security", "basic"),
    _tpl("NAS Security Mode Command 절차는?", "Security", "intermediate"),
    _tpl("HN public key 등록과 SUCI 생성 흐름은?", "Security", "intermediate"),
    _tpl("Inter-PLMN N32 의 SEPP 사용 모드 (PRINS) 는?", "Security", "intermediate"),
    _tpl("Slice-specific Authentication (NSSAA) 절차는?", "Security", "intermediate"),
    _tpl("5G UE Capability privacy 보호 메커니즘은?", "Security", "advanced"),
    _tpl("O-RAN.WG11 의 zero-trust 보안 요구사항은?", "Security", "advanced"),
    _tpl("Quantum-safe cryptography 가 5G/6G NAS 에 도입될 때 영향 영역은?", "Security", "advanced"),
    _tpl("AKMA 와 GBA 의 차이와 응용 시나리오는?", "Security", "advanced"),

    # ── Energy ────────────────────────────────────────────
    _tpl("PSM 과 eDRX 의 정의와 차이는?", "Energy", "basic"),
    _tpl("Connected DRX 의 short/long cycle 동작은?", "Energy", "basic"),
    _tpl("WUS (Wake-Up Signal) 의 정의는?", "Energy", "basic"),
    _tpl("Cell DTX/DRX 의 적용 영역은?", "Energy", "basic"),
    _tpl("RAN energy saving 5가지 기법(symbol/channel/carrier/cell/network shutdown) 비교?", "Energy", "intermediate"),
    _tpl("BS deep sleep 의 wake-up latency 와 KPI 영향은?", "Energy", "intermediate"),
    _tpl("Cell breathing 과 RAN energy saving 의 관계는?", "Energy", "intermediate"),
    _tpl("eMBB 트래픽 패턴별 carrier shutdown 적용 가이드라인은?", "Energy", "intermediate"),
    _tpl("AI 기반 traffic prediction → BS sleep scheduling 의 KPI 영향 정량화는?", "Energy", "advanced"),
    _tpl("RAN 에너지 효율(EE) 측정 지표(EE_Carrier, EE_Cell, EE_Network) 정의는?", "Energy", "advanced"),
    _tpl("MIMO antenna muting 시 SINR 손실과 절전량 트레이드오프 계산은?", "Energy", "advanced"),
    _tpl("Renewable BS (solar+battery) 의 동적 부하 매핑 알고리즘은?", "Energy", "advanced"),
]


def _seed_for_date(d: datetime.date) -> int:
    h = hashlib.sha256(d.isoformat().encode()).digest()
    return int.from_bytes(h[:4], "big")


def generate_questions(
    target_date: datetime.date | None = None,
    per_category: int = 5,
    seed: int | None = None,
) -> list[QuestionTemplate]:
    """카테고리당 per_category 문제, 분포 2 basic + 2 intermediate + 1 advanced.

    기본은 날짜 시드로 셔플(동일 풀에서 매일 다른 조합). seed 를 주면 그 값으로
    셔플 — 상시 배치가 같은 날에도 매번 다른 조합을 뽑게 할 때 사용.
    """
    target_date = target_date or datetime.date.today()
    rng = random.Random(seed if seed is not None else _seed_for_date(target_date))

    by_cat_diff: dict[tuple[str, str], list[QuestionTemplate]] = {}
    for q in QUESTION_POOL:
        by_cat_diff.setdefault((q.category, q.difficulty), []).append(q)

    out: list[QuestionTemplate] = []
    # 분포: basic 2, intermediate 2, advanced 1 → 합 5
    quotas = {"basic": 2, "intermediate": 2, "advanced": 1}
    for cat in CATEGORIES:
        for diff, n in quotas.items():
            pool = list(by_cat_diff.get((cat, diff), []))
            rng.shuffle(pool)
            out.extend(pool[:n])
    return out


if __name__ == "__main__":
    qs = generate_questions()
    print(f"Generated {len(qs)} questions for {datetime.date.today()}")
    for q in qs[:10]:
        print(f"  [{q.category:18s} {q.difficulty:12s}] {q.text}")
