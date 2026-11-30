#!/usr/bin/env python3
"""v5 Fine-tuning 데이터셋 빌더.

사용자 요구:
- quality.db 에서 C/D/F 등급 답변 수집 → RAG 기반 개선 버전 자동 생성
  (정확한 규격 인용, 올바른 수식 방향, 2000자+ 상세 답변)
- A 등급 답변 일부 포함 (좋은 패턴 유지)
- 최소 100건 고품질 학습 페어

출력: data/training/telecom_qa_v5.jsonl  (chat 포맷)
"""

from __future__ import annotations

import argparse
import json
import logging
import sqlite3
import sys
import time
from pathlib import Path

import httpx

PROJECT_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(PROJECT_ROOT / "src"))

QUALITY_DB = PROJECT_ROOT / "data" / "quality.db"
OUT_PATH = PROJECT_ROOT / "data" / "training" / "telecom_qa_v5.jsonl"

# vLLM 직접 호출 (port 8001) — RAG 게이트 우회 위해 chat API 안 씀
VLLM_URL = "http://localhost:8001/v1/chat/completions"
VLLM_MODEL = "data/training/qwen3-32b-telecom-merged-v4"

# RAG 검색은 별도 — qubi.core.api.rag_service.RAGService.hybrid_search 활용
# (서버 모드 없이 직접 import)


SYSTEM_PROMPT_IMPROVE = """당신은 통신 분야 최고 전문가입니다. 아래에 제시되는
1) 사용자 질문, 2) 기존 답변(품질 낮음 — 등급 C/D/F), 3) RAG 검색 결과 컨텍스트 를 바탕으로
**기존 답변보다 훨씬 우수한 새로운 답변**을 작성하세요.

【필수 요구】
1. **정확한 규격 인용**: TS/TR 번호 + §section 형식 (예: [3GPP TS 38.300 §16.3.1]).
   RAG 컨텍스트에 등장한 spec/section 만 인용. 추측 금지.
2. **수식 방향 올바름**: "X를 높이면 Y가 증가" 같은 진술이 같은 답변 내 모순되지 않게.
3. **2000자 이상 상세 답변**: 도입, 핵심 정의, 절차/매개변수, 수치 임계값, 예시,
   주의사항 모두 포함.
4. **할루시네이션 금지**: RAG 컨텍스트에 없는 함수명·spec 섹션·수치 절대 사용 금지.
   확인 불가 영역은 "확인 불가" 명시.
5. **한국어로 작성**, 약어 첫 등장 시 풀이 병기.

답변만 출력 — 설명/메타데이터 생략.
/no_think"""


SYSTEM_PROMPT_EVAL = """당신은 통신 전문가입니다. RAG 컨텍스트를 바탕으로
정확한 한국어 답변을 작성하세요. 답변에 [3GPP TS xxx.xxx §section] 형식 인용 포함,
2000자 이상 상세히 기술.
/no_think"""


def parse_args():
    p = argparse.ArgumentParser()
    p.add_argument("--n-improve", type=int, default=60,
                   help="C/D/F 답변 개선 생성 개수 (기본 60)")
    p.add_argument("--n-positive", type=int, default=80,
                   help="A 등급 학습 데이터 포함 개수 (기본 80)")
    p.add_argument("--max-tokens", type=int, default=2400)
    p.add_argument("--temperature", type=float, default=0.3)
    return p.parse_args()


def collect_low_grade_samples(limit: int) -> list[dict]:
    """quality.db 에서 C/D/F 등급 + 답변 본문 수집."""
    with sqlite3.connect(QUALITY_DB) as conn:
        conn.row_factory = sqlite3.Row
        rows = conn.execute(
            """SELECT answer_id, query, answer, l5_grade, l5_overall,
                      category, root_cause
               FROM quality_log
               WHERE l5_grade IN ('C','D','F')
                 AND length(query) > 10
                 AND length(answer) > 50
               ORDER BY l5_overall ASC
               LIMIT ?""",
            (limit,),
        ).fetchall()
    return [dict(r) for r in rows]


def collect_a_grade_samples(limit: int) -> list[dict]:
    """quality.db 에서 A 등급 답변 — 길이 충분한 것 선호."""
    with sqlite3.connect(QUALITY_DB) as conn:
        conn.row_factory = sqlite3.Row
        rows = conn.execute(
            """SELECT answer_id, query, answer, l5_grade, l5_overall, category
               FROM quality_log
               WHERE l5_grade = 'A'
                 AND length(answer) > 800
                 AND length(query) > 10
               ORDER BY l5_overall DESC
               LIMIT ?""",
            (limit,),
        ).fetchall()
    return [dict(r) for r in rows]


def get_rag_context(rag_service, query: str, top_k: int = 6) -> str:
    """RAGService 직접 호출 — context 문자열만 추출."""
    try:
        results = rag_service.hybrid_search(query, top_k=top_k)
        return rag_service._build_context(results, max_chars=4000)
    except Exception as e:
        logging.warning("RAG context 실패: %s", e)
        return ""


def call_vllm(client: httpx.Client, system: str, user: str,
              max_tokens: int, temperature: float) -> str:
    resp = client.post(
        VLLM_URL,
        json={
            "model": VLLM_MODEL,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
            "max_tokens": max_tokens,
            "temperature": temperature,
        },
        timeout=180,
    )
    resp.raise_for_status()
    return resp.json()["choices"][0]["message"]["content"]


def build_chat_pair(question: str, answer: str) -> dict:
    """SFT 학습 chat 포맷."""
    return {
        "messages": [
            {"role": "system", "content": SYSTEM_PROMPT_EVAL},
            {"role": "user", "content": question},
            {"role": "assistant", "content": answer},
        ],
        "source": "v5",
    }


def main() -> int:
    args = parse_args()
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )
    log = logging.getLogger("v5_data")
    log.info("=== v5 데이터셋 빌드 시작 ===")

    # RAGService 직접 import — context 생성 위해
    from qubi.core.api.rag_service import RAGService
    rag = RAGService()
    # 임베딩 모델·Milvus 만 로드 (vLLM HTTP 클라이언트 불필요 — 우리가 직접 호출)
    import asyncio
    asyncio.run(rag.initialize())
    log.info("RAGService initialize done")

    OUT_PATH.parent.mkdir(parents=True, exist_ok=True)

    pairs: list[dict] = []
    skipped = 0

    # 1) A 등급 페어 — 그대로 학습 데이터에 합류
    a_samples = collect_a_grade_samples(args.n_positive)
    log.info("A 등급 수집: %d", len(a_samples))
    for s in a_samples:
        if len(s["answer"].strip()) < 200:
            skipped += 1
            continue
        pairs.append(build_chat_pair(s["query"], s["answer"]))

    # 2) C/D/F 등급 — RAG 기반 개선 답변 생성
    low_samples = collect_low_grade_samples(args.n_improve)
    log.info("C/D/F 등급 수집: %d", len(low_samples))

    with httpx.Client() as client:
        for i, s in enumerate(low_samples, 1):
            t0 = time.time()
            ctx = get_rag_context(rag, s["query"])
            if not ctx.strip():
                log.warning("[%d/%d] no RAG context, skip", i, len(low_samples))
                skipped += 1
                continue
            user_prompt = (
                f"【사용자 질문】\n{s['query']}\n\n"
                f"【기존 답변 (등급 {s['l5_grade']}, {s['l5_overall']:.0f}점)】\n"
                f"{(s['answer'] or '').strip()[:1500]}\n\n"
                f"【RAG 검색 컨텍스트】\n{ctx}\n\n"
                f"위 컨텍스트만 근거로 새 고품질 답변을 작성해주세요."
            )
            try:
                improved = call_vllm(client, SYSTEM_PROMPT_IMPROVE, user_prompt,
                                     args.max_tokens, args.temperature)
            except Exception as e:
                log.warning("[%d/%d] vLLM fail: %s", i, len(low_samples), e)
                skipped += 1
                continue
            if len(improved.strip()) < 800:
                log.warning("[%d/%d] improved too short (%d chars), skip",
                            i, len(low_samples), len(improved.strip()))
                skipped += 1
                continue
            pairs.append(build_chat_pair(s["query"], improved))
            log.info("[%d/%d] %s → %d chars (%.1fs)",
                     i, len(low_samples), s.get("category", "?"),
                     len(improved), time.time() - t0)

    log.info("총 페어: %d (skip=%d)", len(pairs), skipped)

    if len(pairs) < 100:
        log.warning("⚠ 100 미만 — 추가 A 등급으로 보충")
        more_a = collect_a_grade_samples(args.n_positive + 100)
        for s in more_a[args.n_positive:]:
            if len(s["answer"].strip()) >= 200:
                pairs.append(build_chat_pair(s["query"], s["answer"]))
            if len(pairs) >= 100:
                break

    with OUT_PATH.open("w", encoding="utf-8") as f:
        for p in pairs:
            f.write(json.dumps(p, ensure_ascii=False) + "\n")

    log.info("=== 완료 → %s (%d pairs) ===", OUT_PATH, len(pairs))
    return 0


if __name__ == "__main__":
    sys.exit(main())
