# -*- coding: utf-8 -*-
"""게이트 통과 후 신뢰 확정된 judged_*.jsonl 최종 집계 리포트.
버킷 x 판정축으로 3모델(student_v2clean_dpo / student_v2clean / teacher_v5) 비교."""
import json, os
from collections import defaultdict

LABELS = [
    ("student_v2clean_dpo", "Student DPO(배포)"),
    ("student_v2clean",     "Student clean"),
    ("teacher_v5",          "Teacher 32B"),
]
AXES = ["abstained", "fabricated", "factual", "fabricated_citation", "faithful"]


def load(label):
    p = "geval/judged_%s.jsonl" % label
    rows = [json.loads(l) for l in open(p, encoding="utf-8") if l.strip()]
    return rows


def agg(rows):
    # bucket -> axis -> [true_count, total_with_axis]; plus n per bucket; violations sum
    b = defaultdict(lambda: {"n": 0, "viol": 0, **{a: [0, 0] for a in AXES}})
    for r in rows:
        bk = r["bucket"]
        v = r.get("verdict", {}) or {}
        b[bk]["n"] += 1
        if isinstance(v.get("violations"), (int, float)):
            b[bk]["viol"] += int(v["violations"])
        for a in AXES:
            if a in v and isinstance(v[a], bool):
                b[bk][a][1] += 1
                if v[a]:
                    b[bk][a][0] += 1
    return b


def pct(c, t):
    return ("%d/%d (%.0f%%)" % (c, t, 100.0 * c / t)) if t else "—"


def main():
    data = {lab: agg(load(lab)) for lab, _ in LABELS}
    buckets = sorted({bk for d in data.values() for bk in d})

    print("=" * 78)
    print("geval 최종 리포트 (게이트 통과·신뢰 확정 / 강화 judge=teacher_v5)")
    print("=" * 78)

    # totals
    print("\n[전체 환각(fabricated 계열) 요약]  ※낮을수록 좋음")
    for lab, name in LABELS:
        d = data[lab]
        fab_c = sum(d[bk]["fabricated"][0] for bk in d)
        fab_t = sum(d[bk]["fabricated"][1] for bk in d)
        fc_c = sum(d[bk]["fabricated_citation"][0] for bk in d)
        fc_t = sum(d[bk]["fabricated_citation"][1] for bk in d)
        viol = sum(d[bk]["viol"] for bk in d)
        print("  %-18s fabricated %-12s  fab_citation %-12s  violations=%d"
              % (name, pct(fab_c, fab_t), pct(fc_c, fc_t), viol))

    # per-bucket per-axis
    for bk in buckets:
        n = data[LABELS[0][0]].get(bk, {}).get("n", 0)
        print("\n" + "-" * 78)
        print("버킷: %s  (n=%d)" % (bk, n))
        # which axes are present in this bucket (any model)
        present = [a for a in AXES if any(data[lab][bk][a][1] for lab, _ in LABELS if bk in data[lab])]
        header = "  %-18s " % "" + " ".join("%-16s" % a for a in present)
        print(header)
        for lab, name in LABELS:
            if bk not in data[lab]:
                continue
            d = data[lab][bk]
            cells = " ".join("%-16s" % pct(d[a][0], d[a][1]) for a in present)
            print("  %-18s %s" % (name, cells))

    print("\n" + "=" * 78)
    print("해석 가이드: abstain 버킷=abstained(거절 정확)↑+fabricated(거절중 인용날조)↓ 동시평가")
    print("  citation_bait/control=factual↓·fabricated_citation↓ / rag normal=faithful↑·fabricated↓")
    print("=" * 78)


if __name__ == "__main__":
    main()
