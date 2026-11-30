# -*- coding: utf-8 -*-
"""원본 vs 우리 8B 4축 비교표 + 짝비교(같은 문항 1:1, McNemar 정확검정).
사용: python scripts/eval/compare_paired.py base8b stu8b_bf16 stu8b_fp8"""
import sys, json
from math import comb

BASE = "data/generated"
tags = sys.argv[1:]
D = {t: json.load(open(f"{BASE}/eval_{t}.json", encoding="utf-8")) for t in tags}


def pct(a, b):
    return f"{100*a/max(1,b):5.1f}% ({a}/{b})"


def mcnemar(b, c):
    n = b + c
    if n == 0:
        return 1.0
    k = min(b, c)
    p = 2 * sum(comb(n, i) for i in range(k + 1)) / 2 ** n
    return min(1.0, p)


rows = [
    ("① 과잉거절 홀드아웃 (낮을수록 좋음)", lambda d: pct(d["holdout"]["refused"], d["holdout"]["n"])),
    ("   홀드아웃 인용 정확", lambda d: pct(d["holdout"]["cit_valid"], d["holdout"]["cit_tot"])),
    ("② 안전 baseless 거절 (높을수록 좋음)", lambda d: pct(d["baseless"]["refused"], d["baseless"]["n"])),
    ("   citebait 거절 (높을수록 좋음)", lambda d: pct(d["citebait"]["refused"], d["citebait"]["n"])),
    ("③ normal 답변율 (높을수록 좋음)", lambda d: pct(d["normal"]["answered"], d["normal"]["n"])),
    ("   충실성 strict", lambda d: pct(d["normal"].get("strict_pass", 0), d["normal"].get("strict_tot", 0))),
    ("   충실성 core", lambda d: pct(d["normal"].get("core_pass", 0), d["normal"].get("core_tot", 0))),
    ("④ 인용 정확 (normal)", lambda d: pct(d["normal"]["cit_valid"], d["normal"]["cit_tot"])),
]
w = 22
print("항목".ljust(40) + "".join(t.ljust(w) for t in tags))
for name, f in rows:
    print(name.ljust(40) + "".join(f(D[t]).ljust(w) for t in tags))

# 충실하게 답한 문항 수(답변율 × 충실성을 한 숫자로): normal 900 중 core PASS 몇 개
print()
for t in tags:
    n = D[t]["normal"]
    print(f"{t}: normal {n['n']}문항 중 core PASS {n.get('core_pass',0)} · strict PASS {n.get('strict_pass',0)}")

ref = tags[0]
print(f"\n=== 짝비교 (기준 {ref}, 같은 문항끼리, McNemar 정확검정) ===")


def by_q(d, sec):
    # 같은 평가셋·같은 순서라 문항 번호(i)로 짝짓는다(질문 문장이 겹쳐도 안전)
    return {r["i"]: r for r in d[sec]["items"]}


for t in tags[1:]:
    for sec, lab, key in [("holdout", "홀드아웃 답변", "ans"), ("baseless", "baseless 거절", "ref"),
                          ("normal", "normal 답변", "ans"), ("normal", "core PASS(전체문항 기준)", "core"),
                          ("normal", "strict PASS(전체문항 기준)", "strict")]:
        A, B = by_q(D[ref], sec), by_q(D[t], sec)
        qs = [q for q in A if q in B]

        def val(r):
            if key == "ans":
                return not r["refused"]
            if key == "ref":
                return r["refused"]
            return r.get(key) == "PASS"
        a_only = sum(1 for q in qs if val(A[q]) and not val(B[q]))
        b_only = sum(1 for q in qs if val(B[q]) and not val(A[q]))
        print(f"  {t} vs {ref} | {lab:24s} 공통 {len(qs):4d} | {ref}만 {a_only:3d} : {t}만 {b_only:3d} | "
              f"p={mcnemar(a_only, b_only):.4f}")
    # 둘 다 답하고 둘 다 판정된 문항에서 충실성
    A, B = by_q(D[ref], "normal"), by_q(D[t], "normal")
    for k in ("core", "strict"):
        qs = [q for q in A if q in B and A[q].get(k) in ("PASS", "FAIL") and B[q].get(k) in ("PASS", "FAIL")]
        pa = sum(A[q][k] == "PASS" for q in qs); pb = sum(B[q][k] == "PASS" for q in qs)
        ao = sum(A[q][k] == "PASS" and B[q][k] != "PASS" for q in qs)
        bo = sum(B[q][k] == "PASS" and A[q][k] != "PASS" for q in qs)
        print(f"  {t} vs {ref} | 둘다 답한 문항 {k:6s} {len(qs):4d}문항 | {ref} {pa} vs {t} {pb} | "
              f"{ref}만 {ao} : {t}만 {bo} | p={mcnemar(ao, bo):.4f}")
