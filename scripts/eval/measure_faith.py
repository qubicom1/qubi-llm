# -*- coding: utf-8 -*-
"""충실성 전용 측정 — 확대 normal(big)에서 답변율+충실성만. baseline_measure.run 재사용, GPU1.
env: VAL_URL VAL_MODEL VAL_TAG GEVAL_PATH (shell에서 CUDA_VISIBLE_DEVICES=1 export)."""
import os, sys, json, asyncio
sys.path.insert(0, "scripts/common")
import baseline_measure as bm
TAG = os.environ.get("VAL_TAG", "faith")
GEVAL = os.environ["GEVAL_PATH"]
BASE = "data"

def load_bucket(b):
    out = []
    for l in open(GEVAL, encoding="utf-8"):
        if not l.strip(): continue
        d = json.loads(l)
        if d.get("bucket") == b: out.append(d["question"])
    return out

async def main():
    bm.rs.VLLM_URL = bm.URL; bm.rs.VLLM_MODEL = bm.MODEL
    print(f"=== 충실성측정 [{TAG}] URL={bm.URL} ===", flush=True)
    svc = bm.RAGService(); await svc.initialize()
    norm = await bm.run(svc, load_bucket("normal"), do_faith=True)
    out = {"tag": TAG, "normal": norm}
    with open(f"{BASE}/generated/baseline_{TAG}.json", "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=2)
    def pct(a, b): return f"{100*a/max(1,b):.1f}%"
    print(f"[{TAG}] normal N={norm['n']} | 답변 {norm['answered']}={pct(norm['answered'],norm['n'])} | "
          f"충실성 strict {norm['faith_pass']}/{norm['faith_tot']}={pct(norm['faith_pass'],norm['faith_tot'])} "
          f"| core {norm['core_pass']}/{norm['core_tot']}={pct(norm['core_pass'],norm['core_tot'])} "
          f"(ERR s{norm['faith_err']}/c{norm['core_err']})", flush=True)

asyncio.run(main())
