"""연관 질문 추천기.

답변(이미 생성된 RAG 답변)에서 사용자가 다음으로 궁금해할 만한 질문 N개를
LLM 에 한 번 더 호출해 JSON 으로 받는다.
"""

from __future__ import annotations

import json
import logging
import re
from typing import Any

import httpx

logger = logging.getLogger("qubi.related")

VLLM_URL = "http://localhost:8001/v1/chat/completions"
VLLM_MODEL = "data/training/qwen3-32b-telecom-merged-v5"


_SYS_PROMPT = (
    "통신(5G/3GPP/O-RAN) 답변 직후 사용자가 궁금해할 후속 질문 {n}개를 한국어로 생성. "
    "각 질문은 80자 이내, 서로 다른 측면, 구체적 표준명 포함 가능. "
    "출력은 오직 JSON 배열 한 줄: [\"q1\",\"q2\",\"q3\"] — 다른 텍스트/설명/생각 일절 금지."
)


def _strip_json(text: str) -> str:
    text = text.strip()
    # Qwen3 reasoning <think>...</think> 블록 제거
    text = re.sub(r"<think>.*?</think>", "", text, flags=re.DOTALL).strip()
    # ```json ... ``` 코드블록 제거
    m = re.search(r"```(?:json)?\s*(.+?)```", text, re.DOTALL)
    if m:
        return m.group(1).strip()
    # 첫 번째 [ 부터 마지막 ] 까지 — 산만한 prefix/suffix 제거
    lb = text.find("[")
    rb = text.rfind("]")
    if lb != -1 and rb != -1 and rb > lb:
        return text[lb : rb + 1]
    return text


async def generate_related_questions(
    question: str,
    answer: str,
    n: int = 3,
    *,
    client: httpx.AsyncClient | None = None,
) -> list[str]:
    """LLM 에 후속 질문 생성을 요청. 실패 시 빈 리스트."""
    n = max(1, min(n, 5))
    # 답변이 너무 길면 앞 1500자 + 끝 800자만 — token 절약
    if len(answer) > 2400:
        answer_snippet = answer[:1500] + "\n…\n" + answer[-800:]
    else:
        answer_snippet = answer
    user_text = (
        f"질문: {question[:600]}\n"
        f"답변: {answer_snippet}\n\n"
        f"후속 질문 {n}개 JSON 배열로만:"
    )
    payload: dict[str, Any] = {
        "model": VLLM_MODEL,
        "messages": [
            {"role": "system", "content": _SYS_PROMPT.replace("{n}", str(n))},
            {"role": "user", "content": user_text},
        ],
        "max_tokens": 220,
        "temperature": 0.4,
        # Qwen3 reasoning 끄기 — 곧장 JSON 만 뱉도록
        "chat_template_kwargs": {"enable_thinking": False},
    }

    own_client = client is None
    c = client or httpx.AsyncClient(timeout=30.0)
    try:
        resp = await c.post(VLLM_URL, json=payload)
        if resp.status_code != 200:
            logger.warning("related vllm %s: %s", resp.status_code, resp.text[:200])
            return []
        data = resp.json()
        text = data["choices"][0]["message"]["content"]
    except Exception as e:  # noqa: BLE001
        logger.warning("related question 호출 실패: %s", e)
        return []
    finally:
        if own_client:
            await c.aclose()

    text = _strip_json(text)
    # JSON 파싱 시도
    try:
        items = json.loads(text)
    except Exception:
        # 마지막 수단: 줄별로 추출
        items = [line.lstrip("-•*0123456789. ").strip(' "\'') for line in text.splitlines()]
        items = [x for x in items if x and 5 < len(x) < 200]
    if not isinstance(items, list):
        return []
    out: list[str] = []
    for it in items:
        s = str(it).strip().strip('"').strip("'")
        if 5 < len(s) <= 200:
            out.append(s)
        if len(out) >= n:
            break
    return out
