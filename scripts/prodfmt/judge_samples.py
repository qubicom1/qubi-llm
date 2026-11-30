# -*- coding: utf-8 -*-
"""9B 재학습 2단계 (v2): 수집한 운영 형식 답에 '선생 답' 하나를 더하고 전부 판정한다.
채점관은 calib_judge 에서 Claude 기준선에 가장 잘 맞은 로컬 모델·방식(JUDGE_MODEL·VARIANT).
Claude 는 쓰지 않는다(학습 데이터 선별은 로컬만 — 약관).
- 근거 있음(kind=main) 문항만. ctx = 사용자 칸의 '참조 문서:' 부분(모델이 실제로 본 것).
- 선생 답: 같은 채점관 모델이 같은 messages·max_tokens 로 생성(temperature 0.3, 생각 끔).
- 답마다: 본문(<<RELATED>> 앞)·트레일러 형식·[출처 N] 번호가 문서 수를 넘는지·인용 유무 +
  채점관 한 번 호출로 answered(ANSWER/REFUSE)·core·strict.
출력: data/prodfmt/judged.jsonl (이어 돌리기 가능)
env: JUDGE_URL JUDGE_MODEL VARIANT CONC(문항 동시 수, 기본 16)"""
import os, sys, json, asyncio, time, re, glob
sys.path.insert(0, "scripts/common")
import calib_judge as cj
import httpx

URL, MODEL, VARIANT = os.environ["JUDGE_URL"], os.environ["JUDGE_MODEL"], os.environ.get("VARIANT", "terse")
CONC = int(os.environ.get("CONC", "16"))
MAX_OWN = int(os.environ.get("MAX_OWN", "2"))   # 9B 자기 답은 파이프라인 답 + 추가 (MAX_OWN-1) 개만 판정
D = f"{cj.BASE}/pf_dpo"
OUT = f"{D}/judged.jsonl"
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


async def teacher_answer(client, rec):
    body = {"model": MODEL, "messages": rec["messages"], "max_tokens": rec["max_tokens"] or 1024,
            "temperature": 0.3, "top_p": 0.95, "chat_template_kwargs": {"enable_thinking": False}}
    for k in range(3):
        try:
            r = await client.post(URL, json=body)
            return r.json()["choices"][0]["message"]["content"]
        except Exception:
            await asyncio.sleep(3 * (k + 1))
    return None


async def main():
    recs = [json.loads(l) for f in sorted(glob.glob(f"{D}/capture_[0-9].jsonl")) for l in open(f, encoding="utf-8") if l.strip()]
    recs = [r for r in recs if r.get("kind") == "main" and r.get("messages")]
    done = set()
    if os.path.exists(OUT):
        done = {json.loads(l)["qid"] for l in open(OUT, encoding="utf-8") if l.strip()}
    import random
    todo = [r for r in recs if r["qid"] not in done]
    random.Random(42).shuffle(todo)
    todo.sort(key=lambda r: r["bucket"] == "normal")   # 근거 없음 문항 먼저(드묾)
    print(f"=== 판정 시작: 근거 있음 {len(recs)} (남음 {len(todo)}) 채점관 {os.path.basename(MODEL)}·{VARIANT} ===", flush=True)
    sem = asyncio.Semaphore(CONC); fo = open(OUT, "a", encoding="utf-8"); t0 = time.time(); st = {"n": 0}
    async with httpx.AsyncClient(timeout=900) as client:
        async def one(rec):
            async with sem:
                ctx = ctx_of(rec["messages"]); n_docs = len(re.findall(r"^\[출처 \d+\]", ctx, re.M))
                ta = await teacher_answer(client, rec)
                samples = rec["samples"][:MAX_OWN] + [{"src": "teacher", "temp": 0.3, "content": ta}]

                async def js(s):
                    a = s.get("content")
                    if not a or not a.strip():
                        s.update(label="empty"); return
                    body, tok, cited, cbad = form(a, n_docs)
                    s.update(body_len=len(body), trailer_ok=tok, cited=cited, cite_bad=cbad)
                    v = await cj.judge_one(client, URL, MODEL, ctx, body, VARIANT, q=rec["q"])
                    s.update(ref=v["answered"] or "ERR", core=v["core"], strict=v["strict"], judge_raw=v["raw"][-300:])
                await asyncio.gather(*[js(s) for s in samples])
                out = {k: rec[k] for k in ("qid", "q", "bucket", "max_tokens", "messages")}
                out.update(n_docs=n_docs, ctx_len=len(ctx), judge=f"{os.path.basename(MODEL)}·{VARIANT}", samples=samples)
                fo.write(json.dumps(out, ensure_ascii=False) + "\n"); fo.flush()
                st["n"] += 1
                if st["n"] % 100 == 0:
                    el = time.time() - t0
                    print(f"  ...{st['n']}/{len(todo)} ({el:.0f}s, 남은 예상 {el/st['n']*(len(todo)-st['n'])/60:.0f}분)", flush=True)
        await asyncio.gather(*[one(r) for r in todo])
    fo.close()
    print(f"=== 판정 끝 {st['n']} ({time.time()-t0:.0f}s) ===", flush=True)


asyncio.run(main())
