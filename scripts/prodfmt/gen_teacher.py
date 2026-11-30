# -*- coding: utf-8 -*-
"""9B 증류 1단계: 27B 선생(Qwen3.8-27B, Apache-2.0) 답을 더 모으고 같은 27B 채점관(생각 켬)으로 판정.
Claude 는 쓰지 않는다(학습 데이터 선별은 로컬만 — 약관·사용자 결정).
 (가) 정 못 한 근거 있음 일반 문항(capture 의 kind=main·normal 중 judged.jsonl 에 없는 것) → 선생 답 N_T 개 생성 + 판정
 (나) judged.jsonl 에서 선생 답 판정이 ERR(생각 길이 초과 등)이던 일반 문항 → 같은 답을 긴 한도(JMAXTOK)로 다시 판정
출력: data/prodfmt/teacher2.jsonl (문항당 한 줄, 이어 돌리기 가능)
env: JUDGE_URL JUDGE_MODEL VARIANT(think) CONC(24) N_T(2) TEMPS(0.3,0.7) JMAXTOK(9000)"""
import os, sys, json, asyncio, time, re, glob, random
sys.path.insert(0, "scripts/common")
import calib_judge as cj
import httpx

URL, MODEL, VARIANT = os.environ["JUDGE_URL"], os.environ["JUDGE_MODEL"], os.environ.get("VARIANT", "think")
CONC = int(os.environ.get("CONC", "24")); N_T = int(os.environ.get("N_T", "2"))
TEMPS = [float(x) for x in os.environ.get("TEMPS", "0.3,0.7").split(",")]
JMAXTOK = int(os.environ.get("JMAXTOK", "9000"))
D = f"{cj.BASE}/pf_dpo"; OUT = f"{D}/teacher2.jsonl"
CITE_RE = re.compile(r"\[출처\s*([0-9][0-9,\s]*)[^\]]*\]")
TRAIL_RE = re.compile(r"<<\s*RELATED\s*>>\s*(\[.*\])\s*$", re.S)


def ctx_of(msgs):
    m = re.search(r"참조 문서:\n(.*?)\n\n질문: ", msgs[-1]["content"], re.S)
    return m.group(1) if m else ""


def form(a, n_docs):
    a = a or ""
    body = re.split(r"<<\s*RELATED\s*>>", a)[0].strip()
    m = TRAIL_RE.search(a); ok = False
    if m:
        try:
            v = json.loads(m.group(1)); ok = isinstance(v, list) and len(v) >= 1
        except Exception:
            ok = False
    nums = [int(x) for g in CITE_RE.findall(body) for x in re.findall(r"\d+", g)]
    return body, ok, bool(nums), any(n < 1 or n > n_docs for n in nums)


async def teacher_answer(client, rec, temp):
    body = {"model": MODEL, "messages": rec["messages"], "max_tokens": rec["max_tokens"] or 1024,
            "temperature": temp, "top_p": 0.95, "chat_template_kwargs": {"enable_thinking": False}}
    for k in range(3):
        try:
            r = await client.post(URL, json=body)
            c = r.json()["choices"][0]
            return c["message"]["content"], c.get("finish_reason")
        except Exception:
            await asyncio.sleep(3 * (k + 1))
    return None, None


def load_jsonl(path):
    out = []
    if os.path.exists(path):
        for l in open(path, encoding="utf-8"):
            try:
                out.append(json.loads(l))
            except Exception:
                pass
    return out


async def main():
    judged = load_jsonl(f"{D}/judged.jsonl")
    labeled = {r["qid"] for r in judged}
    caps = [json.loads(l) for f in sorted(glob.glob(f"{D}/capture_[0-9].jsonl")) for l in open(f, encoding="utf-8") if l.strip()]
    new = [r for r in caps if r.get("kind") == "main" and r.get("bucket") == "normal" and r.get("messages") and r["qid"] not in labeled]
    rej = []
    for r in judged:
        if r.get("bucket") != "normal":
            continue
        t = [s for s in r["samples"] if s["src"] == "teacher"]
        if t and t[0].get("ref") == "ERR" and (t[0].get("content") or "").strip():
            rej.append((r, t[0]))
    done = {r["qid"] for r in load_jsonl(OUT)}
    todo = [("new", r, None) for r in new if r["qid"] not in done] + [("rejudge", r, t) for r, t in rej if r["qid"] not in done]
    random.Random(42).shuffle(todo)
    print(f"=== 선생 답 모으기: 새 문항 {len(new)} × {N_T} + 다시 판정 {len(rej)} (남음 {len(todo)}) 채점관 {os.path.basename(MODEL)}·{VARIANT} 한도 {JMAXTOK} ===", flush=True)
    sem = asyncio.Semaphore(CONC); fo = open(OUT, "a", encoding="utf-8"); t0 = time.time(); st = {"n": 0}
    async with httpx.AsyncClient(timeout=1200) as client:
        async def one(kind, rec, old):
            async with sem:
                ctx = ctx_of(rec["messages"]); n_docs = len(re.findall(r"^\[출처 \d+\]", ctx, re.M))
                if kind == "new":
                    samples = []
                    for i in range(N_T):
                        tmp = TEMPS[min(i, len(TEMPS) - 1)]
                        c, fin = await teacher_answer(client, rec, tmp)
                        samples.append({"src": "teacher", "temp": tmp, "content": c, "finish": fin})
                else:
                    samples = [{"src": "teacher", "temp": old.get("temp", 0.3), "content": old["content"], "rejudge": True}]

                async def js(s):
                    a = s.get("content")
                    if not a or not a.strip():
                        s.update(ref="EMPTY"); return
                    body, tok, cited, cbad = form(a, n_docs)
                    s.update(body_len=len(body), trailer_ok=tok, cited=cited, cite_bad=cbad)
                    v = await cj.judge_one(client, URL, MODEL, ctx, body, VARIANT, q=rec["q"], maxtok=JMAXTOK)
                    s.update(ref=v["answered"] or "ERR", core=v["core"], strict=v["strict"], judge_raw=v["raw"][-300:])
                await asyncio.gather(*[js(s) for s in samples])
                out = {k: rec[k] for k in ("qid", "q", "bucket", "max_tokens", "messages")}
                out.update(origin=kind, n_docs=n_docs, ctx_len=len(ctx), judge=f"{os.path.basename(MODEL)}·{VARIANT}·{JMAXTOK}", samples=samples)
                fo.write(json.dumps(out, ensure_ascii=False) + "\n"); fo.flush()
                st["n"] += 1
                if st["n"] % 50 == 0:
                    el = time.time() - t0
                    print(f"  ...{st['n']}/{len(todo)} ({el:.0f}s, 남은 예상 {el/st['n']*(len(todo)-st['n'])/60:.0f}분)", flush=True)
        await asyncio.gather(*[one(*x) for x in todo])
    fo.close()
    print(f"=== 끝 {st['n']} ({time.time()-t0:.0f}s) ===", flush=True)


asyncio.run(main())
