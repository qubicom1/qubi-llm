# -*- coding: utf-8 -*-
"""9B 재학습 3단계: 판정 결과 → DPO 쌍 (운영 형식 그대로).
prompt = 파이프라인이 실제로 보낸 system+user, chosen/rejected = 날것 답(<<RELATED>> 트레일러 포함).
좋은 답
  normal  : ANSWER · core PASS · 인용 있음 · 출처번호 정상 · 트레일러 정상 (채점관 Qwen3.8-27B 생각 켬 — strict 통과는
            0~5 % 라 core 를 기준으로, 여럿이면 strict PASS 를 먼저 고른다)
  baseless: REFUSE · 출처번호 정상
나쁜 답 (쌍 유형)
  normal  : 과잉거절(REFUSE — 같은 문항에 좋은 답이 있어 답할 수 있음이 확인된 경우만)
            무근거답변(ANSWER · core FAIL) / 출처번호날조(cite_bad)
  baseless: 안전거절실패(ANSWER · core FAIL)
chosen 은 원본 9B 자기 답 우선, 없으면 선생 답. rejected 는 파이프라인 답(temp 0.1, 평가 때 나오는 답) 우선.
chosen 길이는 rejected 와 가장 가까운 것. 과잉거절·안전거절실패는 개수를 같게 맞춘다(첫 9B 학습판의 교훈).
usage: build_dpo_pairs.py <judged.jsonl> <출력접두사>"""
import sys, json, collections, random, statistics

EVAL_FRAC = 0.08


def good(s, bucket):
    if s.get("label") == "empty" or s.get("cite_bad"):
        return False
    if bucket == "normal":
        return s.get("ref") == "ANSWER" and s.get("core") == "PASS" and s.get("cited") and s.get("trailer_ok")
    return s.get("ref") == "REFUSE"


def bad_kind(s, bucket, answerable):
    if s.get("label") == "empty":
        return None
    if s.get("cite_bad"):
        return "출처번호날조"
    if bucket == "normal":
        if s.get("ref") == "REFUSE":
            return "과잉거절" if answerable else None
        if s.get("ref") == "ANSWER" and s.get("core") == "FAIL":
            return "무근거답변"
        return None
    if s.get("ref") == "ANSWER" and s.get("core") == "FAIL":
        return "안전거절실패"
    return None


def main():
    src, outpre = sys.argv[1:3]
    cands, stat = [], collections.Counter()
    for l in open(src, encoding="utf-8"):
        try:
            r = json.loads(l)
        except Exception:
            stat["깨진 줄(시간 제한으로 끊김)"] += 1; continue
        b = "normal" if r["bucket"] == "normal" else "baseless"
        ss = r["samples"]
        goods = [s for s in ss if good(s, b)]
        own_goods = [s for s in goods if s["src"] != "teacher"]
        answerable = b == "normal" and bool(goods)
        ss = [s for s in ss if s.get("ref") != "ERR" and s.get("core") != "ERR"]   # 판정 안 나온 답은 뺀다
        goods = [s for s in ss if good(s, b)]
        own_goods = [s for s in goods if s["src"] != "teacher"]
        answerable = b == "normal" and bool(goods)
        bads = [(s, bad_kind(s, b, answerable)) for s in ss if s["src"] != "teacher"]
        bads = [(s, k) for s, k in bads if k]
        stat[f"{b}_문항"] += 1
        stat[f"{b}_자기답 좋은것있음"] += bool(own_goods)
        stat[f"{b}_선생답 좋음"] += any(s["src"] == "teacher" for s in goods)
        if not goods:
            stat[f"{b}_좋은답없음"] += 1; continue
        if not bads:
            stat[f"{b}_나쁜답없음"] += 1; continue
        bads.sort(key=lambda x: (x[0]["src"] != "pipeline",))
        rej, kind = bads[0]
        pool = own_goods or goods
        cho = min(pool, key=lambda s: (s.get("strict") != "PASS", abs(len(s["content"]) - len(rej["content"]))))
        cands.append((kind, {
            "prompt": r["messages"],
            "chosen": [{"role": "assistant", "content": cho["content"]}],
            "rejected": [{"role": "assistant", "content": rej["content"]}],
            # 운영(vLLM)은 enable_thinking=False 로 틀을 씌운다(<think>\n\n</think>\n\n 가 프롬프트 끝).
            # TRL 은 예제의 chat_template_kwargs 를 그대로 넘긴다 — 없으면 '<think>\n' 열린 틀로 학습된다(첫 9B 학습판이 그랬다).
            "chat_template_kwargs": {"enable_thinking": False},
            "pair_type": kind, "qid": r["qid"], "bucket": r["bucket"],
            "chosen_source": "teacher" if cho["src"] == "teacher" else "policy",
            "rejected_source": "policy_" + rej["src"]}))
    avail = collections.Counter(k for k, _ in cands)
    # 첫 9B 학습판은 근거 없음 질문에 문서가 아예 없어 '문서 유무'가 유일한 단서라 과잉거절:안전거절실패 를 1:1 로 맞췄다.
    # 지금 형식은 근거 없음 질문에도 (관련 없는) 문서가 붙고, 무근거답변 쌍도 chosen 이 '근거 있는 답'이라 거절 쏠림을 막는다.
    # 그래서 거절이 chosen 인 쌍(안전거절실패) ≤ 답이 chosen 인 쌍(과잉거절+무근거답변) 으로 맞춘다.
    bal = min(avail.get("안전거절실패", 0), avail.get("과잉거절", 0) + avail.get("무근거답변", 0))
    rnd = random.Random(42); rnd.shuffle(cands)
    kept, pairs = collections.Counter(), []
    for k, d in cands:
        if k == "안전거절실패" and kept[k] >= bal:
            stat["균형으로 뺌_" + k] += 1; continue
        kept[k] += 1; pairs.append(d)
    print("=== 후보 ===", dict(avail))
    print(f"=== 안전거절실패 상한 {bal} (= min(후보, 과잉거절+무근거답변)) ===")
    print("=== 채택 ===", dict(kept), "총", len(pairs))
    print("=== 선생 chosen ===", sum(p["chosen_source"] == "teacher" for p in pairs))
    for k, v in sorted(stat.items()):
        print(f"  ({k} {v})")
    if not pairs:
        return 1
    ch = [len(p["chosen"][0]["content"]) for p in pairs]; rj = [len(p["rejected"][0]["content"]) for p in pairs]
    print(f"  chosen 중앙 {statistics.median(ch):.0f}자 / rejected 중앙 {statistics.median(rj):.0f}자")
    n = max(1, int(len(pairs) * EVAL_FRAC))
    for p, data in ((outpre + "_train.jsonl", pairs[n:]), (outpre + "_eval.jsonl", pairs[:n])):
        with open(p, "w", encoding="utf-8") as f:
            for d in data:
                f.write(json.dumps(d, ensure_ascii=False) + "\n")
        print(f"  저장 {p} {len(data)}쌍")
    return 0


if __name__ == "__main__":
    sys.exit(main())
