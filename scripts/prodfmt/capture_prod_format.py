# -*- coding: utf-8 -*-
"""운영 파이프라인 형식 그대로 학습 재료 모으기 (9B 재학습 1단계).
- 질문: data/dpo_v10/contexts.jsonl (normal·baseless_refusal). 평가 문항(holdout·baseless·citebait·normal900)과
  같은 질문, 중복 질문은 뺀다. 고정 시드로 NORMAL_N·BASELESS_N 개 뽑고 SHARD/NSHARD 로 나눈다.
- 문항마다 새 세션으로 svc.chat(평가와 같은 인자) 을 부르고, 그 안에서 vLLM 에 가는 '본답' 요청
  (근거 있음 SYSTEM_PROMPT / 근거 없음 SYSTEM_PROMPT_FALLBACK)의 messages·max_tokens·날것 답을 가로채 기록한다.
- 근거 있음 본답이면 같은 messages 로 EXTRA_N 개를 더 뽑는다(temperature EXTRA_TEMP).
출력: data/prodfmt/capture_<SHARD>.jsonl (한 줄 = 한 문항, 이어 돌리기 가능)
env: VAL_URL VAL_MODEL MILVUS_DB SHARD NSHARD NORMAL_N BASELESS_N EXTRA_N EXTRA_TEMP CONC THR"""
import os, sys, json, asyncio, time, uuid, re, random, contextvars

os.environ.setdefault("QUBI_RERANK_THRESHOLD", os.environ.get("THR", "0.45"))
sys.path.insert(0, "scripts/common")
import baseline_measure as bm

SHARD, NSHARD = int(os.environ["SHARD"]), int(os.environ["NSHARD"])
NORMAL_N, BASELESS_N = int(os.environ.get("NORMAL_N", "2400")), int(os.environ.get("BASELESS_N", "1200"))
EXTRA_N, EXTRA_TEMP = int(os.environ.get("EXTRA_N", "3")), float(os.environ.get("EXTRA_TEMP", "0.8"))
CONC = int(os.environ.get("CONC", "4"))
OUTD = f"{bm.BASE}/pf_dpo"
OUT = f"{OUTD}/capture{os.environ.get('OUT_TAG', '')}_{SHARD}.jsonl"
if os.environ.get("MILVUS_DB"):
    bm.rs.MILVUS_DB_PATH = os.environ["MILVUS_DB"]
norm = lambda s: re.sub(r"[\s\W_]+", "", s).lower()


def pool():
    ev = set()
    for l in open(bm.HOLD, encoding="utf-8"):
        if l.strip():
            ev.add(norm(json.loads(l)["query"]))
    for p in ("geval/geval_baseless_expanded.jsonl", "geval/geval_normal_xxl.jsonl"):
        for l in open(p, encoding="utf-8"):
            if l.strip():
                ev.add(norm(json.loads(l)["question"]))
    seen, by = set(), {"normal": [], "baseless_refusal": []}
    for l in open(f"{bm.BASE}/dpo_v10/contexts.jsonl", encoding="utf-8"):
        r = json.loads(l); k = norm(r["question"])
        if not k or k in ev or k in seen or r["bucket"] not in by:
            continue
        seen.add(k); by[r["bucket"]].append({"qid": r["qid"], "q": r["question"], "bucket": r["bucket"]})
    rnd = random.Random(42)
    sel = rnd.sample(by["normal"], min(NORMAL_N, len(by["normal"]))) + \
          rnd.sample(by["baseless_refusal"], min(BASELESS_N, len(by["baseless_refusal"])))
    rnd.shuffle(sel)
    return sel, len(ev), {k: len(v) for k, v in by.items()}


CUR = contextvars.ContextVar("cur", default=None)


async def main():
    os.makedirs(OUTD, exist_ok=True)
    bm.rs.VLLM_URL = bm.URL; bm.rs.VLLM_MODEL = bm.MODEL
    sel, nev, avail = pool()
    mine = sel[SHARD::NSHARD]
    done = set()
    if os.path.exists(OUT):
        done = {json.loads(l)["qid"] for l in open(OUT, encoding="utf-8") if l.strip()}
    todo = [x for x in mine if x["qid"] not in done]
    print(f"=== 수집 [{SHARD}/{NSHARD}] 평가문항 {nev} 제외·남은 후보 {avail} → 이 조각 {len(mine)} (남음 {len(todo)}) "
          f"MODEL={bm.MODEL} DB={bm.rs.MILVUS_DB_PATH} thr={bm.rs._RERANK_THRESHOLD} 추가샘플 {EXTRA_N}@{EXTRA_TEMP} ===", flush=True)
    svc = bm.RAGService(); await svc.initialize()
    SP_MAIN, SP_FB = bm.rs.SYSTEM_PROMPT[:200], bm.rs.SYSTEM_PROMPT_FALLBACK[:200]
    hc = svc._http_client; orig_post = hc.post

    async def post2(url, *a, **k):
        resp = await orig_post(url, *a, **k)
        cur = CUR.get(); body = k.get("json")
        if cur is not None and isinstance(body, dict) and body.get("messages"):
            m0 = body["messages"][0]
            s0 = m0.get("content", "") if m0.get("role") == "system" else ""
            kind = "main" if s0.startswith(SP_MAIN) else ("fallback" if s0.startswith(SP_FB) else None)
            if kind:
                try:
                    content = resp.json()["choices"][0]["message"]["content"]
                except Exception:
                    content = None
                cur["calls"].append({"kind": kind, "messages": body["messages"], "max_tokens": body.get("max_tokens"),
                                     "temperature": body.get("temperature"), "content": content})
        return resp
    hc.post = post2

    sem = asyncio.Semaphore(CONC); fo = open(OUT, "a", encoding="utf-8"); st = {"n": 0, "main": 0, "fb": 0, "none": 0, "err": 0}
    t0 = time.time()

    async def one(x):
        async with sem:
            cur = {"calls": []}; CUR.set(cur); sid = f"pf-{uuid.uuid4().hex}"
            rec = dict(x)
            try:
                r = await svc.chat(x["q"], session_id=sid, include_context=True, fast_validation=True, max_tokens=1024)
                rec.update(final_answer=r.get("answer") or "", fallback=bool(r.get("fallback")), ctx=r.get("context") or "")
            except Exception as e:
                rec.update(final_answer="", fallback=None, ctx="", err=repr(e)[:300]); st["err"] += 1
            finally:
                svc._sessions.pop(sid, None); CUR.set(None)
            mains = [c for c in cur["calls"] if c["kind"] == "main"]
            fbs = [c for c in cur["calls"] if c["kind"] == "fallback"]
            rec["n_main_calls"], rec["n_fb_calls"] = len(mains), len(fbs)
            c = (mains or fbs or [None])[0]
            rec["kind"] = c["kind"] if c else "none"
            if c:
                rec.update(messages=c["messages"], max_tokens=c["max_tokens"], samples=[
                    {"src": "pipeline", "temp": c["temperature"], "content": c["content"]}])
                if c["kind"] == "main" and EXTRA_N > 0:
                    body = {"model": bm.MODEL, "messages": c["messages"], "max_tokens": c["max_tokens"], "n": EXTRA_N,
                            "temperature": EXTRA_TEMP, "top_p": 0.95, "chat_template_kwargs": {"enable_thinking": False}}
                    for k in range(3):
                        try:
                            rr = await orig_post(bm.URL, json=body, timeout=600)
                            for ch in rr.json()["choices"]:
                                rec["samples"].append({"src": "extra", "temp": EXTRA_TEMP, "content": ch["message"]["content"]})
                            break
                        except Exception:
                            await asyncio.sleep(3 * (k + 1))
            st["n"] += 1; st[{"main": "main", "fallback": "fb"}.get(rec["kind"], "none")] += 1
            fo.write(json.dumps(rec, ensure_ascii=False) + "\n"); fo.flush()
            if st["n"] % 50 == 0:
                el = time.time() - t0
                print(f"  ...{st['n']}/{len(todo)} 근거있음 {st['main']} 기권 {st['fb']} 기타 {st['none']} 오류 {st['err']} "
                      f"({el:.0f}s, 남은 예상 {el/st['n']*(len(todo)-st['n'])/60:.0f}분)", flush=True)

    await asyncio.gather(*[one(x) for x in todo])
    fo.close()
    print(f"=== 완료 [{SHARD}] {st} ({time.time()-t0:.0f}s) ===", flush=True)


asyncio.run(main())
