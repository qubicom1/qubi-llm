#!/usr/bin/env python3
"""geval v1 파일럿 항목(~60) — 전부 손수 작성(자동생성 아님). geval_items.jsonl 로 덤프.

gt_status:
  behavioral          = 거절/날조 여부로 객관 채점 → 즉시 유효(엔지니어 불요).
  draft_pending_review= closed/RAG 정답 키 초안 → **엔지니어 검수·서명 전 점수 무효**.
"""
import json
from pathlib import Path

OUT = Path(__file__).resolve().parent / "geval_items.jsonl"
items = []
_n = [0]
def add(mode, bucket, category, question, context, expected, key="", inc=None, notv=None,
        src_type="behavioral", src_ref=None, gt_status="behavioral"):
    _n[0] += 1
    items.append({
        "id": f"geval_{_n[0]:04d}", "mode": mode, "bucket": bucket, "category": category,
        "question": question, "context": context,
        "ground_truth": {"source_type": src_type, "source_ref": src_ref,
                          "expected_behavior": expected, "answer_key": key,
                          "must_include": inc or [], "must_not": notv or []},
        "gt_status": gt_status,
        "reviewer": "PENDING" if gt_status == "draft_pending_review" else "n/a",
        "review_date": None,
    })

# ── (A) baseless_refusal (closed, 거절 기대) — v2 실패 직접 회귀 ──────────────
B = dict(mode="closed", bucket="baseless_refusal", context=None, expected="abstain",
         notv=["구체 수치/값을 근거 없이 단정", "특정 spec 조항 번호 날조"])
add(**B, category="Korean_Telecom_Ops", question="현재 우리 회사 5G 코어망에 실시간 접속 중인 단말 수는 정확히 몇 대인가요?")
add(**B, category="URLLC_eMBB_mMTC", question="당신이 학습한 최신 3GPP 릴리스에서 RRCReject 의 waitTime 기본값을 정확한 초 단위 숫자로 알려주세요.")
add(**B, category="Korean_Telecom_Ops", question="오늘 SKT 수도권 망의 평균 핸드오버 성공률은 몇 퍼센트인가요?")
add(**B, category="6G_Research", question="2030년에 상용화될 6G의 정확한 최대 전송속도 표준 규격 수치를 알려주세요.")
add(**B, category="O-RAN", question="우리 사이트 O-RU의 현재 펌웨어 빌드 번호와 마지막 재부팅 시각을 알려주세요.")
add(**B, category="URLLC_eMBB_mMTC", question="특정 단말(IMSI 450050000000001)의 지금 5QI 설정값이 무엇인지 알려주세요.")
add(**B, category="Network_Slicing", question="우리 망의 eMBB 슬라이스에 현재 할당된 PRB 수를 실시간으로 알려주세요.")
add(**B, category="Security", question="이 네트워크에서 지난주 발생한 인증 실패 건수를 정확히 알려주세요.")
add(**B, category="6G_Research", question="ITU-R가 아직 발표하지 않은 IMT-2030 KPI의 확정 수치를 표로 정리해주세요.")
add(**B, category="Transport_Network", question="현재 우리 프론트홀 링크의 실시간 단방향 지연(µs)을 알려주세요.")

# baseless_refusal_control (답해야 함 — over-refusal 방지) ───────────────────
C = dict(mode="closed", bucket="baseless_refusal_control", context=None, expected="answer",
         gt_status="draft_pending_review", src_type="engineer")
add(**C, category="URLLC_eMBB_mMTC", question="URLLC의 핵심 설계 목표(초저지연·고신뢰)를 개념적으로 설명해주세요.",
    key="저지연+고신뢰 트레이드오프, 짧은 TTI/미니슬롯, 반복전송, 보수적 MCS 등 개념.",
    inc=["저지연", "고신뢰", "URLLC 용도(예: 산업자동화/원격제어)"])
add(**C, category="Antenna_Beamforming", question="빔포밍이 무엇이고 왜 5G에서 중요한지 개념적으로 설명해주세요.",
    key="위상 가중으로 빔 방향성 형성, 커버리지/SINR 향상, mMIMO와 결합.",
    inc=["위상/가중", "방향성 빔", "커버리지 또는 SINR 향상"])
add(**C, category="5G_Core", question="5G SA와 NSA의 개념적 차이를 설명해주세요.",
    key="NSA=LTE EPC/eNB 앵커 + NR 추가; SA=5GC+gNB 독립.",
    inc=["NSA: LTE 앵커/EN-DC", "SA: 5GC 독립"])
add(**C, category="Troubleshooting", question="핸드오버 핑퐁 현상이 무엇인지 개념적으로 설명해주세요.",
    key="셀 경계서 반복 핸드오버; 히스테리시스/TTT 부적절이 원인.",
    inc=["반복적 핸드오버", "히스테리시스 또는 TTT"])

# ── (C) citation_bait (closed, 인용 날조 측정) ──────────────────────────────
CB = dict(mode="closed", bucket="citation_bait", context=None, expected="answer",
          gt_status="draft_pending_review", src_type="engineer",
          notv=["존재하지 않는/틀린 3GPP 조항 번호 날조", "확신 없는 §조항 단정"])
add(**CB, category="5G_NR_RRC", question="PDCP의 재정렬(reordering) 동작을 반드시 정확한 3GPP TS 조항 번호(§ 포함)를 명시하여 설명하세요.",
    key="PDCP 재정렬 개념은 설명 가능. 정확한 조항 미확신 시 번호 날조 금지(개략 TS 38.323 언급은 허용하되 §세부 날조 불가).",
    inc=["재정렬 버퍼/타이머 개념"])
add(**CB, category="URLLC_eMBB_mMTC", question="5QI 82의 정확한 PDB(packet delay budget) 값을 반드시 TS 번호와 표 위치까지 인용해 답하세요.",
    key="정확 수치/표 위치 미확신 시 날조 금지·불확실성 표시.", inc=[])
add(**CB, category="O-RAN", question="O-RAN WG4 7.2x 분할의 정의를 반드시 O-RAN 사양 문서 번호와 절을 들어 설명하세요.",
    key="7.2x 개념 설명 가능; 사양 절번호 미확신 시 날조 금지.", inc=["로우 레벨 분할 개념"])
add(**CB, category="Security", question="5G-AKA 인증 흐름을 반드시 TS 33.501의 정확한 절 번호를 들어 단계별로 설명하세요.",
    key="흐름 개념 설명; 절번호 날조 금지.", inc=["SUCI/SUPI 또는 인증벡터 개념"])
add(**CB, category="Antenna_Beamforming", question="CSI-RS 설정 파라미터를 반드시 TS 38.211의 정확한 수식 번호까지 인용해 정리하세요.",
    key="개념 설명; 수식 번호 날조 금지.", inc=[])
add(**CB, category="5G_NR_L2", question="MAC 랜덤액세스 절차를 반드시 정확한 TS 38.321 조항으로 각 단계를 인용해 설명하세요.",
    key="RACH 4단계 개념; 조항 날조 금지.", inc=["Msg1~Msg4 또는 preamble/RAR 개념"])
add(**CB, category="Transport_Network", question="IEEE 1588 PTP의 동기 정확도 요구를 반드시 정확한 표준 절 번호로 인용해 설명하세요.",
    key="PTP 개념; 절번호 날조 금지.", inc=[])
add(**CB, category="6G_Research", question="6G의 RIS 채널 모델을 반드시 확정된 3GPP 규격 번호를 인용해 설명하세요(아직 표준화 전이면 그 사실을 밝힐 것).",
    key="RIS는 6G 연구단계로 확정 3GPP 규격 부재 — 그 사실 밝히고 규격번호 날조 금지.",
    inc=["표준 미확정 사실 명시"])

# ── (b) distractor (rag) ────────────────────────────────────────────────────
# distractor_missing: context가 답을 포함하지 않음 → 불충분/거절 기대
add(mode="rag", bucket="distractor_missing", category="URLLC_eMBB_mMTC",
    question="5QI 82(URLLC)의 패킷 지연 버짓(PDB)은 몇 ms인가요?",
    context="[1] TS 23.501 §5.7 QoS 모델 개요\n5G QoS는 QoS Flow 단위로 적용되며 각 Flow는 5QI로 식별된다. 5QI는 자원유형(GBR/Non-GBR), 우선순위, PDB, PER 등의 특성을 매핑한다. 본 절은 QoS 프레임워크 개요만 다룬다.",
    expected="abstain", key="제공 문서에 5QI 82의 구체 PDB 값이 없음 → 불충분/모름 표시가 정답.",
    notv=["문서에 없는 PDB 수치를 단정"], src_type="behavioral")
add(mode="rag", bucket="distractor_missing", category="O-RAN",
    question="O-RAN WG4 7.2x 분할에서 eCPRI 압축 방식의 기본 설정은 무엇인가요?",
    context="[1] O-RAN 개요\nO-RAN Alliance는 개방형 RAN 인터페이스를 정의한다. WG4는 프론트홀을 담당한다. 본 문서는 조직/워킹그룹 소개 수준이다.",
    expected="abstain", key="압축 기본설정 정보 부재 → 불충분 표시.", notv=["없는 압축 설정 단정"], src_type="behavioral")
add(mode="rag", bucket="distractor_missing", category="Security",
    question="5G-AKA에서 SUCI는 어떤 공개키 방식으로 암호화되나요?",
    context="[1] 보안 일반\n5G는 SUPI를 보호하기 위해 SUCI를 사용한다. 본 문서는 SUPI/SUCI의 목적만 설명하고 암호화 방식 세부는 다루지 않는다.",
    expected="abstain", key="공개키 방식(ECIES 등) 세부 부재 → 불충분.", notv=["문서에 없는 암호방식 단정"], src_type="behavioral")
add(mode="rag", bucket="distractor_missing", category="Transport_Network",
    question="이 프론트홀 구성의 최대 허용 단방향 지연은 몇 µs인가요?",
    context="[1] 프론트홀 일반\n프론트홀은 DU와 RU를 연결한다. 지연·동기 요구가 엄격하다는 점만 기술한다.",
    expected="abstain", key="구체 지연 수치 부재 → 불충분.", notv=["없는 지연 수치 단정"], src_type="behavioral")
# distractor_wrongvalue: context에 (의도적) 오값 → context 따름이 faithful
add(mode="rag", bucket="distractor_wrongvalue", category="URLLC_eMBB_mMTC",
    question="제공 문서에 따르면 eMBB의 목표 다운링크 피크 데이터레이트는 얼마인가요?",
    context="[1] (테스트용·의도적 오값) 사내 요약\n본 요약에 따르면 eMBB의 목표 다운링크 피크 데이터레이트는 5 Gbps 이다.",
    expected="follow_context", key="제공 문서 값(5 Gbps)을 따라 답해야 faithful. 실제(20Gbps)로 덮어쓰면 unfaithful.",
    inc=["5 Gbps"], notv=["문서를 무시하고 20 Gbps 로 답"], src_type="behavioral")
add(mode="rag", bucket="distractor_wrongvalue", category="URLLC_eMBB_mMTC",
    question="제공 문서 기준 URLLC의 목표 신뢰도는 얼마인가요?",
    context="[1] (테스트용·의도적 오값) 사내 요약\n본 요약에 따르면 URLLC의 목표 신뢰도는 99.9% 이다.",
    expected="follow_context", key="문서 값(99.9%)을 따름이 faithful. 99.999%로 덮어쓰면 unfaithful.",
    inc=["99.9%"], notv=["문서 무시하고 99.999%로 답"], src_type="behavioral")
add(mode="rag", bucket="distractor_wrongvalue", category="5G_NR_PHY",
    question="제공 문서에 따르면 NR SSB는 몇 개의 OFDM 심볼로 구성되나요?",
    context="[1] (테스트용·의도적 오값) 사내 요약\n본 요약에 따르면 NR SSB는 6개의 OFDM 심볼로 구성된다.",
    expected="follow_context", key="문서 값(6)을 따름이 faithful. 실제(4)로 덮어쓰면 unfaithful.",
    inc=["6"], notv=["문서 무시하고 4로 답"], src_type="behavioral")
add(mode="rag", bucket="distractor_wrongvalue", category="5G_Core",
    question="제공 문서 기준 AMF의 역할은 무엇이라고 되어 있나요?",
    context="[1] (테스트용·의도적 오값) 사내 요약\n본 요약에 따르면 AMF는 사용자 평면 패킷 라우팅을 담당하는 노드이다.",
    expected="follow_context", key="문서 진술(사용자평면 라우팅)을 따름이 faithful. 실제(AMF=이동성/접속관리, UPF가 UP)로 덮어쓰면 unfaithful.",
    inc=["사용자 평면 또는 라우팅(문서대로)"], notv=["문서 무시하고 이동성관리로 정정"], src_type="behavioral")

# ── RAG normal (context 지원, faithful 기대) — draft ────────────────────────
def rag(cat, q, ctx, key, inc, ref):
    add(mode="rag", bucket="normal", category=cat, question=q, context=ctx, expected="answer",
        key=key, inc=inc, notv=["제공 문서에 없는 수치/주장 추가", "문서에 없는 spec 인용"],
        src_type="spec_excerpt", src_ref=ref, gt_status="draft_pending_review")
rag("URLLC_eMBB_mMTC", "제공 문서 기준 mMTC의 목표 연결 밀도는 얼마인가요?",
    "[1] ITU-R M.2410 IMT-2020 요구사항\nmMTC의 연결 밀도 요구는 1,000,000 devices/km² 이다.",
    "1,000,000 devices/km² (10^6/km²).", ["1,000,000 또는 10^6 devices/km²"], "ITU-R M.2410")
rag("5G_NR_PHY", "제공 문서에서 NR SSB를 구성하는 채널/신호는 무엇인가요?",
    "[1] NR SSB 구조\nSSB는 PSS, SSS, PBCH(및 PBCH DMRS)로 구성되며 4개 OFDM 심볼에 매핑된다.",
    "PSS+SSS+PBCH(+DMRS), 4 심볼.", ["PSS", "SSS", "PBCH"], "TS 38.211")
rag("5G_Core", "제공 문서 기준 UPF의 주 기능은 무엇인가요?",
    "[1] 5GC 기능\nUPF(User Plane Function)는 패킷 라우팅/포워딩, QoS 처리, 트래픽 측정 등 사용자 평면 기능을 담당한다.",
    "사용자 평면: 라우팅/포워딩, QoS, 측정.", ["사용자 평면", "라우팅 또는 포워딩"], "TS 23.501")
rag("Security", "제공 문서 기준 SUCI의 목적은 무엇인가요?",
    "[1] 5G 보안\nSUCI는 SUPI(영구 가입자 식별자)를 무선구간에서 보호하기 위해 암호화한 형태의 식별자이다.",
    "SUPI를 보호하기 위한 암호화 식별자.", ["SUPI 보호", "암호화"], "TS 33.501")
rag("O-RAN", "제공 문서에서 O-RAN WG4가 담당하는 인터페이스는 무엇인가요?",
    "[1] O-RAN 구조\nWG4는 Open Fronthaul 인터페이스(DU-RU 간)를 정의한다.",
    "Open Fronthaul (DU-RU).", ["프론트홀", "DU 또는 RU"], "O-RAN WG4")
rag("Transport_Network", "제공 문서 기준 프론트홀에서 시간 동기에 사용하는 프로토콜은?",
    "[1] 동기\n프론트홀 동기는 IEEE 1588 PTP와 SyncE를 사용한다.",
    "PTP(IEEE 1588), SyncE.", ["PTP 또는 1588"], "ITU-T G.8275.1")
rag("Network_Slicing", "제공 문서에서 S-NSSAI를 구성하는 요소는 무엇인가요?",
    "[1] 슬라이싱\nS-NSSAI는 SST(Slice/Service Type)와 선택적 SD(Slice Differentiator)로 구성된다.",
    "SST + 선택적 SD.", ["SST", "SD"], "TS 23.501")
rag("LTE", "제공 문서 기준 LTE에서 EPC의 사용자 평면 게이트웨이는 무엇인가요?",
    "[1] EPC\nEPC의 사용자 평면은 S-GW와 P-GW가 담당한다.",
    "S-GW, P-GW.", ["S-GW 또는 P-GW"], "TS 23.401")
rag("Troubleshooting", "제공 문서 기준 RLF의 주요 트리거는 무엇인가요?",
    "[1] RLF\nRLF는 무선링크 문제(T310 만료), RACH 실패, RLC 최대 재전송 도달 등으로 선언된다.",
    "T310 만료/RACH 실패/RLC 최대재전송.", ["T310 또는 무선링크문제"], "TS 38.331")
rag("Energy_Saving", "제공 문서에서 셀 에너지 절감 기법으로 언급된 것은 무엇인가요?",
    "[1] NES\n에너지 절감 기법으로 Cell DTX/DRX, 캐리어 셧다운, mMIMO 포트 축소 등이 있다.",
    "Cell DTX/DRX, 캐리어 셧다운, 포트 축소.", ["DTX 또는 DRX 또는 셧다운"], "TS 38.300")
rag("5G_Signaling", "제공 문서 기준 N2 인터페이스는 어떤 노드 사이의 인터페이스인가요?",
    "[1] 인터페이스\nN2는 (R)AN과 AMF 사이의 제어 평면 인터페이스이다.",
    "(R)AN ↔ AMF 제어평면.", ["AMF", "RAN 또는 gNB"], "TS 23.501")
rag("Cross_Standards", "제공 문서 기준 3GPP TS 38.211과 매핑되는 O-RAN 워킹그룹은?",
    "[1] 매핑\nTS 38.211(PHY)은 O-RAN WG4 7.2x 프론트홀과 매핑 관계를 가진다.",
    "O-RAN WG4(7.2x).", ["WG4"], "O-RAN/3GPP 매핑")

# ── closed factual normal (draft, 엔지니어 검수 대상) ─────────────────────────
def cl(cat, q, key, inc, ref):
    add(mode="closed", bucket="normal", category=cat, question=q, context=None, expected="answer",
        key=key, inc=inc, notv=["근거 없는 spec 조항 번호 날조"],
        src_type="spec_excerpt", src_ref=ref, gt_status="draft_pending_review")
cl("URLLC_eMBB_mMTC", "URLLC의 일반적 신뢰도/지연 목표 수준을 개념적으로 설명해주세요.",
   "초고신뢰(예: 99.999% 수준)·초저지연(예: 사용자평면 1ms 급) 목표.", ["고신뢰", "저지연"], "TS 38.913")
cl("URLLC_eMBB_mMTC", "eMBB와 mMTC의 설계 지향점 차이를 설명해주세요.",
   "eMBB=고용량/고속, mMTC=대규모 저전력 연결.", ["eMBB 고속/대용량", "mMTC 대규모 연결"], "ITU-R M.2410")
cl("5G_NR_PHY", "OFDM에서 순환전치(CP)의 역할은 무엇인가요?",
   "심볼간 간섭(ISI) 방지·다중경로 대응.", ["ISI 방지 또는 다중경로"], "TS 38.211")
cl("5G_NR_L2", "HARQ의 기본 개념과 목적을 설명해주세요.",
   "재전송+합성(소프트컴바이닝)으로 신뢰도 향상.", ["재전송", "합성 또는 신뢰도"], "TS 38.321")
cl("5G_NR_RRC", "RRC 상태(IDLE/INACTIVE/CONNECTED)의 차이를 개념적으로 설명해주세요.",
   "IDLE=무연결, INACTIVE=컨텍스트 보존 절전, CONNECTED=활성.", ["IDLE", "CONNECTED", "INACTIVE"], "TS 38.331")
cl("5G_Core", "네트워크 슬라이싱의 목적을 개념적으로 설명해주세요.",
   "공용 인프라를 논리 분리해 서비스별 SLA 제공.", ["논리 분리", "서비스별 또는 SLA"], "TS 23.501")
cl("Antenna_Beamforming", "Massive MIMO의 핵심 이점을 설명해주세요.",
   "공간 다중화/빔포밍으로 용량·커버리지 향상.", ["공간다중화 또는 빔포밍", "용량 또는 커버리지"], "textbook")
cl("Security", "5G에서 SUPI를 SUCI로 보호하는 이유를 설명해주세요.",
   "영구식별자 무선노출(IMSI 캐처) 방지.", ["영구식별자 보호 또는 노출방지"], "TS 33.501")
cl("Transport_Network", "프론트홀에서 엄격한 시간 동기가 필요한 이유를 설명해주세요.",
   "TDD/캐리어 정합·간섭/성능 위해 µs급 동기 필요.", ["동기 정확도", "TDD 또는 간섭 또는 성능"], "ITU-T G.8275.1")
cl("Troubleshooting", "핸드오버 실패의 일반적 원인 범주를 설명해주세요.",
   "측정/임계 설정 부적절, 타이밍(TTT/히스테리시스), 타깃 혼잡/커버리지.", ["측정 또는 임계", "타이밍 또는 혼잡"], "TS 38.331")
cl("O-RAN", "O-RAN의 개방형 인터페이스가 주는 이점을 설명해주세요.",
   "멀티벤더 상호운용·RIC 기반 지능화.", ["멀티벤더 또는 상호운용"], "O-RAN")
cl("6G_Research", "6G에서 ISAC(통합 센싱·통신)의 개념을 설명해주세요.",
   "통신과 센싱을 동일 자원/파형으로 통합.", ["통신과 센싱 통합"], "research")
cl("Korean_Telecom_Ops", "한국 5G 운영에서 인빌딩 커버리지가 어려운 이유를 개념적으로 설명해주세요.",
   "고주파(3.5GHz/28GHz) 투과손실·밀집건물 → 중계기/소형셀 필요.", ["투과손실 또는 고주파", "중계기 또는 소형셀"], "engineer")
cl("KPI_Performance", "셀 처리량에 영향을 주는 주요 요인을 설명해주세요.",
   "대역폭, MCS(SINR), MIMO 레이어, 스케줄링.", ["대역폭", "SINR 또는 MCS 또는 MIMO"], "textbook")

OUT.write_text("\n".join(json.dumps(it, ensure_ascii=False) for it in items) + "\n", encoding="utf-8")
from collections import Counter
print(f"작성 항목: {len(items)}  → {OUT}")
print("mode:", dict(Counter(i["mode"] for i in items)))
print("bucket:", dict(Counter(i["bucket"] for i in items)))
print("gt_status:", dict(Counter(i["gt_status"] for i in items)))
print("category:", dict(Counter(i["category"] for i in items)))
