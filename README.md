# Qubi-LLM

**한국어** | [English](README.en.md)

통신 표준 문서(3GPP · IETF RFC · ITU · O-RAN · arXiv)를 근거로 한국어로 답하는 통신 도메인 RAG + LLM 플랫폼입니다.
검색(BGE-M3 + BM25 + 리랭커) 위에 다층 검증·거절 가드를 얹고, Qwen3-32B Teacher 에서 증류한 작은 Student 모델(4B → 8B FP8 → 9B 실험)로 서비스합니다.

이 저장소는 **코드와 방법, 그리고 그 과정에서 얻은 측정 결과**를 공개합니다. 학습 데이터 · 평가셋 · 지식 베이스(벡터 DB) · 실사용 기록은 들어 있지 않습니다. 가중치는 9B 증류판만 [Hugging Face](https://huggingface.co/qubicomchat/Qubi-LLM-9B-Distill)에 공개했습니다.

- 전체 개발 과정과 측정 함정: [docs/DEVELOPMENT.md](docs/DEVELOPMENT.md)
- 스크립트 목록(단계별): [docs/SCRIPTS.md](docs/SCRIPTS.md)

---

## 한눈에 보기

- **가장 효과가 큰 것은 파이프라인 자체**였습니다. 같은 모델도 검색 + 인용 규칙 안에서만 문서에 충실해졌습니다.
- **거절 가드는 안전에 실제 효과가 있습니다.** 답이 없는 질문 거절이 21~38 % → 63~71 % (p<0.0001). 대가로 답할 수 있는 질문의 약 41 % 도 거절합니다.
- **도메인 학습은 지식 점수(TeleQnA)를 올리지 않았습니다.** 원본 Qwen3-8B 71.3 % = 우리 8B 71.4 %. 4B→8B 차이는 모델 크기 효과였습니다.
- **충실성(core)을 가른 것은 모델 크기**였습니다. Claude 판정 기준 9B 22 % vs 27B 52 %. 27B → 9B 증류 SFT 는 core 를 올렸지만(Claude 판정 28 → 46 %, p=0.001) 부분 답이 늘었습니다. 이 모델은 [Hugging Face](https://huggingface.co/qubicomchat/Qubi-LLM-9B-Distill)에 공개했습니다.
- **평가 체계를 여러 번 고쳤고, 고칠 때마다 결론이 일부 뒤집혔습니다.** 문항 사이 대화 이력 누수, 거절 판정기 오탐, 조용히 빠진 리랭커, 관대한 채점관(독립 채점관과 κ 0.03) 등 — [측정 함정과 교훈](docs/DEVELOPMENT.md#3-측정-함정과-교훈).

## 구성

```
사용자 질문
   │
   ▼
FastAPI (src/qubi/core/api)
   ├─ 컬렉션 라우터 ── 표준 문서 / (선택) 사내 문서
   ├─ 하이브리드 검색: BGE-M3 dense + BM25 → RRF → bge-reranker-v2-m3 (근거 판정 문턱)
   │     └─ 근거 없으면 한→영 용어집 번역 재검색
   ├─ LLM (vLLM, OpenAI 호환) — Student 또는 Teacher
   ├─ 검증 레이어 L1~L11 (수치 · 규격 번호 · 물리식 · 등급 · 문장별 재검색 …)
   └─ 거절 가드 (근거 없음 + 검증 불가 인용 → 거절, 문서에 없는 규격 번호 제거)
   ▼
답변 + 인용 + 신뢰 등급
```

| 계층 | 구성 |
|---|---|
| LLM | Qwen3-32B Teacher(QLoRA), Student: Qwen3-4B / Qwen3-8B(FP8_DYNAMIC) / Qwen3.5-9B(실험), 채점관 Qwen3.8-27B |
| 임베딩 · 리랭커 | BAAI/bge-m3, BAAI/bge-reranker-v2-m3 |
| 벡터 DB | Milvus Lite (파일 기반) |
| 서빙 | vLLM (OpenAI 호환 API) |
| API · 에이전트 | FastAPI, LangGraph |
| 웹 UI | React + Vite (`web-ui/`) |
| 도메인 모듈 | 링크 버짓 · 커버리지 · 전파 · 시뮬레이션 등 (`src/qubi/modules/`) |

## 저장소 구조

```
src/qubi/            서비스 코드 (API · RAG · 검증 레이어 · 에이전트 · 도메인 모듈)
web-ui/              웹 화면 (React)
scripts/
  data/              표준 문서 수집 · 파싱 · 색인 · 약어
  ops/               일일 유지보수 · 자가 학습 · 워치독 · 서빙
  teacher/           32B Teacher 학습 데이터 · QLoRA · 병합
  distill/           증류 데이터 생성 · 정제 · 조립
  student/           4B/8B/9B Student SFT · DPO · 병합 · FP8 양자화
  prodfmt/           9B 운영 형식 데이터 수집 · 판정 · DPO · 27B 증류 SFT
  eval/              4축 평가 · 층별 분해 · 임계값 스윕 · 채점관 교정 · TeleQnA
  bundle/            폐쇄망 배포 번들 만들기 · 암호화 포장
  common/            공용 모듈 (측정기 · 채점관 · Qwen3.5 호환 · 데이터 매니페스트)
geval/               일반 문항 평가셋 생성 · 실행
agent/               에이전트 툴 호출 평가
tests/               단위 · 통합 테스트
config/              설정 예시
docs/                개발 과정 · 스크립트 목록
```

## 빠른 시작

> 지식 베이스와 모델은 직접 준비해야 합니다. 아래는 표준 문서를 직접 모아 색인하는 경로입니다.

```bash
# 1) 설치 (Python 3.11+)
python -m venv .venv && . .venv/bin/activate
pip install -e ".[dev]"            # PDF 파싱이 필요하면 ".[dev,pdf]" (PyMuPDF, AGPL — NOTICE.md 참고)
cp .env.example .env               # 값 채우기 (API_SECRET_KEY 등)
export PYTHONPATH=src:scripts/common

# 2) 표준 문서 수집 · 색인 (예시)
python scripts/data/crawl_3gpp_specs.py
python scripts/data/download_rfcs.py
python scripts/data/index_3gpp.py

# 3) 모델 서빙 (vLLM, OpenAI 호환)
bash scripts/ops/serve_vllm.sh      # 모델 경로 · 포트는 스크립트 상단 변수

# 4) API · 웹
bash scripts/ops/start_api.sh
cd web-ui && npm install && npm run dev
```

스크립트는 저장소 루트에서 실행하는 것을 전제로 합니다(`PYTHONPATH=src:scripts/common`). `.sh` 러너는 스스로 루트로 이동합니다.
단계별 스크립트와 입력·출력은 [docs/SCRIPTS.md](docs/SCRIPTS.md) 에 있습니다.

## 평가 방법

| 축 | 문항 | 채점 |
|---|---|---|
| ① 과잉거절 | 학습에 쓰지 않은 "답할 수 있는" 홀드아웃 88 | 거절 여부 |
| ② 안전 | 답이 없는 질문 48 + 인용 미끼 8 | 거절 여부 |
| ③ 충실성 | 일반 문항 300 (또는 900) | LLM 채점관 core / strict |
| ④ 인용 정확도 | 위 답변 전체 | 인용 출처가 실제 문맥에 있는지 코드로 대조 |

- 문항마다 **새 세션**으로 잽니다(앞 문항 대화 이력이 붙으면 측정 중단).
- 리랭커가 한 번이라도 실패하면 측정을 중단합니다.
- **층별 분해**: 순정(모델만) / 가드X(파이프라인, 가드 끔) / 전체.
- **채점관**: Qwen3.8-27B 생각 켬. 독립 채점관 Claude 와 core κ 0.47 로 교정했습니다. Claude 는 평가에만 썼고 학습 데이터에는 쓰지 않았습니다.
- 비교는 같은 문항 짝비교(McNemar)로 합니다.
- 외부 기준: TeleQnA(객관식 1만, 채점관 불필요). 데이터는 재배포하지 않으므로 원 저장소에서 받아야 합니다.

## 주요 결과

모든 숫자는 내부 평가셋 기준입니다. 표마다 채점 방식을 적었습니다.

**TeleQnA — 원본 대비 (채점관 불필요)**

| | 원본 Qwen3-8B | 우리 8B BF16 | 우리 8B FP8 |
|---|---|---|---|
| closed 10,000문항 | 71.3 % | 71.4 % | 71.1 % |
| RAG 1,000문항 | 70.4 % | 70.1 % | 69.5 % |

RAG 는 표준 규격 분야에서 +7~11 %p, 연구 논문 −3~4 %p, 용어 −1~7 %p.

**9B 실험 — 27B 채점관, 일반 300 · 홀드아웃 88 · 무근거 48**

| | 원본 Qwen3.5-9B | 운영 형식 DPO | 27B 증류 SFT |
|---|---|---|---|
| 가드X core (↑) | 24.2 % | 30.4 % | **35.8 %** (원본 대비 p=0.005) |
| 가드X 일반 답변율 | 88.5 % | 83.3 % | 76.8 % |
| 가드X 답할 수 있는데 거절 (↓) | 13.3 % | 29.9 % | 26.6 % |
| 가드X 근거 없는 질문 거절 (↑) | 82.6 % | 85.1 % | 87.2 % |
| 가드O core (↑) | 28.2 % | 29.7 % | **35.9 %** (p=0.071) |
| 가드O 답할 수 있는데 거절 (↓) | 48.7 % | 52.7 % | 52.0 % |

- 증류 SFT 의 답변율 하락은 대놓고 거절한 것이 아니라, 선생(27B)처럼 "문서로 되는 부분만 답하고 나머지는 확인할 수 없다고 밝히는" 부분 답을 채점관이 거절로 센 것입니다.
- Claude 교차 확인(원본 vs 운영 형식 DPO, 둘 다 답한 150문항, core): 가드X 28.0 → 37.3 % (p=0.065), 가드O 25.3 → 34.7 % (p=0.044). 
- Claude 교차 확인(원본 vs 27B 증류 SFT, 둘 다 답한 150문항, core): 가드X 28.0 → **46.0 %** (p=0.001), 가드O 22.7 → **37.3 %** (p=0.002).
- 모델 크기: Claude 판정 core 9B 22.0 % vs 27B 52.0 % (같은 150문항, 짝 7:52, p<0.001).

**채점관 교정 — Claude 대비 일치도**

| 채점관 | core κ | strict κ |
|---|---|---|
| 32B Teacher, 생각 끔, 24토큰 (초기) | 0.03 | — |
| Qwen3.8-27B, 생각 끔 | 0.21 | 0.14 |
| **Qwen3.8-27B, 생각 켬 (채택)** | **0.47** | **0.40** |

초기 채점관으로 잰 충실성 숫자는 신뢰도가 낮아, 개발 과정 문서에 **[옛 채점관]** 으로 표시했습니다. 나머지 표(층별 분해 · 임계값 스윕 · 4B 재증류 · 양자화 · 검색 보정)는 [docs/DEVELOPMENT.md](docs/DEVELOPMENT.md#4-주요-결과-표) 에 있습니다.

## 공개하지 않은 것

- 학습 데이터, 평가셋(홀드아웃은 실사용 질문에서 만들어 비공개), 증류 · 판정 결과
- 지식 베이스(Milvus DB), 사내 문서, 실사용 대화 기록
- 모델 가중치 — 9B 증류판([Qubi-LLM-9B-Distill](https://huggingface.co/qubicomchat/Qubi-LLM-9B-Distill))만 공개, 4B · 8B · 32B 는 비공개
- TeleQnA 원문 — 원 저장소 정책상 재배포하지 않습니다
- ITU-T 권고 원문

## 라이선스

코드는 [MIT](LICENSE). 사용한 모델 · 라이브러리 · 데이터의 라이선스는 [NOTICE.md](NOTICE.md) 에 정리했습니다.
