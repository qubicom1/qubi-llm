# 제3자 구성 요소

이 저장소의 코드는 MIT 라이선스입니다. 아래 모델 · 라이브러리 · 데이터는 각자의 라이선스를 따르며, 이 저장소에 포함되어 있지 않습니다.

## 모델

| 모델 | 쓰임 | 라이선스 |
|---|---|---|
| Qwen/Qwen3-32B | Teacher (QLoRA 파인튜닝) | Apache-2.0 |
| Qwen/Qwen3-4B, Qwen/Qwen3-8B | Student 바탕 모델 | Apache-2.0 |
| Qwen/Qwen3.5-9B | Student 바탕 모델 (실험) | Apache-2.0 |
| Qwen/Qwen3.8-27B | 채점관 · 증류 선생 | Apache-2.0 |
| BAAI/bge-m3 | 임베딩 | MIT |
| BAAI/bge-reranker-v2-m3 | 리랭커 | Apache-2.0 |

평가에서 Anthropic Claude 를 독립 채점관으로 썼습니다. Claude 의 출력은 학습 데이터나 학습 정답으로 쓰지 않았습니다.

## 라이브러리

- 주요 의존성은 `pyproject.toml` 에 있습니다 (vLLM, Transformers, TRL, PEFT, pymilvus, FastAPI, LangGraph 등).
- **PyMuPDF(AGPL-3.0)** 는 PDF 파싱에만 쓰는 선택 의존성입니다(`pip install -e ".[pdf]"`). 설치해 함께 배포하면 AGPL 조건이 적용될 수 있으니 확인하세요.

## 데이터

- 3GPP · IETF RFC · ITU · O-RAN 문서는 각 기관의 이용 조건을 따릅니다. 이 저장소는 수집 · 색인 코드만 제공합니다.
- O-RAN 규격은 O-RAN Alliance 의 이용 조건(Adopter License 등)을 확인하세요.
- **TeleQnA** 는 원 저장소 정책상 재배포하지 않습니다. `scripts/eval/bench_teleqna.py` 를 쓰려면 원 저장소에서 직접 받으세요.
- ITU-T 권고(M.3080 · M.3384 · M.3385 · M.3388) 원문은 포함하지 않습니다.
