#!/usr/bin/env python3
"""Merge all Q&A sources and create final high-quality training dataset."""

import json
import re
import hashlib
import random
import logging
from pathlib import Path

DATA_DIR = Path("data/training")
OUTPUT_PATH = DATA_DIR / "telecom_qa_dataset.jsonl"

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
log = logging.getLogger(__name__)

BLACKLIST_CONCEPTS = {
    "copyright", "foreword", "introduction", "scope", "references",
    "abbreviations", "definitions", "normative", "informative",
    "annex", "bibliography", "change history", "editorial",
    "general", "overview", "void", "in this case", "note",
    "table", "figure", "clause", "subclause",
}


def clean_text(text: str) -> str:
    text = re.sub(r'\t\d+', '', text)
    text = re.sub(r'\t', ' ', text)
    text = re.sub(r'  +', ' ', text)
    return text.strip()


def is_good_qa(qa: dict) -> bool:
    inst = clean_text(qa.get("instruction", ""))
    output = clean_text(qa.get("output", ""))

    if len(inst) < 20 or len(output) < 50:
        return False

    # Check for blacklisted concepts (case insensitive)
    inst_lower = inst.lower()
    for bl in BLACKLIST_CONCEPTS:
        # Only reject if the blacklisted term IS the main concept
        if inst_lower.startswith(bl) or f"'{bl}'" in inst_lower or f"에서 {bl}" in inst_lower:
            return False

    # Must contain Korean or be a proper English question
    has_korean = any('\uAC00' <= c <= '\uD7A3' for c in inst)
    has_english_q = inst.rstrip().endswith('?') or any(w in inst.lower() for w in ['explain', 'what', 'how', 'describe'])
    if not has_korean and not has_english_q:
        return False

    # Output should have substance
    if len(output) < 80 and '\n' not in output:
        return False

    return True


def main():
    log.info("Merging all Q&A sources...")

    all_qa = []

    # Source 1: Current dataset (document-extracted + expert + RF calc)
    current = DATA_DIR / "telecom_qa_dataset.jsonl"
    if current.exists():
        with open(current) as f:
            for line in f:
                try:
                    all_qa.append(json.loads(line.strip()))
                except:
                    pass
        log.info(f"Source 1 (current): {len(all_qa)} pairs")

    # Source 2: Existing LLM-generated data (highest quality)
    backup_file = DATA_DIR / "backup" / "telecom_qa_intermediate_100.jsonl"
    if backup_file.exists():
        count_before = len(all_qa)
        with open(backup_file) as f:
            for line in f:
                try:
                    all_qa.append(json.loads(line.strip()))
                except:
                    pass
        log.info(f"Source 2 (LLM backup): {len(all_qa) - count_before} pairs")

    log.info(f"Total raw: {len(all_qa)} pairs")

    # Clean and filter
    filtered = []
    for qa in all_qa:
        qa["instruction"] = clean_text(qa["instruction"])
        qa["output"] = clean_text(qa["output"])
        if is_good_qa(qa):
            filtered.append(qa)

    log.info(f"After quality filter: {len(filtered)} pairs")

    # Deduplicate by instruction hash
    seen = set()
    unique = []
    for qa in filtered:
        h = hashlib.md5(qa["instruction"].encode()).hexdigest()
        if h not in seen:
            seen.add(h)
            unique.append(qa)

    log.info(f"After dedup: {len(unique)} pairs")

    # Shuffle
    random.seed(42)
    random.shuffle(unique)

    # Save
    with open(OUTPUT_PATH, "w", encoding="utf-8") as f:
        for qa in unique:
            f.write(json.dumps(qa, ensure_ascii=False) + "\n")

    # Stats
    avg_inst = sum(len(q["instruction"]) for q in unique) / max(len(unique), 1)
    avg_out = sum(len(q["output"]) for q in unique) / max(len(unique), 1)

    log.info(f"\nFinal dataset: {len(unique)} pairs")
    log.info(f"Avg instruction: {avg_inst:.0f} chars")
    log.info(f"Avg output: {avg_out:.0f} chars")
    log.info(f"Saved to: {OUTPUT_PATH}")

    # Verify samples
    log.info("\n--- Verified Samples ---")
    for i, s in enumerate(random.sample(unique, min(8, len(unique)))):
        log.info(f"  Q: {s['instruction'][:90]}")
        log.info(f"  A: {s['output'][:120]}...")
        log.info("")

    return len(unique)


if __name__ == "__main__":
    count = main()
    exit(0 if count >= 5000 else 1)
