# -*- coding: utf-8 -*-
"""신규 필터 8B → FP8_DYNAMIC 저장식 양자화 (Cutlass, 보정 불필요). quant_venv 실행."""
import os
os.environ.setdefault("HF_HUB_OFFLINE", "1"); os.environ.setdefault("TRANSFORMERS_OFFLINE", "1")
T = "data/training"
MODEL = f"{T}/qwen3-8b-student-merged-allcleanfilt-r32e2-dpo"
OUT   = f"{T}/qwen3-8b-student-merged-allcleanfilt-r32e2-dpo-fp8"
try:
    from llmcompressor import oneshot
except ImportError:
    from llmcompressor.transformers import oneshot
from llmcompressor.modifiers.quantization import QuantizationModifier
print(f"모델: {MODEL}\n출력: {OUT}")
recipe = QuantizationModifier(targets="Linear", scheme="FP8_DYNAMIC", ignore=["lm_head"])
oneshot(model=MODEL, recipe=recipe, output_dir=OUT)
print("✅ 양자화 완료 →", OUT)
