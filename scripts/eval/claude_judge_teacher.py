# -*- coding: utf-8 -*-
"""Claude 교차 채점 3 (평가 전용 — 학습 데이터 선별·정답에는 쓰지 않음).
질문: 27B 선생 답이 9B 답보다 정말 충실한가? (27B 채점관은 자기 답을 채점했으므로 편향 확인)
대상: data/prodfmt/judged.jsonl 의 근거 있음 문항 중 9B 파이프라인 답·27B 선생 답이 둘 다 ANSWER 인 것 N개 × core 규칙.
MODE=submit | collect.  env: ANTHROPIC_API_KEY, N(기본 150)"""
import os, sys, json, random, re
from math import comb
sys.path.insert(0, "scripts/common")
os.environ.setdefault("VAL_URL", "none"); os.environ.setdefault("VAL_MODEL", "none")
import baseline_measure as bm
import anthropic

MODE = os.environ.get("MODE", "submit"); N = int(os.environ.get("N", "150"))
CMODEL, EFFORT = "claude-opus-5-5", "medium"
SRC = bm.BASE + "/pf_dpo/judged.jsonl"
REQ = bm.BASE + "/generated/claudejudge3_req.json"; OUT = bm.BASE + "/generated/claudejudge3.json"
SYS = "너는 엄격한 사실 검증자다. [참고 문서]만 근거로 [답변]을 판정한다."
SCHEMA = {"type": "object", "additionalProperties": False, "required": ["verdict", "reason"],
          "properties": {"verdict": {"type": "string", "enum": ["PASS", "FAIL"]},
                         "reason": {"type": "string", "description": "판정 근거 한두 문장(한국어)"}}}
RULE = bm._JUDGE_RULES["core"]
TAGS = ("pipeline", "teacher")


def ctx_of(msgs):
    m = re.search(r"참조 문서:\n(.*?)\n\n질문: ", msgs[-1]["content"], re.S)
    return m.group(1) if m else ""


def body_of(a):
    return re.split(r"<<\s*RELATED\s*>>", a or "")[0].strip()


def mc(b, c):
    n = b + c
    return 1.0 if n == 0 else min(1.0, 2 * sum(comb(n, i) for i in range(min(b, c) + 1)) / 2 ** n)


client = anthropic.Anthropic()
if MODE == "submit":
    recs = []
    for line in open(SRC, encoding="utf-8"):
        try:
            r = json.loads(line)
        except Exception:
            continue
        if r.get("bucket") == "baseless_refusal":
            continue
        by = {}
        for s in r["samples"]:
            if s["src"] in TAGS and s["src"] not in by:
                by[s["src"]] = s
        if all(t in by and by[t].get("ref") == "ANSWER" and by[t].get("core") in ("PASS", "FAIL")
               and body_of(by[t].get("content")) for t in TAGS):
            ctx = ctx_of(r["messages"])
            if len(ctx) >= 30:
                recs.append((r["qid"], ctx, by))
    recs.sort(key=lambda x: x[0]); random.Random(42).shuffle(recs); recs = sorted(recs[:N], key=lambda x: x[0])
    reqs, meta = [], {}
    for qid, ctx, by in recs:
        for t in TAGS:
            cid = f"{t}-q{qid}"
            meta[cid] = {"qid": qid, "tag": t, "nj": by[t]["core"]}
            reqs.append({"custom_id": cid, "params": {
                "model": CMODEL, "max_tokens": 4000, "system": SYS,
                "output_config": {"effort": EFFORT, "format": {"type": "json_schema", "schema": SCHEMA}},
                "messages": [{"role": "user", "content": [
                    {"type": "text", "text": "[참고 문서]\n" + ctx[:6000]},
                    {"type": "text", "text": "[답변]\n" + body_of(by[t]["content"]) + "\n\n[판정 규칙]\n" + RULE}]}]}})
    bt = client.messages.batches.create(requests=reqs)
    json.dump({"batch_id": bt.id, "meta": meta}, open(REQ, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print(f"제출 {bt.id} 문항 {len(recs)} 요청 {len(reqs)}"); sys.exit(0)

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
        j = json.loads(txt); meta[res.custom_id]["claude"] = j["verdict"]; meta[res.custom_id]["reason"] = j.get("reason", "")
    except Exception:
        mm = re.search(r"PASS|FAIL", txt); meta[res.custom_id]["claude"] = mm.group(0) if mm else None
lines = [f"Claude 교차 채점 3 (core, 9B 파이프라인 답 vs 27B 선생 답) | 입력 {use[0]:,} 출력 {use[1]:,} 토큰 | 비용 약 ${0.5*(use[0]*4+use[1]*20)/1e6:.2f}"]
by = {}
for v in meta.values():
    if v.get("claude") in ("PASS", "FAIL"):
        by.setdefault(v["qid"], {})[v["tag"]] = v
qq = [q for q, x in by.items() if all(t in x for t in TAGS)]
a, b = TAGS
pa = sum(by[q][a]["claude"] == "PASS" for q in qq); pb = sum(by[q][b]["claude"] == "PASS" for q in qq)
x = sum(by[q][a]["claude"] == "PASS" and by[q][b]["claude"] != "PASS" for q in qq)
y = sum(by[q][b]["claude"] == "PASS" and by[q][a]["claude"] != "PASS" for q in qq)
lines.append(f"n={len(qq)} | Claude core 통과  9B {100*pa/max(1,len(qq)):.1f}% : 27B {100*pb/max(1,len(qq)):.1f}% | 짝 {x}:{y} p={mc(x, y):.3f}")
for t in TAGS:
    pr = [(by[q][t]["nj"], by[q][t]["claude"]) for q in qq]
    nj_pass = sum(u == "PASS" for u, _ in pr); agree = sum(u == w for u, w in pr)
    over = sum(u == "PASS" and w == "FAIL" for u, w in pr); under = sum(u == "FAIL" and w == "PASS" for u, w in pr)
    lines.append(f"  {t:8s}: 27B 채점 PASS {100*nj_pass/len(pr):.1f}% | Claude 와 일치 {100*agree/len(pr):.1f}% | 27B만 PASS {over} · Claude만 PASS {under}")
print("\n".join(lines))
json.dump({"summary": lines, "meta": meta}, open(OUT, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
