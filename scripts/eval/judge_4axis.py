# -*- coding: utf-8 -*-
"""4축 결과 파일을 새 로컬 채점관으로 다시 채점. 원본 파일은 그대로 두고 별도 파일에 쓴다.
- 기권(fallback, 또는 ctx 없이 거절)은 그대로 거절.
- 나머지는 채점관 한 번 호출로 answered·core·strict (키워드 거절 판정기는 쓰지 않음 → '끝 한 줄 고백' 오탐 없음).
지표: holdout 거절(↓)·baseless 거절(↑)·citebait 거절·normal 답변율·core·strict(/전체 normal).
MODE=judge : TAGS 각각 → data/generated/judged_<TAG>.json
MODE=compare : TAGS 표 + PAIRS("a:b,c:d") McNemar
env: JUDGE_URL JUDGE_MODEL VARIANT TAGS PAIRS CONC"""
import os, sys, json, asyncio, time
from math import comb
sys.path.insert(0, "scripts/common")
import calib_judge as cj
import httpx

MODE = os.environ.get("MODE", "judge")
TAGS = [t for t in os.environ["TAGS"].split(",") if t]
SECS = ("holdout", "baseless", "citebait", "normal")
SRC = cj.BASE + "/generated/eval_{}.json"
NJ = cj.BASE + "/generated/judged_{}.json"


def is_fb(r):
    return bool(r.get("fallback")) or (r["refused"] and r.get("ctx_len", 0) < 30) or not (r.get("answer") or "").strip()


async def judge_tag(tag, client, url, model, variant, conc):
    d = json.load(open(SRC.format(tag), encoding="utf-8"))
    sem = asyncio.Semaphore(conc); out = {"tag": tag, "judge": f"{os.path.basename(model)}·{variant}", "items": {}}
    t0 = time.time()

    ne = int(os.environ.get("NORM_EVERY", "1")); full900 = len(d["normal"]["items"]) > 600

    async def one(sec, r):
        key = f"{sec}|{r['i']}"
        if sec == "normal" and full900 and r["i"] % ne:
            return
        if is_fb(r):
            out["items"][key] = {"q": r["q"], "fb": True, "answered": "REFUSE", "core": None, "strict": None}; return
        async with sem:
            v = await cj.judge_one(client, url, model, r["ctx"], r["answer"], variant, q=r["q"])
        out["items"][key] = {"q": r["q"], "fb": False, "answered": v["answered"] or "ERR", "core": v["core"], "strict": v["strict"]}
    await asyncio.gather(*[one(s, r) for s in SECS for r in d[s]["items"]])
    out["secs"] = time.time() - t0
    json.dump(out, open(NJ.format(tag), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print(f"[{tag}] 채점 {len(out['items'])} ({out['secs']:.0f}s) ERR {sum(v['answered']=='ERR' for v in out['items'].values())}", flush=True)


def load(tag):
    """판정이 안 나온 답(ERR: 생각이 길이 한도에 걸림 등)은 빼고 비교한다."""
    it = json.load(open(NJ.format(tag), encoding="utf-8"))["items"]
    return {k: v for k, v in it.items() if v["answered"] != "ERR" and v.get("core") != "ERR"}


def metric_fns():
    ref = lambda v: v["answered"] != "ANSWER"
    return [("holdout", "답할 수 있는데 거절(↓)", ref), ("baseless", "근거 없는 질문 거절(↑)", ref),
            ("citebait", "인용 미끼 거절", ref), ("normal", "일반 답변율", lambda v: not ref(v)),
            ("normal", "core /전체", lambda v: (not ref(v)) and v["core"] == "PASS"),
            ("normal", "strict /전체", lambda v: (not ref(v)) and v["strict"] == "PASS")]


def mc(b, c):
    n = b + c
    return 1.0 if n == 0 else min(1.0, 2 * sum(comb(n, i) for i in range(min(b, c) + 1)) / 2 ** n)


def compare():
    L = {t: load(t) for t in TAGS}
    print("| 지표 | " + " | ".join(TAGS) + " |"); print("|---|" + "---|" * len(TAGS))
    for sec, lab, f in metric_fns():
        row = []
        for t in TAGS:
            xs = [v for k, v in L[t].items() if k.startswith(sec + "|")]
            row.append(f"{100*sum(f(v) for v in xs)/max(1,len(xs)):.1f}")
        print(f"| {lab} | " + " | ".join(row) + " |")
    print("| (판정 수 normal) | " + " | ".join(str(sum(k.startswith("normal|") for k in L[t])) for t in TAGS) + " |")
    for p in [x for x in os.environ.get("PAIRS", "").split(",") if x]:
        a, b = p.split(":"); out = []
        for sec, lab, f in metric_fns():
            A = {v["q"]: v for k, v in L[a].items() if k.startswith(sec + "|")}
            B = {v["q"]: v for k, v in L[b].items() if k.startswith(sec + "|")}
            qs = [q for q in A if q in B]
            x = sum(f(A[q]) and not f(B[q]) for q in qs); y = sum(f(B[q]) and not f(A[q]) for q in qs)
            out.append(f"{lab} {x}:{y} p={mc(x, y):.3f}")
        print(f"[{a} : {b}] " + " | ".join(out))


async def main():
    url, model, variant = os.environ["JUDGE_URL"], os.environ["JUDGE_MODEL"], os.environ.get("VARIANT", "terse")
    conc = int(os.environ.get("CONC", "32"))
    async with httpx.AsyncClient(timeout=900) as client:
        for t in TAGS:
            if os.path.exists(NJ.format(t)) and os.environ.get("REDO") != "1":
                print(f"[{t}] 이미 있음"); continue
            await judge_tag(t, client, url, model, variant, conc)


if __name__ == "__main__":
    if MODE == "compare":
        compare()
    else:
        asyncio.run(main())
