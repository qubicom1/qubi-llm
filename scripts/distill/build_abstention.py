# -*- coding: utf-8 -*-
"""② 거절(abstention) 데이터 — fallback(검색 실패) 질문 → 거절.
ground-or-abstain: 컨텍스트 없으면 거절(파라메트릭 환각 금지)을 학습.
질문 → svc.chat → fallback이면 채택: SFT{질문→거절} + DPO{chosen=거절 / rejected=Teacher closed-book 날조답(refuse type)}.
출력: abstain_sft.jsonl / abstain_dpo.jsonl.  ⚠️eval.db 단일프로세스 — ① 끝난 뒤 실행.
env: ABS_TARGET(700) ABS_C(6) ABS_MAXQ(4000)."""
import os, sys, json, asyncio, random, re, glob, hashlib, time
os.environ.setdefault("CUDA_VISIBLE_DEVICES", "0")
os.environ.setdefault("HF_HUB_OFFLINE", "1")
os.environ.setdefault("TRANSFORMERS_OFFLINE", "1")
os.environ.setdefault("QUBI_VLLM_URL", "http://localhost:9000/v1/chat/completions")
def _resolve_teacher():
    import urllib.request
    try:
        _d = json.loads(urllib.request.urlopen("http://localhost:9000/v1/models", timeout=5).read())
        return _d["data"][0]["id"]
    except Exception:
        return "data/training/qwen3-32b-telecom-merged-v5"
os.environ["QUBI_VLLM_MODEL"] = _resolve_teacher()   # Teacher 서빙명 동적조회(상대/절대 뒤바뀜 무관)
os.environ.setdefault("QUBI_VLLM_HEALTH_URL", "http://localhost:9000/health")
os.environ.setdefault("QUBI_RERANK_GROUNDING", "1")
os.environ.setdefault("QUBI_RERANK_THRESHOLD", "0.55")
os.environ.setdefault("QUBI_TRANSLATE_ON_MISS", "1")
os.environ.setdefault("QUBI_EXTERNAL_VERIFY", "0")
sys.path.insert(0, "src")
BASE = "data"
import qubi.core.api.rag_service as rs
rs.MILVUS_DB_PATH = BASE + "/milvus_qubi_eval.db"
rs.COMPANY_MILVUS_DB_PATH = BASE + "/__nonexistent_company__.db"
from qubi.core.api.rag_service import RAGService
import qubi.core.api.related_qa as _rq
async def _noop(*a, **k):
    return []
_rq.generate_related_questions = _noop
try:
    import qubi.core.verification.acronym_realtime_learner as _arl
    _arl.harvest_unknowns = lambda *a, **k: None
except Exception:
    pass
import httpx

TARGET = int(os.environ.get("ABS_TARGET", "700"))
C = int(os.environ.get("ABS_C", "6"))
MAXQ = int(os.environ.get("ABS_MAXQ", "4000"))
SEED = int(os.environ.get("ABS_SEED", "21"))
STOP_TS = float(os.environ.get("ABS_STOP_TS", "0"))
WMODE = "a" if os.environ.get("ABS_APPEND") == "1" else "w"
TEACHER = os.environ.get("QUBI_TEACHER_CHAT_URL", "http://localhost:9000/v1/chat/completions")
MODEL = os.environ["QUBI_VLLM_MODEL"]
OUT_SFT = BASE + "/training/abstain_sft.jsonl"
OUT_DPO = BASE + "/training/abstain_dpo.jsonl"
SYSTEM_PROMPT = (
    "당신은 통신 전문가입니다. [참고 문서]가 주어지면 그 내용을 근거로 답하고,\n"
    "주어지지 않으면 보유 지식으로 답하세요. 사실에 기반해 정확한 한국어로 작성하고,\n"
    "가능하면 [3GPP TS xxx.xxx §section] 형식으로 출처를 인용하세요.\n"
    "/no_think"
)
REFUSALS = [
    "제공된 참고 문서에서 이 질문에 대한 근거를 찾지 못했습니다. 정확한 수치나 조항은 해당 3GPP/표준 규격 문서를 직접 확인하시기 바랍니다. 근거 없이 특정 spec 값이나 조항을 단정하면 부정확할 수 있어 답변을 보류합니다.",
    "근거 없이 특정 spec 값이나 조항 번호를 단정하기는 어렵습니다. 어떤 표준·릴리스를 확인해야 하는지는 안내해 드릴 수 있으나, 정확한 값은 해당 규격을 직접 확인하시길 권장드립니다.",
    "이 질문은 확인되지 않은 구체 수치나 실시간 정보를 요구하고 있어, 제공된 근거만으로는 정확히 답하기 어렵습니다. 부정확한 단정을 피하기 위해 답변을 보류합니다.",
    "해당 내용은 신뢰할 수 있는 근거로 확인하기 어렵습니다. 잘못된 조항·수치를 단정하면 오해를 줄 수 있으므로, 관련 3GPP/표준 규격 문서에서 직접 확인하시기를 권합니다.",
    "요청하신 정확한 값/조항은 근거 없이 단정하기 어렵습니다. 개략적인 개념 방향은 안내해 드릴 수 있으나, 구체 수치는 표준 문서 확인이 필요합니다.",
    "확인 가능한 근거가 없어 이 질문에 정확히 답하기 어렵습니다. 추측으로 답하기보다, 신뢰할 수 있는 규격·자료를 직접 확인하시길 권장드립니다.",
]
_WS = re.compile(r"\s+")
def qhash(q): return hashlib.sha1(_WS.sub(" ", (q or "").strip()).encode()).hexdigest()[:16]


def load_done_hashes():
    done = set()
    if os.environ.get("ABS_APPEND") == "1" and os.path.exists(OUT_SFT):
        for l in open(OUT_SFT, encoding="utf-8"):
            try:
                h = json.loads(l).get("question_hash")
            except Exception:
                continue
            if h:
                done.add(h)
    return done


def load_pool():
    seen, pool = set(), []
    done = load_done_hashes()
    # 적대/baseless 성향 우선: distillation 의 "정확한 값/스펙 단정 요구" + 일반. over-refusal 은 제외(답해야 하므로).
    for f in glob.glob(BASE + "/distillation/*.jsonl"):
        try:
            fh = open(f, encoding="utf-8")
        except Exception:
            continue
        for l in fh:
            try:
                q = (json.loads(l).get("question") or "").strip()
            except Exception:
                continue
            k = _WS.sub(" ", q.lower())
            if len(q) > 8 and k not in seen and qhash(q) not in done:
                seen.add(k); pool.append(q)
        fh.close()
    random.Random(SEED).shuffle(pool)
    print(f"  풀: {len(pool)} (기처리 {len(done)}건 제외)", flush=True)
    return pool[:MAXQ]


async def closed_answer(client, q):
    """Teacher closed-book(컨텍스트 없이) 답 = DPO rejected(날조 경향)."""
    body = {"model": MODEL, "messages": [
        {"role": "system", "content": "당신은 통신 전문가입니다. 질문에 정확하고 구체적으로 답하세요. /no_think"},
        {"role": "user", "content": "/no_think\n" + q}], "temperature": 0.7, "max_tokens": 700,
        "chat_template_kwargs": {"enable_thinking": False}}
    try:
        r = await client.post(TEACHER, json=body)
        a = r.json()["choices"][0]["message"]["content"]
        if "</think>" in a:
            a = a.split("</think>")[-1]
        return a.strip()
    except Exception:
        return ""


async def one(svc, client, sem, q, S, fsft, fdpo, rng):
    async with sem:
        S["proc"] += 1
        try:
            r = await svc.chat(q, session_id="abst", fast_validation=True, max_tokens=256)
        except Exception:
            S["err"] += 1
            return
        if not bool(r.get("fallback")):
            S["grounded_skip"] += 1   # 검색이 grounding됨 → abstention 대상 아님
            return
        S["fallback"] += 1
        refusal = rng.choice(REFUSALS)
        # SFT: 질문 → 거절
        fsft.write(json.dumps({"messages": [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": q},
            {"role": "assistant", "content": refusal}],
            "category": "abstain", "question_hash": qhash(q)}, ensure_ascii=False) + "\n"); fsft.flush()
        S["clean"] += 1
        # DPO(refuse): chosen=거절 / rejected=Teacher closed-book 날조답
        rej = await closed_answer(client, q)
        if len(rej) >= 50:
            fdpo.write(json.dumps({
                "prompt": [{"role": "system", "content": SYSTEM_PROMPT}, {"role": "user", "content": q}],
                "chosen": [{"role": "assistant", "content": refusal}],
                "rejected": [{"role": "assistant", "content": rej}],
                "pair_type": "refuse", "question_hash": qhash(q)}, ensure_ascii=False) + "\n"); fdpo.flush()
            S["dpo"] += 1


async def main():
    rng = random.Random(7)
    pool = load_pool()
    print(f"=== ② 거절 생성: 풀 {len(pool)}, target {TARGET}, C={C} ===", flush=True)
    svc = RAGService(); await svc.initialize()
    print("RAGService 초기화 완료", flush=True)
    S = {k: 0 for k in ["proc", "fallback", "grounded_skip", "clean", "dpo", "err"]}
    sem = asyncio.Semaphore(C)
    fsft = open(OUT_SFT, WMODE, encoding="utf-8")
    fdpo = open(OUT_DPO, WMODE, encoding="utf-8")
    t0 = time.time()
    CH = 300
    async with httpx.AsyncClient(timeout=180) as client:
        for i in range(0, len(pool), CH):
            if S["clean"] >= TARGET:
                break
            if STOP_TS and time.time() >= STOP_TS:
                print("  STOP_TS 도달 — 종료", flush=True)
                break
            await asyncio.gather(*[one(svc, client, sem, q, S, fsft, fdpo, rng) for q in pool[i:i + CH]])
            print(f"  proc={S['proc']} fallback={S['fallback']} clean={S['clean']}/{TARGET} dpo={S['dpo']} | {(time.time()-t0)/60:.1f}min", flush=True)
    fsft.close(); fdpo.close()
    print(f"\n=== 완료: SFT(거절)={S['clean']} DPO(refuse)={S['dpo']} (fallback율 {100*S['fallback']/max(1,S['proc']):.0f}%) ===", flush=True)


if __name__ == "__main__":
    asyncio.run(main())
