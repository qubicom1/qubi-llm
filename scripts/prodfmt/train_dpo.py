#!/usr/bin/env python3
"""Stage 3 (Student v2clean): DPO 거절 학습.

클린 SFT(qwen3-4b-student-merged-v2clean)로도 안 잡힌 "근거 없으면 거절"을
DPO 선호쌍으로 교정한다. base 위에 QLoRA adapter 로 거절 행동을 얹는다.

  base   = qwen3-4b-student-merged-v2clean
  data   = data/training/dpo_pairs_{train,eval}.jsonl  (3,000쌍, 거절40/답60)
  출력   = qlora_dpo_student_v2clean/final  (adapter)

안전 가드: STUDENT_V1_TRAIN_OK=yes 필요.
env override: DPO_BASE / DPO_OUTPUT_DIR / DPO_LR / DPO_BETA / DPO_EPOCHS
"""
from __future__ import annotations
import os, sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]
TRAIN_DIR = PROJECT_ROOT / "data" / "training"
BASE  = os.environ.get("DPO_BASE", str(TRAIN_DIR / "qwen3-4b-student-merged-v2clean"))
TRAIN = Path(os.environ.get("DPO_TRAIN_PATH", str(TRAIN_DIR / "dpo_pairs_train.jsonl")))
EVAL  = Path(os.environ.get("DPO_EVAL_PATH", str(TRAIN_DIR / "dpo_pairs_eval.jsonl")))
OUT   = Path(os.environ.get("DPO_OUTPUT_DIR", str(TRAIN_DIR / "qlora_dpo_student_v2clean")))
LR      = float(os.environ.get("DPO_LR", "5e-6"))
BETA    = float(os.environ.get("DPO_BETA", "0.1"))
EPOCHS  = float(os.environ.get("DPO_EPOCHS", "1"))
RANK    = int(os.environ.get("DPO_LORA_RANK", "16"))
ALPHA   = int(os.environ.get("DPO_LORA_ALPHA", str(2 * RANK)))
DRY     = "--dry-run" in sys.argv


def main():
    if os.environ.get("STUDENT_V1_TRAIN_OK") != "yes":
        print("⛔ 안전 가드: STUDENT_V1_TRAIN_OK=yes 필요"); return 1

    import torch
    from datasets import load_dataset
    from transformers import AutoModelForCausalLM, AutoTokenizer, BitsAndBytesConfig
    from peft import LoraConfig
    from trl import DPOTrainer, DPOConfig

    import sys as _sys
    from pathlib import Path as _Path
    _sys.path.insert(0, str(_Path(__file__).resolve().parents[1] / "common"))
    import qwen35_compat  # Qwen3.5 계열 분기 (Qwen3 에는 영향 없음)


    print("=" * 60)
    print(f"DPO Stage3 — base={Path(BASE).name}")
    print(f"  data: {TRAIN.name} / {EVAL.name}")
    print(f"  out : {OUT}")
    print(f"  lr={LR} beta={BETA} epochs={EPOCHS}")
    print(f"  CUDA_VISIBLE_DEVICES={os.environ.get('CUDA_VISIBLE_DEVICES','unset')}")
    print("=" * 60)

    # 데이터 (prompt/chosen/rejected 만 유지)
    train_ds = load_dataset("json", data_files=str(TRAIN), split="train")
    eval_ds  = load_dataset("json", data_files=str(EVAL), split="train")
    keep = {"prompt", "chosen", "rejected", "chat_template_kwargs"}  # pf: enable_thinking=False 유지
    train_ds = train_ds.remove_columns([c for c in train_ds.column_names if c not in keep])
    eval_ds  = eval_ds.remove_columns([c for c in eval_ds.column_names if c not in keep])
    print(f"데이터: train {len(train_ds)} / eval {len(eval_ds)}")

    cfg = DPOConfig(
        output_dir=str(OUT),
        per_device_train_batch_size=1,
        per_device_eval_batch_size=1,
        gradient_accumulation_steps=8,
        learning_rate=LR,
        num_train_epochs=EPOCHS,
        beta=BETA,
        max_length=int(os.environ.get("DPO_MAX_LENGTH", "3072")),  # pf 사본: 운영 프롬프트가 길어 env 로
        logging_steps=10,
        eval_strategy="steps",
        eval_steps=int(os.environ.get("DPO_EVAL_STEPS", "50")),
        # epoch 단위 저장은 1 epoch 학습에서 '끝나야만 산출물이 생긴다'는 뜻이라,
        # 중간에 멈추면 전부 날아간다. 9B DPO 가 25% 지점에서 사실상 수렴했는데도
        # 회수할 체크포인트가 없어 30시간을 더 돌려야 했다. step 단위로 바꾼다.
        save_strategy="steps",
        save_steps=int(os.environ.get("DPO_SAVE_STEPS", "2000")),
        save_total_limit=3,
        bf16=True,
        gradient_checkpointing=True,
        gradient_checkpointing_kwargs={"use_reentrant": False},
        warmup_ratio=0.05,
        lr_scheduler_type="cosine",
        report_to="none",
        seed=42,
    )
    if DRY:
        print("✅ dry-run: config + 데이터 검증 통과 (모델 미로드, 학습 안 함)")
        return 0

    tok = AutoTokenizer.from_pretrained(BASE, trust_remote_code=True)
    if tok.pad_token is None:
        tok.pad_token = tok.eos_token
    bnb = BitsAndBytesConfig(load_in_4bit=True, bnb_4bit_quant_type="nf4",
                             bnb_4bit_compute_dtype=torch.bfloat16,
                             bnb_4bit_use_double_quant=True)
    _base_targets = ["q_proj", "k_proj", "v_proj", "o_proj",
                     "gate_proj", "up_proj", "down_proj"]
    _model_cls, _targets = qwen35_compat.prepare(BASE, _base_targets)

    print("Base 로드 중 (4-bit)…")
    model = _model_cls.from_pretrained(
        BASE, quantization_config=bnb, device_map="auto",
        trust_remote_code=True, dtype=torch.bfloat16)
    lora = LoraConfig(
        r=RANK, lora_alpha=ALPHA, lora_dropout=0.05, bias="none", task_type="CAUSAL_LM",
        target_modules=_targets)

    trainer = DPOTrainer(
        model=model, args=cfg,
        train_dataset=train_ds, eval_dataset=eval_ds,
        processing_class=tok, peft_config=lora)
    # 학습 산출물에 '무엇으로 학습했는지' 를 내용 해시로 남긴다.
    # 경로 이름만으로는 재현이 안 된다 — 실제로 allclean_sft_train.jsonl 이 두 모델
    # 학습 사이에 덮어써져, 배포 8B 가 무엇을 학습했는지 지금 확인할 수 없다.
    try:
        import dataset_manifest as _dm
        _dm.cmd_write(str(OUT), [str(TRAIN), str(EVAL)])
    except Exception as _e:
        print(f"  [경고] 매니페스트 기록 실패: {{_e}}")

    # 중단 후 재개: 체크포인트에는 adapter + optimizer + scheduler + RNG 가 모두 들어
    # 있으므로 마지막 저장 지점부터 정확히 이어갈 수 있다. 인자 없이 train() 을 부르면
    # 체크포인트가 있어도 무시하고 처음부터 다시 도니 반드시 넘겨야 한다.
    # DPO_RESUME=no 로 끄고, 특정 경로를 주면 그 체크포인트를 쓴다.
    _resume = os.environ.get("DPO_RESUME", "auto")
    _ckpt = None
    if _resume == "auto":
        try:
            from transformers.trainer_utils import get_last_checkpoint
            if os.path.isdir(str(OUT)):
                _ckpt = get_last_checkpoint(str(OUT))
        except Exception as _e:
            print(f"  [경고] 체크포인트 탐색 실패: {{_e}}")
    elif _resume not in ("no", ""):
        _ckpt = _resume
    if _ckpt:
        print(f"  ▶ 체크포인트에서 재개: {{_ckpt}}")
    else:
        print("  ▶ 처음부터 학습 (재개할 체크포인트 없음)")
    trainer.train(resume_from_checkpoint=_ckpt)
    final = OUT / "final"
    trainer.save_model(str(final))
    tok.save_pretrained(str(final))
    print(f"✅ DPO adapter 저장: {final}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
