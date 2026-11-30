# -*- coding: utf-8 -*-
"""과잉거절(홀드아웃 88) 전용 측정 — 4축 완성용. baseline_measure.run 재사용.
env: VAL_URL VAL_MODEL VAL_TAG (shell에서 CUDA_VISIBLE_DEVICES=1)."""
import os, sys, json, asyncio
sys.path.insert(0, "scripts/common")
import baseline_measure as bm
TAG = os.environ.get("VAL_TAG", "hold")
BASE = "data"

async def main():
    bm.rs.VLLM_URL = bm.URL; bm.rs.VLLM_MODEL = bm.MODEL
    print(f"=== 과잉거절측정 [{TAG}] URL={bm.URL} ===", flush=True)
    svc = bm.RAGService(); await svc.initialize()
    hold = await bm.run(svc, bm.load_holdout())
    out = {"tag": TAG, "holdout": hold}
    with open(f"{BASE}/generated/baseline_{TAG}.json", "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=2)
    def pct(a, b): return f"{100*a/max(1,b):.1f}%"
    print(f"[{TAG}] 홀드아웃 N={hold['n']} | 거절 {hold['refused']}={pct(hold['refused'],hold['n'])} | "
          f"답변 {hold['answered']} | 인용 {hold['cit_valid']}/{hold['cit_tot']}", flush=True)

asyncio.run(main())
