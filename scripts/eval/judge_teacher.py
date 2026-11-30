# -*- coding: utf-8 -*-
"""저장된 normal 답변을 Teacher 로 충실성 판정(strict·core) — baseline_measure.faithful_judge 그대로.
판정 대상 = baseline_measure.run(do_faith=True) 와 같은 조건(거절 아님 + ctx 30자 이상).
env: QUBI_JUDGE_BASE (Teacher 주소), TAGS (쉼표), CONC (동시 요청, 기본 8)."""
import os, sys, json, asyncio, time
sys.path.insert(0, "scripts/common")
import baseline_measure as bm
import httpx

TAGS = [t for t in os.environ["TAGS"].split(",") if t]
CONC = int(os.environ.get("CONC", "8"))


async def judge_file(tag):
    p = f"{bm.BASE}/generated/eval_{tag}.json"
    d = json.load(open(p, encoding="utf-8"))
    items = d["normal"]["items"]
    todo = [r for r in items if not r["refused"] and r.get("ctx_len", 0) >= 30]
    sem = asyncio.Semaphore(CONC)
    t = time.time()
    async with httpx.AsyncClient(timeout=180) as client:
        async def one(r):
            async with sem:
                v = await bm.faithful_judge(client, r["ctx"], r["answer"])
                r["strict"], r["core"] = v["strict"], v["core"]
        await asyncio.gather(*[one(r) for r in todo])
    n = d["normal"]
    for k in ("strict", "core"):
        ok = sum(1 for r in todo if r[k] == "PASS")
        tot = sum(1 for r in todo if r[k] in ("PASS", "FAIL"))
        err = sum(1 for r in todo if r[k] == "ERR")
        n[f"{k}_pass"], n[f"{k}_tot"], n[f"{k}_err"] = ok, tot, err
    n["ans_ctx"] = len(todo)
    d["judge_model"] = bm.TMODEL; d["judge_base"] = bm.JUDGE_BASE
    d["judged"] = time.strftime("%F %T")
    json.dump(d, open(p, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print(f"[{tag}] 판정 {len(todo)}건 ({time.time()-t:.0f}s) | strict {n['strict_pass']}/{n['strict_tot']} "
          f"(ERR {n['strict_err']}) | core {n['core_pass']}/{n['core_tot']} (ERR {n['core_err']})", flush=True)


async def main():
    print(f"=== 판정 시작 judge={bm.TMODEL} @ {bm.JUDGE_BASE} tags={TAGS} conc={CONC} ===", flush=True)
    for tag in TAGS:
        await judge_file(tag)


asyncio.run(main())
