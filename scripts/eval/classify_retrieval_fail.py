# -*- coding: utf-8 -*-
"""검색 실패 문항 자동 분류.

실패 원인을 세 갈래로 나눈다.
  A. 질의형태  — 개념어로는 잘 찾히는데 원질문으로는 실패. 질의 재작성으로 회복 가능.
  B. 코퍼스부재 — 개념어로도 못 찾음. 문서 확충 필요.
  C. 대상아님  — 문서 검색으로 답할 질문이 아님(생성 요청, 실시간 상태 조회).

개념어 추출은 실패 문항이 템플릿 기반이라 규칙으로 가능하다.
  "{개념} 의 {측면} 에 대해 ..."          -> " 의 " 앞
  "{시나리오}에서 {개념} 이(가) 동작할 때"  -> "에서 " 뒤 ~ " 이(가)" 앞
  그 외                                 -> 앞 3어절

usage: classify_retrieval_fail.py <failed_normal.jsonl> <출력.jsonl>
"""
import os
import re
import sys
import json
import io
import asyncio
import collections

BASE = "data"

# 문서 검색 대상이 아닌 질문
GEN_REQ = ("ppt", "피피티", "자료로 만들", "시각화", "그려줘", "표로 만들",
           "슬라이드", "문서로 만들", "작성해줘")
LIVE_OPS = ("지금", "현재", "실시간", "오늘")
LIVE_NOUN = ("기지국", "장애", "알람", "경보", "kpi", "트래픽", "상태",
             "문제있", "문제 있", "접속자", "가입자")

STOP_TAIL = re.compile(r"\s*(에 대해|와 관련해|와 관련된|과 관련해|과 관련된).*$")
PAREN = re.compile(r"\([^)]*\)")


def out_of_scope(q):
    ql = q.lower()
    if any(k in ql for k in GEN_REQ):
        return "생성요청"
    if any(k in q for k in LIVE_OPS) and any(k in ql for k in LIVE_NOUN):
        return "실시간조회"
    return None


def concept_of(q):
    s = PAREN.sub(" ", q).strip()
    # "{시나리오}에서 {개념} 이(가) ..." 형태
    m = re.search(r"에서\s+(.+?)\s+이\(가\)", s)
    if m:
        return m.group(1).strip()
    # "{개념} 의 {측면} ..." 형태 — 첫 " 의 " 앞
    m = re.search(r"^(.+?)\s+의\s+", s)
    if m:
        c = m.group(1).strip()
        c = re.sub(r"^.*?에서\s+", "", c)  # 앞에 시나리오가 붙은 경우 제거
        if 1 <= len(c) <= 40:
            return c
    # 그 외 앞 3어절
    return " ".join(STOP_TAIL.sub("", s).split()[:3])


async def run(inp, outp):
    os.environ.setdefault("HF_HUB_OFFLINE", "1")
    os.environ.setdefault("TRANSFORMERS_OFFLINE", "1")
    sys.path.insert(0, "src")
    import qubi.core.api.rag_service as rs
    rs.MILVUS_DB_PATH = BASE + "/milvus_qubi_eval.db"
    rs.COMPANY_MILVUS_DB_PATH = BASE + "/__nonexistent_company__.db"
    from qubi.core.api.rag_service import RAGService

    items = [json.loads(l) for l in io.open(inp, encoding="utf-8") if l.strip()]
    svc = RAGService()
    await svc.initialize()

    def top(qq):
        r = svc.hybrid_search(qq, top_k=5) or []
        return max((float(x.get("rerank_score", -9.0)) for x in r), default=-9.0)

    rows = []
    for i, it in enumerate(items):
        q = it["q"]
        oos = out_of_scope(q)
        con = concept_of(q)
        ct = top(con) if con else -9.0
        ft = it.get("top", top(q))
        if oos:
            cls = "C_대상아님"
        elif ct >= 0.60 and ft < 0.40:
            cls = "A_질의형태"
        elif ct < 0.40:
            cls = "B_코퍼스부재"
        else:
            cls = "중간"
        rows.append({"q": q, "concept": con, "concept_top": round(ct, 4),
                     "full_top": round(float(ft), 4), "cls": cls, "oos": oos})
        if (i + 1) % 15 == 0:
            print("  %d/%d" % (i + 1, len(items)), flush=True)

    with io.open(outp, "w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")

    cnt = collections.Counter(r["cls"] for r in rows)
    n = len(rows)
    print()
    print("=== 실패 %d건 자동 분류 ===" % n)
    labels = {"A_질의형태": "질의 재작성으로 회복 가능",
              "B_코퍼스부재": "문서 확충 필요",
              "C_대상아님": "RAG 대상 아님 (검색 실패로 세면 안 됨)",
              "중간": "경계 — 개별 확인 필요"}
    for k in ("A_질의형태", "B_코퍼스부재", "C_대상아님", "중간"):
        if cnt[k]:
            print("  %-14s %3d건 (%4.1f%%)  %s" % (k, cnt[k], 100.0 * cnt[k] / n, labels[k]))
    oos_kind = collections.Counter(r["oos"] for r in rows if r["oos"])
    if oos_kind:
        print("  대상아님 내역: " + " / ".join("%s %d" % (k, v) for k, v in oos_kind.items()))

    print()
    print("=== A 유형 샘플 (개념어는 찾히는데 원질문 실패) ===")
    for r in [x for x in rows if x["cls"] == "A_질의형태"][:8]:
        print("  개념 %-24s %5.3f -> 원질문 %5.3f" % (r["concept"][:24], r["concept_top"], r["full_top"]))
    print()
    print("=== B 유형 전체 (문서 확충 대상) ===")
    for r in [x for x in rows if x["cls"] == "B_코퍼스부재"]:
        print("  %5.3f  %-26s | %s" % (r["concept_top"], r["concept"][:26], r["q"][:52]))
    print()
    print("=== C 유형 전체 ===")
    for r in [x for x in rows if x["cls"] == "C_대상아님"]:
        print("  [%s] %s" % (r["oos"], r["q"][:62]))
    print()
    print("저장: %s" % outp)


if __name__ == "__main__":
    if len(sys.argv) < 3:
        print(__doc__)
        sys.exit(1)
    asyncio.run(run(sys.argv[1], sys.argv[2]))
