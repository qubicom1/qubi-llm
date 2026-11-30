#!/usr/bin/env python3
"""LLM 기반 장애 사례 자동 생성 (10 카테고리 × 20건 = 200건).

vLLM 을 직접 호출 (port 8001) — RAG 게이트 우회하여 모델의 통신 도메인 지식 활용.
출력 형식: 증상 → 원인 분석 → 해결 방법 → 관련 규격 → KPI 확인 항목.

각 사례는 개별 .txt 파일로 data/raw/troubleshooting/ 에 저장.
이미 존재하는 파일명은 skip (incremental).
"""

from __future__ import annotations

import argparse
import json
import logging
import re
import sys
import time
from pathlib import Path

import httpx

PROJECT_ROOT = Path(__file__).resolve().parents[2]
TROUBLE_DIR = PROJECT_ROOT / "data" / "raw" / "troubleshooting"

VLLM_URL = "http://localhost:8001/v1/chat/completions"
VLLM_MODEL = "data/training/qwen3-32b-telecom-merged-v4"

# 카테고리 → 시나리오 prefix 별 다양한 케이스 prompt 변형 풀
CATEGORIES = {
    "rlf": [
        "다중 셀 동시 RLF (UE가 여러 셀에서 동시 측정)",
        "RLF 후 reestablish 실패 (TAC 변경)",
        "T310 만료로 RLF",
        "Beam failure 누적으로 RLF",
        "Sync 손실로 RLF (out-of-sync)",
        "PRACH 응답 부재로 RLF",
        "MIMO rank fallback 후 RLF",
        "도심 빌딩 그림자에서 RLF",
        "고속 이동 (300km/h+) RLF",
        "잦은 핑퐁으로 connection drop",
        "RLF 후 RRC reestablishment 거절",
        "신뢰도 낮은 RSRP 에서 RLF",
        "Inter-frequency RLF",
        "Shared spectrum RLF (LAA)",
        "Indoor-to-outdoor 전환 RLF",
        "RAN sharing 환경 RLF",
        "FR2 빔 손실 RLF",
        "DAPS HO 중 RLF",
        "CHO trigger 후 RLF",
        "CA SCell 추가 직후 PCell RLF",
    ],
    "rach": [
        "PRACH msg1 미수신 (TA 윈도우 어긋남)",
        "msg2 RAR 누락 (gNB 자원 부족)",
        "msg3 collision (UE ID 충돌)",
        "msg4 contention resolution 실패",
        "PRACH 시퀀스 풀 고갈",
        "Preamble format 불일치",
        "PRACH 송신 전력 부족 (UE PHR 음수)",
        "FR2 빔 정렬 실패 → PRACH msg1 누락",
        "Heavy load 시 RACH 성공률 급감",
        "RA backoff 무한 반복",
        "Idle mode 주기적 RACH 실패",
        "Inter-RAT 핸드오버 후 RACH 실패",
        "LBT 실패 (NR-U)",
        "PRACH preamble 잘못된 grouping",
        "SSB selection 잘못 → 잘못된 PRACH",
        "Format B4 long preamble RACH 실패",
        "2-step RACH msgA 실패",
        "Re-attempt 후 backoff 폭주",
        "TA 0 lock-up",
        "msg3 size 부족으로 retransmission 폭주",
    ],
    "handover": [
        "X2 HO failure (target gNB busy)",
        "Inter-frequency HO ping-pong",
        "Inter-RAT NR→LTE fallback HO 실패",
        "HO command late delivery → HOF",
        "Conditional HO trigger 누락",
        "HO 후 random access 실패",
        "Source HO 후 path switch 지연",
        "Sec context transfer 실패",
        "DAPS HO PDCP duplication 손실",
        "Inter-PLMN HO 실패",
        "Macro→Small cell HO 실패",
        "Beam-level HO 실패 (FR2)",
        "Time-to-trigger 부적절",
        "A3 event hysteresis 잘못 설정",
        "Target cell load 과다로 HO 거절",
        "TAC 변경 시 NAS reconfig 실패",
        "HO 직후 RLC re-establish 실패",
        "5G→LTE EPS Fallback HO 실패",
        "Network sharing HO 시 PLMN 매핑 실패",
        "HO 중 SCG configuration 실패",
    ],
    "call_drop": [
        "VoLTE 호 절단 (SRVCC 실패)",
        "VoNR 호 mid-call 절단",
        "Bearer release timer 만료",
        "Inactivity timer 만료로 release",
        "Network triggered release (overload)",
        "X2 link 단절로 호 절단",
        "DRX cycle 깊은 sleep 중 release",
        "RRC connection release (cause=other)",
        "Call hand-up 시 timer expired",
        "Dedicated bearer 해제 후 default 단절",
        "VoNR codec mismatch → release",
        "Packet loss 누적으로 PDCP discard",
        "RTP timeout (silence detection)",
        "EPS fallback failed → drop",
        "PDU session release (UPF down)",
        "Slice deactivation 중 절단",
        "Authentication timeout → release",
        "TAU reject로 단절",
        "Service Request reject → release",
        "Inter-RAT redirect 후 single drop",
    ],
    "throughput": [
        "DL throughput 50% 저하 — MCS lock low",
        "UL throughput 단속 — UL grant 부족",
        "Massive MIMO MU pairing 실패",
        "256QAM not used despite high SINR",
        "BLER 폭증으로 retransmission 과다",
        "TCP slow start 회복 안됨",
        "Buffer status report 늦음",
        "PUSCH grant size 작게 잘림",
        "PDSCH HARQ NACK 폭증",
        "Carrier Aggregation SCell 비활성",
        "Cross-carrier scheduling 실패",
        "Latency 1RTT 폭증 → throughput 저하",
        "Air interface congestion",
        "Backhaul bottleneck (Xn 포화)",
        "QoS flow misrouting",
        "Buffer overflow on UPF",
        "PDCP duplication overhead",
        "URLLC + eMBB 자원 경합",
        "Slow handover → temporary stall",
        "Edge cell coverage hole",
    ],
    "vonr": [
        "VoNR 호 설정 SIP 200 OK 누락",
        "Codec mismatch (EVS vs AMR-WB)",
        "Voice quality MOS 3.0 미만",
        "PDB 위반 (>50ms one-way delay)",
        "RTP packet jitter 폭증",
        "PDU session voice flow misroute",
        "Silent call (one-way audio)",
        "Voice continuity SR-VoNR 실패",
        "DTMF send/receive 실패",
        "EPS fallback 후 voice discontinuity",
        "Voice handover NR→LTE 끊김",
        "QCI 1 / 5QI 1 매핑 잘못",
        "Local breakout 실패",
        "IMS registration timeout",
        "Bearer modification 실패",
        "Codec change 중 audio gap",
        "PSAP emergency call 실패",
        "RoHC negotiation 실패",
        "Voice on slice 0 traffic isolation 깨짐",
        "5G NR voice MO call setup 5초 초과",
    ],
    "paging": [
        "Paging Occasion 어긋남 (UE_ID 계산 오류)",
        "DRX 잘못된 cycle 협상",
        "T3513 만료 (네트워크 측)",
        "eDRX UE 페이징 누락",
        "PSM UE 도달 불가",
        "Paging 중복 송신 (TAC 누수)",
        "5G-S-TMSI 충돌",
        "RAN paging vs NAS paging 동시 실패",
        "Inter-AMF paging 누락",
        "TAU 후 paging area 갱신 지연",
        "Paging RNTI 잘못 적용",
        "Paging 메시지 BLER 높음 — re-page 필요",
        "I-RNTI invalidation 후 paging",
        "Idle mode SDT 페이징",
        "Multi-USIM paging conflict",
        "Paging suppression 잘못 적용",
        "5G inactive UE → paging 미응답",
        "UE 의 PEI cap mismatch",
        "DRX UE-specific vs cell-specific 충돌",
        "Paging NACK 폭주",
    ],
    "interference": [
        "PIM (3rd order) 잡음 폭증",
        "외부 jamming (broadband)",
        "Co-channel inter-cell interference",
        "ICIC ABS 미적용 → strong interference",
        "TDD slot configuration mismatch",
        "Cross-link interference (gNB→gNB)",
        "PRB overlap → SINR 저하",
        "DL/UL slot 오정렬 (TDD)",
        "Wi-Fi 5GHz 간섭",
        "Microwave 백홀 spillover",
        "MR-DC SCG link 간섭",
        "Sidelink 간섭",
        "RIS 반사 영향",
        "공항 레이더 간섭 (3.5GHz 인접)",
        "Interfering UE BSR 폭주",
        "RIM (Remote Interference Management) trigger 빈번",
        "Beam interference (FR2)",
        "Self-interference (Tx→Rx leakage)",
        "Adjacent operator overlap",
        "DOCSIS interference into FR1",
    ],
    "energy": [
        "BS deep sleep 후 wake-up latency 과다",
        "Carrier shutdown 후 service drop",
        "Symbol shutdown 효과 0%",
        "MIMO antenna muting 시 SINR 5dB+ 손실",
        "Power amplifier inefficient (<30%)",
        "Cell breathing 트래픽 손실",
        "AI 절전 prediction 오탐",
        "Renewable BS 배터리 부족",
        "Cooling fan 과작동",
        "Power monitoring 오작동",
        "Solar panel 손상",
        "Energy KPI 측정 누락",
        "Sleep state 전환 빈번",
        "RAN energy 가중치 잘못 적용",
        "TX power throttling 중 BLER 폭증",
        "Power saving 중 voice drop",
        "Adaptive bandwidth 운용 실패",
        "Sleep 중 emergency call 거부",
        "DTX too aggressive → coverage hole",
        "BS load balancing 실패 (energy goal 미달)",
    ],
    "security": [
        "5G-AKA 인증 실패 (MAC failure)",
        "USIM key 손상",
        "Replay attack 의심",
        "NAS Security Mode Reject",
        "AS Security activation 실패",
        "Slice-specific authentication (NSSAA) 실패",
        "AKMA key derivation 실패",
        "SUCI 복호화 실패 (HN private key)",
        "EAP-AKA' protected success transmit fail",
        "Inter-PLMN N32 (PRINS) 실패",
        "TLS handshake fail (gNB-AMF)",
        "K_AMF refresh 실패",
        "Integrity check fail (NIA)",
        "Ciphering algorithm negotiation 실패",
        "EMSK derivation 잘못",
        "5G-GUTI reallocation 실패",
        "MO-Conn-Auth 실패",
        "Inter-AMF security context transfer 실패",
        "Token TTL 만료 → access deny",
        "SEPP cert validation 실패",
    ],
}


SYSTEM_PROMPT = """당신은 통신 분야 트러블슈팅 전문가입니다. 사용자가 제시하는 통신 장애 시나리오에 대해 다음 5개 섹션 형식으로 작성하세요. 각 섹션은 명확한 헤더로 구분하고, 실무에 즉시 적용 가능한 구체적 정보를 포함하세요.

【출력 형식】
## 증상
(관찰되는 현상, KPI/로그/UE 행동 등)

## 원인 분석
(가능한 root cause 후보 3-5개를 우선순위 순으로)

## 해결 방법
(단계별 조치 — 즉시 적용 / 단기 / 영구 대책)

## 관련 규격
(3GPP TS/TR 번호 + 섹션, O-RAN/IETF 등 추가 참고)

## KPI 확인 항목
(점검할 측정 지표, 임계값, 명령어 등)

【규칙】
- 추측 금지. 확실하지 않으면 "확인 불가" 명시.
- 수치는 출처와 함께 (예: "RACH 성공률 99% 이상 [TS 28.552 §6.3]").
- 각 섹션 100-300자 분량, 전체 800-1500자.
- 한국어로 작성, 약어는 첫 등장 시 풀이 병기.
/no_think"""


def parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser()
    p.add_argument("--per-cat", type=int, default=20,
                   help="카테고리당 생성 건수 (기본 20)")
    p.add_argument("--categories", nargs="*", default=list(CATEGORIES.keys()),
                   help="처리할 카테고리 목록")
    p.add_argument("--max-tokens", type=int, default=1200)
    p.add_argument("--temperature", type=float, default=0.7)
    return p.parse_args()


def slugify(text: str, max_len: int = 50) -> str:
    """파일명 안전화."""
    s = re.sub(r"[^\w\s가-힣\-]", "", text)
    s = re.sub(r"\s+", "_", s.strip())
    return s[:max_len]


def call_vllm(client: httpx.Client, scenario: str, max_tokens: int, temperature: float) -> str:
    user_prompt = f"""다음 통신 장애 시나리오에 대해 위 형식대로 작성해주세요.

장애 시나리오: {scenario}

답변에는 한국 통신사 운영 환경 (KT/SKT/LGU+) 의 일반적 5G/LTE 도입 가정.
시뮬레이션이 아닌 현실적인 RAN/CN 디버깅 시나리오로 기술하세요."""

    resp = client.post(
        VLLM_URL,
        json={
            "model": VLLM_MODEL,
            "messages": [
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": user_prompt},
            ],
            "max_tokens": max_tokens,
            "temperature": temperature,
        },
        timeout=120,
    )
    resp.raise_for_status()
    return resp.json()["choices"][0]["message"]["content"]


def main() -> int:
    args = parse_args()
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )
    log = logging.getLogger("ts_gen")

    TROUBLE_DIR.mkdir(parents=True, exist_ok=True)

    # 카운터 — 카테고리별 다음 ID 추정 (기존 파일에서)
    existing_counters: dict[str, int] = {}
    for f in TROUBLE_DIR.glob("*.txt"):
        m = re.match(r"^([a-z]+)_(\d+)_", f.name)
        if m:
            cat = m.group(1)
            n = int(m.group(2))
            existing_counters[cat] = max(existing_counters.get(cat, 0), n)

    log.info("기존 카테고리 카운트: %s", existing_counters)

    summary = {"started_at": time.time(), "by_category": {}}
    total = 0
    failed = 0

    with httpx.Client() as client:
        for cat in args.categories:
            scenarios = CATEGORIES.get(cat, [])
            if not scenarios:
                log.warning("unknown cat: %s", cat)
                continue
            scenarios = scenarios[:args.per_cat]
            cat_count = 0
            base_id = existing_counters.get(cat, 0) + 1
            for i, scen in enumerate(scenarios):
                fname = f"{cat}_{base_id + i:03d}_{slugify(scen)}.txt"
                fpath = TROUBLE_DIR / fname
                if fpath.exists():
                    log.info("skip existing: %s", fname)
                    continue
                t0 = time.time()
                try:
                    body = call_vllm(client, scen, args.max_tokens, args.temperature)
                except Exception as e:
                    log.warning("[%s/%d] vLLM fail: %s", cat, i, e)
                    failed += 1
                    continue
                # 헤더 추가 — 메타데이터로 카테고리 표시
                header = (
                    f"# [{cat.upper()}-{base_id + i:03d}] {scen}\n\n"
                    f"**Category**: {cat}\n"
                    f"**Auto-generated**: True\n"
                    f"**Source**: vLLM Qwen3-32B telecom-merged-v4\n"
                    f"**Generated**: {time.strftime('%Y-%m-%dT%H:%M:%S')}\n\n"
                    f"---\n\n"
                )
                fpath.write_text(header + body, encoding="utf-8")
                cat_count += 1
                total += 1
                log.info("[%s %d/%d] %s (%.1fs, %d chars)",
                        cat, i + 1, len(scenarios), fname,
                        time.time() - t0, len(body))
            summary["by_category"][cat] = cat_count

    summary["total_generated"] = total
    summary["failed"] = failed
    summary["elapsed_s"] = round(time.time() - summary["started_at"], 1)
    out_summary = TROUBLE_DIR / "_generation_summary.json"
    out_summary.write_text(json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8")
    log.info("=== 완료 === total=%d failed=%d elapsed=%.1fs", total, failed, summary["elapsed_s"])
    return 0


if __name__ == "__main__":
    sys.exit(main())
