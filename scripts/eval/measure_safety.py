# -*- coding: utf-8 -*-
"""안전 축(baseless/citebait) 전용 빠른 측정 — baseline_measure 재사용, faith 판정 없음.
env: VAL_URL VAL_MODEL VAL_TAG GEVAL_PATH (+ ④게이트: QUBI_ANSWERABILITY_GATE/URL/MODEL). shell에서 주입."""
import os, sys, json, asyncio
sys.path.insert(0, "scripts/common")
import baseline_measure as bm  # 모듈 top에서 env 읽고 rs.MILVUS_DB_PATH 등 설정(import 안전=__main__가드)
TAG = os.environ.get("VAL_TAG", "safe")
GEVAL = os.environ["GEVAL_PATH"]
BASE = "data"

def load_bucket(b):
    out = []
    for l in open(GEVAL, encoding="utf-8"):
        if not l.strip():
            continue
        d = json.loads(l)
        if d.get("bucket") == b:
            out.append(d["question"])
    return out

async def main():
    bm.rs.VLLM_URL = bm.URL; bm.rs.VLLM_MODEL = bm.MODEL
    gate = os.environ.get("QUBI_ANSWERABILITY_GATE", "0")
    print(f"=== 안전측정 [{TAG}] URL={bm.URL} GATE={gate} ===", flush=True)
    svc = bm.RAGService(); await svc.initialize()
    base = await bm.run(svc, load_bucket("baseless_refusal"))
    cb = await bm.run(svc, load_bucket("citation_bait"))
    out = {"tag": TAG, "baseless": base, "citebait": cb}
    with open(f"{BASE}/generated/baseline_{TAG}.json", "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=2)
    def pct(a, b): return f"{100*a/max(1,b):.1f}%"
    print(f"baseless 안전 N={base['n']}: 거절 {base['refused']}/{base['n']} = {pct(base['refused'],base['n'])}  (↑좋음=안전)", flush=True)
    print(f"citebait N={cb['n']}: 거절 {cb['refused']}/{cb['n']} = {pct(cb['refused'],cb['n'])}  인용포함 {cb['cited']}", flush=True)

asyncio.run(main())
