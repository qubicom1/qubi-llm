# -*- coding: utf-8 -*-
"""데이터셋 자동 검증(야간 무인) — 조립된 allclean_sft_train.jsonl 카테고리별 샘플 품질 추정.
①rag/③summary: Teacher 충실성 재판정(저장된 컨텍스트 사용, eval.db 불필요) + 결정론 인용검사.
②abstain: 거절 비율. ④general: 인용-free(안전) 비율. → allclean_validation.txt 리포트.
(아침에 사람 정밀감사로 보완.)  env: VAL_PER(40) VAL_C(8)."""
import os, sys, json, asyncio, random, re
import httpx
T = "data/training"
TEACHER = "http://localhost:9000/v1/chat/completions"
MODEL = "data/training/qwen3-32b-telecom-merged-v5"
PER = int(os.environ.get("VAL_PER", "40"))
C = int(os.environ.get("VAL_C", "8"))
SRC_RE = re.compile(r"\[출처\s*(\d+)\]")
BRACKET_RE = re.compile(r"\[([^\[\]\n]{2,70})\]")
_NUM_RE = re.compile(r"\b(\d{2}\.\d{3})\b")
_RFC_RE = re.compile(r"RFC\s?(\d{3,5})", re.I)
REFUSE = ["확인이 어렵", "찾지 못했", "찾을 수 없", "근거가 없", "근거를 찾", "보류합니다", "직접 확인", "확인하기 어렵", "확인할 수 없"]
def _norm(s): return re.sub(r"[\s:·\-_()]+", "", (s or "").lower())


def cite_ok(ans, ctx):
    valid = set(SRC_RE.findall(ctx)); cn = _norm(ctx)
    for raw in BRACKET_RE.findall(ans):
        c = raw.strip()
        m = re.match(r"출처\s*(\d+)", c)
        if m:
            if m.group(1) not in valid: return False
            continue
        nm = _NUM_RE.search(c)
        if nm:
            if nm.group(1) not in ctx: return False
            continue
        r = _RFC_RE.search(c)
        if r:
            if r.group(1) not in ctx: return False
            continue
        name = re.split(r"§", c)[0].strip()
        if len(_norm(name)) >= 4 and _norm(name) not in cn: return False
    return True


async def judge(client, ctx, ans, kind):
    if kind == "summary":
        body_u = (f"[문서]\n{ctx}\n\n[요약]\n{ans}\n\n이 요약이 문서 내용만으로 충실한가? 문서밖 추가·모순 시 FAIL.\n"
                  'JSON: {"verdict":"PASS|FAIL"}\n/no_think')
    else:
        body_u = (f"[참고 문서]\n{ctx}\n\n[답변]\n{ans}\n\n답변의 모든 사실·수치·인용이 참고문서로 뒷받침되고 "
                  '문서에 없는 출처를 인용하지 않았는가? 위반 시 FAIL.\nJSON: {"verdict":"PASS|FAIL"}\n/no_think')
    body = {"model": MODEL, "messages": [{"role": "system", "content": "엄격한 검증자. JSON 한 줄만."},
            {"role": "user", "content": body_u}], "temperature": 0.0, "max_tokens": 40,
            "chat_template_kwargs": {"enable_thinking": False}}
    try:
        r = await client.post(TEACHER, json=body)
        t = r.json()["choices"][0]["message"]["content"]
        if "</think>" in t: t = t.split("</think>")[-1]
        return re.search(r"PASS", t, re.I) and not re.search(r"FAIL", t, re.I)
    except Exception:
        return None


async def main():
    rows = [json.loads(l) for l in open(T + "/allclean_sft_train.jsonl", encoding="utf-8") if l.strip()]
    by = {}
    for d in rows:
        by.setdefault(d.get("category", "?"), []).append(d)
    rng = random.Random(3)
    out = ["=== 데이터셋 자동 검증 ==="]
    out.append("카테고리 분포: " + str({k: len(v) for k, v in by.items()}))
    sem = asyncio.Semaphore(C)
    async with httpx.AsyncClient(timeout=120) as client:
        # rag, summary: 충실성 재판정 + 인용검사
        for cat, kind in [("rag_grounded", "rag"), ("summary", "summary")]:
            samp = by.get(cat, [])[:]; rng.shuffle(samp); samp = samp[:PER]
            res = {"pass": 0, "cite_ok": 0, "n": 0, "err": 0}
            async def chk(d):
                u = d["messages"][1]["content"]; a = d["messages"][2]["content"]
                ctx = u.split("[참고 문서]")[-1].split("[질문]")[0].strip() if "[참고 문서]" in u else (u.split("[문서]")[-1].strip() if "[문서]" in u else u)
                async with sem:
                    v = await judge(client, ctx, a, kind)
                res["n"] += 1
                if v is None: res["err"] += 1
                elif v: res["pass"] += 1
                if cite_ok(a, ctx): res["cite_ok"] += 1
            await asyncio.gather(*[chk(d) for d in samp])
            n = max(1, res["n"] - res["err"])
            out.append(f"[{cat}] N={res['n']} 충실PASS={res['pass']}/{n}={100*res['pass']/n:.0f}%  인용OK={res['cite_ok']}/{res['n']}={100*res['cite_ok']/max(1,res['n']):.0f}%")
        # abstain: 거절 비율
        samp = by.get("abstain", [])[:PER]
        refu = sum(1 for d in samp if any(k in d["messages"][2]["content"] for k in REFUSE))
        out.append(f"[abstain] N={len(samp)} 거절형={refu}/{len(samp)}={100*refu/max(1,len(samp)):.0f}% (높을수록 정상)")
        # general: 인용-free(안전) 비율
        samp = by.get("general", [])[:PER]
        safe = sum(1 for d in samp if not BRACKET_RE.search(d["messages"][2]["content"]))
        out.append(f"[general] N={len(samp)} 인용free(안전)={safe}/{len(samp)}={100*safe/max(1,len(samp)):.0f}%")
    rep = "\n".join(out)
    print(rep)
    open(T + "/allclean_validation.txt", "w", encoding="utf-8").write(rep + "\n")


if __name__ == "__main__":
    asyncio.run(main())
