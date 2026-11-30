#!/usr/bin/env bash
# Qubi RAG 오프라인 번들 v3 조립 — 8B FP8_DYNAMIC Student(allcleanfilt-r32e2-dpo-fp8) + Milvus KB + 임베더/리랭커 + rag_service(가드) + 기동스크립트.
# v2(4B fp8w)와 차이: ① Student 8B, ② FP8_DYNAMIC(compressed-tensors/Cutlass) → Marlin 강제 불필요(제거), ③ VRAM 커짐(24GB 권장).
set -eo pipefail
cd "$(dirname "$0")/../.." || exit 1
OUT=${OUT:-$PWD/../qubi-rag-bundle}
STUDENT=qwen3-8b-student-merged-allcleanfilt-r32e2-dpo-fp8
LOG=logs/build_bundle_v3.log
say(){ echo "[$(date +%H:%M:%S)] $*" | tee -a "$LOG"; }
: > "$LOG"; echo "RUNNING" > /tmp/build_bundle_v3_state
say "=== 번들 v3 조립 시작 (8B FP8_DYNAMIC) → $OUT ==="
[ -d "data/training/$STUDENT" ] || { say "❌ 중단: student 없음 data/training/$STUDENT"; echo FAIL > /tmp/build_bundle_v3_state; exit 1; }
rm -rf "$OUT"; mkdir -p "$OUT"/data/training "$OUT"/data/raw "$OUT"/hf_cache/hub

# 1) 코드 (rag_service + API + 가드 + 검증레이어) — .bak/__pycache__ 제외
say "코드(src, pyproject) 복사"
cp -a src "$OUT"/src
[ -f pyproject.toml ] && cp -a pyproject.toml "$OUT"/
find "$OUT"/src -name "__pycache__" -type d -prune -exec rm -rf {} + 2>/dev/null || true
find "$OUT"/src -name "*.bak*" -delete 2>/dev/null || true

# 2) Student 모델 (8B FP8_DYNAMIC, ~8.9G)
say "Student 모델 복사 (8B FP8_DYNAMIC, ~8.9G)"
cp -a "data/training/$STUDENT" "$OUT"/data/training/

# 3) KB — 라이브(8888 점유) 직접 cp 금지 → 일관 스냅샷 eval.db 를 milvus_qubi.db 로
say "KB 복사 (일관 스냅샷 milvus_qubi_eval.db → milvus_qubi.db, ~12G)"
cp -a data/milvus_qubi_eval.db "$OUT"/data/milvus_qubi.db

# 4) 소형 런타임 data
say "소형 data(learned/cache/glossary) 복사"
for f in chunk_penalties.json external_spec_cache.json learned_expansions.json \
         learned_standard_params.json enricher_state.json acronym_realtime_daily.json; do
  [ -f "data/$f" ] && cp -a "data/$f" "$OUT"/data/
done
[ -d data/raw/curated ] && cp -a data/raw/curated "$OUT"/data/raw/

# 5) HF 캐시 (임베더 BGE-M3 + 리랭커 bge-reranker-v2-m3)
say "임베더+리랭커 캐시 복사 (~6.5G)"
cp -a ~/.cache/huggingface/hub/models--BAAI--bge-m3 "$OUT"/hf_cache/hub/
cp -a ~/.cache/huggingface/hub/models--BAAI--bge-reranker-v2-m3 "$OUT"/hf_cache/hub/

# 6) requirements freeze
say "requirements freeze"
python -m pip freeze > "$OUT"/requirements.txt 2>/dev/null || echo "# pip freeze 실패" > "$OUT"/requirements.txt

# 7) 기동 스크립트 — FP8_DYNAMIC 은 Marlin 강제 불필요(Cutlass 자동). VRAM 옵션(GPU_MEM_UTIL/MAXLEN) 노출.
say "start_service.sh 생성 (FP8_DYNAMIC / Cutlass, Marlin 없음)"
cat > "$OUT"/start_service.sh <<'START'
#!/usr/bin/env bash
# Qubi RAG 서비스 기동 v3 (오프라인, 8B FP8_DYNAMIC Student). Student vLLM(9001, 내부) + RAG API(8888, 외부노출).
# 사전: python 환경에 requirements.txt 설치됨(또는 동봉 venv). GPU 24GB 권장(8B+임베더+리랭커 동거 시).
set -eo pipefail
BUNDLE="$(cd "$(dirname "$0")" && pwd)"
PY="${PY:-python}"                       # deps 설치된 python (예: /opt/venv/bin/python)
GPU="${GPU:-0}"
GPU_MEM_UTIL="${GPU_MEM_UTIL:-0.6}"      # 24GB→0.6 권장 / 16GB→0.7+MAXLEN 축소(빠듯)
MAXLEN="${MAXLEN:-8192}"                  # RAG 프롬프트 짧음 → 8192로 KV 절약(16384도 가능)
STUDENT="$BUNDLE/data/training/qwen3-8b-student-merged-allcleanfilt-r32e2-dpo-fp8"
export HF_HOME="$BUNDLE/hf_cache"
export HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1
# 1) Student vLLM — FP8_DYNAMIC(compressed-tensors)은 vLLM이 Cutlass FP8 커널로 자동 인식(Marlin 강제 불필요)
echo "[start] Student vLLM 기동 (GPU$GPU, 9001, 8B FP8_DYNAMIC / Cutlass, util=$GPU_MEM_UTIL len=$MAXLEN)"
CUDA_VISIBLE_DEVICES="$GPU" nohup "$PY" -m vllm.entrypoints.openai.api_server \
  --model "$STUDENT" --served-model-name "$STUDENT" --port 9001 --host 0.0.0.0 \
  --gpu-memory-utilization "$GPU_MEM_UTIL" --max-model-len "$MAXLEN" --tensor-parallel-size 1 --dtype auto \
  --trust-remote-code --default-chat-template-kwargs '{"enable_thinking": false}' \
  > "$BUNDLE/vllm_9001.log" 2>&1 &
for i in $(seq 1 72); do
  [ "$(curl -s -m3 -o /dev/null -w %{http_code} http://localhost:9001/health)" = "200" ] && break; sleep 5
done
echo "[start] 9001 health=$(curl -s -m3 -o /dev/null -w %{http_code} http://localhost:9001/health)"
# 2) RAG API (검색+리랭커+student생성+strict_cite+translate+가드)
export QUBI_VLLM_URL="http://localhost:9001/v1/chat/completions"
export QUBI_VLLM_MODEL="$STUDENT"
export QUBI_VLLM_HEALTH_URL="http://localhost:9001/health"
export QUBI_STRICT_CITE=1 QUBI_RERANK_GROUNDING=1 QUBI_TRANSLATE_ON_MISS=1
export QUBI_EXTERNAL_VERIFY=0 QUBI_GROUNDING_GUARD=1 QUBI_ENTAILMENT_GUARD=1
export QUBI_L5_HARDGATE=1 QUBI_L9_CRITICAL_GATE=1
export QUBI_REPETITION_PENALTY=1.1   # 퇴행성 반복 루프 억제 (검증: 4~5%→~2%, 심각루프 제거)
export QUBI_COMPANY_MILVUS_DB_PATH="$BUNDLE/data/__no_company__.db"
echo "[start] RAG API 기동 (8888)"
cd "$BUNDLE"
CUDA_VISIBLE_DEVICES="$GPU" exec "$PY" -m uvicorn src.qubi.core.api.server:app --host 0.0.0.0 --port 8888
START
chmod +x "$OUT"/start_service.sh

# 8) README
say "README_DEPLOY.md 생성"
cat > "$OUT"/README_DEPLOY.md <<'README'
# Qubi RAG 서비스 번들 v3 (8B FP8_DYNAMIC Student + Milvus KB + 가드)

telecom 3GPP 규격 RAG 서비스. 다른 프로젝트는 HTTP API(/chat)로 질문→근거답변/거절 수신.
⚠️ 이 안의 Student(8B)는 단독으론 확신 날조 위험 → 반드시 이 서비스(RAG+가드) 형태로만 사용.

## v2(4B) 대비 변경
- Student: qwen3-8b-student-merged-allcleanfilt-r32e2-dpo-fp8 (8B, FP8_DYNAMIC = W8A8 동적, compressed-tensors)
  → 디스크 8.9G(bf16 16G 대비 -44%), 로드 VRAM ~8~9G. 성능은 bf16 8B와 동등(4축·짝비교 검증).
- 검증 결과(4B fp8w → 8B fp8): 충실성 56.5%→78.7%, TeleQnA(1만 객관식) 정답률 67.6%→71.5%(+3.9%p),
  표준 스펙 카테고리는 +4~8%p. 근거 있을 때의 답 신뢰도가 크게 향상.
- 거절필터 정제 데이터로 재학습(rank32/ep2): 답변율 63.1→72.7%, 과잉거절 63.6→56.8% 개선(충실성 유지).
- FP8_DYNAMIC 은 vLLM 이 Cutlass FP8 커널로 자동 인식 → v2의 Marlin 강제(VLLM_TEST_FORCE_FP8_MARLIN) 제거됨.

## 구성
- data/training/qwen3-8b-student-merged-allcleanfilt-r32e2-dpo-fp8 : 생성 LLM(내부, 8B FP8_DYNAMIC)
- data/milvus_qubi.db          : 3GPP KB 벡터DB (일관 스냅샷)
- hf_cache/                    : 임베더 BGE-M3 + 리랭커 bge-reranker-v2-m3 (오프라인)
- src/ + requirements.txt      : rag_service + API + 가드(거절/엔테일먼트/L1~L12)
- start_service.sh             : 기동 스크립트 (Cutlass 자동, VRAM 옵션 노출)

## 요구사항 (★ v2보다 VRAM 증가)
- GPU **24GB 권장** (8B ~8.9G + 임베더 ~2.3 + 리랭커 ~2.3 + KV → 여유 확보).
  - 24GB: GPU_MEM_UTIL=0.6 (기본) 그대로.
  - 16GB: 빠듯. GPU_MEM_UTIL=0.7 MAXLEN=4096 로 낮추고 동시요청 최소화(권장은 24GB↑).
- Python 3.12 + requirements.txt 설치 (동일 플랫폼이면 원본 .venv 복사가 가장 간단).

## 기동
```
pip install -r requirements.txt          # 또는 동일플랫폼 venv 복사
PY=/path/to/python GPU=0 ./start_service.sh
# VRAM 조절: GPU_MEM_UTIL=0.7 MAXLEN=4096 PY=... GPU=0 ./start_service.sh
```
→ 내부 Student vLLM(9001) + 외부 RAG API(8888) 기동.

## 호출 (다른 프로젝트)
```
curl -X POST http://HOST:8888/api/v1/auth/token ...   # JWT 발급
curl -X POST http://HOST:8888/chat \
  -H "Authorization: Bearer <token>" -H "Content-Type: application/json" \
  -d '{"message":"n79 100MHz 대역폭이 뭐야?","session_id":"projA-1"}'
```
응답: 근거답변(+[출처N]+신뢰등급) 또는 근거없으면 거절(fallback). 멀티턴=session_id, 스트리밍=stream:true.

## 보안/상용화
- 가중치·KB는 독점 자산 → 전송 시 tar+zstd+gpg AES-256, 박스에선 LUKS/BitLocker+TPM 볼륨 권장.
- 8888은 JWT 인증. 다른 프로젝트에 키 발급.
- KB는 telecom 전용 — 타 도메인은 해당 도메인 문서로 재인덱싱 필요.
README

# 9) VERSION
{ echo "bundle: v3"; echo "student: $STUDENT"; echo "quant: FP8_DYNAMIC (W8A8 dynamic, compressed-tensors/Cutlass) — Marlin 불필요"; \
  echo "KB: milvus_qubi_eval.db (일관 스냅샷)"; \
  echo "built: $(date +%Y-%m-%d_%H:%M)"; echo "git: $(git rev-parse HEAD 2>/dev/null || echo n/a)"; } > "$OUT"/VERSION.txt

say "=== v3 조립 완료. 총 크기: $(du -sh "$OUT" | cut -f1) ==="
say "구성: $(ls "$OUT")"
echo "DONE" > /tmp/build_bundle_v3_state
