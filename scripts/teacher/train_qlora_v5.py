#!/usr/bin/env python3
"""Stage 2 (v5): QLoRA — quality-driven RAG-aligned 답변 학습.

v5 요점 (사용자 요구):
- 데이터: quality.db C/D/F 답변의 RAG 기반 개선본 (≥60) + A 등급 (≥40) = 100+
- 하이퍼파라미터 동일: rank=16, alpha=32, lr=5e-6, epoch=1
- Base = v4 merged (incremental)
- Dataset 포맷: chat (messages 리스트)

Usage:
    python3 scripts/teacher/train_qlora_v5.py
"""

import json
import os
import sys
from pathlib import Path

import torch

os.environ["CUDA_VISIBLE_DEVICES"] = "0"

from datasets import Dataset
from peft import LoraConfig, get_peft_model, prepare_model_for_kbit_training
from transformers import AutoModelForCausalLM, AutoTokenizer, BitsAndBytesConfig
from trl import SFTConfig, SFTTrainer

MODEL_NAME = "data/training/qwen3-32b-telecom-merged-v4"
DATASET_PATH = Path("data/training/telecom_qa_v5.jsonl")
OUTPUT_DIR = Path("data/training/qlora_output_v5")
OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

# Hyperparameters (사용자 요구 — v3/v4 와 동일)
LORA_RANK = 16
LORA_ALPHA = 32
LORA_DROPOUT = 0.05
TARGET_MODULES = ["q_proj", "k_proj", "v_proj", "o_proj", "gate_proj", "up_proj", "down_proj"]
LEARNING_RATE = 5e-6
NUM_EPOCHS = 1
MAX_SEQ_LENGTH = 4096
GRADIENT_ACCUMULATION_STEPS = 4
WARMUP_STEPS = 10


def main() -> int:
    print("=" * 60)
    print("Stage 2 (v5): Quality-driven RAG-aligned QLoRA")
    print(f"  base : {MODEL_NAME}")
    print(f"  data : {DATASET_PATH}")
    print(f"  out  : {OUTPUT_DIR}")
    print(f"  rank={LORA_RANK}, alpha={LORA_ALPHA}, lr={LEARNING_RATE}, epochs={NUM_EPOCHS}")
    print("=" * 60)

    if not torch.cuda.is_available():
        print("ERROR: CUDA unavailable")
        return 1

    print(f"GPU: {torch.cuda.get_device_name(0)} "
          f"({torch.cuda.get_device_properties(0).total_memory/1e9:.1f}GB)")

    # 1) Dataset 로드 — chat 포맷 (messages 리스트)
    if not DATASET_PATH.exists():
        print(f"ERROR: dataset not found: {DATASET_PATH}")
        print("  → 먼저 scripts/teacher/build_dataset_v5.py 실행")
        return 1

    raw = []
    with DATASET_PATH.open(encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                item = json.loads(line)
                if "messages" in item and isinstance(item["messages"], list):
                    raw.append(item)
            except json.JSONDecodeError:
                continue
    print(f"\nDataset 로드: {len(raw)} 페어")
    if len(raw) < 100:
        print(f"ERROR: 100 미만 ({len(raw)}건) — 사용자 요구 미달")
        return 1

    # 길이 통계
    out_lens = [len(m["content"]) for r in raw for m in r["messages"] if m["role"] == "assistant"]
    print(f"Assistant length: min={min(out_lens)}, "
          f"avg={sum(out_lens)//len(out_lens)}, max={max(out_lens)}")

    # 2) Tokenizer + chat template 적용
    tokenizer = AutoTokenizer.from_pretrained(
        MODEL_NAME, trust_remote_code=True, padding_side="right",
    )
    if tokenizer.pad_token is None:
        tokenizer.pad_token = tokenizer.eos_token

    formatted = []
    skipped_long = 0
    for item in raw:
        text = tokenizer.apply_chat_template(
            item["messages"], tokenize=False, add_generation_prompt=False,
        )
        if len(tokenizer.encode(text)) > MAX_SEQ_LENGTH:
            skipped_long += 1
            continue
        formatted.append({"text": text})
    print(f"Formatted: {len(formatted)}, dropped(too long): {skipped_long}")

    if len(formatted) < 50:
        print("ERROR: usable samples < 50 after length filter")
        return 1

    dataset = Dataset.from_list(formatted)
    split = dataset.train_test_split(test_size=0.1, seed=42)
    print(f"Train: {len(split['train'])}, Eval: {len(split['test'])}")

    # 3) 4-bit quantization
    bnb_config = BitsAndBytesConfig(
        load_in_4bit=True,
        bnb_4bit_quant_type="nf4",
        bnb_4bit_compute_dtype=torch.bfloat16,
        bnb_4bit_use_double_quant=True,
    )

    # 4) Base model
    print(f"\nBase model 로드 중...")
    model = AutoModelForCausalLM.from_pretrained(
        MODEL_NAME,
        quantization_config=bnb_config,
        device_map="auto",
        trust_remote_code=True,
        torch_dtype=torch.bfloat16,
        attn_implementation="sdpa",
    )
    model = prepare_model_for_kbit_training(model)
    print(f"GPU mem: {torch.cuda.memory_allocated()/1e9:.1f} GB")

    # 5) LoRA
    lora_config = LoraConfig(
        r=LORA_RANK,
        lora_alpha=LORA_ALPHA,
        lora_dropout=LORA_DROPOUT,
        target_modules=TARGET_MODULES,
        bias="none",
        task_type="CAUSAL_LM",
    )
    model = get_peft_model(model, lora_config)
    trainable, total = model.get_nb_trainable_parameters()
    print(f"Trainable: {trainable:,} / {total:,} ({100*trainable/total:.3f}%)")

    # 6) Train
    training_args = SFTConfig(
        output_dir=str(OUTPUT_DIR),
        num_train_epochs=NUM_EPOCHS,
        per_device_train_batch_size=1,
        per_device_eval_batch_size=1,
        gradient_accumulation_steps=GRADIENT_ACCUMULATION_STEPS,
        learning_rate=LEARNING_RATE,
        weight_decay=0.01,
        warmup_steps=WARMUP_STEPS,
        lr_scheduler_type="cosine",
        logging_steps=1,
        eval_strategy="epoch",
        save_strategy="epoch",
        save_total_limit=2,
        load_best_model_at_end=False,
        bf16=True,
        gradient_checkpointing=True,
        gradient_checkpointing_kwargs={"use_reentrant": False},
        max_length=MAX_SEQ_LENGTH,
        packing=False,
        dataset_text_field="text",
        report_to="none",
        push_to_hub=False,
    )

    trainer = SFTTrainer(
        model=model,
        args=training_args,
        train_dataset=split["train"],
        eval_dataset=split["test"],
        processing_class=tokenizer,
    )

    print("\n학습 시작...")
    trainer.train()

    # 7) Save adapter
    final_dir = OUTPUT_DIR / "final"
    trainer.save_model(str(final_dir))
    tokenizer.save_pretrained(str(final_dir))
    print(f"Saved adapter: {final_dir}")
    print("\n다음: scripts/teacher/merge_adapter.py (또는 v4 merge 스크립트 응용) 로 base+adapter 병합")
    return 0


if __name__ == "__main__":
    sys.exit(main())
