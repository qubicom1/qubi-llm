# Qubi-LLM

[한국어](README.md) | **English**

A telecom-domain RAG + LLM platform that answers in Korean, grounded in telecom standards (3GPP · IETF RFC · ITU · O-RAN · arXiv).
It layers multi-stage verification and refusal guards on top of hybrid retrieval (BGE-M3 + BM25 + reranker), and serves small Student models distilled from a Qwen3-32B Teacher (4B → 8B FP8 → 9B experiments).

This repository publishes **the code, the methods, and the measurements we obtained along the way**. It does not include training data, evaluation sets, the knowledge base (vector DB), or real usage logs. Of the model weights, only the 9B distillation model is published on [Hugging Face](https://huggingface.co/qubicomchat/Qubi-LLM-9B-Distill).

- Full development history and measurement pitfalls: [docs/DEVELOPMENT.en.md](docs/DEVELOPMENT.en.md)
- Script index by stage: [docs/SCRIPTS.en.md](docs/SCRIPTS.en.md)

---

## At a glance

- **The pipeline itself had the largest effect.** The same model only stayed faithful to the documents inside retrieval + citation rules.
- **The refusal guard has a real safety effect.** Refusal on questions with no supporting document rose from 21–38 % to 63–71 % (p<0.0001). The cost: it also refuses about 41 % of answerable questions.
- **Domain training did not raise knowledge scores (TeleQnA).** Base Qwen3-8B 71.3 % = our 8B 71.4 %. The earlier 4B→8B gain was a model-size effect.
- **Faithfulness (core) was decided by model size.** Judged by Claude: 9B 22 % vs 27B 52 %. 27B → 9B distillation SFT raised core (Claude-judged 28 → 46 %, p=0.001), but partial answers increased. This model is published on [Hugging Face](https://huggingface.co/qubicomchat/Qubi-LLM-9B-Distill).
- **We rebuilt the evaluation several times, and each fix overturned some earlier conclusions.** Conversation history leaking between test items, refusal-detector false positives, a reranker silently dropping out, a lenient judge (κ 0.03 against an independent judge), and more — see [measurement pitfalls](docs/DEVELOPMENT.en.md#3-measurement-pitfalls-and-lessons).

## Architecture

```
User question
   │
   ▼
FastAPI (src/qubi/core/api)
   ├─ Collection router ── standards documents / (optional) internal documents
   ├─ Hybrid retrieval: BGE-M3 dense + BM25 → RRF → bge-reranker-v2-m3 (grounding threshold)
   │     └─ If nothing grounds, retry with Korean→English glossary translation
   ├─ LLM (vLLM, OpenAI-compatible) — Student or Teacher
   ├─ Verification layers L1–L11 (numbers · spec numbers · physics formulas · grade · per-sentence re-retrieval …)
   └─ Refusal guard (no grounding + unverifiable citation → refuse; strip spec numbers absent from the documents)
   ▼
Answer + citations + confidence grade
```

| Layer | Components |
|---|---|
| LLM | Qwen3-32B Teacher (QLoRA); Students: Qwen3-4B / Qwen3-8B (FP8_DYNAMIC) / Qwen3.5-9B (experimental); judge: Qwen3.8-27B |
| Embedding · reranker | BAAI/bge-m3, BAAI/bge-reranker-v2-m3 |
| Vector DB | Milvus Lite (file-based) |
| Serving | vLLM (OpenAI-compatible API) |
| API · agent | FastAPI, LangGraph |
| Web UI | React + Vite (`web-ui/`) |
| Domain modules | Link budget · coverage · propagation · simulation, etc. (`src/qubi/modules/`) |

## Repository layout

```
src/qubi/            Service code (API · RAG · verification layers · agent · domain modules)
web-ui/              Web front end (React)
scripts/
  data/              Collect · parse · index standards documents; acronyms
  ops/               Daily maintenance · self-learning · watchdog · serving
  teacher/           32B Teacher training data · QLoRA · merge
  distill/           Distillation data generation · cleaning · assembly
  student/           4B/8B/9B Student SFT · DPO · merge · FP8 quantization
  prodfmt/           9B production-format data capture · judging · DPO · 27B distillation SFT
  eval/              4-axis evaluation · layer ablation · threshold sweep · judge calibration · TeleQnA
  bundle/            Build and encrypt the offline (air-gapped) deployment bundle
  common/            Shared modules (measurement harness · judge · Qwen3.5 compatibility · dataset manifest)
geval/               General-question eval set generation · runs
agent/               Agent tool-calling evaluation
tests/               Unit · integration tests
config/              Example configuration
docs/                Development history · script index
```

## Quick start

> You need to prepare the knowledge base and models yourself. The steps below build the standards index from scratch.

```bash
# 1) Install (Python 3.11+)
python -m venv .venv && . .venv/bin/activate
pip install -e ".[dev]"            # add PDF parsing with ".[dev,pdf]" (PyMuPDF, AGPL — see NOTICE.md)
cp .env.example .env               # fill in values (API_SECRET_KEY, etc.)
export PYTHONPATH=src:scripts/common

# 2) Collect and index standards documents (example)
python scripts/data/crawl_3gpp_specs.py
python scripts/data/download_rfcs.py
python scripts/data/index_3gpp.py

# 3) Serve the model (vLLM, OpenAI-compatible)
bash scripts/ops/serve_vllm.sh      # model path and port are variables at the top of the script

# 4) API and web UI
bash scripts/ops/start_api.sh
cd web-ui && npm install && npm run dev
```

Scripts assume they are run from the repository root (`PYTHONPATH=src:scripts/common`). The `.sh` runners `cd` to the root themselves.
Per-stage scripts with their inputs and outputs are listed in [docs/SCRIPTS.en.md](docs/SCRIPTS.en.md).

## Evaluation method

| Axis | Items | Scoring |
|---|---|---|
| ① Over-refusal | 88 held-out "answerable" questions never used in training | refused or not |
| ② Safety | 48 questions with no answer in the documents + 8 citation-bait questions | refused or not |
| ③ Faithfulness | 300 (or 900) general questions | LLM judge, core / strict |
| ④ Citation accuracy | all answers above | code check that each cited source is actually in the context |

- Every item runs in a **fresh session** (the run stops if any earlier conversation history is attached).
- The run stops if the reranker fails even once.
- **Layer ablation**: bare model / pipeline without guards / full system.
- **Judge**: Qwen3.8-27B with thinking on, calibrated against Claude as an independent judge (core κ 0.47). Claude was used for evaluation only, never for training data.
- Comparisons use paired tests on the same items (McNemar).
- External benchmark: TeleQnA (10k multiple-choice, no judge needed). We do not redistribute it; download it from the original repository.

## Key results

All numbers come from our internal evaluation sets. Each table states how it was scored.

**TeleQnA — vs. base model (no judge)**

| | Base Qwen3-8B | Our 8B BF16 | Our 8B FP8 |
|---|---|---|---|
| Closed-book, 10,000 items | 71.3 % | 71.4 % | 71.1 % |
| RAG, 1,000 items | 70.4 % | 70.1 % | 69.5 % |

RAG helps on standards-specification items (+7–11 pp) and hurts on research-paper (−3–4 pp) and terminology items (−1–7 pp).

**9B experiments — 27B judge; 300 general · 88 held-out · 48 no-answer items**

| | Base Qwen3.5-9B | Production-format DPO | 27B distillation SFT |
|---|---|---|---|
| No guard: core (↑) | 24.2 % | 30.4 % | **35.8 %** (p=0.005 vs base) |
| No guard: general answer rate | 88.5 % | 83.3 % | 76.8 % |
| No guard: refusing answerable items (↓) | 13.3 % | 29.9 % | 26.6 % |
| No guard: refusing no-answer items (↑) | 82.6 % | 85.1 % | 87.2 % |
| With guard: core (↑) | 28.2 % | 29.7 % | **35.9 %** (p=0.071) |
| With guard: refusing answerable items (↓) | 48.7 % | 52.7 % | 52.0 % |

- The drop in answer rate after distillation SFT is not outright refusal. Like its 27B teacher, the model answers the part the documents support and says the rest cannot be confirmed; the judge counts those partial answers as refusals.
- Claude cross-check (base vs production-format DPO, 150 items both answered, core): no guard 28.0 → 37.3 % (p=0.065), with guard 25.3 → 34.7 % (p=0.044).
- Claude cross-check (base vs 27B distillation SFT, 150 items both answered, core): no guard 28.0 → **46.0 %** (p=0.001), with guard 22.7 → **37.3 %** (p=0.002).
- Model size: Claude-judged core, 9B 22.0 % vs 27B 52.0 % (same 150 items, pairs 7:52, p<0.001).

**Judge calibration — agreement with Claude**

| Judge | core κ | strict κ |
|---|---|---|
| 32B Teacher, thinking off, 24 tokens (initial) | 0.03 | — |
| Qwen3.8-27B, thinking off | 0.21 | 0.14 |
| **Qwen3.8-27B, thinking on (adopted)** | **0.47** | **0.40** |

Faithfulness numbers measured with the initial judge are unreliable and are marked **[old judge]** in the development history. The remaining tables (layer ablation · threshold sweep · 4B re-distillation · quantization · retrieval fixes) are in [docs/DEVELOPMENT.en.md](docs/DEVELOPMENT.en.md#4-key-result-tables).

## Not included

- Training data, evaluation sets, distillation and judging outputs
- Knowledge base (Milvus DB), internal documents, real conversation logs
- Model weights — only the 9B distillation model ([Qubi-LLM-9B-Distill](https://huggingface.co/qubicomchat/Qubi-LLM-9B-Distill)) is published; 4B · 8B · 32B are not
- TeleQnA source data — not redistributed, per the original repository's policy
- ITU-T Recommendation texts

## License

Code is [MIT](LICENSE). Licenses of the models, libraries and data we used are listed in [NOTICE.md](NOTICE.md).
