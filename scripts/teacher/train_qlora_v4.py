#!/usr/bin/env python3
"""Stage 2 (v4): QLoRA 파인튜닝 — 할루시네이션 감소 / RAG-aligned 답변.

v3 와 동일한 보수적 하이퍼파라미터 (rank=16, lr=5e-6, epoch=1) 를 사용하여
RAG/검증 친화적 답변 스타일을 강화한다.

데이터셋: data/training/telecom_qa_v4.jsonl
  (스크립트: scripts/teacher/build_dataset_v4.py)

핵심 변화 vs v3:
- 신규 도메인 커버리지 추가 (MCPTT/PS-LTE, NR-U, NTN, V2X, Energy Saving)
- Hallucination-resistant 응답 패턴 학습 ("X는 공식 규격에서 확인 안 됨" / 출처 인용)
- Korean 회사명 (KEPCO/KORAIL/Qubicom) 약어 오인 방지

출력: data/training/qlora_output_v4/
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

# Base = v3 merged model — incremental learning on top of v3 (avoids re-downloading 65GB)
MODEL_NAME = "data/training/qwen3-32b-telecom-merged-v3"
DATASET_PATH = Path("data/training/telecom_qa_v4.jsonl")
OUTPUT_DIR = Path("data/training/qlora_output_v4")
OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

# Conservative hyperparameters (same as v3 baseline, per user spec)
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
    "관련 표준 문서 번호를 인용하고, 필요시 계산 과정을 포함합니다. "
    "확실하지 않은 약어·수치는 만들지 말고 '확인되지 않습니다'라고 답하세요."
)


def main() -> int:
    print("=" * 60)
    print("Stage 2 (v4): Hallucination-resistant QLoRA Fine-tuning")
    print(f"  rank={LORA_RANK}, lr={LEARNING_RATE}, epochs={NUM_EPOCHS}")
    print(f"  dataset: {DATASET_PATH}")
    print("=" * 60)

    if not torch.cuda.is_available():
        print("ERROR: CUDA not available!")
        return 1

    gpu_name = torch.cuda.get_device_name(0)
    gpu_mem = torch.cuda.get_device_properties(0).total_memory / 1e9
    print(f"GPU: {gpu_name} ({gpu_mem:.1f} GB)")

    # Dataset
    print("\nLoading dataset...")
    data = []
    with DATASET_PATH.open(encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                item = json.loads(line)
                if "instruction" in item and "output" in item:
                    data.append(item)
            except json.JSONDecodeError:
                continue
    print(f"Loaded {len(data)} examples")
    if not data:
        print("ERROR: empty dataset")
        return 1
    lengths = [len(d["output"]) for d in data]
    print(f"Output lengths: min={min(lengths)}, avg={sum(lengths)//len(lengths)}, max={max(lengths)}")

    # Quantization
    print("\nConfiguring 4-bit quantization (NF4)...")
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

    # Format dataset using chat template
    print("Formatting dataset with chat template...")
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

    # Load base model
    print(f"\nLoading {MODEL_NAME}...")
    model = AutoModelForCausalLM.from_pretrained(
        MODEL_NAME,
        quantization_config=bnb_config,
        device_map="auto",
        trust_remote_code=True,
        torch_dtype=torch.bfloat16,
        attn_implementation="sdpa",
    )
    model = prepare_model_for_kbit_training(model)
    print(f"Model loaded. GPU mem: {torch.cuda.memory_allocated()/1e9:.1f} GB")

    # LoRA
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
    metrics["eval_loss_final"] = eval_metrics.get("eval_loss", None)

    with (OUTPUT_DIR / "training_metrics.json").open("w") as f:
        json.dump(metrics, f, indent=2)

    config = {
        "model": MODEL_NAME,
        "dataset": str(DATASET_PATH),
        "dataset_size": len(formatted),
        "lora_rank": LORA_RANK,
        "lora_alpha": LORA_ALPHA,
        "lr": LEARNING_RATE,
        "epochs": NUM_EPOCHS,
    }
    with (OUTPUT_DIR / "config.json").open("w") as f:
        json.dump(config, f, indent=2)

    print(f"\nTraining complete. Adapter at: {adapter_path}")
    print(f"Eval loss: {metrics.get('eval_loss_final')}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
