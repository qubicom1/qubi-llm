#!/usr/bin/env python3
"""Stage 2 (Student v1): Qwen3-4B QLoRA — distillation 50K → Student.

배경: [[project_student_build]] Task 3.
- Base: Qwen/Qwen3-4B (teacher 계열 일치, 호환성·안정성 우선)
- Dataset: dataset_v1_{train,eval}.jsonl (Task 2 산출, 61,912 → 55,722/3,095)
- Hyperparameter: v5 검증값 그대로 (lr=5e-6, rank=16, alpha=32, 1 epoch)
- 시스템 프롬프트 v5 그대로 (변수 최소화·일관성 우선)
- **loss curve 기록 필수** — v2/v3 조정 근거 + 대외 보고 자료

⚠️ 안전 가드: 같은 GPU 를 쓰는 다른 서비스가 없을 때만 실행.
   환경변수 STUDENT_V1_TRAIN_OK=yes 설정 후에만 학습 시작.

Usage (Ollama 이전 후):
    STUDENT_V1_TRAIN_OK=yes  CUDA_VISIBLE_DEVICES=0 \
        python3 scripts/student/train_sft.py
    # 학습 중간 산출:
    #   qlora_output_student_v1/loss_curve.csv     (스텝별 loss/lr/eval_loss)
    #   qlora_output_student_v1/loss_curve.json    (동일 데이터, 그래프용)
    #   qlora_output_student_v1/checkpoint-*/      (정기 저장)
    #   qlora_output_student_v1/final/             (학습 후 LoRA 어댑터)
"""

from __future__ import annotations

import csv
import json
import os
import sys
import time
from pathlib import Path

import torch

from datasets import Dataset
from peft import LoraConfig, get_peft_model, prepare_model_for_kbit_training
from transformers import AutoModelForCausalLM, AutoTokenizer, BitsAndBytesConfig, TrainerCallback
from trl import SFTConfig, SFTTrainer

import sys as _sys
from pathlib import Path as _Path
_sys.path.insert(0, str(_Path(__file__).resolve().parents[1] / "common"))
import qwen35_compat  # Qwen3.5 계열 분기 (Qwen3 에는 영향 없음)

# ---------- 경로 / 모델 ----------
PROJECT_ROOT = Path(__file__).resolve().parents[2]
BASE_MODEL = os.environ.get("STUDENT_BASE_MODEL", "Qwen/Qwen3-4B")

# 데이터셋 버전 파라미터화 — STUDENT_DATASET=v2 면 dataset_v2_* 를 읽고
# qlora_output_student_v2 로 출력(기본 v1, 하위호환). 경로를 직접 지정하려면
# STUDENT_TRAIN_PATH / STUDENT_EVAL_PATH / STUDENT_OUTPUT_DIR 로 개별 override.
DATASET_TAG = os.environ.get("STUDENT_DATASET", "v1")
_TRAIN_DIR = PROJECT_ROOT / "data" / "training"
_DEF_TRAIN = _TRAIN_DIR / f"dataset_{DATASET_TAG}_train.jsonl"
_DEF_EVAL = _TRAIN_DIR / f"dataset_{DATASET_TAG}_eval.jsonl"
_DEF_OUT = _TRAIN_DIR / f"qlora_output_student_{DATASET_TAG}"
TRAIN_PATH = Path(os.environ.get("STUDENT_TRAIN_PATH", _DEF_TRAIN))
EVAL_PATH = Path(os.environ.get("STUDENT_EVAL_PATH", _DEF_EVAL))
OUTPUT_DIR = Path(os.environ.get("STUDENT_OUTPUT_DIR", _DEF_OUT))
LOSS_CSV   = OUTPUT_DIR / "loss_curve.csv"
LOSS_JSON  = OUTPUT_DIR / "loss_curve.json"

# ---------- Hyperparameters (사용자 확정: v5 검증값) ----------
LORA_RANK = int(os.environ.get("STUDENT_LORA_RANK", "16"))
LORA_ALPHA = int(os.environ.get("STUDENT_LORA_ALPHA", str(2 * LORA_RANK)))
LORA_DROPOUT = 0.05
TARGET_MODULES = ["q_proj", "k_proj", "v_proj", "o_proj", "gate_proj", "up_proj", "down_proj"]
LEARNING_RATE = 5e-6
NUM_EPOCHS = int(os.environ.get("STUDENT_EPOCHS", "1"))
MAX_SEQ_LENGTH = 4096
GRADIENT_ACCUMULATION_STEPS = 4
WARMUP_STEPS = 10
# 평가 1회 = eval 건수 / 약 6 samples/s. 16만건 학습(40K step)에 250 간격이면
# 161회 × 5.6분 = 15시간이 평가로만 나간다. 학습셋 크기에 맞춰 env 로 조정할 것.
EVAL_STEPS = int(os.environ.get("STUDENT_EVAL_STEPS", "250"))
SAVE_STEPS = int(os.environ.get("STUDENT_SAVE_STEPS", "1000"))


# ============================================================
# Loss Curve 콜백 — TrainerCallback 으로 step 별 loss/lr/eval 기록
# ============================================================
class LossCurveCallback(TrainerCallback):
    """매 logging step 마다 한 줄씩 CSV + JSON 누적.

    기록 항목: step, epoch, train_loss, eval_loss, learning_rate, grad_norm, wall_seconds
    on_log 한 곳에서 train/eval 둘 다 잡음 (eval_log 는 'eval_loss' 키로 들어옴).
    """

    def __init__(self, csv_path: Path, json_path: Path) -> None:
        self.csv_path = csv_path
        self.json_path = json_path
        self.records: list[dict] = []
        self._t0 = time.time()
        # 헤더 작성 (덮어쓰기 시작)
        csv_path.parent.mkdir(parents=True, exist_ok=True)
        with csv_path.open("w", encoding="utf-8", newline="") as f:
            w = csv.writer(f)
            w.writerow(["step", "epoch", "train_loss", "eval_loss",
                        "learning_rate", "grad_norm", "wall_seconds"])
        # 빈 JSON 으로 초기화
        json_path.write_text(json.dumps({"records": []}, ensure_ascii=False), encoding="utf-8")

    def on_log(self, args, state, control, logs=None, **kwargs):
        if not logs:
            return
        rec = {
            "step":           state.global_step,
            "epoch":          round(float(logs.get("epoch", state.epoch or 0.0)), 4),
            "train_loss":     logs.get("loss"),         # train log 시 들어옴
            "eval_loss":      logs.get("eval_loss"),    # eval log 시 들어옴
            "learning_rate":  logs.get("learning_rate"),
            "grad_norm":      logs.get("grad_norm"),
            "wall_seconds":   round(time.time() - self._t0, 1),
        }
        # 의미 있는 줄만(전부 None 인 logs 는 skip)
        if all(v is None for k, v in rec.items() if k not in ("step", "epoch", "wall_seconds")):
            return
        self.records.append(rec)
        # CSV append (실패해도 학습은 계속 — 중간 저장 우선)
        try:
            with self.csv_path.open("a", encoding="utf-8", newline="") as f:
                w = csv.writer(f)
                w.writerow([rec["step"], rec["epoch"],
                            rec["train_loss"] if rec["train_loss"] is not None else "",
                            rec["eval_loss"]  if rec["eval_loss"]  is not None else "",
                            rec["learning_rate"] if rec["learning_rate"] is not None else "",
                            rec["grad_norm"] if rec["grad_norm"] is not None else "",
                            rec["wall_seconds"]])
        except Exception as e:
            print(f"  ⚠ loss CSV 쓰기 실패: {e}", file=sys.stderr)
        # JSON 은 종료 시점에 한 번에 — on_train_end 에서 처리

    def on_train_end(self, args, state, control, **kwargs):
        try:
            self.json_path.write_text(
                json.dumps({"records": self.records,
                            "total_steps": state.global_step,
                            "wall_seconds_total": round(time.time() - self._t0, 1)},
                           ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
            print(f"  loss curve 저장: {self.csv_path.name} / {self.json_path.name} "
                  f"({len(self.records)} 레코드)")
        except Exception as e:
            print(f"  ⚠ loss JSON 쓰기 실패: {e}", file=sys.stderr)


# ============================================================
# 데이터셋 로드/포맷
# ============================================================
def load_split(path: Path, tokenizer, max_len: int) -> tuple[Dataset, int]:
    if not path.exists():
        raise FileNotFoundError(f"dataset 없음: {path} — 먼저 scripts/build_dataset_{DATASET_TAG}.py 실행")
    raw = []
    with path.open(encoding="utf-8") as f:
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
    formatted = []
    skipped = 0
    for item in raw:
        text = tokenizer.apply_chat_template(
            item["messages"], tokenize=False, add_generation_prompt=False,
        )
        if len(tokenizer.encode(text)) > max_len:
            skipped += 1
            continue
        formatted.append({"text": text})
    return Dataset.from_list(formatted), skipped


# ============================================================
# Main
# ============================================================
def main() -> int:
    # --- 안전 가드: Ollama 이전 전 실수 실행 차단 ---
    if os.environ.get("STUDENT_V1_TRAIN_OK") != "yes":
        print("⛔ 안전 가드: 환경변수 STUDENT_V1_TRAIN_OK=yes 가 필요합니다.")
        print("   사유: [[project_student_build]] 결정에 따라 Ollama analyst 별도 서버")
        print("        이전 완료 후에만 학습 시작 (32B vLLM 과 GPU 경합 회피).")
        print("   진행하려면:")
        print("     STUDENT_V1_TRAIN_OK=yes python3 scripts/student/train_sft.py")
        return 2

    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    print("=" * 64)
    print(f"Stage 2 (Student {DATASET_TAG}): Qwen3-4B QLoRA on dataset_{DATASET_TAG}")
    print(f"  base   : {BASE_MODEL}")
    print(f"  train  : {TRAIN_PATH.name}")
    print(f"  eval   : {EVAL_PATH.name}")
    print(f"  out    : {OUTPUT_DIR}")
    print(f"  rank={LORA_RANK}, alpha={LORA_ALPHA}, lr={LEARNING_RATE}, "
          f"epochs={NUM_EPOCHS}, max_seq={MAX_SEQ_LENGTH}")
    print(f"  loss curve: {LOSS_CSV.name} + {LOSS_JSON.name}")
    print("=" * 64)

    if not torch.cuda.is_available():
        print("ERROR: CUDA unavailable")
        return 1
    print(f"GPU: {torch.cuda.get_device_name(0)} "
          f"({torch.cuda.get_device_properties(0).total_memory/1e9:.1f}GB) "
          f"CUDA_VISIBLE_DEVICES={os.environ.get('CUDA_VISIBLE_DEVICES','unset')}")

    # 1) Tokenizer (Qwen3-4B 의 chat template 사용 — v5 dataset 의 system/user/assistant 와 동일)
    tokenizer = AutoTokenizer.from_pretrained(
        BASE_MODEL, trust_remote_code=True, padding_side="right",
    )
    if tokenizer.pad_token is None:
        tokenizer.pad_token = tokenizer.eos_token

    # 2) Dataset (Task 2 의 사전 분할 사용 — random split 안 함)
    print("\nDataset 로드/포맷 중…")
    train_ds, train_skip = load_split(TRAIN_PATH, tokenizer, MAX_SEQ_LENGTH)
    eval_ds,  eval_skip  = load_split(EVAL_PATH,  tokenizer, MAX_SEQ_LENGTH)
    print(f"  train: {len(train_ds)} (길이초과 skip {train_skip})")
    print(f"  eval : {len(eval_ds)} (길이초과 skip {eval_skip})")
    if len(train_ds) < 1000:
        print(f"ERROR: train 너무 적음 ({len(train_ds)})")
        return 1

    # 3) 4-bit quantization (Qwen3-4B → 학습 시 VRAM ~5-7GB 예상)
    bnb_config = BitsAndBytesConfig(
        load_in_4bit=True,
        bnb_4bit_quant_type="nf4",
        bnb_4bit_compute_dtype=torch.bfloat16,
        bnb_4bit_use_double_quant=True,
    )

    print(f"\nBase model 로드 중 ({BASE_MODEL}, 4-bit)…")
    # Qwen3.5 는 vLLM 이 ForCausalLM 을 못 읽고(ForConditionalGeneration 만 지원),
    # 선형 어텐션 24개 층의 투영 이름도 q/k/v/o_proj 가 아니다. 아래에서 분기한다.
    _model_cls, _targets = qwen35_compat.prepare(BASE_MODEL, TARGET_MODULES)
    _is35 = _targets is not TARGET_MODULES

    model = _model_cls.from_pretrained(
        BASE_MODEL,
        quantization_config=bnb_config,
        device_map="auto",
        trust_remote_code=True,
        torch_dtype=torch.bfloat16,
        **({} if _is35 else {"attn_implementation": "sdpa"}),
    )
    model = prepare_model_for_kbit_training(model)
    print(f"  GPU mem after base: {torch.cuda.memory_allocated()/1e9:.1f} GB")

    # 4) LoRA
    lora_config = LoraConfig(
        r=LORA_RANK,
        lora_alpha=LORA_ALPHA,
        lora_dropout=LORA_DROPOUT,
        target_modules=_targets,
        bias="none",
        task_type="CAUSAL_LM",
    )
    model = get_peft_model(model, lora_config)
    trainable, total = model.get_nb_trainable_parameters()
    print(f"  trainable: {trainable:,} / {total:,} ({100*trainable/total:.3f}%)")

    # 5) TrainingArguments — v5 와 동일 구조. step-based eval/save (4B 라 epoch=1 이지만 중간 측정 위해)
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
        logging_steps=10,           # train_loss 기록 빈도 (LossCurveCallback 가 받음)
        eval_strategy="steps",
        eval_steps=EVAL_STEPS,
        save_strategy="steps",
        save_steps=SAVE_STEPS,
        save_total_limit=3,
        load_best_model_at_end=False,
        bf16=True,
        gradient_checkpointing=True,
        gradient_checkpointing_kwargs={"use_reentrant": False},
        max_length=MAX_SEQ_LENGTH,
        packing=False,
        dataset_text_field="text",
        report_to="none",            # tensorboard/wandb 비활성 — 자체 콜백으로 충분
        push_to_hub=False,
    )

    trainer = SFTTrainer(
        model=model,
        args=training_args,
        train_dataset=train_ds,
        eval_dataset=eval_ds,
        processing_class=tokenizer,
        callbacks=[LossCurveCallback(LOSS_CSV, LOSS_JSON)],
    )

    print("\n학습 시작…")
    # 학습 산출물에 '무엇으로 학습했는지' 를 내용 해시로 남긴다.
    # 경로 이름만으로는 재현이 안 된다 — 실제로 allclean_sft_train.jsonl 이 두 모델
    # 학습 사이에 덮어써져, 배포 8B 가 무엇을 학습했는지 지금 확인할 수 없다.
    try:
        import dataset_manifest as _dm
        _dm.cmd_write(str(OUTPUT_DIR), [str(TRAIN_PATH), str(EVAL_PATH)])
    except Exception as _e:
        print(f"  [경고] 매니페스트 기록 실패: {{_e}}")

    # 중단 후 재개: 체크포인트에는 adapter + optimizer + scheduler + RNG 가 모두 들어
    # 있으므로 마지막 저장 지점부터 정확히 이어갈 수 있다. 인자 없이 train() 을 부르면
    # 체크포인트가 있어도 무시하고 처음부터 다시 도니 반드시 넘겨야 한다.
    # STUDENT_RESUME=no 로 끄고, 특정 경로를 주면 그 체크포인트를 쓴다.
    _resume = os.environ.get("STUDENT_RESUME", "auto")
    _ckpt = None
    if _resume == "auto":
        try:
            from transformers.trainer_utils import get_last_checkpoint
            if os.path.isdir(str(OUTPUT_DIR)):
                _ckpt = get_last_checkpoint(str(OUTPUT_DIR))
        except Exception as _e:
            print(f"  [경고] 체크포인트 탐색 실패: {{_e}}")
    elif _resume not in ("no", ""):
        _ckpt = _resume
    if _ckpt:
        print(f"  ▶ 체크포인트에서 재개: {{_ckpt}}")
    else:
        print("  ▶ 처음부터 학습 (재개할 체크포인트 없음)")
    trainer.train(resume_from_checkpoint=_ckpt)

    # 6) Save adapter
    final_dir = OUTPUT_DIR / "final"
    trainer.save_model(str(final_dir))
    tokenizer.save_pretrained(str(final_dir))
    print(f"Saved adapter: {final_dir}")
    print("\n다음 단계:")
    print("  1) scripts/merge_student_v1_adapter.py  — base + LoRA adapter → student_v1 merged")
    print("  2) scripts/benchmark_student_v1.py     — teacher(v5) vs student_v1 평가")
    return 0


if __name__ == "__main__":
    sys.exit(main())
