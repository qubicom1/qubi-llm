# -*- coding: utf-8 -*-
"""DPO 학습셋 건전성 검사 — 학습을 돌리기 전에 실패를 예측한다.

세 번 실패하고 얻은 검사 항목이다.
  v6_dpo_train        길이규칙 81.9% / SFT겹침 45.5%  → 25%   지점에 정확도 1.0 로 신호 소멸
  v7 (구 세트 합본)     길이규칙 64.8% / SFT겹침  7.0%  → 13.7% 지점에 chosen 보상이 음수로 퇴화
  allclean_dpo_train  길이규칙 54.9% / SFT겹침 96.9%  → 시작부터 무의미

두 지표만으로는 부족했다(v7 이 통과하고도 실패). 그래서 '단순 특징만으로 chosen 을
맞힐 수 있는가' 를 여러 축에서 본다. 사람이 내용을 안 읽고도 맞히는 규칙이 있으면
모델은 그 규칙을 배운다.

usage: python scripts/common/dpo_health_check.py <dpo.jsonl> [--sft <sft.jsonl>]
"""
import json, re, sys, statistics, collections

CITE = re.compile(r"\[출처\s*\d+\]")
NUM = re.compile(r"\b\d{2}\.\d{3}\b")
HAN = re.compile(r"[가-힣]")
REFUSE = ["확인이 어렵", "찾지 못했", "찾을 수 없", "근거가 없", "정보가 없",
          "확인되지 않", "확인할 수 없", "알 수 없"]

def txt(x):
    return "".join(m.get("content", "") for m in x) if isinstance(x, list) else str(x)

def feats(s):
    return {"길이": len(s),
            "인용유무": 1 if CITE.search(s) else 0,
            "규격번호유무": 1 if NUM.search(s) else 0,
            "거절유무": 1 if any(k in s for k in REFUSE) else 0,
            "줄바꿈수": s.count("\n"),
            "한글비율": len(HAN.findall(s)) / max(1, len(s))}

def sep_acc(rows, name):
    """이 특징 하나만 보고 chosen 을 맞히는 최대 정확도."""
    hi = sum(1 for c, r in rows if c[name] > r[name])
    lo = sum(1 for c, r in rows if c[name] < r[name])
    n = len(rows)
    return max(hi, lo) / n * 100, hi, lo, n - hi - lo

def main():
    path = sys.argv[1]
    sft_path = None
    if "--sft" in sys.argv:
        sft_path = sys.argv[sys.argv.index("--sft") + 1]

    rows = [json.loads(l) for l in open(path, encoding="utf-8") if l.strip()]
    print("=== %s ===" % path)
    print("  %s쌍\n" % format(len(rows), ","))

    # 두 텍스트가 거의 같으면(최소수정 대조쌍) 방향이 일정해도 지름길이 못 된다.
    # 7자 차이와 500자 문체 격차를 같게 취급하면 오탐이 난다 — 크기를 함께 본다.
    import difflib
    diffs = [(1 - difflib.SequenceMatcher(None, txt(d["rejected"]), txt(d["chosen"])).ratio()) * 100
             for d in rows[:1500]]
    med_diff = statistics.median(diffs) if diffs else 100.0
    print("  chosen/rejected 텍스트 차이 중앙 %.2f%%" % med_diff)
    if med_diff < 10:
        print("     → 최소수정 대조쌍. 목표 행동 외에는 배울 게 없어 지름길 위험이 낮다.")
    print()

    pairs = [(feats(txt(d["chosen"])), feats(txt(d["rejected"]))) for d in rows]
    print("  단일 특징만으로 chosen 을 맞히는 정확도  (50%% = 정보 없음 / 65%% 이상 = 위험)")
    worst = 0
    for k in ("길이", "인용유무", "규격번호유무", "거절유무", "줄바꿈수", "한글비율"):
        a, hi, lo, tie = sep_acc(pairs, k)
        worst = max(worst, a)
        flag = "  ← 지름길" if a >= 65 else ""
        print("    %-12s %6.1f%%   (chosen 이 큼 %d / 작음 %d / 동률 %d)%s"
              % (k, a, hi, lo, tie, flag))
    verdict = "통과"
    if worst >= 65:
        verdict = "실패" if med_diff >= 10 else "통과 (차이가 %.1f%% 뿐이라 지름길 용량 없음)" % med_diff
    print("  최악 특징 %.1f%%  %s" % (worst, verdict))

    # SFT 암기
    if sft_path:
        sft = set()
        for l in open(sft_path, encoding="utf-8"):
            if not l.strip(): continue
            d = json.loads(l)
            m = d.get("messages")
            if m: sft.add(txt(m[-1]["content"])[:120])
        ov = sum(1 for d in rows if txt(d["chosen"])[:120] in sft) / len(rows) * 100
        print("\n  chosen 이 SFT 학습셋에 있음  %.1f%%   %s   (10%% 미만 권장)"
              % (ov, "실패" if ov >= 10 else "통과"))

    # 중복 편중
    dup = collections.Counter(txt(d["chosen"])[:120] for d in rows)
    top = dup.most_common(3)
    conc = sum(n for _, n in top) / len(rows) * 100
    print("\n  chosen 고유 %s개 / 상위 3개가 전체의 %.1f%%   %s"
          % (format(len(dup), ","), conc, "실패" if conc >= 15 else "통과"))
    for s, n in top:
        print("     %5d회 | %s" % (n, s[:58].replace("\n", " ")))

    # 인용 방향
    cc = sum(1 for d in rows if CITE.search(txt(d["chosen"]))) / len(rows) * 100
    cr = sum(1 for d in rows if CITE.search(txt(d["rejected"]))) / len(rows) * 100
    print("\n  인용율  chosen %.1f%% / rejected %.1f%%   방향 %s"
          % (cc, cr, "정상(인용 강화)" if cc > cr + 3 else
             ("역전(인용 억제 학습)" if cr > cc + 3 else "중립")))

    # on-policy 표식
    onp = sum(1 for d in rows if d.get("rejected_source") == "policy")
    print("\n  rejected 가 policy 자신의 출력으로 표시됨: %s / %s"
          % (format(onp, ","), format(len(rows), ",")))
    if onp == 0:
        print("     ※ off-policy 쌍은 policy 가 실제로 저지르지 않는 실수를 배우게 한다.")
        print("       v6·v7·allclean 이 모두 여기서 무너졌다.")

if __name__ == "__main__":
    if len(sys.argv) < 2: print(__doc__); sys.exit(1)
    main()
