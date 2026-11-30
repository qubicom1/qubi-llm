#!/usr/bin/env python3
"""9B 증류 SFT: 운영 형식(prompt-completion) + enable_thinking=False + 답 부분만 손실.
찾은 함정 둘을 피한다: (1) 옛 SFT 는 프롬프트까지 손실에 넣고 (2) 생각 칸이 열린 틀로 학습했다.
  base = 원본 Qwen3.5-9B,  data = build_sft.py 출력
env: SFT_BASE SFT_TRAIN_PATH SFT_EVAL_PATH SFT_OUTPUT_DIR SFT_LR(5e-5) SFT_EPOCHS(2) SFT_LORA_RANK(32)
     SFT_MAX_LENGTH(6144) SFT_GA(8) SFT_EVAL_STEPS(50) SFT_SAVE_STEPS(50) SFT_RESUME(auto)
--check : 토크나이저만 — 프롬프트 렌더가 전체 렌더의 앞부분과 같은지, 경계 텍스트, 길이 분포 확인(GPU 안 씀)
안전 가드: STUDENT_V1_TRAIN_OK=yes"""
from __future__ import annotations
import os, sys, json
from pathlib import Path

BASE = os.environ["SFT_BASE"]
TRAIN = Path(os.environ["SFT_TRAIN_PATH"]); EVAL = Path(os.environ["SFT_EVAL_PATH"])
OUT = Path(os.environ.get("SFT_OUTPUT_DIR", "data/training/qlora_sft_student_9b_pf_sft"))
LR = float(os.environ.get("SFT_LR", "5e-5")); EPOCHS = float(os.environ.get("SFT_EPOCHS", "2"))
RANK = int(os.environ.get("SFT_LORA_RANK", "32")); ALPHA = int(os.environ.get("SFT_LORA_ALPHA", str(2 * RANK)))
MAXLEN = int(os.environ.get("SFT_MAX_LENGTH", "6144")); GA = int(os.environ.get("SFT_GA", "8"))
CHECK = "--check" in sys.argv
KEEP = {"prompt", "completion", "chat_template_kwargs"}


def load(path, tok):
    rows, skip = [], 0
    for l in open(path, encoding="utf-8"):
        if not l.strip():
            continue
        r = json.loads(l)
        kw = r.get("chat_template_kwargs", {})
        full = tok.apply_chat_template(r["prompt"] + r["completion"], tokenize=False, **kw)
        if len(tok(full)["input_ids"]) > MAXLEN:
            skip += 1; continue
        rows.append({k: r[k] for k in KEEP})
    return rows, skip


def main():
    from transformers import AutoTokenizer
    tok = AutoTokenizer.from_pretrained(BASE, trust_remote_code=True)
    if tok.pad_token is None:
        tok.pad_token = tok.eos_token
    tr, s1 = load(TRAIN, tok); ev, s2 = load(EVAL, tok)
    print(f"데이터 train {len(tr)} (길이 초과 뺌 {s1}) / eval {len(ev)} (뺌 {s2})", flush=True)

    if CHECK:
        bad, lens = 0, []
        for r in tr[:200]:
            kw = r["chat_template_kwargs"]
            p = tok.apply_chat_template(r["prompt"], tokenize=False, add_generation_prompt=True, **kw)
            f = tok.apply_chat_template(r["prompt"] + r["completion"], tokenize=False, **kw)
            pi, fi = tok(p)["input_ids"], tok(f)["input_ids"]
            if fi[:len(pi)] != pi:
                bad += 1
            lens.append((len(pi), len(fi) - len(pi)))
        r = tr[0]; kw = r["chat_template_kwargs"]
        p = tok.apply_chat_template(r["prompt"], tokenize=False, add_generation_prompt=True, **kw)
        f = tok.apply_chat_template(r["prompt"] + r["completion"], tokenize=False, **kw)
        print(f"앞부분 불일치 {bad}/{min(200, len(tr))}")
        print("프롬프트 끝 ⟨" + p[-60:].replace("\n", "⏎") + "⟩")
        print("답 시작 ⟨" + f[len(p):len(p) + 60].replace("\n", "⏎") + "⟩  답 끝 ⟨" + f[-40:].replace("\n", "⏎") + "⟩")
        lp = sorted(a for a, _ in lens); lc = sorted(b for _, b in lens)
        print(f"프롬프트 토큰 중앙 {lp[len(lp)//2]} 최대 {lp[-1]} | 답 토큰 중앙 {lc[len(lc)//2]} 최대 {lc[-1]}")
        return 0

    if os.environ.get("STUDENT_V1_TRAIN_OK") != "yes":
        print("⛔ 안전 가드: STUDENT_V1_TRAIN_OK=yes 필요"); return 1
    import torch
    from datasets import Dataset
    from transformers import BitsAndBytesConfig
    from peft import LoraConfig
    from trl import SFTTrainer, SFTConfig
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "common"))
    import qwen35_compat

    print("=" * 60)
    print(f"SFT 증류 — base={Path(BASE).name} out={OUT}")
    print(f"  lr={LR} epochs={EPOCHS} r={RANK} α={ALPHA} max_len={MAXLEN} GA={GA} CUDA={os.environ.get('CUDA_VISIBLE_DEVICES', 'unset')}")
    print("=" * 60, flush=True)
    cfg = SFTConfig(
        output_dir=str(OUT), per_device_train_batch_size=1, per_device_eval_batch_size=1,
        gradient_accumulation_steps=GA, learning_rate=LR, num_train_epochs=EPOCHS,
        weight_decay=0.01, warmup_ratio=0.05, lr_scheduler_type="cosine", logging_steps=10,
        eval_strategy="steps", eval_steps=int(os.environ.get("SFT_EVAL_STEPS", "50")),
        save_strategy="steps", save_steps=int(os.environ.get("SFT_SAVE_STEPS", "50")), save_total_limit=3,
        bf16=True, gradient_checkpointing=True, gradient_checkpointing_kwargs={"use_reentrant": False},
        max_length=MAXLEN, packing=False, completion_only_loss=True, report_to="none", seed=42)
    bnb = BitsAndBytesConfig(load_in_4bit=True, bnb_4bit_quant_type="nf4",
                             bnb_4bit_compute_dtype=torch.bfloat16, bnb_4bit_use_double_quant=True)
    _model_cls, _targets = qwen35_compat.prepare(BASE, ["q_proj", "k_proj", "v_proj", "o_proj", "gate_proj", "up_proj", "down_proj"])
    print("Base 로드 중 (4-bit)…", flush=True)
    model = _model_cls.from_pretrained(BASE, quantization_config=bnb, device_map="auto",
                                       trust_remote_code=True, dtype=torch.bfloat16)
    lora = LoraConfig(r=RANK, lora_alpha=ALPHA, lora_dropout=0.05, bias="none", task_type="CAUSAL_LM",
                      target_modules=_targets)
    trainer = SFTTrainer(model=model, args=cfg, train_dataset=Dataset.from_list(tr), eval_dataset=Dataset.from_list(ev),
                         processing_class=tok, peft_config=lora)
    try:
        import dataset_manifest as _dm
        _dm.cmd_write(str(OUT), [str(TRAIN), str(EVAL)])
    except Exception as _e:
        print(f"  [경고] 매니페스트 기록 실패: {_e}")
    _resume = os.environ.get("SFT_RESUME", "auto"); _ckpt = None
    if _resume == "auto" and OUT.is_dir():
        from transformers.trainer_utils import get_last_checkpoint
        _ckpt = get_last_checkpoint(str(OUT))
    elif _resume not in ("auto", "no", ""):
        _ckpt = _resume
    print(f"  ▶ {'재개 ' + _ckpt if _ckpt else '처음부터'}", flush=True)
    trainer.train(resume_from_checkpoint=_ckpt)
    final = OUT / "final"
    trainer.save_model(str(final)); tok.save_pretrained(str(final))
    print(f"✅ SFT adapter 저장: {final}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
