# -*- coding: utf-8 -*-
"""한 질문에 여러 답을 샘플링한다 (temperature 사용).
vLLM 의 n 파라미터를 쓰면 프롬프트를 한 번만 처리하므로 개별 요청보다 훨씬 싸다.
usage: selfplay_sample.py <port> <model> <출력파일> [n] [temperature]"""
import json, sys, asyncio, httpx, time, os

PORT, MODEL, OUT = sys.argv[1], sys.argv[2], sys.argv[3]
N    = int(sys.argv[4]) if len(sys.argv) > 4 else 4
TEMP = float(sys.argv[5]) if len(sys.argv) > 5 else 0.8
BASE = os.environ.get("V10_BASE", "data/dpo_v10")
CONC = int(os.environ.get("V10_CONC", "24"))
URL = "http://localhost:%s/v1/chat/completions" % PORT

SYS = ("당신은 통신 전문가입니다. [참고 문서]가 주어지면 그 내용을 근거로 답하고,\n"
       "주어지지 않으면 보유 지식으로 답하세요. 사실에 기반해 정확한 한국어로 작성하세요.\n"
       "[참고 문서]가 주어진 경우, 답변의 각 핵심 사실·수치·규격 뒤에\n"
       "반드시 [출처 N] 라벨로 근거 출처를 명시하세요.\n/no_think")

async def one(c, sem, d):
    async with sem:
        user = ("다음 참고 문서를 근거로 질문에 답하세요.\n\n[참고 문서]\n%s\n\n[질문]\n%s"
                % (d["ctx"], d["question"])) if d["has_ctx"] else d["question"]
        body = {"model": MODEL, "temperature": TEMP, "top_p": 0.95, "n": N,
                "max_tokens": 1000, "chat_template_kwargs": {"enable_thinking": False},
                "messages": [{"role": "system", "content": SYS},
                             {"role": "user", "content": user}]}
        for a in range(3):
            try:
                r = await c.post(URL, json=body); r.raise_for_status(); j = r.json()
                return {"qid": d["qid"], "system": SYS,
                        "samples": [ch["message"]["content"].strip() for ch in j["choices"]]}
            except Exception as e:
                if a == 2: return {"qid": d["qid"], "system": SYS, "samples": [], "err": str(e)[:60]}
                await asyncio.sleep(3)

async def main():
    rows = [json.loads(l) for l in open(BASE + "/contexts.jsonl", encoding="utf-8") if l.strip()]
    print("[sample] %s문항 × %d샘플 / temp %.1f / 동시 %d" % (format(len(rows), ","), N, TEMP, CONC), flush=True)
    sem = asyncio.Semaphore(CONC); t0 = time.time()
    async with httpx.AsyncClient(timeout=600) as c:
        res = await asyncio.gather(*[one(c, sem, d) for d in rows])
    res.sort(key=lambda x: x["qid"])
    with open(OUT, "w", encoding="utf-8") as f:
        for d in res: f.write(json.dumps(d, ensure_ascii=False) + "\n")
    err = sum(1 for d in res if not d["samples"])
    print("[sample] 저장 %s / %.0f초 / 실패 %d" % (OUT, time.time()-t0, err), flush=True)

asyncio.run(main())
