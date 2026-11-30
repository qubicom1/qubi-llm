# -*- coding: utf-8 -*-
"""normal 300→900 확대 (짝비교 검정력 확보용). grounded(top_rr>=0.45)만 채택. GPU1.
목표: 답변율 ~35% × 900 → 각 모델 ~315 답변 → 둘 다 답한 짝 ~200 (현재 66의 3배)
→ McNemar 검정력 확보로 weight-only 품질차 확정 가능."""
import os, sys, json, asyncio, random, glob
os.environ.setdefault("CUDA_VISIBLE_DEVICES", "1")   # GPU1 (GPU0는 사용자 확인 필요)
os.environ.setdefault("HF_HUB_OFFLINE", "1"); os.environ.setdefault("TRANSFORMERS_OFFLINE", "1")
os.environ.setdefault("QUBI_RERANK_GROUNDING", "1"); os.environ.setdefault("QUBI_RERANK_THRESHOLD", "0.45")
sys.path.insert(0, "src")
BASE = "data"
import qubi.core.api.rag_service as rs
rs.MILVUS_DB_PATH = BASE + "/milvus_qubi_eval.db"; rs.COMPANY_MILVUS_DB_PATH = BASE + "/__none__.db"
from qubi.core.api.rag_service import RAGService
import qubi.core.api.related_qa as _rq
async def _noop(*a, **k): return []
_rq.generate_related_questions = _noop

TARGET = int(os.environ.get("XXL_TARGET", "900"))
MAXSCAN = int(os.environ.get("XXL_MAXSCAN", "4000"))
G = "geval/geval_normal_xl.jsonl"
orig = [json.loads(l) for l in open(G, encoding="utf-8") if l.strip()]
normal = [d["question"] for d in orig if d.get("bucket") == "normal"]   # 300

def _q(d): return d.get("query") or d.get("question") or d.get("q") or ""
cands = []
for l in open(BASE + "/training/auto_improvement/overrefusal_targets.jsonl", encoding="utf-8"):
    if l.strip(): cands.append(_q(json.loads(l)))
dis = []
for f in glob.glob("data/distillation/*.jsonl"):
    for l in open(f, encoding="utf-8"):
        if not l.strip(): continue
        try: q = _q(json.loads(l))
        except Exception: continue
        if q: dis.append(q)
random.seed(101); random.shuffle(dis); random.shuffle(cands)
cands = [q for q in cands if q] + dis
print(f"후보 풀: over-refusal+distillation = {len(cands)}개")

async def main():
    svc = RAGService(); await svc.initialize()
    seen = set(normal); out = list(normal); added = 0; scanned = 0
    for q in cands:
        if len(out) >= TARGET or scanned >= MAXSCAN: break
        if not q or q in seen: continue
        scanned += 1
        try: r = svc.hybrid_search(q, top_k=5) or []
        except Exception: r = []
        top = max((x.get("rerank_score", -9.0) for x in r), default=-9.0)
        if top >= 0.45:
            out.append(q); seen.add(q); added += 1
        if scanned % 500 == 0:
            print(f"  스캔 {scanned} → 확보 {len(out)}", flush=True)
    rows = [{"question": q, "bucket": "normal"} for q in out]
    for d in orig:
        if d.get("bucket") in ("baseless_refusal", "citation_bait"): rows.append(d)
    with open("geval/geval_normal_xxl.jsonl", "w", encoding="utf-8") as f:
        for d in rows: f.write(json.dumps(d, ensure_ascii=False) + "\n")
    print(f"확대 normal: 기존 {len(normal)} + 추가 {added} = {len(out)}개 (목표 {TARGET}, 스캔 {scanned})")
    print(f"예상: 각 모델 답변 ~{int(len(out)*0.35)} → 둘 다 답한 짝 ~{int(len(out)*0.22)}")
asyncio.run(main())
