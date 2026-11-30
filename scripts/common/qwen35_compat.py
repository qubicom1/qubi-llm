# -*- coding: utf-8 -*-
"""Qwen3.5(선형 어텐션 하이브리드) 계열을 학습·병합·서빙까지 태우기 위한 호환층.

Qwen3 계열에는 아무 영향이 없다. is_qwen35() 가 False 면 모든 함수가 기존 동작
(AutoModelForCausalLM / 기존 TARGET_MODULES)을 그대로 돌려준다.

세 가지 함정을 처리한다.

1) causal_conv1d 1.6.2 확장이 torch 2.11 과 어긋나 순전파에서 바로 죽는다
   (RuntimeError: Cannot access data pointer of Tensor that doesn't have storage).
   모델 생성 '전에' 꺼야 transformers 의 순수 torch 폴백을 탄다. conv 는 폴백해도
   속도 영향이 거의 없다.

2) vLLM 0.22 는 Qwen3_5ForCausalLM 을 아예 모른다 — Qwen3_5ForConditionalGeneration
   만 등록돼 있다. AutoModelForCausalLM 으로 학습·병합하면 텍스트 전용 체크포인트가
   나와서 서빙 단계에서 막힌다. 그래서 학습·병합 모두 ForConditionalGeneration 으로
   한다. 비전 타워는 텍스트 배치에서 순전파를 타지 않고, 아래 3) 의 대상 이름과도
   겹치지 않아 그대로 통과한다.

3) 32층 중 24층이 선형 어텐션이라 투영 이름이 q/k/v/o_proj 가 아니라
   in_proj_qkv / in_proj_z / in_proj_a / in_proj_b / out_proj 다. 기존
   TARGET_MODULES 로는 full-attention 8층에만 어댑터가 붙고 나머지 24층은 어텐션이
   통째로 안 배운다(어댑터 128개). 확장하면 248개, trainable 86.6M 으로 현행
   Qwen3-8B(87.3M)와 거의 같아진다. 속도 대가는 0.31→0.34 s/step.

추가로, fla 는 triton 3.4 이상 3.7.1 미만 + Hopper 조합에서 gated 역전파 기울기를
틀리게 계산한다. 공유 venv 의 triton 3.6.0 은 torch/vLLM 이 고정한 버전이라 올릴 수
없어 vendor/triton-3.7.1 을 PYTHONPATH 로 얹는다(scripts/student/qwen35_env.sh). 이걸 빼먹으면
조용히 틀린 학습이 되는 게 아니라 require_triton_ok() 가 즉시 중단시킨다.
"""
from __future__ import annotations
import os

# 선형 어텐션 층의 투영들. 기존 목록에 더해서 쓴다.
LINEAR_ATTN_MODULES = ["in_proj_qkv", "in_proj_z", "in_proj_a", "in_proj_b", "out_proj"]


def is_qwen35(model_path: str) -> bool:
    """config 의 model_type 으로 판별. 실패하면 보수적으로 False."""
    try:
        from transformers import AutoConfig
        mt = getattr(AutoConfig.from_pretrained(model_path, trust_remote_code=True),
                     "model_type", "") or ""
        return mt.startswith("qwen3_5")
    except Exception:
        return False


def patch_kernels() -> None:
    """깨진 causal_conv1d 를 끄고 tilelang 백엔드를 비활성화한다.
    반드시 모델 생성 '전에' 부를 것."""
    os.environ.setdefault("FLA_TILELANG", "0")
    try:
        import transformers.models.qwen3_5.modeling_qwen3_5 as M
        M.causal_conv1d_fn = None
        M.causal_conv1d_update = None
    except Exception as e:
        print(f"  [qwen35_compat] conv 커널 비활성화 실패(무시): {e}")


def require_triton_ok() -> None:
    """기울기가 틀린 채로 몇 시간을 태우는 사고를 막는다."""
    import triton
    v = tuple(int(x) for x in triton.__version__.split(".")[:3] if x.isdigit())
    if v < (3, 7, 1):
        raise SystemExit(
            f"⛔ triton {triton.__version__} — Hopper 에서 gated 역전파 기울기가 틀립니다.\n"
            "   학습 전에 `. scripts/student/qwen35_env.sh` 를 실행해 vendor/triton-3.7.1 을 얹으세요.")
    print(f"  [qwen35_compat] triton {triton.__version__} OK")


def model_class(model_path: str):
    """vLLM 이 읽을 수 있는 아키텍처로 학습·병합하기 위한 클래스 선택."""
    if is_qwen35(model_path):
        import transformers
        return transformers.Qwen3_5ForConditionalGeneration
    from transformers import AutoModelForCausalLM
    return AutoModelForCausalLM


def target_modules(model_path: str, base_modules: list[str]) -> list[str]:
    """Qwen3.5 면 선형 어텐션 투영을 더해서 돌려준다."""
    if not is_qwen35(model_path):
        return base_modules
    return list(base_modules) + [m for m in LINEAR_ATTN_MODULES if m not in base_modules]


def prepare(model_path: str, base_modules: list[str]):
    """학습 스크립트가 부를 단일 진입점. (모델클래스, 대상모듈) 을 돌려준다."""
    if not is_qwen35(model_path):
        from transformers import AutoModelForCausalLM
        return AutoModelForCausalLM, base_modules
    print(f"  [qwen35_compat] Qwen3.5 계열 감지: {model_path}")
    require_triton_ok()
    patch_kernels()
    tm = target_modules(model_path, base_modules)
    print(f"  [qwen35_compat] 클래스=Qwen3_5ForConditionalGeneration / 대상모듈 {len(tm)}종")
    return model_class(model_path), tm
