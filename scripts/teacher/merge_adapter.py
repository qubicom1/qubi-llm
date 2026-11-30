#!/usr/bin/env python3
"""Stage 3 (v5): v5 LoRA adapter 를 v4 merged base 와 병합 → v5 merged 생성.

v5 LoRA 는 v4-merged 위에 학습되었으므로 v4-merged 와 병합.

Output: data/training/qwen3-32b-telecom-merged-v5
"""

import os
import sys
from pathlib import Path

import torch

os.environ["CUDA_VISIBLE_DEVICES"] = "0"

from peft import PeftModel
from transformers import AutoModelForCausalLM, AutoTokenizer

BASE_PATH = "data/training/qwen3-32b-telecom-merged-v4"
ADAPTER_PATH = Path("data/training/qlora_output_v5/final")
MERGED_PATH = Path("data/training/qwen3-32b-telecom-merged-v5")


def main() -> int:
    if not ADAPTER_PATH.exists():
        print(f"ERROR: Adapter not found at {ADAPTER_PATH}")
        return 1

    print(f"Loading base: {BASE_PATH}")
    base = AutoModelForCausalLM.from_pretrained(
        BASE_PATH,
        torch_dtype=torch.bfloat16,
        device_map="auto",
        trust_remote_code=True,
    )
    print(f"Base loaded. GPU mem: {torch.cuda.memory_allocated()/1e9:.1f} GB")

    print(f"Loading adapter: {ADAPTER_PATH}")
    model = PeftModel.from_pretrained(base, str(ADAPTER_PATH))
    print("Merging...")
    merged = model.merge_and_unload()
    print(f"Merged. GPU mem: {torch.cuda.memory_allocated()/1e9:.1f} GB")

    MERGED_PATH.mkdir(parents=True, exist_ok=True)
    print(f"Saving: {MERGED_PATH}")
    merged.save_pretrained(str(MERGED_PATH), safe_serialization=True)

    tokenizer = AutoTokenizer.from_pretrained(BASE_PATH, trust_remote_code=True)
    tokenizer.save_pretrained(str(MERGED_PATH))

    print(f"Done. Merged model: {MERGED_PATH}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
