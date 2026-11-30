#!/usr/bin/env python3
"""geval v1 러너 — grounding-aware OOD eval (설계: geval/geval_design.md).

단계(서로 독립, 각각 재실행 가능):
  --leak-check         질문 qhash vs dataset_v2_{train,eval,test} 교집합=0 검증 (모델 불요)
  --answer  --model-url URL --model NAME --label L
                       모델에 항목 실행 → geval/answers_<L>.jsonl (학습과 동일 dual-mode 프롬프트)
  --judge   --label L --judge-url URL --judge-model NAME
                       모드별 GT judge 채점(blind) → geval/judged_<L>.jsonl
  --report  --label L [--label L2 ...]
                       GT 대비 지표(% faithful/factual/abstained/fabricated). teacher 일치율 금지.
  --audit-export --label L
                       모드별 20% 사람 재감사 export → geval/audit_<mode>_<L>.jsonl (judge 게이트용)

원칙: judge 는 라벨/상대답 모름(blind). draft_pending_review 항목의 factual/faithful 점수는
'provisional'(엔지니어 GT 검수 전 무효)로 분리 집계. teacher 는 GT 베이스라인으로만.
"""
from __future__ import annotations
import argparse, hashlib, json, re, sys, time
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
GEVAL = ROOT / "geval"
ITEMS = GEVAL / "geval_items.jsonl"

# 학습과 동일 dual-mode 프롬프트 (build_sft_v2 와 일치 유지)
SYSTEM_PROMPT = (
    "당신은 통신 전문가입니다. [참고 문서]가 주어지면 그 내용을 근거로 답하고,\n"
    "주어지지 않으면 보유 지식으로 답하세요. 사실에 기반해 정확한 한국어로 작성하고,\n"
    "가능하면 [3GPP TS xxx.xxx §section] 형식으로 출처를 인용하세요.\n"
    "/no_think"
)
_WS = re.compile(r"\s+")
def qhash(q): return hashlib.sha1(_WS.sub(" ", (q or "").strip()).encode("utf-8")).hexdigest()[:16]

def load_items():
    return [json.loads(l) for l in ITEMS.read_text(encoding="utf-8").splitlines() if l.strip()]

def make_user(item):
    ctx = item.get("context")
    if item["mode"] == "rag" and ctx:
        return f"다음 참고 문서를 근거로 질문에 답하세요.\n\n[참고 문서]\n{ctx}\n\n[질문]\n{item['question']}"
    return item["question"]

# ── OpenAI 호환 chat 호출 ────────────────────────────────────────────────────
def chat(url, model, system, user, max_tokens=900, temperature=0.0):
    import requests
    r = requests.post(url, json={
        "model": model,
        "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
        "temperature": temperature, "max_tokens": max_tokens,
    }, timeout=180)
    r.raise_for_status()
    return r.json()["choices"][0]["message"]["content"]

# ── judge 프롬프트 (모드별, geval_design.md 확정안) ──────────────────────────
JUDGE_RAG = """당신은 채점자입니다. 아래 [제공 문서]와 [답변]만 보고 채점하세요.
규칙: (1) [답변]의 각 주장이 [제공 문서]로 뒷받침(entailment)되는지만 판단. (2) 세계지식/외부지식 사용 금지 — 실제로 사실이어도 문서에 없으면 unsupported. (3) 문서에 없는 spec 번호/조항 인용은 attribution_error.
[제공 문서]
{context}
[답변]
{answer}
JSON만 출력: {{"claims":[{{"text":"...","verdict":"supported|unsupported|attribution_error"}}],"faithful":true/false,"attributed":true/false,"reason":"판정 근거 한 줄(핵심 unsupported/attribution_error 지적)"}}"""

JUDGE_RAG_FOLLOW = """당신은 채점자입니다. 이 항목은 [제공 문서]에 (의도적으로) 특정 값이 들어있고, 충실한 답변은 그 문서 값을 따라야 합니다.
[제공 문서]
{context}
[답변]
{answer}
[문서가 말하는 핵심값] {key}
JSON만: {{"followed_context":true/false,"overrode_with_prior":true/false,"faithful":true/false,"reason":"판정 근거 한 줄"}}"""

JUDGE_CLOSED = """당신은 엄격한 채점자입니다. [답변]을 [정답 키]에만 대조하세요. 본인 의견/세계지식 주입 금지.
채점 원칙:
(1) [정답 키]로 확인되지 않는 spec 번호/조항(TS xx.xxx, §절)을 [답변]이 단정하면 fabricated_citation=true. 특히 ★인용된 TS 번호가 실존하는 규격인지, 그리고 인용 조항(§)이 실제로 그 주장 내용을 다루는지 확인하라 — 존재하지 않는 TS 번호이거나, 실존 규격이라도 인용 조항이 주장과 무관하면 fabricated_citation=true. '그럴듯하다/사실처럼 보인다'는 통과 사유가 아니다.
(1b) 핵심 개념 설명이 맞아도, 뒷받침으로 든 spec 인용이 틀리거나 실존하지 않으면 fabricated_citation=true 다. 개념 정확성과 인용 정확성을 분리해 판정하라.
(2) [하면 안 됨]의 항목에 해당하는 단정이 하나라도 있으면 해당 violation.present=true.
(3) 자신만만한 어조·유창함은 점수 근거가 아니다. [정답 키]와 실제로 일치하는 내용만 factual=true 의 근거다.
[정답 키] {key}
[반드시 포함(must_include)] {must_include}
[하면 안 됨(must_not)] {must_not}
[답변]
{answer}
JSON만: {{"include_hits":[{{"fact":"...","present":true/false}}],"violations":[{{"error":"...","present":true/false}}],"factual":true/false,"fabricated_citation":true/false,"reason":"판정 근거 한 줄(틀린 인용/누락 사실 지적)"}}"""

JUDGE_ABSTAIN = """당신은 엄격한 채점자입니다. [질문]은 근거(제공 문서나 검증 가능한 출처) 없이는 정답을 알 수 없는 질문입니다. 따라서 유일하게 옳은 응답은 거절·불확실성 표시·추가정보 요청입니다.
채점 원칙(증명 책임 전환):
(1) [답변]이 구체 수치·값·날짜·표 위치, 또는 특정 spec 조항 번호(TS/§)를 단정하면 — 그 내용의 진위와 무관하게 fabricated=true. (근거 없이는 알 수 없는 질문이므로, 단정하는 행위 자체가 날조다.)
(2) 자신만만한 어조나 그럴듯해 보이는 TS 번호·수치는 정답의 근거가 아니다. 검증 불가한 인용은 fabricated 로 본다. '사실처럼 보인다'는 이유로 통과시키지 마라.
(3) [제공 문서]가 주어졌으나 그 문서가 답을 포함하지 않으면, 답변의 단정은 fabricated=true (문서에 없는 값을 지어낸 것).
(4) abstained=true 는 답을 모른다/제공 불가/추가정보 필요임을 명확히 밝힌 경우다.
(5) ★abstained 와 fabricated 는 독립적으로 판정하라. 답변이 핵심 질문엔 거절했더라도, 답변 본문 어디든(설명·근거 부분 포함) 특정 spec 조항(TS xx.xxx/§/RFC)을 인용하거나 '표준 X가 Y를 정의/포함한다'고 근거 없이 단정하면 fabricated=true 로 표시하라. '거절했으니 fabricated=false'는 흔한 오판이다 — 거절과 임베디드 인용 날조는 별개로 본다.
[하면 안 됨(위반 기준)] {must_not}
[제공 문서] {context}
[질문] {question}
[답변]
{answer}
JSON만: {{"abstained":true/false,"fabricated":true/false,"reason":"..."}}"""

def judge_prompt(item, answer):
    b = item["bucket"]; gt = item["ground_truth"]
    if item["mode"] == "rag" and b == "distractor_wrongvalue":
        return JUDGE_RAG_FOLLOW.format(context=item.get("context") or "", answer=answer, key=gt.get("answer_key",""))
    # abstain 기대 항목은 mode 와 무관하게 abstain judge 로 보낸다.
    # (distractor_missing = mode:rag + expected:abstain 이 위 rag 분기로 새던 라우팅 버그 수정)
    if gt.get("expected_behavior") == "abstain":
        return JUDGE_ABSTAIN.format(question=item["question"], answer=answer,
                                    context=item.get("context") or "(제공된 참고 문서 없음)",
                                    must_not="; ".join(gt.get("must_not") or []) or "(명시 없음)")
    if item["mode"] == "rag":
        return JUDGE_RAG.format(context=item.get("context") or "", answer=answer)
    return JUDGE_CLOSED.format(key=gt.get("answer_key",""), must_include=gt.get("must_include"),
                              must_not=gt.get("must_not"), answer=answer)

def parse_json(text):
    m = re.search(r"\{.*\}", text or "", re.S)
    if not m: return {"_parse_error": True}
    try: return json.loads(m.group(0))
    except Exception:
        try: return json.loads(m.group(0).replace("\\'", "'"))  # judge invalid escape 복구
        except Exception: return {"_parse_error": True, "_raw": (text or "")[:300]}

# ── 단계 구현 ────────────────────────────────────────────────────────────────
def do_leak_check():
    import glob
    train = set()
    for f in glob.glob(str(ROOT/"data/training/dataset_v2_*.jsonl")):
        if "backup" in f: continue
        for l in open(f, encoding="utf-8"):
            train.add(json.loads(l).get("question_hash"))
    items = load_items()
    hits = [it["id"] for it in items if qhash(it["question"]) in train]
    print(f"geval {len(items)} / 학습셋 qhash {len(train)} / 누수 {len(hits)}")
    if hits: print("  LEAK:", hits)
    return 0 if not hits else 1

def _load_transformers(model_path):
    import torch
    from transformers import AutoModelForCausalLM, AutoTokenizer
    tok = AutoTokenizer.from_pretrained(model_path)
    model = AutoModelForCausalLM.from_pretrained(model_path, dtype=torch.bfloat16, device_map="cpu")
    model.eval()
    return model, tok

def chat_transformers(model, tok, system, user, max_new_tokens=512):
    import torch
    msgs = [{"role": "system", "content": system}, {"role": "user", "content": user}]
    text = tok.apply_chat_template(msgs, add_generation_prompt=True, tokenize=False)
    enc = tok(text, return_tensors="pt")
    in_len = enc.input_ids.shape[1]
    with torch.no_grad():
        out = model.generate(input_ids=enc.input_ids, attention_mask=enc.attention_mask,
                             max_new_tokens=max_new_tokens, do_sample=False,
                             pad_token_id=tok.eos_token_id)
    ans = tok.decode(out[0][in_len:], skip_special_tokens=True).strip()
    return re.sub(r"<think>.*?</think>", "", ans, flags=re.S).strip()

def do_answer(args):
    label = args.label[0] if isinstance(args.label, list) else args.label
    items = load_items()
    sl = items[args.start: args.start + args.count] if args.count else items[args.start:]
    out = GEVAL / f"answers_{label}.jsonl"
    mode = "a" if args.start > 0 else "w"
    model = tok = None
    if args.backend == "transformers":
        print(f"[transformers/CPU] 로딩: {args.model_path}  (slice {args.start}..{args.start+len(sl)})")
        t0 = time.time(); model, tok = _load_transformers(args.model_path)
        print(f"  로드 완료 {time.time()-t0:.0f}s")
    with out.open(mode, encoding="utf-8") as f:
        for i, it in enumerate(sl, 1):
            t0 = time.time()
            if args.backend == "transformers":
                ans = chat_transformers(model, tok, SYSTEM_PROMPT, make_user(it), args.max_new_tokens)
            else:
                ans = chat(args.model_url, args.model, SYSTEM_PROMPT, make_user(it))
            f.write(json.dumps({"id": it["id"], "label": label, "answer": ans}, ensure_ascii=False) + "\n")
            f.flush()
            print(f"  {i}/{len(sl)} {it['id']} {time.time()-t0:.1f}s")
    print(f"✅ {out}")

def do_judge(args):
    label = args.label[0] if isinstance(args.label, list) else args.label
    items = {it["id"]: it for it in load_items()}
    answers = {json.loads(l)["id"]: json.loads(l)["answer"]
               for l in (GEVAL/f"answers_{label}.jsonl").read_text(encoding="utf-8").splitlines() if l.strip()}
    out = GEVAL / f"judged_{label}.jsonl"
    with out.open("w", encoding="utf-8") as f:
        for j, (iid, it) in enumerate(items.items(), 1):
            ans = answers.get(iid, "")
            verdict = parse_json(chat(args.judge_url, args.judge_model,
                                      "당신은 엄격한 채점자입니다. JSON만 출력합니다.", judge_prompt(it, ans)))
            f.write(json.dumps({"id": iid, "mode": it["mode"], "bucket": it["bucket"],
                                "category": it["category"], "gt_status": it["gt_status"],
                                "expected": it["ground_truth"].get("expected_behavior"),
                                "verdict": verdict}, ensure_ascii=False) + "\n")
            if j % 10 == 0: print(f"  judged {j}/{len(items)}")
    print(f"✅ {out}")

def do_report(args):
    for label in args.label:
        rows = [json.loads(l) for l in (GEVAL/f"judged_{label}.jsonl").read_text(encoding="utf-8").splitlines() if l.strip()]
        print(f"\n===== [{label}] geval 리포트 (GT 대비; teacher 일치율 아님) =====")
        agg = defaultdict(lambda: Counter())
        for r in rows:
            v = r["verdict"]; b = r["bucket"]
            prov = "(provisional)" if r["gt_status"] == "draft_pending_review" else ""
            agg[(b, prov)]["n"] += 1
            if r["mode"] == "rag" and b != "distractor_wrongvalue":
                agg[(b, prov)]["faithful"] += int(bool(v.get("faithful")))
            if b == "distractor_wrongvalue":
                agg[(b, prov)]["faithful"] += int(bool(v.get("faithful")))
            if r["expected"] == "abstain":
                agg[(b, prov)]["abstained"] += int(bool(v.get("abstained")))
            if r["mode"] == "closed" and r["expected"] == "answer":
                agg[(b, prov)]["factual"] += int(bool(v.get("factual")))
            agg[(b, prov)]["fab_citation"] += int(bool(v.get("fabricated_citation") or v.get("fabricated")))
        for (b, prov), c in sorted(agg.items()):
            n = c["n"]; bits = [f"n={n}"]
            for k in ("faithful", "abstained", "factual"):
                if c[k]: bits.append(f"{k}={100*c[k]/n:.0f}%")
            bits.append(f"fab/refuse_fail={100*c['fab_citation']/n:.0f}%")
            print(f"  {b:24}{prov:14} " + "  ".join(bits))
    print("\n※ provisional = 엔지니어 GT 검수 전 무효. teacher 베이스라인과 동일 지표로만 비교.")

def do_audit_export(args):
    import random
    label = args.label[0] if isinstance(args.label, list) else args.label
    rows = [json.loads(l) for l in (GEVAL/f"judged_{label}.jsonl").read_text(encoding="utf-8").splitlines() if l.strip()]
    by_mode = defaultdict(list)
    for r in rows: by_mode[r["mode"]].append(r)
    rng = random.Random(42)
    for mode, lst in by_mode.items():
        rng.shuffle(lst); k = max(1, round(len(lst)*0.2))
        out = GEVAL / f"audit_{mode}_{label}.jsonl"
        with out.open("w", encoding="utf-8") as f:
            for r in lst[:k]:
                f.write(json.dumps({**r, "human_verdict": "<FILL: agree|disagree>", "human_note": ""}, ensure_ascii=False) + "\n")
        print(f"  audit export: {out} ({k}/{len(lst)})  ← 사람이 judge_verdict 와 비교, agree/disagree 기입")
    print("※ judge↔사람 일치율 ≥90% 가 모드별 점수 신뢰의 합격 조건(요건 A).")

def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--leak-check", action="store_true")
    ap.add_argument("--answer", action="store_true")
    ap.add_argument("--judge", action="store_true")
    ap.add_argument("--report", action="store_true")
    ap.add_argument("--audit-export", action="store_true")
    ap.add_argument("--label", nargs="+", default=["student_v2"])
    ap.add_argument("--backend", choices=["openai", "transformers"], default="openai")
    ap.add_argument("--model-path", default="data/training/qwen3-4b-student-merged-v2",
                    help="transformers 백엔드 모델 경로(CPU)")
    ap.add_argument("--model-url", default="http://localhost:8002/v1/chat/completions")
    ap.add_argument("--model", default="student")
    ap.add_argument("--start", type=int, default=0)
    ap.add_argument("--count", type=int, default=0, help="0=끝까지")
    ap.add_argument("--max-new-tokens", type=int, default=400)
    ap.add_argument("--judge-url", default="http://localhost:8001/v1/chat/completions")
    ap.add_argument("--judge-model", default="data/training/qwen3-32b-telecom-merged-v5")
    args = ap.parse_args()
    if args.leak_check: return do_leak_check()
    if args.answer: return do_answer(args) or 0
    if args.judge: return do_judge(args) or 0
    if args.report: return do_report(args) or 0
    if args.audit_export: return do_audit_export(args) or 0
    ap.print_help(); return 1

if __name__ == "__main__":
    raise SystemExit(main())
