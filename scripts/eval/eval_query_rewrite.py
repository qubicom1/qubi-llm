# -*- coding: utf-8 -*-
"""질의 재작성 회복률 측정.

검색에 실패한 문항을 27B 가 검색용 질의로 다시 쓰게 한 뒤, 그 질의로 검색해
임계값을 넘는 문항이 몇 건 회복되는지 잰다. 원인 진단이 아니라 해결책 검증이다.

비교 대상 3종:
  orig    원질문 그대로 (현재 파이프라인)
  rw      27B 가 재작성한 질의
  best    max(orig, rw) — 운영에서 둘 다 돌려 좋은 쪽을 쓰는 경우

usage: eval_query_rewrite.py <failed_normal.jsonl> <출력.jsonl> [모델URL] [모델명]
"""
import os
import sys
import json
import io
import asyncio
import collections

BASE = "data"
THRESHOLD = 0.60

SYS = "너는 통신 문서 검색 질의를 만드는 도구다. 설명하지 말고 검색어만 출력한다."
TMPL = """다음 질문에서 문서 검색에 쓸 핵심 검색어만 뽑아라.

규칙:
- 기술 용어와 핵심 개념만 남긴다
- 시나리오 묘사(예: FR1 sub-6 도심, high-load eMBB 시간대)는 버린다
- 지시문(설명해주세요, 분석하고, 비교해주세요, 제공 문서 기준)은 버린다
- 3~8 단어, 한 줄만 출력한다

질문: {q}
검색어:"""


async def rewrite(client, url, model, q):
    payload = {
        "model": model,
        "messages": [{"role": "system", "content": SYS},
                     {"role": "user", "content": TMPL.format(q=q)}],
        "temperature": 0.0,
        "max_tokens": 48,
        "chat_template_kwargs": {"enable_thinking": False},
    }
    try:
        r = await client.post(url, json=payload)
        t = r.json()["choices"][0]["message"]["content"]
        t = (t or "").strip().split("\n")[0].strip()
        for p in ("검색어:", "검색어 :", "-", "*"):
            if t.startswith(p):
                t = t[len(p):].strip()
        return t[:120]
    except Exception as e:
        return ""


async def run(inp, outp, url, model):
    os.environ.setdefault("HF_HUB_OFFLINE", "1")
    os.environ.setdefault("TRANSFORMERS_OFFLINE", "1")
    sys.path.insert(0, "src")
    import httpx
    import qubi.core.api.rag_service as rs
    rs.MILVUS_DB_PATH = BASE + "/milvus_qubi_eval.db"
    rs.COMPANY_MILVUS_DB_PATH = BASE + "/__nonexistent_company__.db"
    from qubi.core.api.rag_service import RAGService

    items = [json.loads(l) for l in io.open(inp, encoding="utf-8") if l.strip()]
    svc = RAGService()
    await svc.initialize()
    print("RAG 초기화 완료 / 문항 %d건" % len(items), flush=True)

    def top(qq):
        if not qq:
            return -9.0
        r = svc.hybrid_search(qq, top_k=5) or []
        return max((float(x.get("rerank_score", -9.0)) for x in r), default=-9.0)

    rows = []
    async with httpx.AsyncClient(timeout=90) as client:
        for i, it in enumerate(items):
            q = it["q"]
            o = float(it.get("top", -9.0))
            rq = await rewrite(client, url, model, q)
            rt = top(rq)
            rows.append({"q": q, "orig_top": round(o, 4),
                         "rewrite": rq, "rw_top": round(rt, 4),
                         "best_top": round(max(o, rt), 4)})
            if (i + 1) % 10 == 0:
                print("  %d/%d" % (i + 1, len(items)), flush=True)

    with io.open(outp, "w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")

    n = len(rows)
    empt = sum(1 for r in rows if not r["rewrite"])
    rec_rw = sum(1 for r in rows if r["orig_top"] < THRESHOLD <= r["rw_top"])
    rec_best = sum(1 for r in rows if r["orig_top"] < THRESHOLD <= r["best_top"])
    worse = sum(1 for r in rows if r["rw_top"] < r["orig_top"] - 0.05)
    import statistics as st
    print()
    print("=== 질의 재작성 회복률 (임계값 %.2f, 검색 실패 %d건 대상) ===" % (THRESHOLD, n))
    print("  재작성 실패(빈 응답)        %3d건" % empt)
    print("  재작성 질의로 회복          %3d건 (%.1f%%)" % (rec_rw, 100.0 * rec_rw / n))
    print("  max(원질문, 재작성)로 회복   %3d건 (%.1f%%)" % (rec_best, 100.0 * rec_best / n))
    print("  재작성이 오히려 나빠진 경우   %3d건" % worse)
    print()
    print("  평균 점수  원질문 %.3f -> 재작성 %.3f (%+.3f)"
          % (st.mean(r["orig_top"] for r in rows),
             st.mean(r["rw_top"] for r in rows),
             st.mean(r["rw_top"] - r["orig_top"] for r in rows)))
    print()
    print("=== 회복 사례 (상위 12) ===")
    got = sorted([r for r in rows if r["orig_top"] < THRESHOLD <= r["rw_top"]],
                 key=lambda x: -x["rw_top"])
    for r in got[:12]:
        print("  %5.3f -> %5.3f | %-32s | %s" % (r["orig_top"], r["rw_top"], r["rewrite"][:32], r["q"][:44]))
    print()
    print("=== 재작성해도 실패 (상위 10) ===")
    bad = sorted([r for r in rows if r["rw_top"] < THRESHOLD], key=lambda x: -x["rw_top"])
    for r in bad[:10]:
        print("  %5.3f -> %5.3f | %-32s | %s" % (r["orig_top"], r["rw_top"], r["rewrite"][:32], r["q"][:44]))
    print()
    print("저장: %s" % outp)


if __name__ == "__main__":
    if len(sys.argv) < 3:
        print(__doc__)
        sys.exit(1)
    u = sys.argv[3] if len(sys.argv) > 3 else "http://localhost:9030/v1/chat/completions"
    m = sys.argv[4] if len(sys.argv) > 4 else "qwen38-27b"
    asyncio.run(run(sys.argv[1], sys.argv[2], u, m))
