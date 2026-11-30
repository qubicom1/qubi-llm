#!/usr/bin/env python3
"""Stage 2 (v3): Conservative QLoRA - preserve base model capability.

Key changes from v2:
- LoRA rank: 64 → 16 (less modification to base weights)
- Learning rate: 2e-5 → 5e-6 (much more conservative)
- Epochs: 3 → 1 (prevent overfitting on small dataset)
- Dataset: ~30 high-quality long-form pairs + RF calculation data
"""

import os
import sys
import json
import torch
from pathlib import Path

os.environ["CUDA_VISIBLE_DEVICES"] = "0"

from datasets import Dataset
from transformers import (
    AutoModelForCausalLM,
    AutoTokenizer,
    BitsAndBytesConfig,
)
from peft import LoraConfig, get_peft_model, prepare_model_for_kbit_training
from trl import SFTTrainer, SFTConfig

MODEL_NAME = "Qwen/Qwen3-32B"
DATASET_PATH = Path("data/training/telecom_qa_v3_longform.jsonl")
OUTPUT_DIR = Path("data/training/qlora_output_v3")
OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

# Conservative hyperparameters
LORA_RANK = 16
LORA_ALPHA = 32  # 2x rank
LORA_DROPOUT = 0.05
TARGET_MODULES = ["q_proj", "k_proj", "v_proj", "o_proj", "gate_proj", "up_proj", "down_proj"]
LEARNING_RATE = 5e-6
NUM_EPOCHS = 1
MAX_SEQ_LENGTH = 4096
GRADIENT_ACCUMULATION_STEPS = 4
WARMUP_STEPS = 10

SYSTEM_PROMPT = (
    "당신은 통신 분야 전문 AI 어시스턴트입니다. "
    "3GPP, IETF, O-RAN 표준에 기반한 정확하고 상세한 기술 답변을 제공합니다. "
    "관련 표준 문서 번호를 인용하고, 필요시 계산 과정을 포함합니다."
)


def main():
    print("=" * 60)
    print("Stage 2 (v3): Conservative QLoRA Fine-tuning")
    print(f"  rank={LORA_RANK}, lr={LEARNING_RATE}, epochs={NUM_EPOCHS}")
    print("=" * 60)

    if not torch.cuda.is_available():
        print("ERROR: CUDA not available!")
        sys.exit(1)

    gpu_name = torch.cuda.get_device_name(0)
    gpu_mem = torch.cuda.get_device_properties(0).total_memory / 1e9
    print(f"GPU: {gpu_name} ({gpu_mem:.1f} GB)")

    # Load dataset
    print("\nLoading dataset...")
    data = []
    with open(DATASET_PATH, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                try:
                    item = json.loads(line)
                    if 'instruction' in item and 'output' in item:
                        data.append(item)
                except json.JSONDecodeError:
                    continue

    print(f"Loaded {len(data)} examples")
    lengths = [len(d['output']) for d in data]
    print(f"Answer lengths: min={min(lengths)}, avg={sum(lengths)//len(lengths)}, max={max(lengths)}")

    # Quantization
    print("\nConfiguring 4-bit quantization...")
    bnb_config = BitsAndBytesConfig(
        load_in_4bit=True,
        bnb_4bit_quant_type="nf4",
        bnb_4bit_compute_dtype=torch.bfloat16,
        bnb_4bit_use_double_quant=True,
    )

    # Tokenizer
    tokenizer = AutoTokenizer.from_pretrained(MODEL_NAME, trust_remote_code=True, padding_side="right")
    if tokenizer.pad_token is None:
        tokenizer.pad_token = tokenizer.eos_token

    # Format dataset
    print("Formatting dataset...")
    formatted = []
    skipped = 0
    for item in data:
        messages = [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": item["instruction"]},
            {"role": "assistant", "content": item["output"]},
        ]
        text = tokenizer.apply_chat_template(messages, tokenize=False, add_generation_prompt=False)
        token_count = len(tokenizer.encode(text))
        if token_count > MAX_SEQ_LENGTH:
            skipped += 1
            continue
        formatted.append({"text": text})

    print(f"Formatted: {len(formatted)}, Skipped (too long): {skipped}")

    dataset = Dataset.from_list(formatted)
    split = dataset.train_test_split(test_size=0.1, seed=42)
    train_dataset = split["train"]
    eval_dataset = split["test"]
    print(f"Train: {len(train_dataset)}, Eval: {len(eval_dataset)}")

    # Load model
    print(f"\nLoading {MODEL_NAME} with 4-bit quantization...")
    model = AutoModelForCausalLM.from_pretrained(
        MODEL_NAME,
        quantization_config=bnb_config,
        device_map="auto",
        trust_remote_code=True,
        torch_dtype=torch.bfloat16,
        attn_implementation="sdpa",
    )
    model = prepare_model_for_kbit_training(model)

    mem_used = torch.cuda.memory_allocated() / 1e9
    print(f"Model loaded. GPU memory: {mem_used:.1f} GB")

    # LoRA - conservative rank
    print(f"\nConfiguring LoRA (rank={LORA_RANK}, alpha={LORA_ALPHA})...")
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

    batch_size = 1  # Small dataset, small batch

    training_args = SFTConfig(
        output_dir=str(OUTPUT_DIR),
        num_train_epochs=NUM_EPOCHS,
        per_device_train_batch_size=batch_size,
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
        packing=False,  # No packing - each example is a full long-form answer
        dataset_text_field="text",
        report_to="none",
        optim="paged_adamw_8bit",
        max_grad_norm=1.0,
        seed=42,
    )

    print("\nStarting training...")
    trainer = SFTTrainer(
        model=model,
        args=training_args,
        train_dataset=train_dataset,
        eval_dataset=eval_dataset,
        processing_class=tokenizer,
    )

    train_result = trainer.train()

    # Save
    adapter_path = OUTPUT_DIR / "final_adapter"
    print(f"\nSaving adapter to {adapter_path}...")
    trainer.save_model(str(adapter_path))
    tokenizer.save_pretrained(str(adapter_path))

    metrics = train_result.metrics
    eval_metrics = trainer.evaluate()
    metrics["eval_loss_final"] = eval_metrics.get("eval_loss", "N/A")

    with open(OUTPUT_DIR / "training_metrics.json", "w") as f:
        json.dump(metrics, f, indent=2)

    config = {
        "model": MODEL_NAME,
        "dataset": str(DATASET_PATH),
        "dataset_size": len(formatted),
        "lora_rank": LORA_RANK,
        "lora_alpha": LORA_ALPHA,
        "learning_rate": LEARNING_RATE,
        "num_epochs": NUM_EPOCHS,
        "max_seq_length": MAX_SEQ_LENGTH,
        "gradient_accumulation_steps": GRADIENT_ACCUMULATION_STEPS,
    }
    with open(OUTPUT_DIR / "training_config.json", "w", encoding="utf-8") as f:
        json.dump(config, f, ensure_ascii=False, indent=2)

    print(f"\n{'='*60}")
    print("Training Complete!")
    print(f"  Train loss: {metrics.get('train_loss', 'N/A')}")
    print(f"  Eval loss:  {metrics.get('eval_loss_final', 'N/A')}")
    print(f"  Runtime:    {metrics.get('train_runtime', 0)/60:.1f} min")
    print(f"{'='*60}")

    del model, trainer
    torch.cuda.empty_cache()


if __name__ == "__main__":
    main()
