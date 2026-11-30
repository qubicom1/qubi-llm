# -*- coding: utf-8 -*-
"""자기샘플 대조쌍 — 안전거절실패 / 과잉거절 개수를 자동으로 대등하게 맞춘다.

원본 build_dpo_selfplay.py 를 그대로 import 해 judge/정규식/상한을 재사용하고,
선택 단계만 바꾼다. 바뀌는 것은 딱 하나:

  안전거절실패·과잉거절 상한 = min(실제 후보수, 실제 후보수)

이 둘은 정면으로 반대되는 신호이고 구분 단서가 '컨텍스트 유무' 하나뿐이라,
개수가 기울면 모델이 단서를 무시하고 다수 쪽으로 쏠린다. v10 이 702 vs 345(2:1)
로 그렇게 무너졌다 — 과잉거절 1.0% → 5.7%, baseless 거절은 40% 에서 정체.

usage: build_dpo_selfplay.py <contexts> <samples> <출력접두사>
"""
import sys, json, collections, statistics, random, importlib.util, os

_HERE = os.path.dirname(os.path.abspath(__file__))
_spec = importlib.util.spec_from_file_location("_bds", os.path.join(_HERE, "build_dpo_selfplay.py"))
_bds = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_bds)          # __main__ 가드가 있어 main() 은 실행되지 않는다

judge       = _bds.judge
CAP_BY_TYPE = dict(_bds.CAP_BY_TYPE)
CAP_DEFAULT = _bds.CAP_DEFAULT
EVAL_N      = _bds.EVAL_N
OPPOSED     = ("안전거절실패", "과잉거절")


def build_candidates(cpath, spath):
    C = {d["qid"]: d for d in (json.loads(l) for l in open(cpath, encoding="utf-8") if l.strip())}
    cands, stat = [], collections.Counter()
    for l in open(spath, encoding="utf-8"):
        if not l.strip():
            continue
        s = json.loads(l)
        c = C.get(s["qid"])
        if not c or not s.get("samples"):
            continue
        scored = [(a, judge(a, c["ctx"], c["has_ctx"], c["bucket"])) for a in s["samples"]]
        clean = [a for a, f in scored if not f]
        dirty = [(a, f) for a, f in scored if f]
        if not clean:
            stat["전부실패"] += 1; continue
        if not dirty:
            stat["전부성공"] += 1; continue
        rej, fs = max(dirty, key=lambda x: len(x[1]))
        cho = min(clean, key=lambda a: abs(len(a) - len(rej)))
        user = ("다음 참고 문서를 근거로 질문에 답하세요.\n\n[참고 문서]\n%s\n\n[질문]\n%s"
                % (c["ctx"], c["question"])) if c["has_ctx"] else c["question"]
        cands.append((fs[0], {
            "prompt": [{"role": "system", "content": s.get("system", "")},
                       {"role": "user", "content": user}],
            "chosen":   [{"role": "assistant", "content": cho}],
            "rejected": [{"role": "assistant", "content": rej}],
            "pair_type": fs[0], "qid": s["qid"],
            "rejected_source": "policy", "chosen_source": "policy"}))
    return cands, stat


def main():
    cpath, spath, outpre = sys.argv[1:4]
    cands, stat = build_candidates(cpath, spath)
    avail = collections.Counter(k for k, _ in cands)

    caps = dict(CAP_BY_TYPE)
    a, b = avail.get(OPPOSED[0], 0), avail.get(OPPOSED[1], 0)
    bal = min(a, b, CAP_BY_TYPE.get(OPPOSED[0], CAP_DEFAULT), CAP_BY_TYPE.get(OPPOSED[1], CAP_DEFAULT))
    caps[OPPOSED[0]] = caps[OPPOSED[1]] = bal
    print("=== 대립쌍 균형 ===")
    print("  후보  안전거절실패 %s / 과잉거절 %s" % (format(a, ","), format(b, ",")))
    print("  상한  양쪽 %s 로 통일" % format(bal, ","))
    print()

    pairs, kept = [], collections.Counter()
    for kind, d in cands:
        if kept[kind] >= caps.get(kind, CAP_DEFAULT):
            stat["상한초과_" + kind] += 1; continue
        kept[kind] += 1
        pairs.append(d)

    print("=== 유형별 채택 ===")
    for k, v in kept.most_common():
        print("  %-14s %6s쌍" % (k, format(v, ",")))
    print()
    for k, v in stat.most_common():
        print("  (%s %s)" % (k, format(v, ",")))
    print("\n  총 %s쌍" % format(len(pairs), ","))
    if not pairs:
        return 1
    ch = [len(d["chosen"][0]["content"]) for d in pairs]
    rj = [len(d["rejected"][0]["content"]) for d in pairs]
    print("  chosen 중앙 %.0f자 / rejected 중앙 %.0f자" % (statistics.median(ch), statistics.median(rj)))
    random.Random(42).shuffle(pairs)
    n = min(EVAL_N, max(1, len(pairs) // 10))
    for p, data in ((outpre + "_train.jsonl", pairs[n:]), (outpre + "_eval.jsonl", pairs[:n])):
        with open(p, "w", encoding="utf-8") as f:
            for d in data:
                f.write(json.dumps(d, ensure_ascii=False) + "\n")
        print("  저장 %s  %s쌍" % (p, format(len(data), ",")))
    return 0


if __name__ == "__main__":
    if len(sys.argv) < 4:
        print(__doc__); sys.exit(1)
    sys.exit(main())
