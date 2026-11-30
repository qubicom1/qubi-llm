# -*- coding: utf-8 -*-
"""TeleQnA 객관식 벤치마크 — closed-book / RAG open-book, 단일토큰 제약 채점.
채점: 생성텍스트 첫 유효숫자 → 없으면 첫토큰 top_logprobs 중 숫자 argmax (거절/포맷 면역).
env: BENCH_URL BENCH_MODEL BENCH_MODE(closed|rag) BENCH_TAG BENCH_N BENCH_STRAT BENCH_TOPK BENCH_CONC BENCH_RAGCONC
"""
import os, sys, json, re, asyncio
sys.path.insert(0, "scripts/common")
import httpx

MODE   = os.environ.get("BENCH_MODE", "closed")
URL    = os.environ["BENCH_URL"]
MODEL  = os.environ["BENCH_MODEL"]
TAG    = os.environ.get("BENCH_TAG", "bench")
NLIM   = int(os.environ.get("BENCH_N", "0"))          # 0=전체
STRAT  = int(os.environ.get("BENCH_STRAT", "0"))      # >0 이면 카테고리 비례 층화표본 크기
TOPK   = int(os.environ.get("BENCH_TOPK", "5"))
CONC   = int(os.environ.get("BENCH_CONC", "24"))      # 생성 동시성
RAGCONC= int(os.environ.get("BENCH_RAGCONC", "2"))    # 검색(GPU) 동시성
DATA   = "bench/teleqna/TeleQnA.txt"
OUT    = f"bench/teleqna/result_{TAG}.json"

# ── 데이터 로드/파싱 ──
d = json.load(open(DATA, encoding="utf-8"))
items = []
for qid, v in d.items():
    if not isinstance(v, dict) or "question" not in v:
        continue
    opts, i = [], 1
    while f"option {i}" in v:
        opts.append(str(v[f"option {i}"])); i += 1
    if len(opts) < 2:
        continue
    m = re.search(r"option\s+(\d+)", str(v.get("answer", "")))
    if not m:
        continue
    correct = int(m.group(1))
    if not (1 <= correct <= len(opts)):
        continue
    items.append({"qid": qid, "q": v["question"].strip(), "opts": opts,
                  "correct": correct, "cat": v.get("category", "?")})

# 층화표본(카테고리 비례) — 결정론적(정렬 후 균등 간격)
if STRAT and STRAT < len(items):
    from collections import defaultdict
    bycat = defaultdict(list)
    for it in items:
        bycat[it["cat"]].append(it)
    total = len(items); picked = []
    for c, lst in sorted(bycat.items()):
        k = max(1, round(STRAT * len(lst) / total))
        step = max(1, len(lst) // k)
        picked += lst[::step][:k]
    items = picked
elif NLIM and NLIM < len(items):
    items = items[:NLIM]

SYS = ("You are a telecommunications expert taking a multiple-choice exam. "
       "Always answer with a single option number, even if unsure. Do not explain.")

def build_prompt(q, opts, ctx=None):
    lines = "\n".join(f"{i+1}) {o}" for i, o in enumerate(opts))
    head = f"Context:\n{ctx}\n\n" if ctx else ""
    return (f"{head}Question: {q}\nOptions:\n{lines}\n\n"
            f"Reply with ONLY the number (1-{len(opts)}) of the correct option.")

def parse_pred(text, toplp, nopt):
    for ch in (text or ""):
        if ch.isdigit():
            v = int(ch)
            if 1 <= v <= nopt:
                return v, "text"
    if toplp:
        best, blp = None, -1e9
        for e in toplp:
            t = (e.get("token") or "").strip()
            if t.isdigit():
                v = int(t)
                if 1 <= v <= nopt and e["logprob"] > blp:
                    best, blp = v, e["logprob"]
        if best is not None:
            return best, "logprob"
    return None, "none"

async def gen(client, prompt):
    body = {"model": MODEL,
            "messages": [{"role": "system", "content": SYS},
                         {"role": "user", "content": prompt}],
            "max_tokens": 6, "temperature": 0,
            "logprobs": True, "top_logprobs": 20,
            "chat_template_kwargs": {"enable_thinking": False}}
    r = await client.post(URL, json=body, timeout=90)
    j = r.json(); ch = j["choices"][0]
    msg = ch["message"]["content"] or ""
    cont = (ch.get("logprobs") or {}).get("content") or []
    toplp = cont[0].get("top_logprobs") if cont else None
    return msg, toplp

async def main():
    svc = None
    rag_sem = None
    if MODE == "rag":
        # baseline_measure 는 import 시 VAL_URL/VAL_MODEL 를 요구 → 주입
        os.environ.setdefault("VAL_URL", URL)
        os.environ.setdefault("VAL_MODEL", MODEL)
        os.environ.setdefault("VAL_TAG", TAG)
        import baseline_measure as bm
        bm.rs.VLLM_URL = URL; bm.rs.VLLM_MODEL = MODEL
        svc = bm.RAGService(); await svc.initialize()
        rag_sem = asyncio.Semaphore(RAGCONC)
    sem = asyncio.Semaphore(CONC)
    results = []
    n = len(items)
    print(f"=== TeleQnA [{TAG}] MODE={MODE} N={n} URL={URL} ===", flush=True)

    async def retrieve(q):
        def _do():
            try:
                res = svc.hybrid_search(q, top_k=TOPK)
                return "\n\n".join((r.get("content") or "")[:1200] for r in res[:3])
            except Exception:
                return None
        async with rag_sem:
            return await asyncio.to_thread(_do)

    async def worker(client, it):
        ctx = await retrieve(it["q"]) if MODE == "rag" else None
        async with sem:
            try:
                msg, toplp = await gen(client, build_prompt(it["q"], it["opts"], ctx))
                pred, how = parse_pred(msg, toplp, len(it["opts"]))
                err = None
            except Exception as e:
                pred, how, err = None, "err", str(e)[:50]
        results.append({"qid": it["qid"], "cat": it["cat"], "pred": pred,
                        "correct": it["correct"], "ok": pred == it["correct"], "how": how, "err": err})
        if len(results) % 500 == 0:
            acc = sum(x["ok"] for x in results) / len(results)
            print(f"    ...{len(results)}/{n}  acc={acc:.3f}", flush=True)

    async with httpx.AsyncClient() as client:
        await asyncio.gather(*[worker(client, it) for it in items])

    from collections import defaultdict
    tot = len(results); ok = sum(x["ok"] for x in results)
    nopred = sum(1 for x in results if x["pred"] is None)
    by = defaultdict(lambda: [0, 0])
    for x in results:
        by[x["cat"]][1] += 1
        if x["ok"]: by[x["cat"]][0] += 1
    print(f"\n[{TAG}] MODE={MODE} N={tot} | 정답률 {ok}/{tot} = {100*ok/tot:.1f}% | 무응답 {nopred}", flush=True)
    for c, (o, m) in sorted(by.items()):
        print(f"    {c}: {o}/{m} = {100*o/m:.1f}%", flush=True)
    json.dump({"tag": TAG, "mode": MODE, "n": tot, "ok": ok, "acc": ok/tot, "nopred": nopred,
               "by_cat": {c: {"ok": o, "n": m} for c, (o, m) in by.items()}},
              open(OUT, "w"), ensure_ascii=False, indent=2)
    print("saved:", OUT, flush=True)

asyncio.run(main())
