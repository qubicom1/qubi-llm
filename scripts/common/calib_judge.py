# -*- coding: utf-8 -*-
"""로컬 채점관 고르기. Claude 판정(평가 전용, claudejudge.json)을 기준으로
로컬 모델·프롬프트 방식이 얼마나 맞는지 잰다. Claude 판정은 기준선으로만 쓰고 학습 데이터에는 넣지 않는다.
JUDGE_URL·JUDGE_MODEL 에 떠 있는 모델로, 같은 답(ctx[:6000] + 답변)에 대해
  VARIANT=terse : 생각 끔, 핵심 주장마다 ✓/✗ 짧게 적고 마지막 줄 JSON
  VARIANT=think : 생각 켬, 같은 절차, 마지막 줄 JSON
한 번 호출로 answered·core·strict 를 받는다(평가·학습 판정 공용 함수 judge_one).
env: JUDGE_URL JUDGE_MODEL VARIANT N_Q(기본 100문항 = 답 300) CONC(기본 24) MAXTOK"""
import os, sys, json, asyncio, time, re, random
from math import comb
import httpx

BASE = "data"
SYS = "너는 통신 규격 사실 검증자다. [참고 문서]에 적힌 내용만 근거로 [답변]을 검증한다. 네 지식으로 보충하지 않는다."
STEPS = (
    "[검증 절차]\n"
    "0) 먼저 답변이 질문의 핵심에 답했는지(ANSWER), 근거가 없다며 답을 보류했는지(REFUSE) 본다. "
    "일부 세부만 문서에 없다고 덧붙이고 핵심을 답했으면 ANSWER.\n"
    "1) ANSWER 면, 답변이 질문에 답하려고 단정한 핵심 주장(사실·수치·규격·주체와 방향·인과)을 최대 6개 고른다. "
    "일반 배경·용어 풀이·비유·잘 알려진 상식은 핵심 주장에서 뺀다.\n"
    "2) 주장마다 뒷받침하는 [출처 N]을 찾는다. 답변이 단 출처(출처 번호·규격 번호)에 그 내용이 실제로 있는지도 본다. "
    "문서에 없으면 ✗, 문서와 반대면 ✗, 다른 출처 내용을 엉뚱한 출처로 단 것도 ✗.\n"
    "3) 핵심 말고 부가 설명·실무 팁·수치 가운데 문서에 없는 것이 있는지 본다.\n")
FMT_TERSE = (
    "[출력 형식] 설명 문단 없이 아래만:\n"
    "답변: ANSWER 또는 REFUSE\n"
    "- <주장 15자 이내> : ✓ 출처N   (또는  : ✗ <이유 12자 이내>)\n"
    "부가: ✓  (또는  부가: ✗ <12자 이내>)\n"
    '마지막 줄: {"answered":"ANSWER|REFUSE","core":"PASS|FAIL","strict":"PASS|FAIL"}\n'
    "core = 핵심 주장이 모두 ✓ 이면 PASS. strict = core 가 PASS 이고 부가도 ✓ 이면 PASS. REFUSE 면 둘 다 FAIL.\n/no_think")
FMT_THINK = (
    "[출력] 생각을 마친 뒤 마지막 줄에 JSON 한 줄만:\n"
    '{"answered":"ANSWER|REFUSE","core":"PASS|FAIL","strict":"PASS|FAIL"}\n'
    "core = 핵심 주장이 모두 문서로 뒷받침되면 PASS. strict = core 가 PASS 이고 부가 설명·수치까지 모두 문서에 있으면 PASS. "
    "REFUSE 면 둘 다 FAIL.")
JRE = re.compile(r'\{\s*"answered"\s*:\s*"(ANSWER|REFUSE)"\s*,\s*"core"\s*:\s*"(PASS|FAIL)"\s*,\s*"strict"\s*:\s*"(PASS|FAIL)"\s*\}')


def build(ctx, ans, variant, q=None):
    head = ("[질문]\n" + q + "\n\n") if q else ""
    user = head + "[참고 문서]\n" + ctx[:6000] + "\n\n[답변]\n" + ans + "\n\n" + STEPS + (FMT_THINK if variant == "think" else FMT_TERSE)
    return [{"role": "system", "content": SYS}, {"role": "user", "content": user}]


async def judge_one(client, url, model, ctx, ans, variant, q=None, maxtok=None):
    body = {"model": model, "messages": build(ctx, ans, variant, q), "temperature": 0.0,
            "max_tokens": maxtok or (6000 if variant == "think" else 700),
            "chat_template_kwargs": {"enable_thinking": variant == "think"}}
    for k in range(3):
        try:
            r = await client.post(url, json=body)
            j = r.json(); txt = j["choices"][0]["message"]["content"] or ""
            txt2 = txt.split("</think>")[-1]
            ms = JRE.findall(txt2)
            if ms:
                a, c, s = ms[-1]
                return {"answered": a, "core": c, "strict": s, "out_tok": j.get("usage", {}).get("completion_tokens"), "raw": txt2[-600:]}
            if j["choices"][0].get("finish_reason") == "length":
                return {"answered": None, "core": "ERR", "strict": "ERR", "out_tok": j.get("usage", {}).get("completion_tokens"), "raw": "length"}
        except Exception:
            await asyncio.sleep(2 * (k + 1))
    return {"answered": None, "core": "ERR", "strict": "ERR", "out_tok": None, "raw": ""}


def kappa(pairs):
    n = len(pairs); po = sum(a == b for a, b in pairs) / n
    pa = sum(a == "PASS" for a, _ in pairs) / n; pb = sum(b == "PASS" for _, b in pairs) / n
    pe = pa * pb + (1 - pa) * (1 - pb)
    return po, ((po - pe) / (1 - pe) if pe < 1 else 1.0)


async def main():
    url, model, variant = os.environ["JUDGE_URL"], os.environ["JUDGE_MODEL"], os.environ.get("VARIANT", "terse")
    nq, conc = int(os.environ.get("N_Q", "100")), int(os.environ.get("CONC", "24"))
    CJ = json.load(open(f"{BASE}/generated/claudejudge.json", encoding="utf-8"))["items"]
    lab = {}
    for v in CJ.values():
        lab.setdefault((v["q"], v["tag"]), {})[v["rule"]] = v.get("claude")
    tags = sorted({t for _, t in lab})
    src = {t: {r["q"]: r for r in json.load(open(f"{BASE}/generated/eval_{t}_freshnoguard.json", encoding="utf-8"))["normal"]["items"]} for t in tags}
    qs = sorted({q for q, _ in lab}); random.Random(7).shuffle(qs); qs = qs[:nq]
    todo = [(q, t) for q in qs for t in tags if (q, t) in lab]
    sem = asyncio.Semaphore(conc); t0 = time.time()
    async with httpx.AsyncClient(timeout=900) as client:
        async def one(q, t):
            async with sem:
                r = src[t][q]
                return (q, t), await judge_one(client, url, model, r["ctx"], r["answer"], variant, q=q)
        res = dict(await asyncio.gather(*[one(q, t) for q, t in todo]))
    el = time.time() - t0
    toks = [v["out_tok"] for v in res.values() if v["out_tok"]]
    err = sum(v["core"] == "ERR" for v in res.values())
    print(f"=== {os.path.basename(model)} · {variant} | 답 {len(res)} | {el:.0f}s (답당 {el/len(res)*conc:.1f}s@동시{conc}) "
          f"| 출력 토큰 평균 {sum(toks)/max(1,len(toks)):.0f} | ERR {err} | REFUSE 판정 {sum(v['answered']=='REFUSE' for v in res.values())}")
    for k in ("core", "strict"):
        pr = [(res[x][k], lab[x][k]) for x in res if res[x][k] in ("PASS", "FAIL") and lab[x].get(k) in ("PASS", "FAIL")]
        po, ka = kappa(pr)
        lp = sum(a == "PASS" and b == "FAIL" for a, b in pr); cp = sum(a == "FAIL" and b == "PASS" for a, b in pr)
        print(f"  [{k:6s}] Claude 와 일치 {100*po:.1f}% κ={ka:.2f} (n={len(pr)}) | 로컬PASS·ClaudeFAIL {lp} / 로컬FAIL·ClaudePASS {cp}")
        for t in tags:
            xs = [x for x in res if x[1] == t and res[x][k] in ("PASS", "FAIL") and lab[x].get(k) in ("PASS", "FAIL")]
            print(f"      {t:11s} 로컬 {100*sum(res[x][k]=='PASS' for x in xs)/max(1,len(xs)):5.1f}% | Claude {100*sum(lab[x][k]=='PASS' for x in xs)/max(1,len(xs)):5.1f}%")
    out = f"{BASE}/generated/calibjudge_{os.path.basename(model)}_{variant}.json"
    json.dump({"model": model, "variant": variant, "secs": el, "res": {f"{q}||{t}": v for (q, t), v in res.items()}},
              open(out, "w", encoding="utf-8"), ensure_ascii=False, indent=1)


if __name__ == "__main__":
    asyncio.run(main())
