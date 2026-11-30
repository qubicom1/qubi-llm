# -*- coding: utf-8 -*-
"""③ 문서 요약 데이터 — KB 문서를 검색해 Teacher가 요약 → 충실성 검증(문서밖 내용 추가시 FAIL).
SFT {user="다음 문서를 요약: [문서]", assistant=요약}. eval.db 단일프로세스 — ① 끝난 뒤 실행.
env: SUM_TARGET(350) SUM_C(6) SUM_MAXQ(3000)."""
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

TARGET = int(os.environ.get("SUM_TARGET", "350"))
C = int(os.environ.get("SUM_C", "6"))
MAXQ = int(os.environ.get("SUM_MAXQ", "3000"))
SEED = int(os.environ.get("SUM_SEED", "31"))
STOP_TS = float(os.environ.get("SUM_STOP_TS", "0"))
WMODE = "a" if os.environ.get("SUM_APPEND") == "1" else "w"
TEACHER = os.environ.get("QUBI_TEACHER_CHAT_URL", "http://localhost:9000/v1/chat/completions")
MODEL = os.environ["QUBI_VLLM_MODEL"]
OUT_SFT = BASE + "/training/summary_sft.jsonl"
SYSTEM_PROMPT = (
    "당신은 통신 전문가입니다. [참고 문서]가 주어지면 그 내용을 근거로 답하고,\n"
    "주어지지 않으면 보유 지식으로 답하세요. 사실에 기반해 정확한 한국어로 작성하고,\n"
    "가능하면 [3GPP TS xxx.xxx §section] 형식으로 출처를 인용하세요.\n"
    "/no_think"
)
_WS = re.compile(r"\s+")
def qhash(q): return hashlib.sha1(_WS.sub(" ", (q or "").strip()).encode()).hexdigest()[:16]


def load_topics():
    """검색용 토픽(질문) — 다양한 KB 문서를 끌어오기 위한 시드."""
    seen, qs = set(), []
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
            if len(q) > 8 and k not in seen:
                seen.add(k); qs.append(q)
        fh.close()
    random.Random(SEED).shuffle(qs)
    return qs[:MAXQ]


def build_ctx(r):
    return (r.get("context") or "").strip()


async def summarize(client, doc):
    body = {"model": MODEL, "messages": [
        {"role": "system", "content": "당신은 통신 전문가입니다. 주어진 문서를 그 내용만으로 정확히 요약하세요. 문서에 없는 내용을 추가하지 마세요. /no_think"},
        {"role": "user", "content": f"/no_think\n다음 문서를 핵심 위주로 간결히 요약해 주세요. 문서에 있는 사실만 사용하세요.\n\n[문서]\n{doc}"}],
        "temperature": 0.3, "max_tokens": 700, "chat_template_kwargs": {"enable_thinking": False}}
    try:
        r = await client.post(TEACHER, json=body)
        a = r.json()["choices"][0]["message"]["content"]
        if "</think>" in a:
            a = a.split("</think>")[-1]
        return a.strip()
    except Exception:
        return ""


async def faithful_sum(client, doc, summ):
    prompt = (f"[문서]\n{doc}\n\n[요약]\n{summ}\n\n"
              "이 요약이 문서 내용만으로 충실한지 검증하세요. 문서에 없는 사실·수치·규격·주장을 추가했거나 "
              "문서와 모순되면 FAIL, 문서 범위 내 충실 요약이면 PASS.\n"
              'JSON 한 줄로만: {"verdict":"PASS|FAIL"}\n/no_think')
    body = {"model": MODEL, "messages": [
        {"role": "system", "content": "당신은 엄격한 검증자입니다. JSON 한 줄로만 답하세요."},
        {"role": "user", "content": prompt}], "temperature": 0.0, "max_tokens": 40,
        "chat_template_kwargs": {"enable_thinking": False}}
    try:
        r = await client.post(TEACHER, json=body)
        t = r.json()["choices"][0]["message"]["content"]
        if "</think>" in t:
            t = t.split("</think>")[-1]
        return "PASS" if re.search(r"PASS", t, re.I) and not re.search(r"FAIL", t, re.I) else "FAIL"
    except Exception:
        return "ERR"


async def one(svc, client, sem, q, S, fsft):
    async with sem:
        S["proc"] += 1
        try:
            r = await svc.chat(q, session_id="sum", include_context=True, fast_validation=True, max_tokens=64)
        except Exception:
            S["err"] += 1
            return
        if bool(r.get("fallback")):
            S["fallback"] += 1
            return
        doc = build_ctx(r)
        if len(doc) < 300:
            S["short"] += 1
            return
        S["grounded"] += 1
        summ = await summarize(client, doc)
        if len(summ) < 60:
            return
        v = await faithful_sum(client, doc, summ)
        if v != "PASS":
            S["unfaithful"] += 1
            return
        S["clean"] += 1
        user = f"다음 문서를 핵심 위주로 요약해 주세요.\n\n[문서]\n{doc}"
        fsft.write(json.dumps({"messages": [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": user},
            {"role": "assistant", "content": summ}],
            "category": "summary", "question_hash": qhash(doc[:200])}, ensure_ascii=False) + "\n"); fsft.flush()


async def main():
    topics = load_topics()
    print(f"=== ③ 요약 생성: 토픽 {len(topics)}, target {TARGET}, C={C} ===", flush=True)
    svc = RAGService(); await svc.initialize()
    print("RAGService 초기화 완료", flush=True)
    S = {k: 0 for k in ["proc", "fallback", "short", "grounded", "unfaithful", "clean", "err"]}
    sem = asyncio.Semaphore(C)
    fsft = open(OUT_SFT, WMODE, encoding="utf-8")
    t0 = time.time()
    CH = 300
    async with httpx.AsyncClient(timeout=180) as client:
        for i in range(0, len(topics), CH):
            if S["clean"] >= TARGET:
                break
            if STOP_TS and time.time() >= STOP_TS:
                print("  STOP_TS 도달 — 종료", flush=True)
                break
            await asyncio.gather(*[one(svc, client, sem, q, S, fsft) for q in topics[i:i + CH]])
            print(f"  proc={S['proc']} grounded={S['grounded']} unfaithful={S['unfaithful']} clean={S['clean']}/{TARGET} | {(time.time()-t0)/60:.1f}min", flush=True)
    fsft.close()
    print(f"\n=== 완료: 요약 SFT={S['clean']} (grounded {S['grounded']}, 충실FAIL {S['unfaithful']}) ===", flush=True)


if __name__ == "__main__":
    asyncio.run(main())
