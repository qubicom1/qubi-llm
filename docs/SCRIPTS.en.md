# Script index

[한국어](SCRIPTS.md) | **English**

Run every script from the repository root (`export PYTHONPATH=src:scripts/common`). The `.sh` runners `cd` to the root themselves.
Input data, models and the knowledge base are not in the repository, so point the paths at your own environment. For what each stage does, see [DEVELOPMENT.en.md](DEVELOPMENT.en.md).

## 1. Data collection and indexing — `scripts/data/`

| File | What it does |
|---|---|
| `crawl_3gpp_specs.py` | Fetch additional core 3GPP specifications |
| `download_rfcs.py` | Bulk-download telecom-related IETF RFCs |
| `crawl_arxiv.py` · `crawl_arxiv_focused.py` | Collect and index 6G arXiv papers (keyword-focused variant) |
| `crawl_korean_news.py` | Collect Korean telecom news RSS + incremental indexing |
| `index_3gpp.py` | Parse 3GPP documents → chunk → BGE-M3 → Milvus |
| `index_augmented.py` · `index_curated.py` | Index supplementary and curated documents |
| `build_oran_fixtures.py` · `index_oran.py` | Build and index O-RAN summary documents |
| `build_telecom_textbook.py` | Textbook-style concept documents |
| `build_troubleshooting_fixtures.py` · `generate_troubleshooting_cases.py` · `ingest_troubleshooting.py` | Build and index troubleshooting cases |
| `parse_tr21905.py` · `harvest_acronyms.py` | Collect acronyms from TR 21.905, RFCs and O-RAN |

## 2. Operations and maintenance — `scripts/ops/`

| File | What it does |
|---|---|
| `maintenance_window.py` | Daily maintenance: disk guard → stop API → incremental update → quality loop → acronyms → report → restart API |
| `daily_update.py` · `weekly_spec_scan.py` · `monthly_rfc_scan.py` | Incremental, weekly and monthly spec scans |
| `daily_quality_loop.py` · `improvement_report.py` · `weekly_report.py` | Gap analysis · enrichment · retrain trigger, delta report, weekly reliability report |
| `run_self_learning.py` · `run_self_learning_batch.py` · `weekly_self_learning_review.py` | Run self-learning questions and track trends |
| `api_watchdog.sh` | API health check + automatic restart |
| `serve_vllm.sh` · `start_api.sh` · `kb_snapshot.sh` | vLLM serving, API start-up, consistent vector-DB snapshot |

An example schedule is in [`crontab.example`](../crontab.example).

## 3. 32B Teacher — `scripts/teacher/`

Trained in sequence: v3 (on the base model) → v4 (on the merged v3) → v5 (on the merged v4). v5 was used as the Teacher.

| File | What it does |
|---|---|
| `extract_text.py` | docx · PDF → text |
| `gen_qa.py` · `gen_longform.py` · `gen_supplement.py` | Generate structured, long-form and supplementary QA |
| `clean_qa.py` · `merge_datasets.py` | Clean and merge |
| `build_dataset_v4.py` · `build_dataset_v5.py` | Training sets shaped for the RAG format |
| `train_qlora_v3.py` · `train_qlora_v4.py` · `train_qlora_v5.py` | QLoRA training |
| `merge_adapter.py` · `run_train.sh` | LoRA merge, runner |

## 4. Distillation data — `scripts/distill/`

| File | What it does |
|---|---|
| `gen_distill.py` · `run_nightly.sh` · `versioning.py` | Teacher → distillation pool (overnight batch); freeze the pool and manage versions |
| `gen_rag_grounded.py` | Retrieve → document-grounded answer → faithfulness re-check (hardened quality gate) |
| `build_abstention.py` · `build_summarization.py` · `build_general.py` | Refusal, summarization and general data |
| `filter_rag_refusals.py` · `assemble_dataset.py` · `validate_dataset.py` · `run_dataset.sh` | Filter refusal-style answers · assemble · validate · runner |
| `lb_proxy.py` | Round-robin across several Teacher servers (optional) |

## 5. Students — `scripts/student/`

| File | What it does |
|---|---|
| `build_sft_v1.py` · `build_sft_v2.py` · `build_dpo_pairs.py` | Early 4B SFT and DPO data |
| `train_sft.py` · `train_dpo.py` · `merge_adapter.py` | QLoRA SFT · DPO · merge (shared by 4B/8B/9B) |
| `run_4b.sh` · `run_8b.sh` | 4B and 8B runners (8B = refusal-filtered version, rank 32 · 2 epochs) |
| `quantize_fp8_dynamic.py` | FP8_DYNAMIC (dynamic W8A8) quantization — for 8B use this, not weight-only |
| `qwen35_env.sh` | Qwen3.5 training environment (triton · fla settings; source only in the training shell) |
| `run_9b_sft.sh` · `selfplay_sample.py` · `build_dpo_selfplay.py` · `run_9b_selfplay.sh` · `run_9b_dpo.sh` | First 9B training version (SFT, self-play DPO) |

## 6. 9B production-format training and 27B distillation — `scripts/prodfmt/`

| File | What it does |
|---|---|
| `capture_prod_format.py` · `run_capture.sh` | Capture questions and answers with the production prompt as-is (excluding overlaps with evaluation items) |
| `judge_samples.py` | Local 27B judge verdicts + a teacher answer |
| `build_dpo_pairs.py` · `train_dpo.py` · `run_dpo_chain.sh` | Production-format DPO (balancing over-refusal against failed safety refusals) |
| `gen_teacher.py` · `build_sft.py` · `train_sft.py` · `run_distill_chain.sh` | 27B teacher answers → core PASS only → SFT with loss on the answer only (enable_thinking=False) |

## 7. Evaluation — `scripts/eval/`, `scripts/common/`, `geval/`, `agent/`

| File | What it does |
|---|---|
| `common/baseline_measure.py` | Core of the 4-axis measurement (holdout · no-answer · citation bait · general) |
| `eval/gen_fresh.py` | Fresh session per item · layers (bare / no-guard / full) · threshold sweep |
| `common/calib_judge.py` · `eval/judge_4axis.py` · `eval/run_calib_judge.sh` | Shared local-judge (27B, thinking on) verdicts · 4-axis re-judging · calibration |
| `eval/judge_teacher.py` | Initial Teacher judge (kept for comparison only) |
| `eval/compare_layers.py` · `compare_sweep.py` · `compare_paired.py` | Layer, sweep and paired (McNemar) tables |
| `eval/claude_judge.py` · `claude_judge_pair.py` · `claude_judge_teacher.py` | Independent judging with Claude (evaluation only; requires `ANTHROPIC_API_KEY`) |
| `eval/measure_faith.py` · `measure_holdout.py` · `measure_safety.py` · `eval_4axis.sh` · `run_baseline.sh` | Per-axis measurement · fixed harness |
| `eval/measure_grounding.py` | Grounding check without a judge |
| `eval/measure_retrieval.py` · `classify_retrieval_fail.py` · `eval_query_rewrite.py` · `build_rewrite_cache.py` | Retrieval evaluation |
| `eval/run_sweep.sh` | Threshold sweep and 9B layer runner |
| `eval/bench_teleqna.py` · `run_teleqna.sh` | TeleQnA (download the data from the original repository) |
| `eval/build_normal_set.py` · `build_baseless_set.py` | Build the general and no-answer evaluation sets |
| `geval/build_geval_items.py` · `run_geval.py` · `geval_report.py` | Generate, run and report the general-question evaluation set |
| `agent/*.py` | Agent tool-calling evaluation (single-turn · multi-turn · argument audit) |

## 8. Air-gapped bundle — `scripts/bundle/`

| File | What it does |
|---|---|
| `build_offline_bundle.sh` | Put the Student + knowledge base + embedder + reranker + source + offline start script into one folder |
| `pack_bundle.sh` | Package as tar → zstd → gpg. The passphrase file stays outside the repository (`BUNDLE_KEY_FILE`) and is never printed |
