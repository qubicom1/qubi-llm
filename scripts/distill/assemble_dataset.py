# -*- coding: utf-8 -*-
"""데이터셋 조립 — ①②③④ SFT 합본 + DPO 4종 구성 + 홀드아웃 누수제거 + dedup + train/eval 분할.
SFT 소스: rag_sft_hard(①) abstain_sft(②) summary_sft(③) general_sft(④).
DPO: answer_grounded(rag_dpo_hard) + refuse(abstain_dpo) + faithful(①답 vs +날조주입) + cite(①답 vs 인용strip).
출력: allclean_sft_{train,eval}.jsonl, allclean_dpo_{train,eval}.jsonl + allclean_manifest.json.
균형 캡: ②≤0.45×①, ③≤0.27×①, ④≤200. 누수=over-refusal 홀드아웃(qhash%5==0) 제외."""
import os, json, re, hashlib, random
from collections import Counter

T = "data/training"
OVER = T + "/auto_improvement/overrefusal_targets.jsonl"
OUT_TAG = os.environ.get("OUT_TAG", "allclean")
ABSTAIN_RATIO = float(os.environ.get("ABSTAIN_RATIO", "0.45"))   # ②거절 SFT 캡 (rag 대비). answer-편향 재조정시 ↓
REFUSE_RATIO = float(os.environ.get("REFUSE_RATIO", "1.0"))      # refuse DPO 캡 (answer_grounded 대비). ↓ = 거절 덜 학습
_WS = re.compile(r"\s+")
SRC_RE = re.compile(r"\[출처\s*\d+\]")
CITE_STRIP_RE = re.compile(r"\s*\[(?:출처\s*\d+|(?:TS|TR)\s?\d{2}\.\d{3}[^\]]*|RFC\s?\d{3,5}[^\]]*|[^\]]*§[^\]]*)\]")
_FAKE = ["TS 38.211 §6.3.2", "TS 38.214 §5.1.3", "TS 23.501 §5.7.1", "TS 38.331 §6.2.2", "TS 33.501 §6.1.3"]


def qh(q): return hashlib.sha1(_WS.sub(" ", (q or "").strip()).encode()).hexdigest()[:16]
def exq(user): return user.split("[질문]")[-1].strip() if "[질문]" in (user or "") else (user or "").strip()
def load(p):
    try:
        return [json.loads(l) for l in open(p, encoding="utf-8") if l.strip()]
    except FileNotFoundError:
        return []


def holdout_set():
    hs = set()
    if os.path.exists(OVER):
        for l in open(OVER, encoding="utf-8"):
            if l.strip():
                try:
                    h = qh((json.loads(l).get("query") or ""))
                    if int(h, 16) % 5 == 0:
                        hs.add(h)
                except Exception:
                    pass
    return hs


def dedup_sft(rows, hold):
    seen, out = set(), []
    for d in rows:
        u = d["messages"][1]["content"]
        h = qh(exq(u))
        if h in hold or h in seen:
            continue
        seen.add(h); out.append(d)
    return out


def main():
    rng = random.Random(42)
    hold = holdout_set()
    # ---- SFT ----
    rag = dedup_sft(load(T + "/rag_sft_hard.jsonl"), hold)
    abst = dedup_sft(load(T + "/abstain_sft.jsonl"), hold)
    summ = dedup_sft(load(T + "/summary_sft.jsonl"), hold)
    genl = dedup_sft(load(T + "/general_sft.jsonl"), hold)
    rng.shuffle(rag); rng.shuffle(abst); rng.shuffle(summ); rng.shuffle(genl)
    n_rag = len(rag)
    abst = abst[:int(ABSTAIN_RATIO * n_rag)]
    summ = summ[:int(0.27 * n_rag)]
    genl = genl[:200]
    sft = rag + abst + summ + genl
    rng.shuffle(sft)
    ne = max(20, int(0.05 * len(sft)))
    sft_eval, sft_train = sft[:ne], sft[ne:]
    open(T + f"/{OUT_TAG}_sft_train.jsonl", "w", encoding="utf-8").write(
        "\n".join(json.dumps(d, ensure_ascii=False) for d in sft_train) + "\n")
    open(T + f"/{OUT_TAG}_sft_eval.jsonl", "w", encoding="utf-8").write(
        "\n".join(json.dumps(d, ensure_ascii=False) for d in sft_eval) + "\n")

    # ---- DPO ----
    def dpo_dedup(rows):
        seen, out = set(), []
        for d in rows:
            h = qh(exq(d["prompt"][1]["content"]))
            if h in hold or (h, d.get("pair_type")) in seen:
                continue
            seen.add((h, d.get("pair_type"))); out.append(d)
        return out
    ag = dpo_dedup(load(T + "/rag_dpo_hard.jsonl"))            # answer_grounded
    rf = dpo_dedup(load(T + "/abstain_dpo.jsonl"))             # refuse
    # faithful / cite : ① SFT 답에서 구성
    faith, cite = [], []
    for d in rag:
        u = d["messages"][1]["content"]; a = d["messages"][2]["content"]; h = qh(exq(u))
        # faithful: chosen=답 / rejected=답+날조 spec 주입
        inj = " 이는 3GPP %s 에 명시되어 있습니다." % rng.choice(_FAKE)
        m = re.search(r"[.!?다요]\s", a)
        rej = (a[:m.end()] + inj.strip() + " " + a[m.end():]) if m else (a + inj)
        faith.append({"prompt": d["messages"][:2], "chosen": [{"role": "assistant", "content": a}],
                      "rejected": [{"role": "assistant", "content": rej}], "pair_type": "faithful", "question_hash": h})
        # cite: 답에 [출처N] 있으면 chosen=답 / rejected=인용 strip
        if SRC_RE.search(a):
            stripped = CITE_STRIP_RE.sub("", a).strip()
            if len(stripped) > 40 and stripped != a:
                cite.append({"prompt": d["messages"][:2], "chosen": [{"role": "assistant", "content": a}],
                             "rejected": [{"role": "assistant", "content": stripped}], "pair_type": "cite", "question_hash": h})
    rng.shuffle(faith); rng.shuffle(cite)
    # 균형: refuse≤ag, faithful≤0.6×ag, cite≤0.5×ag
    na = len(ag)
    rf = rf[:int(REFUSE_RATIO * na)]; faith = faith[:int(0.6 * na)]; cite = cite[:int(0.5 * na)]
    dpo = ag + rf + faith + cite
    rng.shuffle(dpo)
    nde = max(20, int(0.05 * len(dpo)))
    dpo_eval, dpo_train = dpo[:nde], dpo[nde:]
    open(T + f"/{OUT_TAG}_dpo_train.jsonl", "w", encoding="utf-8").write(
        "\n".join(json.dumps(d, ensure_ascii=False) for d in dpo_train) + "\n")
    open(T + f"/{OUT_TAG}_dpo_eval.jsonl", "w", encoding="utf-8").write(
        "\n".join(json.dumps(d, ensure_ascii=False) for d in dpo_eval) + "\n")

    man = {"sft_total": len(sft), "sft_train": len(sft_train),
           "sft_by_cat": {"rag": len(rag), "abstain": len(abst), "summary": len(summ), "general": len(genl)},
           "dpo_total": len(dpo), "dpo_by_type": {"answer_grounded": len(ag), "refuse": len(rf), "faithful": len(faith), "cite": len(cite)},
           "holdout_excluded": len(hold)}
    json.dump(man, open(T + f"/{OUT_TAG}_manifest.json", "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    print(f"=== 조립 완료 (tag={OUT_TAG}, abstain_ratio={ABSTAIN_RATIO}, refuse_ratio={REFUSE_RATIO}) ===")
    print("SFT:", man["sft_by_cat"], "→ train", len(sft_train), "/ eval", len(sft_eval))
    print("DPO:", man["dpo_by_type"], "→ train", len(dpo_train), "/ eval", len(dpo_eval))


if __name__ == "__main__":
    main()
