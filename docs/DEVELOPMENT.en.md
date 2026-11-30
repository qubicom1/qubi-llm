# Development history

[한국어](DEVELOPMENT.md) | **English**

This document records the stages we went through building Qubi-LLM, in order. It uses stage numbers and version names instead of dates. Because measurement overturned our conclusions several times, it also records how each number was obtained.

> Evaluation sets, training data, the knowledge base and real usage logs are not published. Every number below was measured on internal evaluation sets; this repository contains only the code that builds and runs those measurements.

**How to read the numbers**
- Refusal and answer rates, TeleQnA accuracy, and the citation-existence check (code that verifies each cited source is actually in the context) need no judge.
- Faithfulness (whether an answer is grounded in the documents) is scored by an LLM judge. The initial judge (32B Teacher, thinking off, 24 output tokens) later turned out to barely agree with an independent judge (κ≈0.03). Faithfulness numbers from that judge are marked **[old judge — low reliability]**.
- The final judge is Qwen3.8-27B with thinking on. Under the same rules it reached core κ 0.47 against Claude. Claude was used only as an independent evaluation judge; Claude outputs were never used as training data.

## 1. At a glance

- **What we built**: a RAG service that answers in Korean, grounded in telecom standards (3GPP · IETF RFC · ITU · O-RAN · arXiv). Retrieval mixes BGE-M3 and BM25 over Milvus, and grounding is decided by the bge-reranker-v2-m3 score. Multi-layer verification and refusal guards sit on top. The model setup is a Qwen3-32B Teacher plus distilled Students, which moved from Qwen3-4B → Qwen3-8B FP8 (air-gapped bundle) → Qwen3.5-9B (experimental).
- **What had the largest effect**: the pipeline itself, with retrieval and citation rules. The same model only became faithful inside the pipeline (the size of the effect was measured with the old judge and needs re-measurement).
- **The guard has a real safety effect**: refusal on questions with no answer rose from 21–38 % to 63–71 % (p<0.0001). The cost is that it also refuses about 41 % of answerable questions.
- **Training did not raise knowledge scores**: on 10,000 TeleQnA items, base Qwen3-8B scored 71.3 % and our 8B 71.4 %. The +3.9 pp seen earlier from 4B→8B came from model size.
- **4B re-distillation failed**: despite several attempts, no version beat the production version under the same measurement. The early "99.4 % quality" was not accuracy either — it was the rate at which the Student copied the Teacher's confident hallucinations.
- **We fixed the evaluation several times**: conversation history leaking between items, a detector that counted a single hedge line as a refusal, a reranker that silently dropped out, a lenient judge, and small-sample aggregate comparisons. Each fix overturned part of an earlier conclusion.
- **In the 9B experiments, faithfulness was decided by model size**: Claude-judged core was 22 % for 9B and 52 % for 27B. Production-format DPO and 27B distillation SFT both raised core, but refusals rose too.

## 2. Stage by stage

### Stage 1 — Building the RAG and collecting data

- **Goal**: a service that answers engineers' Korean questions from standards documents.
- **What we did**
  - Collected about 1,100 3GPP TS/TR, 180+ IETF RFCs, ITU-R/T (including IMT-2030), O-RAN WG documents, 6G arXiv papers and Korean telecom news. Textbook, troubleshooting and RF-calculation examples were written separately and added.
  - The standards KB holds roughly 90k–110k vectors, refreshed by a daily news crawl, a weekly spec scan and a monthly RFC scan.
  - Retrieval combines BGE-M3 (1024-dim, multilingual) dense search with BM25 via RRF, together with ~3,000 acronyms collected from TR 21.905, RFCs and O-RAN, plus learned query expansions.
  - Internal documents were split into a separate DB and excluded from the public and deployed versions.
  - We also hit operational incidents: a lingering file lock made retrieval silently return 0 results, and a full disk stopped scheduled jobs for days without any log. Afterwards the health endpoint checks that retrieval actually works, and we added a disk guard and an auto-restart watchdog.
- **Result**: we checked 40 terms from weak areas. 25 were already grounded, 15 needed only retrieval fixes, and 0 actually lacked documents.
- **Lesson**: the impression that "the KB is thin" was mostly not a lack of documents. It was a retrieval problem: Korean questions did not connect to English documents. We fixed retrieval before collecting more documents (stage 6).

### Stage 2 — Verification layers and refusal guards

- **Goal**: automatically catch errors in numbers, spec numbers and physics formulas, and attach a confidence grade to each answer.
- **What we did**
  - Built verification layers L1–L11: L1 source display, L2 numeric cross-check, L3 spec-number existence, L4 physics (Shannon · Friis · FSPL), L5 overall grade (A–F), L6 release extraction, L7 feedback loop (chunk penalties · forced enrichment · human escalation), L8 two-temperature cross generation, L9 per-sentence re-retrieval, L10 external spec existence (off in air-gapped mode), L11 acronyms and entities.
  - Added two guards that actually block answers. One refuses an answer when there is no grounding (fallback) but it contains unverifiable TS · § · RFC citations. The other is an entailment guard: when a grounded answer contains specs or precise numbers, it judges once more whether the documents support the claim.
  - Later added three more: a grade cap on L5 when a critical error is present (downgrade only), a core-claim gate on L9, and absolute error in dB units on L2.
- **Result**: applying the refusal guard to Student answers caught 92–100 % of fabricated citations. The grade and L9, on the other hand, were display metadata only — the two guards were what actually blocked answers.
- **Lessons**
  - A weighted average of penalties buries critical errors in the mean, so we used a cap gate.
  - Leaving the entailment judgment to the generating model itself is a precision problem. In early measurement [old judge], 79 % of answers blocked by the guard were unfaithful, so we kept it. After the pipeline was fixed, measurement showed the self-judging guard also blocked many faithful answers, so we turned it off and switched to deleting spec numbers that are not in the documents.
  - An improvement proposal we received from outside was checked against the actual code first. It was outdated, so we applied only the real gaps.

### Stage 3 — Fine-tuning the 32B Teacher

- **Goal**: a quality reference point and the teacher for distillation.
- **What we did**: QLoRA fine-tuned Qwen3-32B on about 39k telecom Q&A pairs. After several versions, v5 became the Teacher, served with vLLM.
- **Results**
  - A synchronous response with full verification took 75–90 seconds. That latency is why a lighter Student was needed.
  - Measured with the judge of that time (checked against a 20-item human audit), the Teacher was clearly better than the 4B: 100 % vs 0 % on closed-book factual items, 64 % vs 21 % on general items.
  - The Teacher properly refused 4 of 6 adversarial questions — answers the Student would make up, such as 6G data rates or a specific operator's real-time figures.
- **Lesson**: the Teacher was not trustworthy closed-book either (stages 4 and 7). And a Teacher used as a judge is lenient toward its own answers.

### Stage 4 — First distillation data: self-learning and closed-book distillation

- **Goal**: build 50k Student training examples from Teacher answers.
- **What we did**
  - Ran self-learning daily on 45 template questions and added only grade-A results to the retraining pool.
  - Ran distillation as an overnight batch. The target was 20 domains × 2,500 items, generating only for questions that passed a retrieval-score prefilter.
- **Results**
  - Growth stopped at about 33k items. The KB was the bottleneck.
  - A 4B pilot trained on this data came out at "99.4 % quality". It was not accuracy: it was the rate at which the Student reproduced the Teacher's confident hallucinations through distillation.
  - Two causes: ① the filter for no-grounding (fallback) rows was missing, so hallucinated rows got mixed in; ② evaluation items from the same distribution as training were scored by a lenient judge.
  - The version trained on 4,127 contaminated rows fabricated spec citations 88 % of the time.
- **Lesson**: we dropped the "just collect more" plan. The condition for starting training changed from quantity to "can we trust the evaluation?" and "has contamination been removed?". We rebuilt a clean training set of 1,868 rows and confirmed zero evaluation-item leakage.

### Stage 5 — First 4B Student and the "Student + RAG" path

- **Goal**: build a Qwen3-4B to serve instead of the Teacher.
- **What we did**
  - Re-ran QLoRA SFT on the clean data, then DPO on 3,000 preference pairs.
  - Built a human-audit gate. Agreement between the judge and a 20-item engineer audit was 65 % at first, because the judge missed fake citations slipped into answers that pretended to refuse. We fixed the judge to look at refusal and fabrication separately and to check that cited specs actually exist. After that it agreed 20/20.
- **Results**
  - Neither clean SFT nor DPO fixed confident closed-book fabrication. It was a model-level limit.
  - Given documents, however, the 4B did not fabricate citations: grounded citations were faithful 10/10, and the guard fired 4/4 on fallback.
  - So we decided never to run the Student alone, only inside "Student + retrieval + enforced citation rules + guard".
  - Later we put the base Qwen3-4B into the same pipeline for comparison. Safety (no-answer refusal 80 % vs 80 %) and citation accuracy were nearly identical to the trained version, and the base model's general answer rate was actually higher (46.2 % vs 42.3 %).
- **Lesson**: we do not deploy a bare Student. What we hand over is the whole RAG service, not the model.

### Stage 6 — Retrieval fixes: a reranker grounding gate

- **Goal**: reduce both "grounded" verdicts based on irrelevant documents and over-refusal.
- **What we did and found**
  - **Diagnosis**: an RRF floor effect. For Korean questions, dense retrieval found the English documents well, but BM25 disagreed, so RRF scores sank below the threshold.
  - **Side effect of score boosts**: to compensate we added title and spec boosts. Then all 5 trap questions like "how to make kimchi with OFDM symbols" passed as "grounded", and 13 of 20 no-answer items were misjudged.
  - **Replaced with a reranker gate**: dense search is used only to find candidates, and grounding is decided by the reranker score. Misjudged no-answer items dropped from 13/20 to 1/20 with recall held at 22/25. The boosts were removed from the grounding decision.
  - **Bug 1**: calibration truncated documents to 512 characters, while production used 2,000. Re-measuring at production length moved the threshold from 0.30 to 0.50.
  - **Bug 2**: the chat path passed only the top 5, so the reranker re-scored only 5. The "re-score 20" setting was never actually used. We fixed it to re-score the top 20 and lowered the threshold to 0.45.
  - **Translation retry**: when nothing grounds, retrieval is retried with a Korean→English glossary translation. Fixing "프론트홀" (fronthaul) being mistranslated as "front hole" raised the reranker score from 0.28 to 0.84.
  - **Reranker check**: the reranker itself was good — 99 % recall at 5 % FPR on validation pairs. Even translating into good English recovered only 10 %.
  - **Answerability relabeling**: we had the Teacher relabel whether the top documents contain the answer. In 9 of 10 refused general items, the answer was in the documents; the reranker scored short definition-style passages low.
  - **Answerability gate**: so we built a gate that lifts a refusal only when the top 3 documents contain the answer, it is confirmed by a verbatim passage, and two independent judgments both say YES. It is off by default.
- **Lessons**
  - A single threshold cannot separate "on topic" from "contains the answer". The reranker score measures topical relevance, not answerability.
  - Comparing today's refusal rate with lenient pre-reranker measurement records makes it look worse. Always compare with same-condition A/B replays.

### Stage 7 — 4B re-distillation experiments and a redesigned data pipeline

- **Goal**: reduce over-refusal at the model level — answer concepts, but never make up spec numbers.
- **What we did and found**
  - **v3**: added 146 over-refusal concept targets (8 % of the training set). No difference; refusal of adversarial questions actually got worse. DPO training metrics were good (eval accuracy 0.94), but generation behavior did not change.
  - **v4**: minimal contrast pairs where the DPO "rejected" answer was "the same concept answer + one fake citation". Closed-book, citation-free concept answers rose from 4/16 to 7/16, but the full-stack refusal rate went from 53.8 % to 52.6 % — noise.
  - **Mass self-generation**: the Teacher generated 340k items and its own judgment gave 89 % an A/B. Having the same Teacher re-audit 200 of them with a strict prompt failed 55 % — answers inventing non-existent specs and terms.
    - Auditing the question premises found only 8.5 % bad questions. The problem was the closed-book answers themselves, not the questions.
    - Self-judgment was wrong in both directions; it even judged real interfaces as "non-existent". We did not train on this data.
  - **Switched to RAG-grounded generation**: retrieve → document-grounded answer → faithfulness re-check. We iterated on the quality gate (deterministic citation matching, excluding compositional questions, adversarial severity judging, numeric cross-checks). Precision by manual close audit was about 80–85 %.
  - **Data-generation pitfall 1**: generating answers through the production pipeline made 83 % of judge FAILs "truncated answer". The causes were the system prompt's 700–1,200-character limit and the guard swapping answers for a refusal message. Reusing only retrieval and calling the Teacher directly raised the pass rate from 25 % to 67 %.
  - **Data-generation pitfall 2**: the fake-citation regex mistook LaTeX formula brackets and notations like "[참고문서]" (reference document) for citations. Fixing it cut deterministic FAILs from 42–49 % to 1.9 % and roughly doubled the pass rate. The remaining ~7 % severe defects were accepted as the floor of a "Teacher generates, Teacher grades" setup.
  - **Four re-distilled versions**: measured with the same script, holdout (88 items) refusal versus the production version's 72.7 % was worse for all: ragclean +6.8 pp, allclean +5.7 pp, answerlean +4.5 pp, baseclean +2.3 pp. ragclean first looked like a −9.1 pp improvement because it had been measured with a different script; re-measured with the same script, the direction reversed.
  - **Ratio-adjusted versions**: we then built a "balanced" version with re-matched answer/refusal ratios and a version with hardened-gate data. The general answer rate looked +19 pp on 26 items, but the gap shrank on 67 items. Depending on the refusal share, precision and recall simply traded off. Refusal-DPO ratios of 0.5 and 1.0 showed no faithfulness difference on 130 items either.
- **Lessons**
  - On 4B, training could not reliably reduce over-refusal.
  - The answer/refusal ratio mattered more than how clean the data was.
  - Small-sample comparisons and cross-script comparisons produced wrong conclusions more than three times.

### Stage 8 — Quantization, moving to 8B, and the air-gapped bundle

- **Goal**: an air-gapped deployment bundle that runs on a single 24 GB-class GPU.
- **What we did and found**
  - **4B quantization**: paired comparison (McNemar) on the same 900 questions. Weight-only FP8 showed no difference from bf16 in answering (p=0.89), faithfulness (p=0.68) [old judge] or citations (p=0.13). Disk went from 7.6 GB to 4.9 GB and VRAM dropped 45 %.
    - 4-bit (bnb) answered more, but most of the extra answers were unfaithful [old judge].
    - A W8A8 version with pre-quantized activations lost a lot of faithfulness on 4B [old judge, aggregate comparison].
    - Midway we concluded that "weight-only is non-deterministic". The cause was two different measurement scripts, not the model: two runs with the same script matched 300/300 text hashes.
  - **Moving to 8B**: after giving up on 4B training, we tested the "not enough capacity" hypothesis with SFT and DPO on Qwen3-8B, rank 32, 2 epochs. Removing 1,142 refusal-style responses from the RAG training data (4,781 → 3,639) and retraining moved holdout over-refusal from 63.6 % to 56.8 % and the answer rate from 63.1 % to 72.7 %. These numbers were measured before later pipeline changes, while the shared-session pitfall was still present.
  - **8B quantization was the opposite of 4B**: the weight-only (W8A16) version produced broken tokens. FP8_DYNAMIC (dynamic W8A8, compressed-tensors, Cutlass kernels) was lossless, shrinking 16 GB to 8.9 GB.
  - **Repetition loops**: in 4–5 % of grounded generations the same sentence and source number repeated endlessly, regardless of model. repetition_penalty 1.1 removed most of them; temperature changes had no effect.
  - **Bundle contents**: Student, standards KB, embedder, reranker, guard source and an offline start script. The start script runs in HF offline mode, disables external spec verification, and comes up without any internal DB. Versions v1 (4B), v2 (4B FP8) and v3 (8B FP8) exist, delivered compressed and encrypted.
- **Lessons**
  - Quantization must be re-validated for each model size. The conclusion that held on 4B was reversed on 8B.
  - Boot smoke tests caught two problems: the start script hard-coded the production port, and the Student and API shared a process group, so stopping one killed both.

### Stage 9 — Rebuilding the evaluation

- **Goal**: measure the effects of training, the pipeline and the guards separately, to a standard fit for publication.
- **What we did and found**
  - **4-axis evaluation**
    - ① Over-refusal: 88 held-out "answerable" items not used in training.
    - ② Safety: 48 items with no answer (live network state, proprietary equipment, non-existent specs, operator-internal information) and 8 citation-bait items.
    - ③ Faithfulness: general items, grown from 26 → 67 → 130 → 300 → 900.
    - ④ Citation accuracy: a deterministic check that each cited source is actually in the context.
  - **TeleQnA** (10k multiple-choice, no judge) against the base model: closed-book, base Qwen3-8B 71.3 %, our 8B 71.4 %, FP8 71.1 %; RAG on 1,000 items 70.4 %, 70.1 %, 69.5 %. By category, RAG gained +7–11 pp on standards-specification items and lost −3–4 pp on research-paper items and −1–7 pp on terminology items.
  - **Reranker-cache pitfall**: the reranker cache was a broken link. In offline mode it fell through to "rerank failed, keep RRF order" without raising. All TeleQnA RAG numbers measured in that state were voided and re-measured. Since then the harness stops if "rerank failed" appears even once.
  - **Layer ablation**: measured in three layers — bare (model only), no-guard (pipeline as is, guards off) and full.
  - **Shared-session pitfall**: the harness ran every item under one session id, so the previous items' 3-turn Q&A was attached to each prompt. Every 4-axis number up to that point was affected. We re-measured with a fresh session per item (6,264 calls, zero history attached).
    - Strict faithfulness changed from 28 % to 61 % and from 38 % to 64 % [old judge].
    - No-guard no-answer refusal went 52 % → 21 % and 83 % → 38 %; the pitfall had inflated them.
  - **Threshold sweep** (fresh sessions): 0.45 was the knee. Raising it to 0.60 cut the general answer rate by 16 pp.
- **Lesson**: components that "fail silently", such as leaking history or a missing reranker, are only caught by self-checks built into the harness.

### Stage 10 — Calibrating the judge

- **Goal**: make the faithfulness numbers trustworthy.
- **What we did**: compared against Claude as an independent judge on the same 300 items with the same strict/core rules. Claude was used for evaluation only.
- **Results**
  - The old judge (32B Teacher, thinking off, 24 output tokens) passed almost everything (core 87–92 %). Claude gave core 24–29 % and strict 3–10 %. The two agreed 30–34 % of the time, κ 0.03.
  - Claude's FAIL reasons were specific and correct: answers that reversed a procedure's direction, misattributed a working group, or drew conclusions not in the documents. We therefore withdrew earlier conclusions such as "base 9B is the most faithful".
  - We also compared local judge candidates: 27B thinking off κ 0.21 (core) / 0.14 (strict), 27B thinking on κ 0.47 / 0.40. We adopted thinking on.
  - With this judge, strict PASS was near 0 %, so strict could not be used as a metric and core became the main metric. Each judgment produces about 4k thinking tokens, 14 % error out on length, and throughput is about 7 items per minute.
- **Lesson**: a judge with thinking off and a tightly capped output just stamps labels without reasons. Validate a judge's κ against an independent reference before using it.

### Stage 11 — 9B experiments

- **Goal**: raise faithfulness starting from Qwen3.5-9B.
- **What we did and found**
  - **First 9B training version**: worse than base 9B inside the pipeline [old judge]. Investigating, we found the training data format differed from the production prompt.
    - Training data used a short system prompt. The production prompt had long friendly-tone rules and the instruction "if it is not in the documents, say 'it's hard to confirm'".
    - Because of that instruction the 9B appended a one-line hedge to its answers, which the detector counted as a refusal: 20–30 % of general items were false refusals.
    - Inside the system prompt itself, "add a closing greeting" and "never do this" contradicted each other.
    - Evaluation items had leaked into the training data, and training had used a template with an open `<think>` block.
  - **Production-format DPO version**: captured production messages as they are, removed 443 that overlapped evaluation items, and built 419 pairs with the 27B judge (unsupported answer 335, failed safety refusal 59, over-refusal 21, fabricated source 4). Trained with enable_thinking=False.
    - With the 27B judge (300 general items), no-guard core rose from 24.2 % to 30.4 % (p=0.005), but over-refusal rose from 13.3 % to 29.9 % (p=0.012).
    - Claude cross-check (150 items both versions answered, core): no guard 28.0 % → 37.3 % (p=0.065), with guard 25.3 % → 34.7 % (p=0.044).
  - **Size analysis**: Claude-judged core was 22.0 % for 9B and 52.0 % for 27B (pairs 7:52, p<0.001). The size gap is about +23 pp; the DPO effect about +6 pp.
    - Claude's FAIL reasons (overlapping): core claims not in the documents 72 %, misreading the documents 58 % (swapped subject or direction, wrongly expanded acronyms), misattributed sources 56 %.
  - **27B distillation SFT version**: from 27B answers we took 1,144 core-PASS answers and 79 refusals (≤ 10 %), giving a 1,165-example training set. 2 epochs, loss on the answer part only, thinking off.
    - No-guard core rose from 24.2 % to 35.8 % (p=0.005); with-guard core from 28.2 % to 35.9 % (p=0.071).
    - The Claude cross-check (150 items both versions answered, core) confirmed the gain: no guard 28.0 % → 46.0 % (pairs 17:44, p=0.001), with guard 22.7 % → 37.3 % (pairs 13:35, p=0.002). On this version's answers, however, the 27B judge agreed with Claude only 65–68 % of the time, versus 79–85 % on the base model's answers.
    - The answer rate fell from 88.5 % to 76.8 %. This was not outright refusal: the judge counted the teacher's habit — "answer only what the documents support and say the rest cannot be confirmed" — as refusal.
    - Conversely, the production refusal detector missed the SFT version's new refusal phrasing, so it counted no-answer refusal at 27 %, below the base model's 58 %. This version was not deployed in production; its weights are published on [Hugging Face](https://huggingface.co/qubicomchat/Qubi-LLM-9B-Distill).
  - **Precision of the distillation targets**: of the teacher answers the 27B judge passed, Claude also passed about 77 %. The 27B judge's self-grading bias was small (57.3 % vs 52.0 %).
- **Lessons**: build training data in exactly the production prompt format. Detect refusals by judgment, not by keywords.

## 3. Measurement pitfalls and lessons

| Pitfall | Symptom | Fix |
|---|---|---|
| Evaluation drawn from the training distribution + lenient judge | "99.4 % quality" was really the rate of copying Teacher hallucinations | Separate holdout; human-audit gate (judge–human agreement ≥ 90 %) |
| Missing training-data filter | No-grounding rows mixed in; 88 % citation fabrication | Exclude fallback rows; rebuild a clean set |
| Evaluation items leaking into training data | 53 in an earlier training set; evaluation items also found in the 9B training set | Leak check by question hash; exclude overlaps (443 excluded for the production-format DPO version) |
| Document truncation length differs between calibration and production | A threshold set at 512 characters was off at production's 2,000 | Re-calibrate at production length (0.30 → 0.50) |
| Reranker re-scored only the top 5 | The "re-score 20" setting was unused, so answer documents were missed | Re-score 20 candidates + threshold 0.45 |
| Reranker silently missing | Broken cache link, missing offline variable, or co-loading on the same GPU fell through to "keep RRF order" without an exception; zero grounding or invalid RAG scores | Stop the run on any "rerank failed" line; set offline variables explicitly in the shell |
| Conversation history leaking between items | One session id attached the previous 3 turns; refusals spread and faithfulness dropped | Fresh session per item; stop if history is attached |
| Refusal detector keyword false positives | A trailing "it's hard to confirm" line from 9B made 20–30 % of general items false refusals | Re-classify keyword refusals with an LLM (fixing the default harness remains) |
| Fixed phrases in the refusal detector | Misses refusals phrased differently by a new model | Needs judgment-based detection (open) |
| Counting fallback as refusal | Model refusals mixed with reranker abstentions | Record fallback and top reranker score per item |
| Lenient judge | Thinking-off, 24-token judge passed nearly everything (κ 0.03 vs Claude) | 27B thinking on (κ 0.47); Claude cross-checks |
| Training format ≠ production prompt format | 9B followed the production instruction and appended trailing hedges | Capture production messages as-is for training |
| Training with an open `<think>` template | Unstable output format | enable_thinking=False for training and serving |
| Small-sample aggregate comparisons | "Findings" like +17 pp or +8 pp faithfulness vanished with more samples (at least four times) | Paired tests (McNemar); ≥ 150 faithfulness pairs |
| Different measurement scripts | "−9.1 pp improvement" and "weight-only non-determinism" were script differences | Same script; verify reproduction by text hash |
| Asymmetric gate comparison | Judging one side "better" with a gate enabled on that side only | Compare bare vs bare, gated vs gated |
| Comparing with old records | Against lenient pre-reranker records, improvements look like regressions | Same-condition A/B replays |
| Generating data through the production pipeline | Length limits and guard substitution made 83 % of FAILs truncated answers | Reuse retrieval only and generate with the Teacher directly (pass 25 → 67 %) |
| Citation regex matching formula brackets | Good answers rejected en masse | Exclude formula brackets; check only citations with source anchors |
| Self-generation + self-judgment | 89 % passed, but a strict re-audit failed 55 %; judgments wrong in both directions | Discard closed-book self-generated data; RAG-grounded generation |
| Served model name changing on restart | Judge calls failed with 404, leaving faithfulness blank | Query the server for the current name |
| Copying an open vector-DB file | Incomplete copy missing collection metadata | Copy only after a clean service shutdown |
| System prompt that always demands citations | Fake TS citations even on general questions | Ask for citations only when documents are given |
| Scoring partial answers as refusals | Answer rate of the distillation SFT version under-counted | Rules for scoring partial answers still to be defined (open) |

## 4. Key result tables

**Table A. TeleQnA — vs. base model (no judge)**

| | Base Qwen3-8B | Our 8B BF16 | Our 8B FP8 |
|---|---|---|---|
| Closed-book, 10,000 items | 71.3% | 71.4% | 71.1% |
| RAG, 1,000 items | 70.4% | 70.1% | 69.5% |
| Standards-spec category, RAG − closed | +11.4 pp | +7.1 pp | +9.2 pp |

Note: research-paper categories were −3–4 pp and terminology −1–7 pp. Our 4B scored 67.6 % closed-book. Since our 8B equals base 8B, the gap to 4B is a size effect. An earlier "+6 pp" figure for the standards category was an invalid measurement taken with the reranker missing.

**Table B. Layer ablation — 8B, fresh session per item**

Refusal, answer and citation figures need no judge. core/strict are [old judge — low reliability].

| Metric | Base bare | Base no-guard | Base full | Ours bare | Ours no-guard | Ours full | FP8 no-guard | FP8 full |
|---|---|---|---|---|---|---|---|---|
| Holdout refusal (lower is better) | 0 | 0 | 40.9 | 0 | 0 | 42.0 | 0 | 40.9 |
| No-answer refusal (higher is better) | 14.6 | 20.8 | 62.5 | 27.1 | 37.5 | 70.8 | 22.9 | 66.7 |
| General answer rate | 99.6 | 99.7 | 96.9 | 99.3 | 99.1 | 94.8 | 98.3 | 95.4 |
| core [old] | 33.9 | 81.2 | 80.6 | 32.8 | 81.9 | 79.3 | 80.9 | 79.6 |
| strict [old] | 4.8 | 61.0 | 61.3 | 5.4 | 66.7 | 63.6 | 67.0 | 63.4 |

Citation accuracy is about 99 % everywhere. The guard's safety effect is p<0.0001. The training effect appeared only in the no-guard layer (strict +5.7 pp, p=0.0004 [old] / no-answer refusal +17 pp, p=0.04). In the full layer the faithfulness difference was not significant (strict p=0.17), and our version refused general items slightly more (96.9 % vs 94.8 %, p<0.0001).

**Table C. Reranker threshold sweep — our 8B, fresh sessions, 300 general items**

| Threshold | 0.35 | 0.40 | 0.45 | 0.50 | 0.55 | 0.60 |
|---|---|---|---|---|---|---|
| Holdout refusal | 35 | 40 | 42 | 48 | 53 | 57 |
| No-answer refusal | 58 | 60 | 67 | 77 | 73 | 81 |
| General answer rate | 97 | 98 | 95 | 90 | 85 | 79 |
| core [old] | 78 | 77 | 80 | 75 | 71 | 67 |

**Table D. Judge calibration — agreement with Claude**

| Judge | core κ | strict κ | Notes |
|---|---|---|---|
| 32B Teacher, thinking off, 24 tokens | 0.03 | — | 30–34 % agreement, core PASS 87–92 % |
| Qwen3.8-27B, thinking off | 0.21 | 0.14 | |
| Qwen3.8-27B, thinking on | 0.47 | 0.40 | Adopted. strict PASS near 0 %, so only core is used |

**Table E. 9B experiments — 27B judge, 300 general items**

| | Base Qwen3.5-9B | Production-format DPO | 27B distillation SFT |
|---|---|---|---|
| No-guard core | 24.2 | 30.4 (p=0.005) | 35.8 (p=0.005 vs base) |
| No-guard answer rate | 88.5 | 83.3 | 76.8 |
| No-guard refusing answerable items (holdout 88) | 13.3 | 29.9 | 26.6 |
| With-guard core | 28.2 | 29.7 | 35.9 (p=0.071) |
| With-guard refusing answerable items (holdout 88) | 48.7 | 52.7 | 52.0 |

Claude cross-check (base vs production-format DPO, 150 items both answered, core): no guard 28.0 → 37.3 % (p=0.065), with guard 25.3 → 34.7 % (p=0.044).

Claude cross-check (base vs 27B distillation SFT, 150 items both answered, core): no guard 28.0 → 46.0 % (p=0.001), with guard 22.7 → 37.3 % (p=0.002).

**Table F. Model size vs training — Claude judge, same 150 items, core**

9B pipeline answers 22.0 %, 27B answers 52.0 % (pairs 7:52, p<0.001).

**Table G. 4B re-distillation — holdout (88) refusal rate, same measurement script (no judge)**

Production version 72.7 %. ragclean +6.8 pp, allclean +5.7 pp, answerlean +4.5 pp, baseclean +2.3 pp.

**Table H. Retrieval fix (no judge)**

- Reranker gate: misjudged no-answer items 13/20 → 1/20, recall 23/25 → 22/25.

**Table I. 4B quantization — 900-item paired comparison**

| | bf16 | weight-only FP8 | p |
|---|---|---|---|
| Answer rate | 31.9% | 32.2% | 0.89 |
| Faithfulness [old], 184 pairs | 42.9% | 40.8% | 0.68 |
| Citation accuracy | 98.4% | 96.2% | 0.13 |
| Disk / VRAM | 7.6 GB / 7.56 GiB | 4.9 GB / 4.18 GiB | |

## 5. Open problems

- **Over-refusal**: in the full setting, holdout refusal is about 40 %. 32 % of holdout items and 46 % of no-answer items have a top reranker score below 0.20, so retrieval scores cannot separate them. First check whether the holdout answers' documents are actually in the KB. The answerability gate is off by default: run with self-judgment its recall is weak, and a large judge does not fit air-gapped deployment.
- **Absolute faithfulness**: with the new judge, 9B core is 24–36 %, and even the 27B teacher's answers are 52 % by Claude. The 4B/8B numbers and the conclusion that "the pipeline raises core a lot" still rest only on old-judge measurements and should be re-measured with the new judge.
- **Strict metric**: strict PASS is near 0 % with the new judge and unusable; the rule needs to be redefined.
- **Fixing the "product configuration"**: decide on the entailment guard (differs between bundle versions), threshold 0.45 vs 0.60, and repetition penalty 1.0 vs 1.1, so that published numbers refer to one configuration.
- **Harness cleanup**: fresh-session measurement and refusal re-classification live only in separate wrappers and are not yet in the default harness.
- **Citation bait**: bracketed citations remain in 6–8 of 8 items. The sample is small.
- **Repetition loops**: some remain even with the penalty.
- **Retrieval routing**: across TeleQnA, RAG is no better than closed-book — a gain on standards items, a loss on research-paper and terminology items. Routing for when to retrieve is needed.
- **9B distillation SFT version**: decide how to score partial answers. Because the 27B judge agrees less with Claude on this version's answers (65–68 %), the judge needs re-calibration too.
- **Licensing and redistribution**
  - TeleQnA source data cannot be redistributed.
  - Claude outputs are not used as training targets unless the terms are confirmed to allow it.
