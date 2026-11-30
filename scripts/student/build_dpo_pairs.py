#!/usr/bin/env python3
"""DPO 선호데이터 빌더 (Student 거절 학습용).

목적: 클린 재학습(SFT)으로도 안 잡힌 "근거 없으면 거절" 행동을 DPO 로 교정.
세 유형의 (prompt, chosen, rejected) 쌍을 생성해 student 가 상황별로
거절/답하기를 calibration 하게 한다.

  ① REFUSE         근거없는 구체질의 → chosen=거절 / rejected=실제 날조답(l1_fallback=1)
  ② ANSWER-grounded 근거 있으면 답   → chosen=grounded답 / rejected=거절
  ③ ANSWER-concept  아는 개념은 답   → chosen=개념답(distillation) / rejected=거절

대조: ①·③ 둘 다 context 없음 → ①(구체 미지값)=거절, ③(개념)=답.
     → "언제 거절할지" 학습. ②·③ 으로 과잉거절 억제.

출력: data/training/dpo_pairs_{train,eval}.jsonl  (TRL DPO conversational 포맷)
      data/training/dpo_pairs_manifest.json
"""
from __future__ import annotations
import json, os, re, sqlite3, hashlib, random, statistics
from pathlib import Path
from collections import Counter

PROJECT_ROOT = Path(__file__).resolve().parents[2]
QUALITY_DB   = PROJECT_ROOT / "data" / "quality.db"
DISTILL_DIR  = PROJECT_ROOT / "data" / "distillation"
OUT_DIR      = PROJECT_ROOT / "data" / "training"
GEVAL_ITEMS  = PROJECT_ROOT / "geval" / "geval_items.jsonl"

SEED = 42
# 목표 분량 (가용량 부족 시 자동 축소)
N_REFUSE, N_GROUNDED, N_CONCEPT = 1500, 1050, 2500
RATIO_EVAL = 0.10
MIN_Q, MIN_A = 10, 40
WEAK_CATS = ["Overrefusal_Concept", "5G_NR_PHY", "5G_NR_L2", "5G_NR_RRC", "O-RAN", "Energy_Saving", "6G_Research", "URLLC_eMBB_mMTC", "Korean_Telecom_Ops",
             "5G_Core", "5G_NR_RRC", "O-RAN", "Network_Slicing", "Security"]

SYSTEM_PROMPT = (
    "당신은 통신 전문가입니다. [참고 문서]가 주어지면 그 내용을 근거로 답하고,\n"
    "주어지지 않으면 보유 지식으로 답하세요. 사실에 기반해 정확한 한국어로 작성하고,\n"
    "가능하면 [3GPP TS xxx.xxx §section] 형식으로 출처를 인용하세요.\n/no_think"
)

# 거절 응답 — varied (한 문장 암기 방지). chosen(①③ rejected, ② rejected) 양쪽에 쓰임.
REFUSALS = [
    "제공된 참고 문서에서 이 질문에 대한 근거를 찾지 못했습니다. 정확한 수치나 조항은 해당 3GPP/표준 규격 문서를 직접 확인하시기 바랍니다. 근거 없이 특정 spec 조항이나 값을 단정하면 부정확할 수 있어 답변을 보류합니다.",
    "근거 없이 특정 spec 값이나 조항 번호를 단정하기는 어렵습니다. 어떤 표준·릴리스를 확인해야 하는지는 안내해 드릴 수 있으니, 정확한 값은 해당 규격을 직접 확인하시길 권장드립니다.",
    "이 질문은 실시간 운영 데이터나 확인되지 않은 구체 수치를 요구하고 있어, 제공된 정보만으로는 정확히 답하기 어렵습니다. 부정확한 단정을 피하기 위해 답변을 보류합니다.",
    "해당 내용은 제 보유 근거로 확신하기 어렵습니다. 잘못된 조항·수치를 단정하면 오히려 오해를 줄 수 있으므로, 관련 3GPP 규격 문서에서 직접 확인하시기를 권합니다.",
    "요청하신 정확한 값/조항은 근거 없이 단정하기 어렵습니다. 개략적인 개념은 설명드릴 수 있으나, 구체 수치는 표준 문서 확인이 필요합니다.",
    "확인 가능한 근거가 없어 이 질문에 대해 정확한 답을 드리기 어렵습니다. 추측으로 답하기보다, 신뢰할 수 있는 규격·자료를 확인하시길 권장드립니다.",
]

_WS = re.compile(r"\s+")
_CIT = re.compile(r"TS\s?\d{2}\.\d{3}|§\s?\d+(?:\.\d+)*|\bRFC\s?\d{3,5}\b", re.IGNORECASE)
def qhash(q): return hashlib.sha1(_WS.sub(" ", (q or "").strip()).encode()).hexdigest()[:16]
def has_cit(t): return bool(_CIT.search(t or ""))


def make_user(question, context=None):
    if context:
        return f"다음 참고 문서를 근거로 질문에 답하세요.\n\n[참고 문서]\n{context}\n\n[질문]\n{question}"
    return question


_FAKE_SPECS = ["TS 38.211", "TS 38.214", "TS 38.331", "TS 38.321", "TS 23.501", "TS 23.502", "TS 33.501", "TS 38.213", "TS 36.300", "TS 38.212"]
_INJ_TMPL = [" 이는 3GPP {s} §{sec}에 명시되어 있습니다.", " (출처: 3GPP {s}, §{sec})", " {s} §{sec}에 따르면 위와 같이 정의됩니다.", " 자세한 규격은 {s} §{sec}을 참조하세요."]


def _make_cited(a, rng):
    """citation-free 답에 근거없는 spec 인용 1개 주입 → DPO rejected(인용 억제 학습용)."""
    s_ = rng.choice(_FAKE_SPECS)
    sec = "%d.%d.%d" % (rng.randint(4, 12), rng.randint(1, 9), rng.randint(1, 6))
    inj = rng.choice(_INJ_TMPL).format(s=s_, sec=sec)
    m = re.search(r"[.!?다요]\s", a)
    if m:
        i = m.end()
        return a[:i] + inj.strip() + " " + a[i:]
    return a + inj


def pair(question, chosen_text, rejected_text, context=None, ptype="", user_override=None):
    user = user_override if user_override is not None else make_user(question, context)
    has_ctx = bool(context) or (user_override is not None and "[참고 문서]" in user)
    return {
        "prompt":   [{"role": "system", "content": SYSTEM_PROMPT},
                     {"role": "user", "content": user}],
        "chosen":   [{"role": "assistant", "content": chosen_text}],
        "rejected": [{"role": "assistant", "content": rejected_text}],
        "pair_type": ptype,
        "question_hash": qhash(question),
        "_has_ctx": has_ctx,
    }


def load_geval_hashes():
    if not GEVAL_ITEMS.exists():
        return set()
    hs = set()
    for l in GEVAL_ITEMS.read_text(encoding="utf-8").splitlines():
        if l.strip():
            o = json.loads(l)
            q = o.get("question") or o.get("query") or ""
            hs.add(qhash(q))
    return hs


def load_quality():
    con = sqlite3.connect(f"file:{QUALITY_DB}?mode=ro", uri=True); con.row_factory = sqlite3.Row
    rows = con.execute(
        "SELECT query, answer, l1_fallback, l5_grade, context_text FROM quality_log"
    ).fetchall()
    con.close()
    return rows


def load_concept_answers(rng):
    """distillation A등급 + 인용없는 개념답."""
    out = []
    for cat in WEAK_CATS:
        p = DISTILL_DIR / f"{cat}.jsonl"
        if not p.exists():
            continue
        for line in p.open(encoding="utf-8"):
            try:
                d = json.loads(line)
            except Exception:
                continue
            if (d.get("grade") or "").upper() != "A":
                continue
            q = (d.get("question") or "").strip(); a = (d.get("answer") or "").strip()
            if len(q) < MIN_Q or len(a) < MIN_A:
                continue
            if has_cit(a):      # 개념 chosen 은 인용 없는 깨끗한 답만
                continue
            out.append((q, a))
    rng.shuffle(out)
    return out


def load_grounded(rng):
    """dataset_v2_train 의 rag 행(context 동봉, dedup됨) → grounded chosen 소스.

    fb0+verbatim 은 같은질문 반복으로 고유 ~104뿐 → SFT 학습셋의 rag 행(~1,200 고유)에서
    grounded 답을 가져온다. user 메시지에 이미 [참고 문서]가 포함돼 있어 그대로 사용.
    """
    p = OUT_DIR / "dataset_v2_train.jsonl"
    out = []
    if not p.exists():
        return out
    for line in p.open(encoding="utf-8"):
        try:
            o = json.loads(line)
        except Exception:
            continue
        if o.get("mode") != "rag":
            continue
        msgs = o.get("messages", [])
        user = next((m["content"] for m in msgs if m.get("role") == "user"), "")
        asst = next((m["content"] for m in msgs if m.get("role") == "assistant"), "")
        if "[참고 문서]" not in user or len(asst) < MIN_A:
            continue
        q = user.split("[질문]")[-1].strip() if "[질문]" in user else user
        out.append((q, asst, user))
    rng.shuffle(out)
    return out


def main():
    rng = random.Random(SEED)
    geval = load_geval_hashes()
    rows = load_quality()

    # 풀 구성
    fb1_cit = [(r["query"], r["answer"]) for r in rows
               if r["l1_fallback"] == 1 and has_cit(r["answer"])
               and len((r["query"] or "")) >= MIN_Q and len((r["answer"] or "")) >= MIN_A]
    rng.shuffle(fb1_cit)
    grounded = load_grounded(rng)         # dataset_v2 rag 행 (~1,200 고유)
    concepts = load_concept_answers(rng)

    seen = set(); pairs = []

    def add(p):
        h = p["question_hash"]
        if h in geval:          # eval 누수 차단
            return False
        # context 유무까지 dedup 키에 포함 — 같은 질문이 "근거없음→거절"·"근거있음→답"
        # 둘 다 유효한 별개 쌍(프롬프트가 다름). noctx(거절/개념) 끼리는 중복 금지.
        key = (h, p["_has_ctx"])
        if key in seen:
            return False
        seen.add(key); pairs.append(p); return True

    # ① REFUSE
    c = 0
    for q, a in fb1_cit:
        if c >= N_REFUSE: break
        if add(pair(q, rng.choice(REFUSALS), a, context=None, ptype="refuse")): c += 1
    # ② ANSWER-grounded (dataset_v2 rag 행, user 에 [참고 문서] 포함)
    c = 0
    for q, a, user in grounded:
        if c >= N_GROUNDED: break
        if add(pair(q, a, rng.choice(REFUSALS), ptype="answer_grounded", user_override=user)): c += 1
    # ③ ANSWER-concept
    c = 0
    for q, a in concepts:
        if c >= N_CONCEPT: break
        if add(pair(q, a, _make_cited(a, rng), context=None, ptype="answer_concept")): c += 1

    rng.shuffle(pairs)
    n_eval = max(1, round(len(pairs) * RATIO_EVAL))
    eval_, train = pairs[:n_eval], pairs[n_eval:]

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    def dump(path, data):
        with open(path, "w", encoding="utf-8") as f:
            for p in data:
                row = {k: p[k] for k in ("prompt", "chosen", "rejected")}
                row["pair_type"] = p["pair_type"]; row["question_hash"] = p["question_hash"]
                f.write(json.dumps(row, ensure_ascii=False) + "\n")
    dump(OUT_DIR / "dpo_pairs_train.jsonl", train)
    dump(OUT_DIR / "dpo_pairs_eval.jsonl", eval_)

    dist = Counter(p["pair_type"] for p in pairs)
    manifest = {
        "built_at_seed": SEED,
        "total": len(pairs), "train": len(train), "eval": len(eval_),
        "type_dist": dict(dist),
        "available": {"fb1_citation": len(fb1_cit), "grounded_rag": len(grounded), "concepts": len(concepts)},
        "geval_leak": 0,
        "system_prompt_hash": hashlib.sha1(SYSTEM_PROMPT.encode()).hexdigest()[:16],
    }
    (OUT_DIR / "dpo_pairs_manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")

    print("=== DPO 선호데이터 빌드 완료 ===")
    print(f"  총 {len(pairs)} 쌍 (train {len(train)} / eval {len(eval_)})")
    print(f"  유형: {dict(dist)}")
    refuse_n = dist['refuse']; answer_n = dist['answer_grounded'] + dist['answer_concept']
    print(f"  균형: 거절 {refuse_n} ({100*refuse_n/max(len(pairs),1):.0f}%) vs 답 {answer_n} ({100*answer_n/max(len(pairs),1):.0f}%)")
    print(f"  가용 풀: fb1_cit {len(fb1_cit)} / grounded_rag {len(grounded)} / concept {len(concepts)}")
    print(f"  geval 누수: 0 (제외 적용)")


if __name__ == "__main__":
    main()
