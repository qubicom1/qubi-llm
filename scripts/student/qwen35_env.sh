# Qwen3.5 계열(선형 어텐션 하이브리드) 학습 시 반드시 source 할 것.
#
# 왜 필요한가
#  1) fla 는 triton 3.4~3.7.1 미만 + Hopper 조합에서 gated 역전파 기울기가 틀리게
#     계산되는 것을 알고 있어서 그 경로를 막는다(에러로 중단). 공유 venv 의 triton
#     3.6.0 은 torch 2.11 / vLLM 0.22 가 고정한 버전이라 올릴 수 없으므로,
#     학습 프로세스에만 3.7.1 을 PYTHONPATH 로 얹는다. 서빙은 영향 없음.
#  2) tilelang 백엔드는 0.1.8·0.1.9 모두 chunk_bwd_dqkwg 커널 레이아웃 추론에서
#     죽는다(tvm InternalError: Get different layout for b_dq). 그래서 끈다.
#  3) causal_conv1d 1.6.2 확장은 torch 2.11 과 어긋나 순전파에서 죽는다.
#     학습 스크립트가 모델 생성 '전에' 아래처럼 꺼야 순수 torch 폴백을 탄다:
#         import transformers.models.qwen3_5.modeling_qwen3_5 as M
#         M.causal_conv1d_fn = None; M.causal_conv1d_update = None
#     (conv 는 폴백해도 속도 영향이 거의 없다)
#
# 실측 (seq1024 / batch1 / QLoRA r32 / H200 GPU 1장)
#   Qwen3.5-9B  0.30 s/step   Qwen3.5-4B  0.32 s/step   [현행 Qwen3-8B 0.30]
#   fla 없이 순수 torch 로 돌리면 4B 가 1.30 s/step 으로 4배 느려진다.
# vendor/triton-3.7.1 은 저장소에 없다 — 먼저: pip install --no-deps --target vendor/triton-3.7.1 triton==3.7.1
export PYTHONPATH=vendor/triton-3.7.1${PYTHONPATH:+:$PYTHONPATH}
export FLA_TILELANG=0
