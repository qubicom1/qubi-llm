# -*- coding: utf-8 -*-
"""평가셋 질문들의 검색용 재작성 질의를 미리 만들어 캐시로 저장한다.

측정 중에 LLM 을 부르지 않기 위해서다. 캐시를 쓰면 재작성이 결정론적이 되고,
같은 캐시로 몇 번을 재측정해도 검색 질의가 동일하다.

usage: build_rewrite_cache.py <출력.jsonl> <입력.jsonl> [...]
  입력 파일은 question 또는 query 키를 가진 jsonl.
"""
import io
import os
import sys
import json
import asyncio

SYS = "너는 통신 문서 검색 질의를 만드는 도구다. 설명하지 말고 검색어만 출력한다."
TMPL = """다음 질문에서 문서 검색에 쓸 핵심 검색어만 뽑아라.

규칙:
- 기술 용어와 핵심 개념만 남긴다
- 시나리오 묘사(예: FR1 sub-6 도심, high-load eMBB 시간대)는 버린다
- 지시문(설명해주세요, 분석하고, 비교해주세요, 제공 문서 기준)은 버린다
- 3~8 단어, 한 줄만 출력한다

질문: {q}
검색어:"""


def _qof(d):
    for k in ("question", "query", "q"):
        if d.get(k):
            return d[k]
    return None


async def main(out, paths, url, model):
    import httpx
    seen, qs = set(), []
    for p in paths:
        for line in io.open(p, encoding="utf-8"):
            if not line.strip():
                continue
            q = _qof(json.loads(line))
            if q and q.strip() not in seen:
                seen.add(q.strip())
                qs.append(q.strip())
    print("고유 질문 %d건" % len(qs), flush=True)

    rows, empty, same = [], 0, 0
    async with httpx.AsyncClient(timeout=90) as c:
        for i, q in enumerate(qs):
            rw = ""
            try:
                r = await c.post(url, json={
                    "model": model,
                    "messages": [{"role": "system", "content": SYS},
                                 {"role": "user", "content": TMPL.format(q=q)}],
                    "temperature": 0.0, "max_tokens": 48,
                    "chat_template_kwargs": {"enable_thinking": False}})
                rw = (r.json()["choices"][0]["message"]["content"] or "").strip().split("\n")[0].strip()
                for pre in ("검색어:", "검색어 :", "-", "*"):
                    if rw.startswith(pre):
                        rw = rw[len(pre):].strip()
                rw = rw[:120]
            except Exception:
                rw = ""
            if not rw:
                empty += 1
                rw = q                      # 실패 시 원문 유지 (안전)
            if rw.strip() == q.strip():
                same += 1
            rows.append({"q": q, "rewrite": rw})
            if (i + 1) % 25 == 0:
                print("  %d/%d" % (i + 1, len(qs)), flush=True)

    with io.open(out, "w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    print()
    print("저장: %s (%d건)" % (out, len(rows)))
    print("  재작성 실패(원문 유지): %d건" % empty)
    print("  원문과 동일          : %d건" % same)
    print()
    print("샘플 5건:")
    for r in rows[:5]:
        print("  %s" % r["q"][:52])
        print("    -> %s" % r["rewrite"][:52])


if __name__ == "__main__":
    if len(sys.argv) < 3:
        print(__doc__)
        sys.exit(1)
    u = os.environ.get("QR_URL", "http://localhost:9030/v1/chat/completions")
    m = os.environ.get("QR_MODEL", "qwen38-27b")
    asyncio.run(main(sys.argv[1], sys.argv[2:], u, m))
