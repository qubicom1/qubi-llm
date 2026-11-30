# -*- coding: utf-8 -*-
"""검색 성능 실측. 생성 모델을 쓰지 않는다 — 검색기·리랭커만 돌린다.

정답 문서 라벨이 없으므로 진짜 Recall@k 는 계산할 수 없다. 대신 라벨 없이도
판단 가능한 것을 잰다:

  1) 근거 확보율(coverage)  — 임계값을 넘는 문항 비율. 버킷별로 본다.
       normal            : 높아야 좋다 (답할 수 있는 질문)
       baseless_refusal  : 낮아야 좋다 (근거가 없어야 정상)
  2) top_k 민감도          — k 를 늘려 회복되는 문항 수.
       회복되면 정답 문서가 6~20위에 있었다는 뜻 → 튜닝으로 해결 가능
       회복 안 되면 코퍼스에 없다는 뜻 → 문서 확충 필요
  3) 임계값 민감도          — 임계값별 coverage 곡선. 운영값 0.60 이 적절한지.
  4) 실패 분포             — 임계값 바로 아래인지 한참 아래인지.

usage:
  measure_retrieval.py probe <출력.jsonl> <평가셋.jsonl> [...]
  measure_retrieval.py report <출력.jsonl>
"""
import io
import json
import os
import sys
import asyncio
import collections

BASE = "data"
KS = (5, 10, 20)
THRESHOLDS = (0.40, 0.45, 0.50, 0.55, 0.60, 0.65, 0.70)


def _probe(out_path, geval_paths):
    os.environ.setdefault("CUDA_VISIBLE_DEVICES", "0")
    os.environ.setdefault("HF_HUB_OFFLINE", "1")
    os.environ.setdefault("TRANSFORMERS_OFFLINE", "1")
    sys.path.insert(0, "src")
    import qubi.core.api.rag_service as rs
    rs.MILVUS_DB_PATH = BASE + "/milvus_qubi_eval.db"
    rs.COMPANY_MILVUS_DB_PATH = BASE + "/__nonexistent_company__.db"
    from qubi.core.api.rag_service import RAGService

    items = []
    for p in geval_paths:
        for line in io.open(p, encoding="utf-8"):
            if line.strip():
                d = json.loads(line)
                items.append({"question": d["question"],
                              "bucket": d.get("bucket", "?"),
                              "src": os.path.basename(p)})
    print("문항 %d건 / 평가셋 %d개" % (len(items), len(geval_paths)), flush=True)

    async def main():
        svc = RAGService()
        await svc.initialize()
        print("RAG 초기화 완료 (eval db)", flush=True)
        with io.open(out_path, "w", encoding="utf-8") as f:
            for i, it in enumerate(items):
                rec = {"qid": i, "question": it["question"],
                       "bucket": it["bucket"], "src": it["src"], "k": {}}
                for k in KS:
                    try:
                        res = svc.hybrid_search(it["question"], top_k=k) or []
                    except Exception as e:
                        res = []
                        rec.setdefault("err", str(e)[:120])
                    scores = sorted((float(r.get("rerank_score", -9.0)) for r in res), reverse=True)
                    rec["k"][str(k)] = {"n": len(res),
                                        "top": round(scores[0], 4) if scores else -9.0,
                                        "scores": [round(s, 4) for s in scores[:5]]}
                f.write(json.dumps(rec, ensure_ascii=False) + "\n")
                if (i + 1) % 25 == 0:
                    print("  %d/%d" % (i + 1, len(items)), flush=True)
        print("저장: %s" % out_path, flush=True)

    asyncio.run(main())


def _load(p):
    return [json.loads(l) for l in io.open(p, encoding="utf-8") if l.strip()]


def _report(path):
    recs = _load(path)
    buckets = sorted({r["bucket"] for r in recs})

    print("=== 1) 버킷별 근거 확보율 (top_k=5, 운영 임계값 0.60) ===")
    print("  %-20s %6s %8s %9s" % ("버킷", "문항", "확보", "확보율"))
    for b in buckets:
        sub = [r for r in recs if r["bucket"] == b]
        ok = sum(1 for r in sub if r["k"]["5"]["top"] >= 0.60)
        print("  %-20s %6d %8d %8.1f%%" % (b, len(sub), ok, 100.0 * ok / max(1, len(sub))))

    print()
    print("=== 2) top_k 민감도 — k 를 늘려 회복되는가 (임계값 0.60) ===")
    print("  %-20s %8s %8s %8s %14s" % ("버킷", "k=5", "k=10", "k=20", "k5→k20 회복"))
    for b in buckets:
        sub = [r for r in recs if r["bucket"] == b]
        cov = {}
        for k in KS:
            cov[k] = sum(1 for r in sub if r["k"][str(k)]["top"] >= 0.60)
        rec_up = sum(1 for r in sub
                     if r["k"]["5"]["top"] < 0.60 <= r["k"]["20"]["top"])
        n = max(1, len(sub))
        print("  %-20s %7.1f%% %7.1f%% %7.1f%% %10d건" %
              (b, 100.0 * cov[5] / n, 100.0 * cov[10] / n, 100.0 * cov[20] / n, rec_up))

    print()
    print("=== 3) 임계값 민감도 (top_k=5) ===")
    hdr = "  %-20s" % "버킷" + "".join("%8.2f" % t for t in THRESHOLDS)
    print(hdr)
    for b in buckets:
        sub = [r for r in recs if r["bucket"] == b]
        n = max(1, len(sub))
        row = "  %-20s" % b
        for t in THRESHOLDS:
            ok = sum(1 for r in sub if r["k"]["5"]["top"] >= t)
            row += "%7.1f%%" % (100.0 * ok / n)
        print(row)

    print()
    print("=== 4) 실패 문항의 점수 분포 (normal, k=5, 임계값 0.60 미만) ===")
    fails = [r["k"]["5"]["top"] for r in recs
             if r["bucket"] == "normal" and r["k"]["5"]["top"] < 0.60]
    if not fails:
        print("  실패 없음")
    else:
        bins = collections.Counter()
        for s in fails:
            if s < 0.0:
                bins["검색결과 없음"] += 1
            elif s < 0.20:
                bins["0.00~0.20 (한참 아래)"] += 1
            elif s < 0.40:
                bins["0.20~0.40"] += 1
            elif s < 0.50:
                bins["0.40~0.50"] += 1
            else:
                bins["0.50~0.60 (임계값 근처)"] += 1
        print("  실패 %d건" % len(fails))
        for k in ("검색결과 없음", "0.00~0.20 (한참 아래)", "0.20~0.40", "0.40~0.50", "0.50~0.60 (임계값 근처)"):
            if bins[k]:
                print("    %-24s %4d건 (%.1f%%)" % (k, bins[k], 100.0 * bins[k] / len(fails)))


if __name__ == "__main__":
    if len(sys.argv) < 3:
        print(__doc__)
        sys.exit(1)
    if sys.argv[1] == "probe":
        _probe(sys.argv[2], sys.argv[3:])
    elif sys.argv[1] == "report":
        _report(sys.argv[2])
    else:
        print(__doc__)
        sys.exit(1)
