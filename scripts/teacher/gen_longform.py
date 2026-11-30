#!/usr/bin/env python3
"""Generate high-quality long-form telecom Q&A dataset using base Qwen3-32B.

Target: 2000+ chars per answer, rich keywords, 3GPP citations.
Uses the BASE model (not fine-tuned) since it naturally produces detailed answers.
"""

import json
import re
import hashlib
import random
import sys
import time
from pathlib import Path

import requests

VLLM_URL = "http://localhost:8001/v1/chat/completions"
OUTPUT_DIR = Path("data/training")
OUTPUT_PATH = OUTPUT_DIR / "telecom_qa_v3_longform.jsonl"
EXTRACTED_DIR = Path("data/extracted_text")

MIN_ANSWER_LEN = 1500  # Minimum chars for answers (filter threshold)


def get_model_name():
    try:
        r = requests.get("http://localhost:8001/v1/models", timeout=5)
        return r.json()["data"][0]["id"]
    except Exception:
        return None


def call_vllm(system: str, user: str, max_tokens: int = 4096, temperature: float = 0.7) -> str:
    model = get_model_name()
    if not model:
        return ""
    try:
        resp = requests.post(VLLM_URL, json={
            "model": model,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
            "max_tokens": max_tokens,
            "temperature": temperature,
            "top_p": 0.9,
        }, timeout=600)
        resp.raise_for_status()
        content = resp.json()["choices"][0]["message"]["content"]
        content = re.sub(r'<think>[\s\S]*?</think>', '', content).strip()
        return content
    except Exception as e:
        print(f"  [ERROR] {e}")
        return ""


def extract_qa_pairs(text: str) -> list[dict]:
    match = re.search(r'\[[\s\S]*\]', text)
    if match:
        try:
            arr = json.loads(match.group())
            return [
                {"instruction": p["instruction"].strip(), "output": p["output"].strip()}
                for p in arr
                if isinstance(p, dict) and "instruction" in p and "output" in p
                and len(p["instruction"]) > 15 and len(p["output"]) >= MIN_ANSWER_LEN
            ]
        except json.JSONDecodeError:
            pass
    return []


# ── Topic definitions: each generates 5-8 long-form Q&A pairs ──

SYSTEM_PROMPT = """당신은 통신 분야 최고 전문가이자 교수입니다.
Q&A 학습 데이터를 생성합니다. 반드시 다음 규칙을 지키세요:

1. 각 답변은 최소 2000자 이상 (한국어 기준)
2. 3GPP TS/TR 문서 번호를 구체적으로 인용 (예: "3GPP TS 38.211 Section 7.4.3에 따르면...")
3. 관련 기술 용어와 약어를 빠짐없이 포함
4. 구조화된 답변: 개요 → 상세 설명 → 파라미터/수식 → 실무 적용
5. 한국어로 작성하되 기술 용어는 영문 병기 (예: "동기 신호 블록(SSB)")

JSON 배열만 출력하세요: [{"instruction": "질문", "output": "2000자 이상의 상세 답변"}]"""

TOPICS = [
    # ── 5G NR Physical Layer (높은 우선순위 - 이전에 점수 낮았음) ──
    {
        "name": "SSB 구조 & 빔 관리",
        "count": 5,
        "prompt": """5G NR SSB(SS/PBCH Block) 관련 Q&A 5개를 생성하세요. 각 답변 2000자 이상.

반드시 포함할 키워드: PSS, SSS, PBCH, DMRS, beam sweeping, SSB burst set, L_max, SSB periodicity, SSB index, GSCN, sync raster, case A/B/C, half-frame

다룰 주제:
1. SSB의 시간-주파수 구조 (4 OFDM symbols × 240 subcarriers = 20 RBs), PSS/SSS/PBCH/DMRS 배치, PBCH payload (MIB 내용)
2. SSB beam sweeping 과정: L_max (4/8/64), SSB burst set 주기 (5/10/20/40/80/160ms), beam index와 SSB index 관계
3. SSB 기반 measurements: SS-RSRP, SS-RSRQ, SS-SINR 정의와 측정 방법 (TS 38.215)
4. Initial cell search 절차에서 SSB 역할: PSS→SSS→PBCH 디코딩 순서, cell ID 결정 (N_ID_cell = 3*N_ID_1 + N_ID_2)
5. SSB와 RMSI/OSI 관계: CORESET#0, SIB1 스케줄링

JSON: [{"instruction": "질문", "output": "2000자+ 상세 답변 (TS 38.211/213 인용)"}]""",
    },
    {
        "name": "CORESET & Search Space & PDCCH",
        "count": 5,
        "prompt": """PDCCH/CORESET/Search Space 관련 Q&A 5개를 생성하세요. 각 답변 2000자 이상.

반드시 포함할 키워드: CORESET, Search Space, CCE, aggregation level (1/2/4/8/16), DCI format (0_0, 0_1, 1_0, 1_1), blind decoding, REG, REG bundle, PDCCH candidate, monitoring occasion, RNTI (C-RNTI, SI-RNTI, P-RNTI, RA-RNTI)

다룰 주제:
1. CORESET 구성: frequency/time domain resources, CCE-to-REG mapping (interleaved/non-interleaved), precoder granularity
2. Search Space Set: Type 0/0A/1/2/3, Common vs UE-specific, monitoring periodicity, PDCCH monitoring occasion
3. Blind decoding: aggregation level별 candidate 수, DCI format별 size, budget limit (TS 38.213 Section 10)
4. DCI format 상세: 0_0/0_1 (UL grant), 1_0/1_1 (DL assignment), 2_0/2_1/2_2/2_3
5. CORESET#0 특수성: MIB에서 설정, controlResourceSetZero, searchSpaceZero

JSON: [{"instruction": "질문", "output": "2000자+ 상세 답변 (TS 38.211/213 인용)"}]""",
    },
    {
        "name": "BWP & Numerology",
        "count": 5,
        "prompt": """BWP와 Numerology 관련 Q&A 5개를 생성하세요. 각 답변 2000자 이상.

반드시 포함할 키워드: BWP, active BWP, initial BWP, dedicated BWP, default BWP, BWP inactivity timer, numerology (μ=0,1,2,3,4), subcarrier spacing (15/30/60/120/240 kHz), slot structure, CP (normal/extended), mini-slot, DCI format 관련 BWP indicator

다룰 주제:
1. BWP 개념과 목적: 전력 절감, 다양한 numerology 지원, spectrum 효율, bandwidth adaptation
2. BWP 종류 (initial/dedicated/default/first active) 및 전환 메커니즘 (DCI, timer, RRC)
3. Numerology와 frame structure: μ별 slot 수, symbol duration, CP overhead, frequency range별 지원 numerology
4. BWP switching 시 latency와 UE behavior: gap, re-tuning, buffering
5. BWP와 CA/DC 연동: PCell BWP vs SCell BWP, cross-carrier scheduling

JSON: [{"instruction": "질문", "output": "2000자+ 상세 답변 (TS 38.211/213/331 인용)"}]""",
    },

    # ── 5G NR Procedures ──
    {
        "name": "RACH & Random Access",
        "count": 5,
        "prompt": """5G NR RACH(Random Access) 관련 Q&A 5개를 생성하세요. 각 답변 2000자 이상.

반드시 포함할 키워드: MSG1, MSG2, MSG3, MSG4, preamble, PRACH, RAR (Random Access Response), contention resolution, TC-RNTI, C-RNTI, contention-free, 2-step RACH (msgA, msgB), SSB-RACH association, ra-ResponseWindow, backoff indicator, preamble index, RAPID

다룰 주제:
1. 4-step RACH 전체 절차: MSG1(Preamble)→MSG2(RAR)→MSG3(RRC)→MSG4(Contention Resolution), 각 단계 상세
2. 2-step RACH (msgA/msgB) vs 4-step RACH 비교, 사용 시나리오
3. Contention-based vs Contention-free RA, dedicated preamble, beam failure recovery
4. PRACH 설정: preamble format (0~3, A1~C2), PRACH occasion, SSB-to-RO mapping
5. RACH 실패 원인별 분석: MSG1 미전송, MSG2 미수신, MSG3 collision, MSG4 실패

JSON: [{"instruction": "질문", "output": "2000자+ 상세 답변 (TS 38.321/211/213 인용)"}]""",
    },
    {
        "name": "Handover & Mobility",
        "count": 5,
        "prompt": """5G NR 핸드오버 & 모빌리티 관련 Q&A 5개를 생성하세요. 각 답변 2000자 이상.

반드시 포함할 키워드: Too Early Handover, Too Late Handover, Handover to Wrong Cell, A3 event, Time-to-Trigger (TTT), hysteresis, MRO (Mobility Robustness Optimization), RLF (Radio Link Failure), N310, N311, T310, measurement report, measurement gap, conditional handover (CHO), DAPS handover

다룰 주제:
1. Xn handover 절차 상세: Measurement→Decision→Preparation→Execution→Completion, 각 단계 메시지 흐름
2. 핸드오버 실패 3유형 (Too Early/Too Late/Wrong Cell): 원인, 탐지 방법 (RLF report), 최적화 파라미터
3. A1/A2/A3/A4/A5/B1/B2 event 상세: 조건식, 사용 시나리오, TTT/hysteresis 설정 가이드
4. Conditional Handover (CHO): 기존 HO 대비 장점, 절차, execution condition
5. DAPS (Dual Active Protocol Stack) Handover: 무중단 HO, 아키텍처, data forwarding

JSON: [{"instruction": "질문", "output": "2000자+ 상세 답변 (TS 38.331/300/413/423 인용)"}]""",
    },

    # ── 5G Core Network ──
    {
        "name": "5GC NF & 인터페이스",
        "count": 5,
        "prompt": """5G Core Network NF & 인터페이스 관련 Q&A 5개를 생성하세요. 각 답변 2000자 이상.

반드시 포함할 키워드: AMF, SMF, UPF, NRF, NSSF, AUSF, UDM, PCF, NEF, N1, N2, N3, N4, N6, N11, NAS, NGAP, PFCP, GTP-U, SBI (Service Based Interface), HTTP/2

다룰 주제:
1. 각 NF의 역할 상세 설명: AMF(Registration/Connection/Mobility), SMF(Session/QoS/UPF selection), UPF(forwarding/QoS enforcement/usage reporting)
2. Reference point vs Service-based 인터페이스: N1~N33 각각의 프로토콜과 용도
3. NRF의 NF discovery/selection: NF profile, service discovery, load balancing
4. UPF의 PFCP session: PDR(Packet Detection Rule), FAR(Forwarding Action Rule), URR(Usage Reporting Rule), QER(QoS Enforcement Rule) 상세
5. SBI 아키텍처: HTTP/2, service operations (request/subscribe/notify), 서비스 mesh 구조

JSON: [{"instruction": "질문", "output": "2000자+ 상세 답변 (TS 23.501/502/503 인용)"}]""",
    },
    {
        "name": "Registration & PDU Session",
        "count": 5,
        "prompt": """5G Registration/PDU Session 관련 Q&A 5개를 생성하세요. 각 답변 2000자 이상.

반드시 포함할 키워드: Registration Request, Authentication (5G-AKA, EAP-AKA'), Security Mode Command/Complete, Registration Accept, SUPI, SUCI, 5G-GUTI, AMF, AUSF, UDM, SEAF, PDU Session Establishment Request/Accept, DNN, S-NSSAI, QoS flow, 5QI, QFI

다룰 주제:
1. Initial Registration 전체 메시지 흐름: UE→gNB→AMF→AUSF→UDM, 각 NF별 역할과 메시지
2. Authentication vectors: 5G-AKA vs EAP-AKA', SUPI/SUCI concealment, home/serving network authentication
3. PDU Session Establishment: SMF selection, UPF selection, QoS flow 설정, N4 session 생성
4. Periodic/Mobility Registration Update: 트리거 조건, 메시지 차이
5. PDU Session types (IPv4/IPv6/Ethernet/Unstructured), SSC mode (1/2/3) 비교

JSON: [{"instruction": "질문", "output": "2000자+ 상세 답변 (TS 23.501/502 인용)"}]""",
    },
    {
        "name": "Network Slicing",
        "count": 5,
        "prompt": """Network Slicing 관련 Q&A 5개를 생성하세요. 각 답변 2000자 이상.

반드시 포함할 키워드: S-NSSAI, SST, SD, NSSF, Allowed NSSAI, Configured NSSAI, Requested NSSAI, eMBB, URLLC, mMTC, NSI (Network Slice Instance), NSSP, AMF reallocation, slice-specific authentication, RAN slicing

다룰 주제:
1. S-NSSAI 구조 (SST 8bit + SD 24bit optional), 표준 SST 값 (1=eMBB, 2=URLLC, 3=mMTC, 4=V2X)
2. NSSF의 슬라이스 선택 절차: Requested/Allowed/Configured NSSAI, AMF set selection
3. E2E 슬라이싱 아키텍처: RAN slicing (scheduling/BWP), TN slicing, CN slicing
4. 슬라이스별 QoS 관리: 5QI mapping, AMBR, GBR/non-GBR, priority level
5. Slice-specific authentication (NSSAA), EAP over NAS, slice admission control

JSON: [{"instruction": "질문", "output": "2000자+ 상세 답변 (TS 23.501/502/503 인용)"}]""",
    },

    # ── LTE & Interworking ──
    {
        "name": "LTE HARQ & EN-DC",
        "count": 5,
        "prompt": """LTE HARQ 및 EN-DC 관련 Q&A 5개를 생성하세요. 각 답변 2000자 이상.

반드시 포함할 키워드: HARQ, ACK, NACK, DTX, RTT (8ms LTE / flexible NR), synchronous/asynchronous, adaptive/non-adaptive, CBG (Code Block Group), HARQ process (8 LTE DL / 16 NR), EN-DC, MCG, SCG, MeNB, SgNB, X2, split bearer, SCG bearer, MCG bearer, SgNB Addition/Modification/Release, RRC Reconfiguration

다룰 주제:
1. LTE HARQ 상세: DL synchronous HARQ, UL synchronous adaptive HARQ, 8 process, timing (k+4), bundling/multiplexing
2. NR HARQ vs LTE HARQ 비교: asynchronous, CBG retransmission, flexible timing, 16 process
3. EN-DC (Option 3/3a/3x) 아키텍처: MCG/SCG bearer, split bearer, data flow path
4. SgNB Addition 절차: MeNB→SgNB via X2, capability exchange, resource allocation, RRC Reconfiguration
5. EN-DC에서 EPS Fallback: VoNR 미지원 시 VoLTE fallback, redirection vs handover

JSON: [{"instruction": "질문", "output": "2000자+ 상세 답변 (TS 36.321/36.300/37.340 인용)"}]""",
    },

    # ── O-RAN ──
    {
        "name": "O-RAN 아키텍처 & RIC",
        "count": 5,
        "prompt": """O-RAN 관련 Q&A 5개를 생성하세요. 각 답변 2000자 이상.

반드시 포함할 키워드: Near-RT RIC, Non-RT RIC, E2 (E2AP, E2SM-KPM, E2SM-RC), A1 (A1-P, A1-EI, A1-ML), O1, O2, xApp, rApp, SMO, R1, subscription, indication, control, O-CU-CP, O-CU-UP, O-DU, O-RU, 7-2x split, eCPRI, Open Fronthaul

다룰 주제:
1. O-RAN 전체 아키텍처: O-CU-CP/O-CU-UP/O-DU/O-RU 역할과 인터페이스 (F1-c, F1-u, E1, Open FH)
2. Near-RT RIC 상세: E2 인터페이스 프로토콜 스택, E2SM (KPM/RC/NI), xApp lifecycle, conflict mitigation
3. Non-RT RIC 상세: A1 policy types, rApp framework, R1 interface, ML model management
4. Open Fronthaul 7-2x split: eCPRI transport, IQ data format, control/user/sync/management planes, latency/bandwidth 요구사항
5. O-RAN use cases: Traffic Steering, QoE Optimization, Anomaly Detection, Energy Saving, Massive MIMO optimization

JSON: [{"instruction": "질문", "output": "2000자+ 상세 답변 (O-RAN WG spec 인용)"}]""",
    },

    # ── Troubleshooting ──
    {
        "name": "네트워크 장애 분석",
        "count": 5,
        "prompt": """5G 네트워크 트러블슈팅 Q&A 5개를 생성하세요. 각 답변 2000자 이상.

반드시 포함할 키워드: PDU Session, SMF, UPF, reject cause, 5GSM cause, DNN, S-NSSAI, PCF, RLF, RACH failure, PDCCH BLER, PDSCH throughput, KPI, counter, trace, PCAP, log analysis

각 답변은 [증상 → 원인 분석 → 확인할 KPI/로그 → 해결 방안] 구조로 작성:
1. PDU Session Establishment 실패 시나리오: DNN mismatch, S-NSSAI 미지원, UPF resource exhaustion, PCF policy rejection
2. RLF(Radio Link Failure) 분석: N310/N311/T310 timer, 원인별 (interference, coverage hole, fast fading), RLF report 활용
3. 5G 처리량(throughput) 저하 분석: PDSCH/PUSCH BLER, MCS, rank indicator, CQI, scheduling 효율, HARQ retransmission rate
4. SCTP/NGAP 장애: SCTP association failure, NGAP setup failure, heartbeat timeout, path failover
5. 코어 NF 장애: AMF overload, SMF session leak, UPF path failure, NRF registration failure

JSON: [{"instruction": "장애 시나리오 질문", "output": "2000자+ 상세 분석 및 해결"}]""",
    },

    # ── RF Calculation (기존 잘 된 부분 - 보강만) ──
    {
        "name": "RF 계산 심화",
        "count": 5,
        "prompt": """RF 계산 심화 Q&A 5개를 생성하세요. 각 답변 2000자 이상.

각 답변에 반드시 계산 과정과 수식을 포함하세요.

다룰 주제:
1. 5G n78 (3.5GHz) Urban Macro 커버리지 설계: 3GPP TR 38.901 UMa path loss model, shadow fading, building penetration loss, cell edge coverage probability 계산 (Tx=46dBm, Antenna=64T64R Massive MIMO gain 24dBi)
2. 5G capacity 설계: Shannon capacity, spectral efficiency, PRB utilization, CA 효과, MIMO layers, 실제 cell throughput 계산
3. Thermal noise + interference: -174+10log10(BW), interference margin, noise figure, receiver sensitivity 계산, MAPL(Maximum Allowable Path Loss) 도출
4. Antenna array: beamwidth 계산 (BW ≈ 65°/sqrt(N)), array gain, digital beamforming gain, azimuth/elevation beam patterns
5. Link budget 종합: UL/DL link budget 비교, coverage-capacity tradeoff, ISD(Inter-Site Distance) 결정

JSON: [{"instruction": "계산 문제", "output": "2000자+ 단계별 풀이 (수식 포함)"}]""",
    },
]


def generate_from_documents() -> list[dict]:
    """Generate Q&A from key 3GPP extracted documents."""
    print("\n--- Document-based long-form Q&A generation ---")

    index_path = EXTRACTED_DIR / "index.json"
    if not index_path.exists():
        print("  No index.json, skipping")
        return []

    with open(index_path) as f:
        index = json.load(f)

    # Select key spec documents
    key_specs = ['23.501', '23.502', '38.211', '38.213', '38.214', '38.300', '38.331', '38.321', '38.401', '36.300', '36.331']
    selected = [d for d in index if any(s in d.get('spec', '') for s in key_specs)]
    selected = selected[:15]  # Limit

    print(f"  Selected {len(selected)} key documents")
    all_qa = []

    for doc_idx, doc in enumerate(selected):
        filepath = doc['file']
        source = doc['source']
        spec = doc.get('spec', '')

        try:
            with open(filepath, 'r', encoding='utf-8') as f:
                text = f.read()
        except Exception:
            continue

        lines = text.split('\n')
        if len(lines) < 100:
            continue

        # Take a substantial chunk from the middle (most technical content)
        mid = len(lines) // 2
        chunk = '\n'.join(lines[mid:mid+150])
        if len(chunk.strip()) < 500:
            continue

        print(f"  [{doc_idx+1}/{len(selected)}] {source} {spec}...", end="", flush=True)

        prompt = f"""다음 3GPP 문서 내용을 기반으로 고품질 Q&A 3개를 생성하세요.

규칙:
- 각 답변은 최소 2000자 이상
- 문서의 구체적인 내용을 인용하고 TS {spec} 섹션 번호를 명시
- 관련 기술 용어를 풍부하게 포함
- [개요 → 상세 설명 → 파라미터/조건 → 실무 적용] 구조

출처: {source} TS {spec}

문서 내용:
---
{chunk[:4000]}
---

JSON 배열: [{{"instruction": "질문", "output": "2000자+ 상세 답변"}}]"""

        response = call_vllm(SYSTEM_PROMPT, prompt, max_tokens=6000, temperature=0.7)
        pairs = extract_qa_pairs(response)
        all_qa.extend(pairs)
        print(f" → {len(pairs)} pairs")

    print(f"  Document-based total: {len(all_qa)} pairs")
    return all_qa


def main():
    print("=" * 60)
    print("Stage 1 (v3): Long-form Q&A Generation")
    print(f"Target: {MIN_ANSWER_LEN}+ chars per answer")
    print("=" * 60)

    model = get_model_name()
    if not model:
        print("ERROR: vLLM not available")
        sys.exit(1)
    print(f"Using model: {model}")

    all_qa = []

    # ── Phase 1: Topic-based generation ──
    print("\n--- Topic-based long-form generation ---")
    for topic in TOPICS:
        print(f"\nGenerating: {topic['name']} (target: {topic['count']} pairs)...")
        response = call_vllm(SYSTEM_PROMPT, topic['prompt'], max_tokens=8000, temperature=0.7)
        pairs = extract_qa_pairs(response)

        # Retry once if too few pairs
        if len(pairs) < 2:
            print(f"  Only {len(pairs)} valid pairs, retrying with higher temp...")
            response = call_vllm(SYSTEM_PROMPT, topic['prompt'], max_tokens=8000, temperature=0.8)
            pairs2 = extract_qa_pairs(response)
            pairs.extend(pairs2)

        all_qa.extend(pairs)
        print(f"  → {len(pairs)} valid pairs (≥{MIN_ANSWER_LEN} chars)")

    # ── Phase 2: Document-based generation ──
    doc_qa = generate_from_documents()
    all_qa.extend(doc_qa)

    # ── Phase 3: Include existing good RF calculation data ──
    print("\n--- Including existing RF calculation data ---")
    rf_path = OUTPUT_DIR / "telecom_qa_supplement.jsonl"
    if rf_path.exists():
        with open(rf_path) as f:
            for line in f:
                line = line.strip()
                if line:
                    try:
                        item = json.loads(line)
                        text = (item.get('instruction','') + item.get('output','')).lower()
                        # Keep RF-related items regardless of length
                        if any(kw in text for kw in ['fspl', 'link budget', 'path loss', 'dbm', 'eirp', 'noise floor', 'shannon', 'thermal noise']):
                            all_qa.append(item)
                    except json.JSONDecodeError:
                        pass
    print(f"  RF data added")

    # ── Deduplicate ──
    seen = set()
    unique = []
    for item in all_qa:
        h = hashlib.md5(item['instruction'][:100].encode()).hexdigest()
        if h not in seen:
            seen.add(h)
            unique.append(item)

    # Stats
    lengths = [len(item['output']) for item in unique]
    long_count = sum(1 for l in lengths if l >= 2000)
    avg_len = sum(lengths) // max(len(lengths), 1)

    print(f"\n{'='*60}")
    print(f"Generation Complete")
    print(f"{'='*60}")
    print(f"  Total Q&A pairs: {len(unique)}")
    print(f"  Answer length: min={min(lengths)}, avg={avg_len}, max={max(lengths)}")
    print(f"  ≥2000 chars: {long_count}/{len(unique)} ({long_count*100//max(len(unique),1)}%)")

    # Save
    random.seed(42)
    random.shuffle(unique)
    with open(OUTPUT_PATH, 'w', encoding='utf-8') as f:
        for item in unique:
            f.write(json.dumps(item, ensure_ascii=False) + '\n')
    print(f"  Saved to: {OUTPUT_PATH}")


if __name__ == '__main__':
    main()
