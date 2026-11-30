#!/usr/bin/env python3
"""Stage 3 (Student v2): LoRA adapter → Qwen3-4B base 와 병합 → student_v2 merged.

입력: scripts/stage2_qlora_student_v2.py (어제 6/8 학습) 가 생성한 LoRA adapter
      data/training/qlora_output_student_v2/final
출력: data/training/qwen3-4b-student-merged-v2  (vLLM 으로 바로 서빙 가능)

⚠️ 병합은 CPU 에서 수행한다. GPU 0,1 은 teacher(v5) vLLM 이 TP=2 로 점유 중이라
   GPU 병합 시 teacher OOM 위험이 있다. 4B bf16 가중치 산술은 CPU(RAM ~8GB)로 충분.

기반: scripts/merge_student_v1_adapter.py (v1 → v2 경로 변경 + CPU 병합).
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

# teacher vLLM 보호: 이 스크립트는 GPU 를 절대 쓰지 않는다.
os.environ.setdefault("CUDA_VISIBLE_DEVICES", "")
# base 모델 로컬 캐시 위치

import torch

from peft import PeftModel
from transformers import AutoModelForCausalLM, AutoTokenizer

import sys as _sys
from pathlib import Path as _Path
_sys.path.insert(0, str(_Path(__file__).resolve().parents[1] / "common"))
import qwen35_compat  # Qwen3.5 계열 분기 (Qwen3 에는 영향 없음)


PROJECT_ROOT = Path(__file__).resolve().parents[2]
BASE_MODEL   = os.environ.get("STUDENT_BASE_MODEL", "Qwen/Qwen3-4B")
ADAPTER_PATH = Path(os.environ.get("STUDENT_ADAPTER_PATH", str(PROJECT_ROOT / "data" / "training" / "qlora_output_student_v2" / "final")))
MERGED_PATH  = Path(os.environ.get("STUDENT_MERGED_PATH", str(PROJECT_ROOT / "data" / "training" / "qwen3-4b-student-merged-v2")))


def main() -> int:
    if not ADAPTER_PATH.exists():
        print(f"ERROR: adapter 없음: {ADAPTER_PATH}")
        return 1
    if MERGED_PATH.exists() and any(MERGED_PATH.iterdir()):
        print(f"ERROR: 출력 경로가 이미 비어있지 않음: {MERGED_PATH}")
        print("  → 의도적 재병합이라면 디렉토리 먼저 제거 후 재실행")
        return 1

    # Qwen3.5 는 ForConditionalGeneration 으로 저장해야 vLLM 이 읽는다.
    _model_cls = qwen35_compat.model_class(BASE_MODEL)
    qwen35_compat.patch_kernels()
    print(f"Loading base (CPU): {BASE_MODEL} [{_model_cls.__name__}]")
    base = _model_cls.from_pretrained(
        BASE_MODEL,
        torch_dtype=torch.bfloat16,
        device_map="cpu",
        low_cpu_mem_usage=True,
        trust_remote_code=True,
    )
    print("  base 로드 완료 (CPU)")

    print(f"Loading adapter: {ADAPTER_PATH}")
    model = PeftModel.from_pretrained(base, str(ADAPTER_PATH))
    print("Merging…")
    merged = model.merge_and_unload()
    print("  병합 완료")

    MERGED_PATH.mkdir(parents=True, exist_ok=True)
    print(f"Saving: {MERGED_PATH}")
    merged.save_pretrained(str(MERGED_PATH), safe_serialization=True)

    # 학습 때 쓴 tokenizer/chat_template 를 그대로 보존 (adapter final 디렉토리 우선)
    tok_src = ADAPTER_PATH if (ADAPTER_PATH / "tokenizer.json").exists() else BASE_MODEL
    print(f"Saving tokenizer from: {tok_src}")
    tokenizer = AutoTokenizer.from_pretrained(str(tok_src), trust_remote_code=True)
    tokenizer.save_pretrained(str(MERGED_PATH))

    # 멀티모달 아키텍처(Qwen3.5 등)는 vLLM 이 image/video processor 설정을 요구한다.
    # tokenizer.save_pretrained 는 이것들을 쓰지 않으므로 base 에서 그대로 복사한다.
    # 없으면 vLLM 이 "Can't load image processor" 로 적재를 거부한다.
    try:
        from transformers.utils import cached_file
        import shutil as _shutil
        for _fn in ("preprocessor_config.json", "video_preprocessor_config.json",
                    "merges.txt", "vocab.json"):
            if (MERGED_PATH / _fn).exists():
                continue
            _src = None
            _bp = Path(BASE_MODEL)
            if _bp.is_dir() and (_bp / _fn).exists():
                _src = _bp / _fn
            else:
                try:
                    _src = Path(cached_file(BASE_MODEL, _fn))
                except Exception:
                    _src = None
            if _src and Path(_src).exists():
                _shutil.copyfile(_src, MERGED_PATH / _fn)
                print(f"  base 에서 복사: {_fn}")
    except Exception as _e:
        print(f"  [경고] 프로세서 파일 복사 실패: {_e}")

    # chat_template.jinja 가 adapter 에 따로 있으면 함께 복사
    src_tmpl = ADAPTER_PATH / "chat_template.jinja"
    if src_tmpl.exists():
        (MERGED_PATH / "chat_template.jinja").write_text(
            src_tmpl.read_text(encoding="utf-8"), encoding="utf-8"
        )

    print(f"✅ Student v2 merged: {MERGED_PATH}")
    print("다음: teacher(v5) vs student_v2 벤치마크")
    return 0


if __name__ == "__main__":
    sys.exit(main())
