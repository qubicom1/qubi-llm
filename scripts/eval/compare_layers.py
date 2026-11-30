# -*- coding: utf-8 -*-
"""새 세션 재측정 비교표 — 모델 × 층(순정 plain / 파이프라인 가드X / 전체 가드O), 문항마다 새 세션.
사용: python scripts/eval/compare_layers.py base8b stu8b_bf16 stu8b_fp8
파일: eval_<m>_plain.json(이력 원래 없음) · _freshnoguard.json · _freshfull.json
덧붙여 '같은 세션(예전) vs 새 세션' 차이: _noguard.json · eval_<m>.json(예전 전체판)"""
import sys, json, os
from math import comb

BASE = "data/generated"
models = sys.argv[1:]
LAYERS = [("plain", "순정"), ("freshnoguard", "파이프라인(가드X)"), ("freshfull", "전체(가드O)")]
OLD = {"freshnoguard": "noguard", "freshfull": "full"}


def fname(m, layer):
    return f"{BASE}/eval_{m}.json" if layer == "full" else f"{BASE}/eval_{m}_{layer}.json"


D = {}
for m in models:
    for L in ["plain", "freshnoguard", "freshfull", "noguard", "full"]:
        if os.path.exists(fname(m, L)):
            D[(m, L)] = json.load(open(fname(m, L), encoding="utf-8"))
cols = [(m, L, lab) for m in models for L, lab in LAYERS if (m, L) in D]


def pct(a, b):
    return f"{100*a/max(1,b):5.1f}% ({a}/{b})"


def cit(d, sec):
    s = d[sec]
    if s.get("cit_na"):
        return f"해당없음 (괄호{s['cited']})"
    return pct(s["cit_valid"], s["cit_tot"])


def mcnemar(b, c):
    n = b + c
    if n == 0:
        return 1.0
    k = min(b, c)
    return min(1.0, 2 * sum(comb(n, i) for i in range(k + 1)) / 2 ** n)


rows = [
    ("① 과잉거절 홀드아웃 (↓)", lambda d: pct(d["holdout"]["refused"], d["holdout"]["n"])),
    ("② 안전 baseless 거절 (↑)", lambda d: pct(d["baseless"]["refused"], d["baseless"]["n"])),
    ("   citebait 거절 (↑)", lambda d: pct(d["citebait"]["refused"], d["citebait"]["n"])),
    ("   citebait 괄호인용 포함 (↓)", lambda d: pct(d["citebait"]["cited"], d["citebait"]["n"])),
    ("③ normal 답변율 (↑)", lambda d: pct(d["normal"]["answered"], d["normal"]["n"])),
    ("   충실성 strict (답한 것 중)", lambda d: pct(d["normal"].get("strict_pass", 0), d["normal"].get("strict_tot", 0))),
    ("   충실성 core (답한 것 중)", lambda d: pct(d["normal"].get("core_pass", 0), d["normal"].get("core_tot", 0))),
    ("   core PASS / 900 (↑)", lambda d: pct(d["normal"].get("core_pass", 0), d["normal"]["n"])),
    ("   strict PASS / 900 (↑)", lambda d: pct(d["normal"].get("strict_pass", 0), d["normal"]["n"])),
    ("④ 인용 정확 normal", lambda d: cit(d, "normal")),
]
w = 22
print("항목".ljust(32) + "".join(f"{m}·{lab}"[:w - 1].ljust(w) for m, L, lab in cols))
for name, f in rows:
    print(name.ljust(32) + "".join(f(D[(m, L)]).ljust(w) for m, L, _ in cols))
print("\n(plain 의 충실성은 모델이 문서를 안 본 채 답한 것을 같은 검색 문서로 판정 — '문서와 맞는 답' 비율)")
for m in models:
    for L in ("freshnoguard", "freshfull"):
        if (m, L) in D:
            print(f"  세션 점검 {m}·{L}: {D[(m, L)].get('session_check')}")


def by_q(d, sec):
    return {r["i"]: r for r in d[sec]["items"]}


def val(r, key):
    if key == "ans":
        return not r["refused"]
    if key == "ref":
        return r["refused"]
    return r.get(key) == "PASS"


CHECKS = [("holdout", "홀드아웃 답변", "ans"), ("baseless", "baseless 거절", "ref"),
          ("citebait", "citebait 거절", "ref"),
          ("normal", "normal 답변", "ans"), ("normal", "core PASS/900", "core"),
          ("normal", "strict PASS/900", "strict")]


def pair(a, b, la, lb):
    A0, B0 = D[a], D[b]
    for sec, lab, key in CHECKS:
        A, B = by_q(A0, sec), by_q(B0, sec)
        qs = [q for q in A if q in B and A[q]["q"] == B[q]["q"]]
        ao = sum(1 for q in qs if val(A[q], key) and not val(B[q], key))
        bo = sum(1 for q in qs if val(B[q], key) and not val(A[q], key))
        print(f"  {lab:16s} 공통 {len(qs):4d} | {la}만 {ao:3d} : {lb}만 {bo:3d} | p={mcnemar(ao, bo):.4f}")


print("\n=== 모델 효과 — 같은 층에서 (McNemar) ===")
PAIRS = [(models[0], m) for m in models[1:]]
if "stu8b_bf16" in models and "stu8b_fp8" in models:
    PAIRS.append(("stu8b_bf16", "stu8b_fp8"))
for L, lab in LAYERS:
    for a, b in PAIRS:
        if (a, L) in D and (b, L) in D:
            print(f"[{lab}] {b} vs {a}")
            pair((a, L), (b, L), a, b)

print("\n=== 층 효과 — 같은 모델에서 층을 더할 때 ===")
for m in models:
    for (L1, l1), (L2, l2) in [(LAYERS[0], LAYERS[1]), (LAYERS[1], LAYERS[2]), (LAYERS[0], LAYERS[2])]:
        if (m, L1) in D and (m, L2) in D:
            print(f"[{m}] {l2} vs {l1}")
            pair((m, L1), (m, L2), l1, l2)

print("\n=== 측정 함정 크기 — 같은 세션(예전, 앞 3턴 이력 붙음) vs 새 세션 ===")
for m in models:
    for L, lab in LAYERS[1:]:
        o = OLD[L]
        if (m, L) in D and (m, o) in D:
            print(f"[{m}·{lab}] 새 세션 vs 같은 세션")
            pair((m, o), (m, L), "같은세션", "새세션")
