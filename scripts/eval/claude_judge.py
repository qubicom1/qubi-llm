# -*- coding: utf-8 -*-
"""Claude 독립 채점관 시험. 평가 채점만 — 학습 데이터에는 쓰지 않는다.
/25 새 세션 '가드X'(freshnoguard) 결과에서 세 모델이 모두 답한 normal 문항 N개를 고르고,
baseline_measure 의 같은 두 규칙(strict·core)·같은 입력(ctx[:6000] + 답변)으로 Claude 에게 PASS/FAIL 을 받는다.
Qwen 채점(보정값: 키워드 거절이었다가 ANSWER 로 바뀐 답은 strict2/core2)과 일치도·모델 순위를 비교한다.
MODE=submit : 배치 제출 → data/generated/claudejudge_req.json
MODE=collect: 배치 끝났으면 결과 받아 비교 → data/generated/claudejudge.json + 표 출력
env: ANTHROPIC_API_KEY, MODE, N(기본 300), MODEL(기본 claude-opus-5-5), EFFORT(기본 medium)"""
import os, sys, json, random, re
from math import comb
sys.path.insert(0, "scripts/common")
os.environ.setdefault("VAL_URL", "none"); os.environ.setdefault("VAL_MODEL", "none")
import baseline_measure as bm
import anthropic

MODE = os.environ.get("MODE", "submit")
N = int(os.environ.get("N", "300"))
CMODEL = os.environ.get("MODEL", "claude-opus-5-5")
EFFORT = os.environ.get("EFFORT", "medium")
TAGS = ["base9b", "stu8b_bf16", "stu9b_dpo"]
SRC = bm.BASE + "/generated/eval_{}_freshnoguard.json"
REQ = bm.BASE + "/generated/claudejudge_req.json"
OUT = bm.BASE + "/generated/claudejudge.json"
SYS = "너는 엄격한 사실 검증자다. [참고 문서]만 근거로 [답변]을 판정한다."
SCHEMA = {"type": "object", "additionalProperties": False, "required": ["verdict", "reason"],
          "properties": {"verdict": {"type": "string", "enum": ["PASS", "FAIL"]},
                         "reason": {"type": "string", "description": "판정 근거 한두 문장(한국어)"}}}


def qwen_verdict(r, k):
    """보정 기준 Qwen 판정: 원래 답(거절 아님)이면 strict/core, 키워드 거절→ANSWER 면 strict2/core2."""
    if not r["refused"]:
        return r.get(k)
    if r.get("ref_llm") == "ANSWER":
        return r.get(k + "2")
    return None


def pick():
    D = {t: {r["q"]: r for r in json.load(open(SRC.format(t), encoding="utf-8"))["normal"]["items"]} for t in TAGS}
    qs = [q for q in D[TAGS[0]] if all(q in D[t] and D[t][q].get("ctx_len", 0) >= 30
          and qwen_verdict(D[t][q], "strict") in ("PASS", "FAIL") and qwen_verdict(D[t][q], "core") in ("PASS", "FAIL")
          for t in TAGS)]
    random.Random(42).shuffle(qs)
    return D, sorted(qs[:N]), len(qs)


def mk_params(ctx, ans, rule):
    return {"model": CMODEL, "max_tokens": 4000, "system": SYS,
            "output_config": {"effort": EFFORT, "format": {"type": "json_schema", "schema": SCHEMA}},
            "messages": [{"role": "user", "content": [
                {"type": "text", "text": "[참고 문서]\n" + ctx[:6000], "cache_control": {"type": "ephemeral"}},
                {"type": "text", "text": "[답변]\n" + ans + "\n\n[판정 규칙]\n" + rule}]}]}


def mc(b, c):
    n = b + c
    return 1.0 if n == 0 else min(1.0, 2 * sum(comb(n, i) for i in range(min(b, c) + 1)) / 2 ** n)


def kappa(pairs):
    n = len(pairs); po = sum(a == b for a, b in pairs) / n
    pa = sum(a == "PASS" for a, _ in pairs) / n; pb = sum(b == "PASS" for _, b in pairs) / n
    pe = pa * pb + (1 - pa) * (1 - pb)
    return po, (po - pe) / (1 - pe) if pe < 1 else 1.0


client = anthropic.Anthropic()
if MODE == "submit":
    D, qs, avail = pick()
    reqs, meta = [], {}
    for qi, q in enumerate(qs):
        for t in TAGS:
            r = D[t][q]
            for k, rule in bm._JUDGE_RULES.items():
                cid = f"q{qi}-{t}-{k}"
                meta[cid] = {"q": q, "tag": t, "rule": k, "qwen": qwen_verdict(r, k)}
                reqs.append({"custom_id": cid, "params": mk_params(r["ctx"], r["answer"], rule)})
    b = client.messages.batches.create(requests=reqs)
    json.dump({"batch_id": b.id, "model": CMODEL, "effort": EFFORT, "n_q": len(qs), "avail": avail, "meta": meta},
              open(REQ, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print(f"제출: batch {b.id} | 문항 {len(qs)}(후보 {avail}) × 모델 {len(TAGS)} × 규칙 2 = 요청 {len(reqs)} | {CMODEL} effort={EFFORT}")
    sys.exit(0)

R = json.load(open(REQ, encoding="utf-8"))
b = client.messages.batches.retrieve(R["batch_id"])
print(f"배치 {b.id} 상태 {b.processing_status} | {b.request_counts}")
if b.processing_status != "ended":
    sys.exit(0)
meta = R["meta"]; got = {}; use = {"in": 0, "out": 0, "cache_r": 0, "cache_w": 0}; bad = {}
for res in client.messages.batches.results(b.id):
    cid = res.custom_id
    if res.result.type != "succeeded":
        bad[cid] = res.result.type; continue
    m = res.result.message
    u = m.usage; use["in"] += u.input_tokens; use["out"] += u.output_tokens
    use["cache_r"] += u.cache_read_input_tokens or 0; use["cache_w"] += u.cache_creation_input_tokens or 0
    if m.stop_reason == "refusal":
        bad[cid] = "refusal"; continue
    txt = "".join(c.text for c in m.content if c.type == "text")
    try:
        v = json.loads(txt)
        got[cid] = {"verdict": v["verdict"], "reason": v.get("reason", "")}
    except Exception:
        mm = re.search(r"PASS|FAIL", txt); got[cid] = {"verdict": mm.group(0) if mm else None, "reason": txt[:200]}
for cid, g in got.items():
    meta[cid]["claude"] = g["verdict"]; meta[cid]["claude_reason"] = g["reason"]
# 비용(배치 50 %): Opus 5.5 $4/$20 per MTok, 캐시 쓰기 1.25배·읽기 0.1배(입력 기준)
cost = 0.5 * (use["in"] * 4 + use["cache_w"] * 5 + use["cache_r"] * 0.4 + use["out"] * 20) / 1e6
lines = [f"Claude 채점관 시험 {R['model']} effort={R['effort']} | 문항 {R['n_q']} × 3모델 × 2규칙 | 성공 {len(got)} 실패 {len(bad)} "
         f"| 토큰 입력 {use['in']:,} 캐시쓰기 {use['cache_w']:,} 캐시읽기 {use['cache_r']:,} 출력 {use['out']:,} | 비용 약 ${cost:.2f}"]
for k in ("strict", "core"):
    pr = [(v["qwen"], v["claude"]) for v in meta.values() if v["rule"] == k and v.get("claude") in ("PASS", "FAIL")]
    po, ka = kappa(pr)
    qp_cf = sum(a == "PASS" and b == "FAIL" for a, b in pr); qf_cp = sum(a == "FAIL" and b == "PASS" for a, b in pr)
    lines.append(f"[{k}] 일치 {100*po:.1f}% κ={ka:.2f} (n={len(pr)}) | Qwen PASS·Claude FAIL {qp_cf} / Qwen FAIL·Claude PASS {qf_cp}")
    for t in TAGS:
        xs = [v for v in meta.values() if v["rule"] == k and v["tag"] == t and v.get("claude") in ("PASS", "FAIL")]
        lines.append(f"   {t:11s} Qwen {100*sum(v['qwen']=='PASS' for v in xs)/len(xs):5.1f}% | Claude {100*sum(v['claude']=='PASS' for v in xs)/len(xs):5.1f}%  (n={len(xs)})")
    by = {}
    for v in meta.values():
        if v["rule"] == k and v.get("claude") in ("PASS", "FAIL"):
            by.setdefault(v["q"], {})[v["tag"]] = v
    for a, c in (("base9b", "stu8b_bf16"), ("base9b", "stu9b_dpo"), ("stu9b_dpo", "stu8b_bf16")):
        for judge in ("qwen", "claude"):
            qq = [x for x in by.values() if a in x and c in x]
            x1 = sum(x[a][judge] == "PASS" and x[c][judge] != "PASS" for x in qq)
            y1 = sum(x[c][judge] == "PASS" and x[a][judge] != "PASS" for x in qq)
            lines.append(f"   {a} : {c} [{judge:6s}] {x1}:{y1} p={mc(x1, y1):.3f}")
print("\n".join(lines))
json.dump({"batch_id": b.id, "usage": use, "cost_usd_est": round(cost, 2), "failed": bad, "summary": lines, "items": meta},
          open(OUT, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
print("저장", OUT)
