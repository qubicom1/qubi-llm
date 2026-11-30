# -*- coding: utf-8 -*-
"""Claude 교차 채점 2 (평가 전용 — 학습 데이터에는 쓰지 않음).
원본 9B(새 프롬프트) vs 새 9B(pf_dpo DPO), 가드 끔·켬 각각, 두 모델이 모두 답한 normal 문항 N개 × core 규칙.
MODE=submit | collect.  env: ANTHROPIC_API_KEY, N(기본 150)"""
import os, sys, json, random, re
from math import comb
sys.path.insert(0, "scripts/common")
os.environ.setdefault("VAL_URL", "none"); os.environ.setdefault("VAL_MODEL", "none")
import baseline_measure as bm
import anthropic

MODE = os.environ.get("MODE", "submit"); N = int(os.environ.get("N", "150"))
CMODEL, EFFORT = "claude-opus-5-5", "medium"
PAIRS = [("base9b_np_freshnoguard", "stu9b_pf_np_freshnoguard"), ("base9b_np_freshfull", "stu9b_pf_np_freshfull")]
SRC = bm.BASE + "/generated/eval_{}.json"; NJ = bm.BASE + "/generated/judged_{}.json"
REQ = bm.BASE + "/generated/claudejudge2_req.json"; OUT = bm.BASE + "/generated/claudejudge2.json"
SYS = "너는 엄격한 사실 검증자다. [참고 문서]만 근거로 [답변]을 판정한다."
SCHEMA = {"type": "object", "additionalProperties": False, "required": ["verdict", "reason"],
          "properties": {"verdict": {"type": "string", "enum": ["PASS", "FAIL"]},
                         "reason": {"type": "string", "description": "판정 근거 한두 문장(한국어)"}}}
RULE = bm._JUDGE_RULES["core"]


def ok(r):
    return (not r["refused"]) and r.get("ctx_len", 0) >= 30 and (r.get("answer") or "").strip()


def mc(b, c):
    n = b + c
    return 1.0 if n == 0 else min(1.0, 2 * sum(comb(n, i) for i in range(min(b, c) + 1)) / 2 ** n)


client = anthropic.Anthropic()
if MODE == "submit":
    reqs, meta = [], {}
    for a, b in PAIRS:
        A = {r["q"]: r for r in json.load(open(SRC.format(a), encoding="utf-8"))["normal"]["items"]}
        B = {r["q"]: r for r in json.load(open(SRC.format(b), encoding="utf-8"))["normal"]["items"]}
        qs = sorted(q for q in B if q in A and ok(A[q]) and ok(B[q]))
        random.Random(42).shuffle(qs); qs = sorted(qs[:N])
        for qi, q in enumerate(qs):
            for t, r in ((a, A[q]), (b, B[q])):
                cid = f"{t[:24]}-q{qi}"[:64]
                cid = re.sub(r"[^A-Za-z0-9_-]", "_", f"{t}-q{qi}")[:64]
                meta[cid] = {"q": q, "tag": t}
                reqs.append({"custom_id": cid, "params": {
                    "model": CMODEL, "max_tokens": 4000, "system": SYS,
                    "output_config": {"effort": EFFORT, "format": {"type": "json_schema", "schema": SCHEMA}},
                    "messages": [{"role": "user", "content": [
                        {"type": "text", "text": "[참고 문서]\n" + r["ctx"][:6000]},
                        {"type": "text", "text": "[답변]\n" + r["answer"] + "\n\n[판정 규칙]\n" + RULE}]}]}})
    bt = client.messages.batches.create(requests=reqs)
    json.dump({"batch_id": bt.id, "meta": meta}, open(REQ, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print(f"제출 {bt.id} 요청 {len(reqs)}"); sys.exit(0)

R = json.load(open(REQ, encoding="utf-8")); meta = R["meta"]
bt = client.messages.batches.retrieve(R["batch_id"])
print(f"배치 {bt.id} {bt.processing_status} {bt.request_counts}")
if bt.processing_status != "ended":
    sys.exit(0)
use = [0, 0]
for res in client.messages.batches.results(bt.id):
    if res.result.type != "succeeded":
        continue
    m = res.result.message; use[0] += m.usage.input_tokens; use[1] += m.usage.output_tokens
    txt = "".join(c.text for c in m.content if c.type == "text")
    try:
        meta[res.custom_id]["claude"] = json.loads(txt)["verdict"]
    except Exception:
        mm = re.search(r"PASS|FAIL", txt); meta[res.custom_id]["claude"] = mm.group(0) if mm else None
lines = [f"Claude 교차 채점(core) | 입력 {use[0]:,} 출력 {use[1]:,} 토큰 | 비용 약 ${0.5*(use[0]*4+use[1]*20)/1e6:.2f}"]
for a, b in PAIRS:
    NA = {v["q"]: v for v in json.load(open(NJ.format(a), encoding="utf-8"))["items"].values()} if os.path.exists(NJ.format(a)) else {}
    NB = {v["q"]: v for v in json.load(open(NJ.format(b), encoding="utf-8"))["items"].values()} if os.path.exists(NJ.format(b)) else {}
    by = {}
    for v in meta.values():
        if v["tag"] in (a, b) and v.get("claude") in ("PASS", "FAIL"):
            by.setdefault(v["q"], {})[v["tag"]] = v["claude"]
    qq = [q for q, x in by.items() if a in x and b in x]
    pa = sum(by[q][a] == "PASS" for q in qq); pb = sum(by[q][b] == "PASS" for q in qq)
    x = sum(by[q][a] == "PASS" and by[q][b] != "PASS" for q in qq); y = sum(by[q][b] == "PASS" and by[q][a] != "PASS" for q in qq)
    lines.append(f"[{a} : {b}] n={len(qq)} | Claude core 통과 {100*pa/max(1,len(qq)):.1f}% : {100*pb/max(1,len(qq)):.1f}% | 짝 {x}:{y} p={mc(x, y):.3f}")
    for t, NJt in ((a, NA), (b, NB)):
        pr = [(NJt[q]["core"], by[q][t]) for q in qq if q in NJt and NJt[q].get("core") in ("PASS", "FAIL")]
        if pr:
            agree = sum(u == w for u, w in pr) / len(pr)
            lines.append(f"    {t}: 로컬 27B 채점관과 Claude 일치 {100*agree:.1f}% (n={len(pr)})")
print("\n".join(lines))
json.dump({"summary": lines, "meta": meta}, open(OUT, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
