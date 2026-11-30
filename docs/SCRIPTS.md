# 스크립트 목록

**한국어** | [English](SCRIPTS.en.md)

모든 스크립트는 저장소 루트에서 실행합니다(`export PYTHONPATH=src:scripts/common`). `.sh` 러너는 스스로 루트로 이동합니다.
입력 데이터 · 모델 · 지식 베이스는 저장소에 없으므로 경로를 자기 환경에 맞게 주어야 합니다. 단계 설명은 [DEVELOPMENT.md](DEVELOPMENT.md) 를 보세요.

## 1. 데이터 수집 · 색인 — `scripts/data/`

| 파일 | 하는 일 |
|---|---|
| `crawl_3gpp_specs.py` | 핵심 3GPP 규격 보강 수집 |
| `download_rfcs.py` | 통신 관련 IETF RFC 대량 다운로드 |
| `crawl_arxiv.py` · `crawl_arxiv_focused.py` | 6G arXiv 논문 수집 + 색인 (키워드 집중판) |
| `crawl_korean_news.py` | 한국어 통신 뉴스 RSS 수집 + 증분 색인 |
| `index_3gpp.py` | 3GPP 문서 파싱 → 청킹 → BGE-M3 → Milvus |
| `index_augmented.py` · `index_curated.py` | 보강 문서 · 큐레이션 문서 색인 |
| `build_oran_fixtures.py` · `index_oran.py` | O-RAN 요약 문서 만들기 · 색인 |
| `build_telecom_textbook.py` | 교과서형 개념 문서 |
| `build_troubleshooting_fixtures.py` · `generate_troubleshooting_cases.py` · `ingest_troubleshooting.py` | 트러블슈팅 사례 만들기 · 색인 |
| `parse_tr21905.py` · `harvest_acronyms.py` | TR 21.905 · RFC · O-RAN 약어 수집 |

## 2. 운영 · 유지보수 — `scripts/ops/`

| 파일 | 하는 일 |
|---|---|
| `maintenance_window.py` | 일일 유지보수: 디스크 가드 → API 정지 → 증분 갱신 → 품질 루프 → 약어 → 보고 → API 재기동 |
| `daily_update.py` · `weekly_spec_scan.py` · `monthly_rfc_scan.py` | 증분 · 주간 · 월간 규격 스캔 |
| `daily_quality_loop.py` · `improvement_report.py` · `weekly_report.py` | 갭 분석 · 보강 · 재학습 트리거, 변화량 보고, 주간 신뢰도 보고 |
| `run_self_learning.py` · `run_self_learning_batch.py` · `weekly_self_learning_review.py` | 자가 학습 문항 실행과 추세 |
| `api_watchdog.sh` | API health 확인 + 자동 재기동 |
| `serve_vllm.sh` · `start_api.sh` · `kb_snapshot.sh` | vLLM 서빙, API 기동, 일관된 벡터 DB 스냅샷 |

예시 스케줄은 [`crontab.example`](../crontab.example).

## 3. 32B Teacher — `scripts/teacher/`

v3(바탕 모델 위) → v4(v3 병합본 위) → v5(v4 병합본 위) 순서로 이어 학습했고, v5 를 Teacher 로 썼습니다.

| 파일 | 하는 일 |
|---|---|
| `extract_text.py` | docx · PDF → 텍스트 |
| `gen_qa.py` · `gen_longform.py` · `gen_supplement.py` | 구조화 QA · 장문 QA · 보충 QA 생성 |
| `clean_qa.py` · `merge_datasets.py` | 정제 · 병합 |
| `build_dataset_v4.py` · `build_dataset_v5.py` | RAG 형식에 맞춘 학습셋 |
| `train_qlora_v3.py` · `train_qlora_v4.py` · `train_qlora_v5.py` | QLoRA 학습 |
| `merge_adapter.py` · `run_train.sh` | LoRA 병합, 러너 |

## 4. 증류 데이터 — `scripts/distill/`

| 파일 | 하는 일 |
|---|---|
| `gen_distill.py` · `run_nightly.sh` · `versioning.py` | Teacher → 증류 풀 (야간 배치), 풀 동결 · 판 관리 |
| `gen_rag_grounded.py` | 검색 → 문서 근거 답 → 충실성 재검증 (품질 게이트 강화판) |
| `build_abstention.py` · `build_summarization.py` · `build_general.py` | 거절 · 요약 · 일반 데이터 |
| `filter_rag_refusals.py` · `assemble_dataset.py` · `validate_dataset.py` · `run_dataset.sh` | 거절형 응답 걸러내기 · 조립 · 검증 · 러너 |
| `lb_proxy.py` | Teacher 여러 개 라운드로빈 (선택) |

## 5. Student — `scripts/student/`

| 파일 | 하는 일 |
|---|---|
| `build_sft_v1.py` · `build_sft_v2.py` · `build_dpo_pairs.py` | 4B 초기 SFT · DPO 데이터 |
| `train_sft.py` · `train_dpo.py` · `merge_adapter.py` | QLoRA SFT · DPO · 병합 (4B/8B/9B 공용) |
| `run_4b.sh` · `run_8b.sh` | 4B · 8B 러너 (8B = 거절 필터 판, rank 32 · 2 epoch) |
| `quantize_fp8_dynamic.py` | FP8_DYNAMIC(W8A8 동적) 양자화 — 8B 는 weight-only 가 아니라 이것 |
| `qwen35_env.sh` | Qwen3.5 학습 환경 (triton · fla 설정, 학습 셸에서만 source) |
| `run_9b_sft.sh` · `selfplay_sample.py` · `build_dpo_selfplay.py` · `run_9b_selfplay.sh` · `run_9b_dpo.sh` | 첫 9B 학습판 (SFT, 자가대전 DPO) |

## 6. 9B 운영 형식 학습 · 27B 증류 — `scripts/prodfmt/`

| 파일 | 하는 일 |
|---|---|
| `capture_prod_format.py` · `run_capture.sh` | 운영 프롬프트 그대로 문항 · 답 수집 (평가 문항과 겹치면 제외) |
| `judge_samples.py` | 로컬 27B 채점관 판정 + 선생 답 |
| `build_dpo_pairs.py` · `train_dpo.py` · `run_dpo_chain.sh` | 운영 형식 DPO (과잉거절:안전거절실패 균형) |
| `gen_teacher.py` · `build_sft.py` · `train_sft.py` · `run_distill_chain.sh` | 27B 선생 답 → core PASS 만 → 답 부분만 손실 SFT (enable_thinking=False) |

## 7. 평가 — `scripts/eval/`, `scripts/common/`, `geval/`, `agent/`

| 파일 | 하는 일 |
|---|---|
| `common/baseline_measure.py` | 4축 측정 핵심 (홀드아웃 · 무근거 · 인용 미끼 · 일반) |
| `eval/gen_fresh.py` | 문항마다 새 세션 · 층(순정/가드X/전체) · 문턱 스윕 측정 |
| `common/calib_judge.py` · `eval/judge_4axis.py` · `eval/run_calib_judge.sh` | 로컬 채점관(27B 생각 켬) 공용 판정 · 4축 재판정 · 교정 |
| `eval/judge_teacher.py` | 초기 Teacher 채점관 (비교용으로만 남김) |
| `eval/compare_layers.py` · `compare_sweep.py` · `compare_paired.py` | 층별 · 스윕 · 짝비교(McNemar) 표 |
| `eval/claude_judge.py` · `claude_judge_pair.py` · `claude_judge_teacher.py` | Claude 독립 채점 (평가 전용, `ANTHROPIC_API_KEY` 필요) |
| `eval/measure_faith.py` · `measure_holdout.py` · `measure_safety.py` · `eval_4axis.sh` · `run_baseline.sh` | 축별 측정 · 고정 하네스 |
| `eval/measure_grounding.py` | 채점관 없는 근거 검사 |
| `eval/measure_retrieval.py` · `classify_retrieval_fail.py` · `eval_query_rewrite.py` · `build_rewrite_cache.py` | 검색 평가 |
| `eval/run_sweep.sh` | 문턱 스윕 · 9B 층별 러너 |
| `eval/bench_teleqna.py` · `run_teleqna.sh` | TeleQnA (데이터는 원 저장소에서) |
| `eval/build_normal_set.py` · `build_baseless_set.py` | 일반 · 무근거 평가셋 만들기 |
| `geval/build_geval_items.py` · `run_geval.py` · `geval_report.py` | 일반 문항 평가셋 생성 · 실행 · 보고 |
| `agent/*.py` | 에이전트 툴 호출 평가 (단일턴 · 멀티턴 · 인자 감사) |

## 8. 폐쇄망 번들 — `scripts/bundle/`

| 파일 | 하는 일 |
|---|---|
| `build_offline_bundle.sh` | Student + 지식 베이스 + 임베더 + 리랭커 + 소스 + 오프라인 기동 스크립트를 한 폴더로 |
| `pack_bundle.sh` | tar → zstd → gpg 포장. 암호 파일은 저장소 밖(`BUNDLE_KEY_FILE`)에 두고 출력하지 않음 |
