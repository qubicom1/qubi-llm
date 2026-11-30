#!/usr/bin/env python3
"""dataset_v1 머지/dedup/split — Student v1 학습 입력 생성.

소스(우선순위 높음→낮음, 충돌 시 위가 이김):
  1. self_learning_pool A 등급  (data/training/auto_improvement/self_learning_pool.jsonl)
  2. distillation_v1            (data/distillation/distillation_v1.jsonl, 동결)
  3. SFT 베이스                  (data/training/telecom_qa_cleaned.jsonl)

산출(chat 포맷, scripts/teacher/train_qlora_v5.py 와 동일 messages 구조):
  data/training/dataset_v1_train.jsonl   (90%)
  data/training/dataset_v1_eval.jsonl    ( 5%)
  data/training/dataset_v1_test.jsonl    ( 5%)
  data/training/dataset_v1_manifest.json (카운트/dedup/소스별 통계)

dedup: 질문 정규화(공백 collapse + strip) 후 SHA1 키. 동일 질문은 우선순위 높은 소스 유지.
필터:
  - self_learning_pool 은 grade=='A' 만 채택
  - 질문 길이 ≥ 10, 답변 길이 ≥ 50 (noise 제거)
  - 빈/잘못된 라인 skip

split: fixed seed=42, 90/5/5 (소스 비율 보존하려 stratified — 단순 random 이면 소수 소스가 한 split 에 몰릴 위험).
"""

from __future__ import annotations

import argparse
import hashlib
import json
import random
import re
import sys
import time
from collections import Counter, defaultdict
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]
DIST_V1   = PROJECT_ROOT / "data" / "distillation" / "distillation_v1.jsonl"
SFT_BASE  = PROJECT_ROOT / "data" / "training" / "telecom_qa_cleaned.jsonl"
SELF_LEARN = PROJECT_ROOT / "data" / "training" / "auto_improvement" / "self_learning_pool.jsonl"

OUT_DIR = PROJECT_ROOT / "data" / "training"
OUT_TRAIN = OUT_DIR / "dataset_v1_train.jsonl"
OUT_EVAL  = OUT_DIR / "dataset_v1_eval.jsonl"
OUT_TEST  = OUT_DIR / "dataset_v1_test.jsonl"
OUT_MANIFEST = OUT_DIR / "dataset_v1_manifest.json"

# v5 학습기와 동일한 system prompt — 동일 모델 계열(Qwen3) 에 같은 정책을 학습시키려 일치시킨다.
SYSTEM_PROMPT = (
    "당신은 통신 전문가입니다. RAG 컨텍스트를 바탕으로\n"
    "정확한 한국어 답변을 작성하세요. 답변에 [3GPP TS xxx.xxx §section] 형식 인용 포함,\n"
    "2000자 이상 상세히 기술.\n"
    "/no_think"
)

MIN_Q_LEN = 10
MIN_A_LEN = 50
SEED = 42
RATIO_TRAIN, RATIO_EVAL, RATIO_TEST = 0.90, 0.05, 0.05


_WS = re.compile(r"\s+")


def normalize(text: str) -> str:
    """dedup 키용 질문 정규화 — whitespace collapse + strip. 한글은 유지."""
    return _WS.sub(" ", text or "").strip()


def qhash(question: str) -> str:
    return hashlib.sha1(normalize(question).encode("utf-8")).hexdigest()[:16]


def _read_jsonl(path: Path):
    if not path.exists():
        print(f"⚠ 소스 없음: {path}", file=sys.stderr)
        return
    with path.open(encoding="utf-8") as f:
        for ln, raw in enumerate(f, 1):
            raw = raw.strip()
            if not raw:
                continue
            try:
                yield json.loads(raw)
            except Exception as e:
                print(f"  ⚠ {path.name}:{ln} JSON 파싱 실패: {e}", file=sys.stderr)


# ---- 소스 어댑터: 각자 다른 스키마 → (question, answer) 공통화 ----------

def load_self_learn() -> list[dict]:
    out, skipped_grade = [], 0
    for obj in _read_jsonl(SELF_LEARN):
        if obj.get("grade") != "A":      # A 등급만
            skipped_grade += 1
            continue
        q, a = obj.get("question", ""), obj.get("answer", "")
        if len(q) < MIN_Q_LEN or len(a) < MIN_A_LEN:
            continue
        out.append({"q": q, "a": a, "src": "self_learn_a"})
    print(f"  self_learn_a: {len(out)} (비A skip {skipped_grade})")
    return out


def load_distillation_v1() -> list[dict]:
    out = []
    for obj in _read_jsonl(DIST_V1):
        q, a = obj.get("question", ""), obj.get("answer", "")
        if len(q) < MIN_Q_LEN or len(a) < MIN_A_LEN:
            continue
        out.append({"q": q, "a": a, "src": "distillation_v1"})
    print(f"  distillation_v1: {len(out)}")
    return out


def load_sft_base() -> list[dict]:
    out = []
    for obj in _read_jsonl(SFT_BASE):
        q, a = obj.get("instruction", ""), obj.get("output", "")
        if len(q) < MIN_Q_LEN or len(a) < MIN_A_LEN:
            continue
        out.append({"q": q, "a": a, "src": "sft_base"})
    print(f"  sft_base: {len(out)}")
    return out


# ---- 머지 + dedup --------------------------------------------------------

def merge_dedup(sources_in_priority: list[list[dict]]) -> list[dict]:
    """우선순위 높은 소스를 먼저 넣고, 이후 소스에서 같은 hash 가 나오면 skip."""
    seen: dict[str, str] = {}     # hash → kept source (통계용)
    merged: list[dict] = []
    dup_by_src: Counter = Counter()
    for src_rows in sources_in_priority:
        for row in src_rows:
            h = qhash(row["q"])
            if h in seen:
                dup_by_src[row["src"]] += 1
                continue
            seen[h] = row["src"]
            row["hash"] = h
            merged.append(row)
    return merged, dup_by_src


# ---- chat 포맷 변환 ------------------------------------------------------

def to_chat(row: dict) -> dict:
    return {
        "messages": [
            {"role": "system",    "content": SYSTEM_PROMPT},
            {"role": "user",      "content": row["q"]},
            {"role": "assistant", "content": row["a"]},
        ],
        "source": row["src"],
        "question_hash": row["hash"],
    }


# ---- split (소스별 stratified 90/5/5) ------------------------------------

def split_stratified(rows: list[dict], rng: random.Random):
    by_src: dict[str, list[dict]] = defaultdict(list)
    for r in rows:
        by_src[r["src"]].append(r)
    train, eval_, test = [], [], []
    for src, lst in by_src.items():
        rng.shuffle(lst)
        n = len(lst)
        n_eval = max(1, round(n * RATIO_EVAL)) if n >= 20 else 0
        n_test = max(1, round(n * RATIO_TEST)) if n >= 20 else 0
        # 소스가 매우 작으면 eval/test 못 떼고 train 으로 흡수 (모델이 보긴 하나 통계는 작음)
        eval_part = lst[:n_eval]
        test_part = lst[n_eval:n_eval + n_test]
        train_part = lst[n_eval + n_test:]
        train.extend(train_part); eval_.extend(eval_part); test.extend(test_part)
    rng.shuffle(train); rng.shuffle(eval_); rng.shuffle(test)
    return train, eval_, test


def write_jsonl(path: Path, rows: list[dict]):
    with path.open("w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(to_chat(r), ensure_ascii=False) + "\n")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--dry-run", action="store_true", help="dedup 통계만 출력하고 파일 미생성")
    args = ap.parse_args()

    print("=== 소스 로드 ===")
    s1 = load_self_learn()
    s2 = load_distillation_v1()
    s3 = load_sft_base()
    raw_total = len(s1) + len(s2) + len(s3)

    print(f"\n=== 머지 + dedup (우선순위: self_learn_a > distillation_v1 > sft_base) ===")
    merged, dup_by_src = merge_dedup([s1, s2, s3])
    print(f"  머지 전 총합: {raw_total}")
    print(f"  dedup 후:    {len(merged)}  (중복 {raw_total - len(merged)} 제거)")
    print(f"  소스별 중복 제거: {dict(dup_by_src)}")
    src_counts_post = Counter(r["src"] for r in merged)
    print(f"  최종 소스 분포: {dict(src_counts_post)}")

    if args.dry_run:
        print("\n(dry-run: 파일 미생성)")
        return 0

    rng = random.Random(SEED)
    train, eval_, test = split_stratified(merged, rng)
    print(f"\n=== split (seed={SEED}, ratio {RATIO_TRAIN}/{RATIO_EVAL}/{RATIO_TEST}, 소스별 stratified) ===")
    print(f"  train: {len(train)} / eval: {len(eval_)} / test: {len(test)}")
    for split_name, split_rows in [("train", train), ("eval", eval_), ("test", test)]:
        c = Counter(r["src"] for r in split_rows)
        print(f"    {split_name:5} 소스분포: {dict(c)}")

    write_jsonl(OUT_TRAIN, train)
    write_jsonl(OUT_EVAL,  eval_)
    write_jsonl(OUT_TEST,  test)

    manifest = {
        "built_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "seed": SEED,
        "system_prompt_hash": hashlib.sha1(SYSTEM_PROMPT.encode("utf-8")).hexdigest()[:16],
        "sources": {
            "self_learn_a":      {"path": str(SELF_LEARN.relative_to(PROJECT_ROOT)), "loaded": len(s1)},
            "distillation_v1":   {"path": str(DIST_V1.relative_to(PROJECT_ROOT)),    "loaded": len(s2)},
            "sft_base":          {"path": str(SFT_BASE.relative_to(PROJECT_ROOT)),   "loaded": len(s3)},
        },
        "raw_total": raw_total,
        "dedup_removed": raw_total - len(merged),
        "dup_by_loser_source": dict(dup_by_src),
        "final_total": len(merged),
        "final_by_source": dict(src_counts_post),
        "split": {
            "train": {"path": str(OUT_TRAIN.relative_to(PROJECT_ROOT)), "count": len(train),
                      "by_source": dict(Counter(r["src"] for r in train))},
            "eval":  {"path": str(OUT_EVAL.relative_to(PROJECT_ROOT)),  "count": len(eval_),
                      "by_source": dict(Counter(r["src"] for r in eval_))},
            "test":  {"path": str(OUT_TEST.relative_to(PROJECT_ROOT)),  "count": len(test),
                      "by_source": dict(Counter(r["src"] for r in test))},
        },
        "filters": {"min_q_len": MIN_Q_LEN, "min_a_len": MIN_A_LEN,
                    "self_learn_grade_filter": "A only"},
        "chat_format": "messages=[system,user,assistant]  (train_qlora_v5.py 호환)",
    }
    OUT_MANIFEST.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\n✅ 산출:\n  {OUT_TRAIN.name}\n  {OUT_EVAL.name}\n  {OUT_TEST.name}\n  {OUT_MANIFEST.name}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
