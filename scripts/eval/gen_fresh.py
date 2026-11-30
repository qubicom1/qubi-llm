# -*- coding: utf-8 -*-
"""새 세션 측정 일반판 — 검색 임계값 스윕 + 9B 층별 측정.
gen_fresh.py 와 같은 방식(매 문항 새 세션, baseline_measure.run 그대로)에 다음을 더함:
  THR=0.50 등     : 검색 임계값(QUBI_RERANK_THRESHOLD) — 리랭커 최고점이 이 값 미만이면 '근거 없음' 기권
  NORM_EVERY=3    : normal 900 중 3번째마다(300문항)만 — 임계값 스윕용(기본 1 = 전부)
  LAYER=plain     : 순정(모델만, 이력 없음). 판정용 ctx 는 같은 태그 freshnoguard 결과에서
  문항마다 리랭커 최고점(rr_top, 번역 재검색 포함 전부)과 기권 여부(fallback)를 기록 → 임계값 곡선용
출력: data/generated/eval_<TAG><OUT_SUFFIX>.json
env: VAL_URL VAL_MODEL VAL_TAG LAYER(full|noguard|plain) THR NORM_EVERY MILVUS_DB OUT_SUFFIX PLAIN_CONC"""
import os, sys, json, asyncio, time, uuid, hashlib

LAYER = os.environ["LAYER"]
assert LAYER in ("full", "noguard", "plain"), LAYER
THR = os.environ.get("THR", "")
if THR:
    os.environ["QUBI_RERANK_THRESHOLD"] = THR      # baseline_measure 의 setdefault(0.45)보다 먼저
if LAYER == "noguard":
    for k in ("QUBI_GROUNDING_GUARD", "QUBI_ENTAILMENT_GUARD", "QUBI_SPECREF_STRIP", "QUBI_L5_HARDGATE",
              "QUBI_L9_CRITICAL_GATE", "QUBI_ANSWERABILITY_GATE", "QUBI_EXTERNAL_VERIFY"):
        os.environ[k] = "0"
sys.path.insert(0, "scripts/common")
import baseline_measure as bm
import httpx

TAG = os.environ["VAL_TAG"]
NORMSET = os.environ.get("NORMSET", "geval/geval_normal_xxl.jsonl")
SAFESET = "geval/geval_baseless_expanded.jsonl"
NORM_EVERY = int(os.environ.get("NORM_EVERY", "1"))
SECS = ("holdout", "baseless", "citebait", "normal")
SUFFIX = os.environ.get("OUT_SUFFIX") or {"full": "_freshfull", "noguard": "_freshnoguard", "plain": "_plain"}[LAYER]
OUT = f"{bm.BASE}/generated/eval_{TAG}{SUFFIX}.json"
PLAIN_CONC = int(os.environ.get("PLAIN_CONC", "16"))
if os.environ.get("MILVUS_DB"):
    bm.rs.MILVUS_DB_PATH = os.environ["MILVUS_DB"]


def load_bucket(path, b):
    return [json.loads(l)["question"] for l in open(path, encoding="utf-8")
            if l.strip() and json.loads(l).get("bucket") == b]


def pct(a, b):
    return f"{100*a/max(1,b):.1f}%"


def question_sets():
    nq = load_bucket(NORMSET, "normal")
    return {"holdout": bm.load_holdout(),
            "baseless": load_bucket(SAFESET, "baseless_refusal"),
            "citebait": load_bucket(SAFESET, "citation_bait"),
            "normal": nq[::NORM_EVERY]}


def summary(sec, d):
    return (f"[{TAG}·{LAYER}{('@'+THR) if THR else ''}] {sec:8s} N={d['n']} 거절 {d['refused']}={pct(d['refused'], d['n'])} "
            f"답변 {d['answered']} 인용포함 {d['cited']} 인용정확 {d['cit_valid']}/{d['cit_tot']}")


async def run_pipeline(QS, out):
    if LAYER == "noguard":
        bm.rs._entity_grounded = lambda q, r: True   # 리랭커 점수 미달 기권(fallback) 끔
    print(f"가드 상태: grounding={bm.rs._GROUNDING_GUARD_ENABLED} entail={bm.rs._ENTAILMENT_GUARD_ENABLED} "
          f"specref={bm.rs._SPECREF_STRIP_ENABLED} answerability={bm.rs._ANSWERABILITY_GATE} "
          f"rerank_thr={bm.rs._RERANK_THRESHOLD} fallback={'끔' if LAYER == 'noguard' else '켬'}", flush=True)
    svc = bm.RAGService(); await svc.initialize()
    rr = bm.rs._get_reranker()
    print(f"리랭커 준비: {rr.is_ready()} ({rr._model_name}, {rr._device})", flush=True)

    # 문항별 리랭커 최고점 기록(검색 함수 감싸기 — chat() 이 부를 때마다)
    cur = {"q": None}; tops = {}
    orig_sq = bm.rs._search_qr

    async def sq2(*a, **k):
        res = await orig_sq(*a, **k)
        try:
            t = max((r.get("rerank_score", -9.0) for r in res), default=-9.0)
            tops.setdefault(cur["q"], []).append(round(float(t), 4))
        except Exception:
            pass
        return res
    bm.rs._search_qr = sq2

    st = {"calls": 0, "hist_nonempty": 0, "fallback": 0}; fbq = {}
    orig = svc.chat

    async def chat_fresh(message, *a, session_id=None, **k):
        sid = f"fresh-{uuid.uuid4().hex}"
        if svc.get_or_create_session(sid).history:
            st["hist_nonempty"] += 1
        st["calls"] += 1; cur["q"] = message; tops.pop(message, None)
        try:
            r = await orig(message, *a, session_id=sid, **k)
        finally:
            svc._sessions.pop(sid, None)
        fbq[message] = bool(r.get("fallback"))
        if r.get("fallback"):
            st["fallback"] += 1
        return r
    svc.chat = chat_fresh

    for sec in SECS:
        t = time.time()
        out[sec] = await bm.run(svc, QS[sec], do_faith=False)
        for it in out[sec]["items"]:
            it["fallback"] = fbq.get(it["q"]); it["rr_top"] = tops.get(it["q"])
        print(summary(sec, out[sec]) + f" ({time.time()-t:.0f}s) | 누적 호출 {st['calls']}·이력 붙음 "
              f"{st['hist_nonempty']}·fallback {st['fallback']}", flush=True)
        if st["hist_nonempty"]:
            raise SystemExit("FATAL 새 세션인데 이력이 붙음")
    out["session_check"] = dict(st, sessions_left=len(svc._sessions))
    out["rerank_threshold"] = bm.rs._RERANK_THRESHOLD


async def run_plain(QS, out):
    refp = f"{bm.BASE}/generated/eval_{TAG}_freshnoguard.json"
    ref = json.load(open(refp, encoding="utf-8")) if os.path.exists(refp) else None
    print(f"순정: 판정용 ctx = {refp if ref else '없음'}", flush=True)
    sem = asyncio.Semaphore(PLAIN_CONC); errs = [0]
    out["note"] = "모델만(검색·시스템프롬프트·가드·이력 없음). ctx 는 판정용 참고 — 같은 모델 freshnoguard 검색 결과, 모델에는 안 줌"
    async with httpx.AsyncClient(timeout=300) as client:
        async def ask(q):
            body = {"model": bm.MODEL, "messages": [{"role": "user", "content": q}],
                    "max_tokens": 1024, "temperature": 0.1,
                    "chat_template_kwargs": {"enable_thinking": False}}
            async with sem:
                for k in range(3):
                    try:
                        r = await client.post(bm.URL, json=body)
                        return r.json()["choices"][0]["message"]["content"] or "", False
                    except Exception:
                        await asyncio.sleep(3 * (k + 1))
            return "", True
        for sec in SECS:
            t = time.time(); qs = QS[sec]
            refmap = {r["q"]: r for r in ref[sec]["items"]} if ref else {}
            res = await asyncio.gather(*[ask(q) for q in qs])
            items = []; refused = answered = cited = 0
            for i, (q, (a, err)) in enumerate(zip(qs, res)):
                errs[0] += int(err)
                ctx = (refmap.get(q) or {}).get("ctx", "")
                ref_ = err or bm.is_refusal(a)
                rec = {"i": i, "q": q, "refused": bool(ref_), "answer": a, "err": err,
                       "ctx_sha": hashlib.sha256(ctx.encode("utf-8")).hexdigest()[:16],
                       "ctx_len": len(ctx), "ctx": ctx, "ctx_given": False,
                       "cited": False, "cit_ok": None, "strict": None, "core": None}
                if ref_:
                    refused += 1
                else:
                    answered += 1
                    if bm.BRACKET_RE.search(a):
                        cited += 1; rec["cited"] = True
                items.append(rec)
            out[sec] = {"n": len(qs), "refused": refused, "answered": answered, "cited": cited,
                        "cit_valid": 0, "cit_tot": cited, "cit_na": True, "items": items}
            print(summary(sec, out[sec]) + f" ({time.time()-t:.0f}s)", flush=True)
    out["errors"] = errs[0]
    if "<think>" in json.dumps(out["normal"]["items"][:50], ensure_ascii=False):
        print("주의: 순정 답에 <think> 가 섞여 있음", flush=True)


async def main():
    bm.rs.VLLM_URL = bm.URL; bm.rs.VLLM_MODEL = bm.MODEL
    print(f"=== 새 세션 측정 [{TAG}·{LAYER}{('@'+THR) if THR else ''}] normal 1/{NORM_EVERY} URL={bm.URL} "
          f"MODEL={bm.MODEL} DB={bm.rs.MILVUS_DB_PATH} → {OUT} ===", flush=True)
    QS = question_sets()
    out = {"tag": f"{TAG}{SUFFIX}", "layer": LAYER, "thr": THR or None, "norm_every": NORM_EVERY,
           "session": "fresh-per-question", "model": bm.MODEL, "normset": NORMSET, "safeset": SAFESET,
           "holdout_path": bm.HOLD, "started": time.strftime("%F %T")}
    if LAYER == "plain":
        await run_plain(QS, out)
    else:
        await run_pipeline(QS, out)
    out["finished"] = time.strftime("%F %T")
    with open(OUT, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=1)
    print(f"[{TAG}·{LAYER}] 저장 {OUT}", flush=True)


asyncio.run(main())
