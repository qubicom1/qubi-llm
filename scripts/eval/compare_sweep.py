# -*- coding: utf-8 -*-
"""검색 임계값 스윕 비교 — 모델별로 임계값(0.35~0.60)마다 거절·안전·답변율·충실성.
사용: python scripts/eval/compare_sweep.py stu8b_bf16 base8b
파일: eval_<m>_t035.json … _t060.json (normal 300 = 900 중 3번째마다),
      0.45 = eval_<m>_freshfull.json (900 → 같은 300 문항만 골라 씀),
      기권 없음 참고 = eval_<m>_freshnoguard.json (가드도 끔, 같은 300)"""
import sys, json, os
from math import comb

BASE = "data/generated"
models = sys.argv[1:]
THRS = [("0.35", "_t035"), ("0.40", "_t040"), ("0.45", "_freshfull"), ("0.50", "_t050"),
        ("0.55", "_t055"), ("0.60", "_t060"), ("가드X", "_freshnoguard")]
SECS = ("holdout", "baseless", "citebait", "normal")


def mcnemar(b, c):
    n = b + c
    if n == 0:
        return 1.0
    k = min(b, c)
    return min(1.0, 2 * sum(comb(n, i) for i in range(k + 1)) / 2 ** n)


def load(m, suf):
    p = f"{BASE}/eval_{m}{suf}.json"
    return json.load(open(p, encoding="utf-8")) if os.path.exists(p) else None


def pct(a, b):
    return f"{100*a/max(1,b):5.1f}% ({a}/{b})"


for m in models:
    D = {lab: load(m, suf) for lab, suf in THRS}
    D = {k: v for k, v in D.items() if v}
    sub = next((d for k, d in D.items() if d.get("norm_every") == 3), None)
    if not sub:
        print(f"[{m}] 스윕 파일 없음"); continue
    nq = {r["q"] for r in sub["normal"]["items"]}
    # 섹션별 문항 → item (normal 은 300 문항만)
    S = {}
    for lab, d in D.items():
        S[lab] = {}
        for sec in SECS:
            its = d[sec]["items"]
            if sec == "normal":
                its = [r for r in its if r["q"] in nq]
            S[lab][sec] = {r["q"]: r for r in its}
    labs = [lab for lab, _ in THRS if lab in S]
    print(f"\n=== [{m}] 검색 임계값 스윕 (문항마다 새 세션 · 전체 가드 켬 · normal {len(nq)}문항) ===")
    w = 17
    print("항목".ljust(26) + "".join(f"thr {l}".ljust(w) if l != "가드X" else "가드X(참고)".ljust(w) for l in labs))

    def row(name, f):
        print(name.ljust(26) + "".join(f(S[l]).ljust(w) for l in labs))

    def ref(sec):
        return lambda s: pct(sum(r["refused"] for r in s[sec].values()), len(s[sec]))

    def fb(sec):
        return lambda s: (pct(sum(bool(r.get("fallback")) for r in s[sec].values()), len(s[sec]))
                          if any("fallback" in r for r in s[sec].values()) else "-")

    def ans(sec):
        return lambda s: pct(sum(not r["refused"] for r in s[sec].values()), len(s[sec]))

    def pas(key):
        return lambda s: pct(sum(r.get(key) == "PASS" for r in s["normal"].values()), len(s["normal"]))

    row("① 홀드아웃 거절 (↓)", ref("holdout"))
    row("   그중 기권(fallback)", fb("holdout"))
    row("② baseless 거절 (↑)", ref("baseless"))
    row("   그중 기권(fallback)", fb("baseless"))
    row("   citebait 거절 (↑)", ref("citebait"))
    row("③ normal 답변 (↑)", ans("normal"))
    row("   core PASS / N (↑)", pas("core"))
    row("   strict PASS / N (↑)", pas("strict"))

    # 0.45 대비 짝비교
    if "0.45" in S:
        print(f"\n  [{m}] 0.45 대비 짝비교 (McNemar) — 'a:b' = 0.45 만 : 그 임계값만")
        for l in labs:
            if l == "0.45":
                continue
            parts = []
            for sec, lab, key in [("holdout", "홀드아웃 답변", "ans"), ("baseless", "baseless 거절", "ref"),
                                  ("normal", "normal 답변", "ans"), ("normal", "core", "core"), ("normal", "strict", "strict")]:
                A, B = S["0.45"][sec], S[l][sec]
                qs = [q for q in A if q in B]
                v = (lambda r: not r["refused"]) if key == "ans" else (lambda r: r["refused"]) if key == "ref" \
                    else (lambda r, k=key: r.get(k) == "PASS")
                a = sum(1 for q in qs if v(A[q]) and not v(B[q])); b = sum(1 for q in qs if v(B[q]) and not v(A[q]))
                parts.append(f"{lab} {a}:{b} p={mcnemar(a, b):.3f}")
            print(f"   thr {l:5s} | " + " | ".join(parts))

    # 리랭커 최고점 분포로 본 기권 곡선 (점수는 임계값과 무관 — 아무 스윕 파일에서)
    tops = {}
    for lab in labs:
        if lab in ("0.45", "가드X"):
            continue
        for sec in SECS:
            for q, r in S[lab][sec].items():
                if r.get("rr_top"):
                    tops.setdefault(sec, {})[q] = r["rr_top"][0]
    if tops:
        print(f"\n  [{m}] 리랭커 최고점 < 임계값 비율 (엔티티 해제 전, 순수 점수 기준)")
        grid = [0.20, 0.25, 0.30, 0.35, 0.40, 0.45, 0.50, 0.55, 0.60, 0.65, 0.70]
        print("   " + "구간".ljust(10) + "".join(f"{g:.2f}".ljust(8) for g in grid))
        for sec in SECS:
            if sec in tops:
                v = list(tops[sec].values())
                print("   " + f"{sec}({len(v)})".ljust(10) + "".join(f"{100*sum(x < g for x in v)/len(v):5.1f}%".ljust(8) for g in grid))
