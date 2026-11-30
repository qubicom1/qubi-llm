#!/usr/bin/env python3
"""Stage 1b (v2): Generate high-quality supplementary Q&A using vLLM API."""

import json
import time
import random
import hashlib
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor, as_completed

import requests

# Config
VLLM_URL = "http://localhost:8001/v1/chat/completions"
MODEL_NAME = "data/training/qwen3-32b-telecom-merged"
OUTPUT_DIR = Path("data/training")
EXTRACTED_DIR = Path("data/extracted_text")
CLEANED_PATH = OUTPUT_DIR / "telecom_qa_cleaned.jsonl"
SUPPLEMENT_PATH = OUTPUT_DIR / "telecom_qa_supplement.jsonl"
FINAL_PATH = OUTPUT_DIR / "telecom_qa_v2_final.jsonl"

MAX_WORKERS = 2  # Parallel requests to vLLM


def call_vllm(messages: list[dict], temperature: float = 0.7, max_tokens: int = 4096) -> str:
    """Call vLLM OpenAI-compatible API."""
    try:
        resp = requests.post(
            VLLM_URL,
            json={
                "model": MODEL_NAME,
                "messages": messages,
                "temperature": temperature,
                "max_tokens": max_tokens,
                "top_p": 0.9,
            },
            timeout=180,
        )
        resp.raise_for_status()
        return resp.json()["choices"][0]["message"]["content"]
    except Exception as e:
        print(f"  [WARN] vLLM call failed: {e}")
        return ""


def extract_json_array(text: str) -> list[dict]:
    """Extract JSON array from LLM response."""
    import re
    # Try to find JSON array
    match = re.search(r'\[[\s\S]*\]', text)
    if match:
        try:
            arr = json.loads(match.group())
            if isinstance(arr, list):
                return arr
        except json.JSONDecodeError:
            pass
    return []


def generate_from_document_chunks() -> list[dict]:
    """Generate Q&A from extracted document chunks using vLLM."""
    print("\n--- Generating Q&A from document chunks ---")

    index_path = EXTRACTED_DIR / "index.json"
    if not index_path.exists():
        print("  No index.json found, skipping document-based generation")
        return []

    with open(index_path) as f:
        index = json.load(f)

    # Prioritize key 3GPP specs that define core procedures
    priority_specs = [
        '23.501', '23.502', '23.503',  # 5GS architecture, procedures, policy
        '38.300', '38.331', '38.321',  # NR architecture, RRC, MAC
        '38.211', '38.212', '38.213', '38.214',  # NR physical layer
        '38.401', '38.413', '38.423',  # NG-RAN architecture, interfaces
        '36.300', '36.331', '36.321',  # LTE architecture, RRC, MAC
        '23.401',  # EPC
    ]

    # Select priority documents
    priority_docs = []
    other_docs = []
    for doc in index:
        spec = doc.get('spec', '')
        is_priority = any(ps in spec for ps in priority_specs)
        if is_priority:
            priority_docs.append(doc)
        elif doc['source'] in ('arxiv', 'ietf', 'itu-r'):
            other_docs.append(doc)

    # Sample: all priority + random subset of others
    selected = priority_docs + random.sample(other_docs, min(30, len(other_docs)))
    print(f"  Selected {len(selected)} documents ({len(priority_docs)} priority)")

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

        # Take strategic chunks: beginning (overview), middle (procedures), end (annexes)
        lines = text.split('\n')
        total = len(lines)
        if total < 50:
            continue

        chunks = []
        # Beginning chunk (usually contains overview/scope)
        chunks.append('\n'.join(lines[:80]))
        # 25% mark
        start = total // 4
        chunks.append('\n'.join(lines[start:start+80]))
        # Middle
        mid = total // 2
        chunks.append('\n'.join(lines[mid:mid+80]))
        # 75% mark
        start = 3 * total // 4
        chunks.append('\n'.join(lines[start:start+80]))

        for chunk_idx, chunk in enumerate(chunks):
            if len(chunk.strip()) < 200:
                continue

            messages = [
                {"role": "system", "content": "You are a senior telecommunications engineer creating training data. Generate high-quality, technically accurate Q&A pairs in Korean."},
                {"role": "user", "content": f"""다음 통신 기술 문서를 기반으로 고품질 Q&A 쌍 5개를 생성하세요.

요구사항:
- 질문은 구체적이고 실무적이어야 함 (개념설명, 절차, 계산, 비교, 트러블슈팅 혼합)
- 답변은 상세하고 정확해야 하며, 관련 3GPP/IETF 표준 번호를 인용
- 한국어로 작성하되 기술 용어는 영문 병기 (예: "핸드오버(Handover)")
- 실제 통신 엔지니어가 물어볼 법한 실무 질문 포함

출처: {source} {spec}

문서 내용:
---
{chunk[:3000]}
---

JSON 배열로만 출력:
[{{"instruction": "질문", "output": "상세 답변 (출처: {source} {spec})"}}]"""},
            ]

            response = call_vllm(messages, temperature=0.75)
            pairs = extract_json_array(response)

            for p in pairs:
                if isinstance(p, dict) and 'instruction' in p and 'output' in p:
                    if len(p['instruction']) > 15 and len(p['output']) > 50:
                        all_qa.append({
                            'instruction': p['instruction'].strip(),
                            'output': p['output'].strip(),
                        })

        if (doc_idx + 1) % 10 == 0:
            print(f"  Processed {doc_idx+1}/{len(selected)} docs, {len(all_qa)} Q&A so far")

    print(f"  Document-based generation complete: {len(all_qa)} pairs")
    return all_qa


def generate_supplementary_topics() -> list[dict]:
    """Generate supplementary Q&A for specific high-value topics."""
    print("\n--- Generating topic-specific supplementary Q&A ---")

    topics = [
        {
            "name": "RF 계산 & Link Budget",
            "prompt": """통신 RF 엔지니어를 위한 고품질 Q&A 15개를 생성하세요. 각 답변에는 반드시 구체적인 계산 과정을 포함하세요.

주제:
1. Free Space Path Loss (Friis 공식): FSPL = 20log10(d) + 20log10(f) + 32.45
2. Link Budget 계산 (Tx Power, Antenna Gain, Cable Loss, Path Loss, Fade Margin)
3. EIRP 계산, RSRP/RSRQ/SINR 관계
4. Thermal Noise Floor: N = kTB = -174 + 10log10(BW)
5. Shannon Capacity: C = B × log2(1 + SNR)
6. dB/dBm/dBW 변환
7. 3GPP path loss models (UMa, UMi, RMa from TR 38.901)
8. Antenna gain, beamwidth, array factor 계산

JSON 배열로 출력: [{"instruction": "계산 문제", "output": "단계별 계산 풀이"}]""",
        },
        {
            "name": "5G NR 물리계층 심화",
            "prompt": """5G NR 물리계층 전문가를 위한 Q&A 15개를 생성하세요.

주제:
1. SSB 구조 (PSS, SSS, PBCH, DMRS) 및 beam sweeping
2. CORESET/Search Space 구성 및 PDCCH 디코딩
3. BWP (Bandwidth Part) 개념, 전환, DCI 포맷
4. CSI-RS, SRS 설정 및 빔 관리 (P1/P2/P3 procedure)
5. HARQ 프로세스: CBG 기반 재전송, HARQ-ACK codebook
6. PDSCH/PUSCH resource allocation (Type 0/1), TDRA/FDRA
7. Numerology (μ=0~4), slot 구조, mini-slot
8. DMRS 패턴 (Type 1/2, configuration type)
9. 5G NR carrier aggregation vs dual connectivity
10. Scheduling: DCI format 0_0/0_1/1_0/1_1

JSON 배열로 출력: [{"instruction": "질문", "output": "상세 기술 답변"}]""",
        },
        {
            "name": "5G Core 프로토콜 & 절차",
            "prompt": """5G Core Network 전문가를 위한 Q&A 15개를 생성하세요.

주제:
1. Registration: Initial, Mobility, Periodic, Emergency
2. PDU Session Establishment (4G->5G 비교 포함)
3. Service Request (UE/Network triggered)
4. AN Release & Session Management
5. Xn/N2 Handover 절차 (source/target gNB, AMF)
6. Inter-AMF Handover, Inter-PLMN mobility
7. NF Discovery & Selection (NRF, NSSF)
8. SBA (Service Based Architecture): HTTP/2, service mesh
9. URSP (UE Route Selection Policy) 및 traffic steering
10. N4 (PFCP) 세션 관리: PDR, FAR, URR, QER

각 답변은 메시지 흐름과 NF 간 인터페이스를 구체적으로 설명.
JSON 배열로 출력: [{"instruction": "질문", "output": "상세 절차 설명"}]""",
        },
        {
            "name": "네트워크 장애 분석 & 트러블슈팅",
            "prompt": """통신 네트워크 운용 엔지니어를 위한 트러블슈팅 Q&A 15개를 생성하세요.

주제:
1. 5G NR Random Access 실패 (MSG1~MSG4 각 단계별)
2. Handover 실패: Too Early HO, Too Late HO, HO to Wrong Cell
3. PDCCH/PDSCH 디코딩 실패 원인 분석
4. UL/DL 처리량 저하 원인 분석 및 최적화
5. VoNR Call Setup 실패 시나리오
6. X2/Xn 인터페이스 장애
7. GTP-U tunnel 해제 안 되는 경우
8. SCTP association 장애
9. 5G Core NF 장애 (AMF/SMF/UPF crash recovery)
10. RLF (Radio Link Failure) 분석

각 답변: 증상 → 원인 분석 → 로그/KPI 확인 → 해결 방안 순서로 구성
JSON 배열로 출력: [{"instruction": "장애 시나리오", "output": "단계별 분석 및 해결"}]""",
        },
        {
            "name": "O-RAN & 네트워크 자동화",
            "prompt": """O-RAN 및 네트워크 자동화 전문가를 위한 Q&A 15개를 생성하세요.

주제:
1. O-RAN 아키텍처: O-CU-CP, O-CU-UP, O-DU, O-RU 분리
2. Near-RT RIC: E2 인터페이스, xApp 개발, E2SM
3. Non-RT RIC: A1 인터페이스, rApp, R1 인터페이스
4. O-RAN 7-2x functional split 상세
5. Open Fronthaul: eCPRI, synchronization, latency 요구사항
6. SMO (Service Management and Orchestration)
7. O-RAN 테스트 및 인증 (TIFG, PlugFest)
8. AI/ML 기반 RAN 최적화 (Traffic Steering, QoE Optimization)
9. MEC (Multi-access Edge Computing) + O-RAN 연동
10. Cloud-native RAN: containerized DU/CU, Kubernetes

JSON 배열로 출력: [{"instruction": "질문", "output": "상세 기술 답변"}]""",
        },
        {
            "name": "LTE/LTE-A 심화 & 4G-5G 연동",
            "prompt": """LTE/4G 전문가 및 4G-5G 마이그레이션 엔지니어를 위한 Q&A 15개를 생성하세요.

주제:
1. EN-DC (E-UTRA NR Dual Connectivity): SgNB Addition/Modification
2. EPS Fallback for Voice (5G → 4G VoLTE fallback)
3. IRAT Handover (5G↔4G): N26 interface, connected mode mobility
4. LTE MIMO 모드 (TM1~TM10) 비교 및 사용 시나리오
5. LTE CA 조합 (inter-band, intra-band contiguous/non-contiguous)
6. VoLTE 호 설정 절차 (SIP/SDP over IMS)
7. eICIC/FeICIC (ABS, CRS muting)
8. SON (Self-Organizing Network): ANR, MRO, MLB
9. LTE scheduling 알고리즘 (PF, RR, Max C/I, MLWDF)
10. NB-IoT / LTE-M 차이점 및 coverage enhancement

JSON 배열로 출력: [{"instruction": "질문", "output": "상세 기술 답변"}]""",
        },
        {
            "name": "6G 및 미래 통신 기술",
            "prompt": """6G 및 미래 통신 기술 연구자를 위한 Q&A 15개를 생성하세요.

주제:
1. IMT-2030 비전 및 6G 핵심 KPI (1Tbps, 0.1ms, 10^7 devices/km²)
2. THz 통신: 대역 특성, 전파 모델, 안테나 기술
3. RIS (Reconfigurable Intelligent Surface) 원리 및 활용
4. AI-Native Air Interface: 학습 기반 변복조, 채널 추정
5. Non-Terrestrial Network (NTN): LEO 위성, HAPS
6. Semantic Communication: 의미 기반 전송
7. Integrated Sensing and Communication (ISAC/JCS)
8. Digital Twin for network optimization
9. Quantum communication / QKD in telecom
10. Open RAN evolution toward 6G

JSON 배열로 출력: [{"instruction": "질문", "output": "상세 기술 답변"}]""",
        },
        {
            "name": "다중턴 대화형 Q&A",
            "prompt": """통신 엔지니어가 AI 어시스턴트와 나눌 수 있는 실무 대화 시나리오 10개를 생성하세요.
각 시나리오는 2-3턴의 follow-up 질문을 포함하는 하나의 Q&A로 구성합니다.

예시 형태:
- 사용자: "5G 기지국 설치 시 inter-site distance는 어떻게 결정하나요?"
- AI: [상세 답변]
- 사용자: "그렇다면 3.5GHz 밴드에서 urban 환경이면 ISD를 얼마로 잡아야 하나요?"
- AI: [계산 포함 답변]

시나리오 주제: 기지국 설계, 커버리지 분석, 용량 설계, 장애 처리, 최적화, 표준 해석

이를 instruction/output 형태로 변환하여 JSON 배열로 출력:
[{"instruction": "사용자의 전체 대화 (follow-up 포함)", "output": "AI의 최종 종합 답변"}]""",
        },
    ]

    all_qa = []
    for topic in topics:
        print(f"  Generating: {topic['name']}...")
        messages = [
            {"role": "system", "content": "You are a senior telecommunications engineer and trainer. Create technically accurate, detailed training data in Korean. Always include specific numbers, formulas, and standard references."},
            {"role": "user", "content": topic['prompt']},
        ]

        response = call_vllm(messages, temperature=0.8, max_tokens=6000)
        pairs = extract_json_array(response)

        valid = 0
        for p in pairs:
            if isinstance(p, dict) and 'instruction' in p and 'output' in p:
                if len(p['instruction']) > 15 and len(p['output']) > 50:
                    all_qa.append({
                        'instruction': p['instruction'].strip(),
                        'output': p['output'].strip(),
                    })
                    valid += 1
        print(f"    → {valid} valid pairs")

    print(f"  Topic supplementary complete: {len(all_qa)} pairs")
    return all_qa


def merge_datasets():
    """Merge cleaned + supplementary into final dataset."""
    print("\n--- Merging datasets ---")

    # Load cleaned
    cleaned = []
    with open(CLEANED_PATH, 'r', encoding='utf-8') as f:
        for line in f:
            line = line.strip()
            if line:
                cleaned.append(json.loads(line))

    # Load supplement
    supplement = []
    if SUPPLEMENT_PATH.exists():
        with open(SUPPLEMENT_PATH, 'r', encoding='utf-8') as f:
            for line in f:
                line = line.strip()
                if line:
                    supplement.append(json.loads(line))

    print(f"  Cleaned: {len(cleaned)}, Supplement: {len(supplement)}")

    # Merge and deduplicate
    all_data = cleaned + supplement
    seen = set()
    unique = []
    for item in all_data:
        h = hashlib.md5(item['instruction'][:100].encode()).hexdigest()
        if h not in seen:
            seen.add(h)
            unique.append(item)

    # Shuffle for training
    random.seed(42)
    random.shuffle(unique)

    # Save final
    with open(FINAL_PATH, 'w', encoding='utf-8') as f:
        for item in unique:
            f.write(json.dumps(item, ensure_ascii=False) + '\n')

    print(f"  Final dataset: {len(unique)} pairs → {FINAL_PATH}")
    return len(unique)


def main():
    print("=" * 60)
    print("Stage 1b (v2): Supplementary Q&A Generation")
    print("=" * 60)

    # Check vLLM availability
    try:
        resp = requests.get("http://localhost:8001/v1/models", timeout=5)
        resp.raise_for_status()
        print("vLLM server is available")
    except Exception:
        print("WARNING: vLLM not available, generating topic Q&A only with Ollama fallback")

    # Generate from documents
    doc_qa = generate_from_document_chunks()

    # Generate topic-specific supplementary
    topic_qa = generate_supplementary_topics()

    # Combine and save supplement
    all_supplement = doc_qa + topic_qa
    print(f"\nTotal supplementary Q&A: {len(all_supplement)}")

    with open(SUPPLEMENT_PATH, 'w', encoding='utf-8') as f:
        for item in all_supplement:
            f.write(json.dumps(item, ensure_ascii=False) + '\n')

    # Merge into final dataset
    total = merge_datasets()

    print(f"\n{'='*60}")
    print(f"Complete! Final dataset: {total:,} Q&A pairs")
    print(f"{'='*60}")


if __name__ == '__main__':
    main()
