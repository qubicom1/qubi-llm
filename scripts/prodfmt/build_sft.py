# -*- coding: utf-8 -*-
"""9B 증류 2단계: 27B 선생 답 중 27B 채점관 core PASS 만 골라 SFT(prompt-completion) 데이터로.
 - 답 예시: bucket=normal, 선생 답 ANSWER·core PASS·인용 있음·출처 번호 정상·<<RELATED>> 트레일러 정상·잘리지 않음.
   문항당 하나(strict PASS 우선 → 낮은 temperature 우선).
 - 거절 예시: bucket=baseless_refusal 에서 선생이 REFUSE 한 답(트레일러 정상) — 전체의 REFUSE_MAX_FRAC 이하로 제한
   (DPO 에서 거절 쪽 쌍이 많아 과잉거절이 늘었던 것을 피하려고).
 - 형식: {"prompt": 운영 messages, "completion": [assistant], "chat_template_kwargs": {"enable_thinking": false}}
사용: build_sft.py OUT_PREFIX   (입력 data/prodfmt/judged.jsonl + teacher2.jsonl)
env: REFUSE_MAX_FRAC(0.10) EVAL_FRAC(0.05)"""
import os, sys, json, random, collections, hashlib
D = "data/prodfmt"
OUTP = sys.argv[1]
RMAX = float(os.environ.get("REFUSE_MAX_FRAC", "0.10")); EF = float(os.environ.get("EVAL_FRAC", "0.05"))


def rows(p):
    if not os.path.exists(p):
        return
    for l in open(p, encoding="utf-8"):
        try:
            yield json.loads(l)
        except Exception:
            pass


def good_answer(s):
    return (s.get("src") == "teacher" and s.get("ref") == "ANSWER" and s.get("core") == "PASS" and s.get("cited")
            and s.get("trailer_ok") and not s.get("cite_bad") and s.get("finish") != "length" and (s.get("content") or "").strip())


by = {}   # qid -> (rec, [teacher samples])
for src in (f"{D}/judged.jsonl", f"{D}/teacher2.jsonl"):
    for r in rows(src):
        t = [s for s in r["samples"] if s.get("src") == "teacher"]
        if r["qid"] in by:
            by[r["qid"]][1].extend(t)      # teacher2 의 다시 판정본이 뒤에 붙는다
        else:
            by[r["qid"]] = (r, t)

C = collections.Counter(); ans, ref = [], []
for qid, (r, ts) in by.items():
    b = r["bucket"]; C[b] += 1
    if b == "normal":
        g = [s for s in ts if good_answer(s)]
        if g:
            g.sort(key=lambda s: (s.get("strict") != "PASS", s.get("temp", 0.3)))
            ans.append((r, g[0]))
        else:
            C["normal_no_good"] += 1
    else:
        g = [s for s in ts if s.get("ref") == "REFUSE" and s.get("trailer_ok") and (s.get("content") or "").strip()]
        if g:
            ref.append((r, g[0]))
        else:
            C["baseless_no_refuse"] += 1
random.Random(42).shuffle(ref)
cap = int(RMAX * len(ans) / (1 - RMAX)) if RMAX < 1 else len(ref)
ref_used = ref[:cap]
print(f"문항 {dict(C)} | 답 예시 {len(ans)} · 거절 예시 {len(ref)} 중 {len(ref_used)} 사용 (상한 {RMAX:.0%})")
items = [(r, s, "answer") for r, s in ans] + [(r, s, "refuse") for r, s in ref_used]
tr = open(f"{OUTP}_train.jsonl", "w", encoding="utf-8"); ev = open(f"{OUTP}_eval.jsonl", "w", encoding="utf-8")
n = collections.Counter()
for r, s, kind in items:
    rec = {"prompt": r["messages"], "completion": [{"role": "assistant", "content": s["content"]}],
           "chat_template_kwargs": {"enable_thinking": False}, "qid": r["qid"], "kind": kind}
    is_ev = int(hashlib.md5(str(r["qid"]).encode()).hexdigest(), 16) % 1000 < EF * 1000
    (ev if is_ev else tr).write(json.dumps(rec, ensure_ascii=False) + "\n")
    n[("eval" if is_ev else "train", kind)] += 1
tr.close(); ev.close()
print("출력", dict(n), f"→ {OUTP}_train.jsonl / _eval.jsonl")
