# -*- coding: utf-8 -*-
"""RAG-그라운디드 데이터 생성 (하드닝 게이트) — 검증 가능한 깨끗한 학습데이터.
게이트: ③강한 그라운딩(rerank≥0.55) + ②결정론 검사(인용 TS/RFC·[출처N]이 컨텍스트 실재)
 + ①④LLM 3종판정(충실성+관련성+완결성). 전부 통과만 채택.
질문풀: over-refusal 타깃 우선 + distillation 채움. clean>=RAGGEN_TARGET 시 종료.
출력: rag_sft_hard.jsonl / rag_dpo_hard.jsonl / rag_grounded_hard.jsonl(감사용).
env: RAGGEN_TARGET(120) RAGGEN_C(6) RAGGEN_CHUNK(300) RAGGEN_MAXQ(2000)."""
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
os.environ.setdefault("QUBI_STRICT_CITE", "1")
os.environ.setdefault("QUBI_RERANK_GROUNDING", "1")
os.environ.setdefault("QUBI_RERANK_THRESHOLD", "0.55")   # ③ 학습용은 더 엄격(프로덕션 0.45)
os.environ.setdefault("QUBI_TRANSLATE_ON_MISS", "1")
os.environ.setdefault("QUBI_EXTERNAL_VERIFY", "0")

sys.path.insert(0, "src")
BASE = "data"
import qubi.core.api.rag_service as rs
rs.MILVUS_DB_PATH = BASE + "/milvus_qubi_eval.db"
rs.COMPANY_MILVUS_DB_PATH = BASE + "/__nonexistent_company__.db"
from qubi.core.api.rag_service import RAGService
try:
    from qubi.core.verification.numerical_verifier import NumericalVerifier
    _NUMV = NumericalVerifier()
except Exception:
    _NUMV = None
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

TARGET = int(os.environ.get("RAGGEN_TARGET", "120"))
C = int(os.environ.get("RAGGEN_C", "6"))
CHUNK = int(os.environ.get("RAGGEN_CHUNK", "300"))
MAXQ = int(os.environ.get("RAGGEN_MAXQ", "2000"))
SEED = int(os.environ.get("RAGGEN_SEED", "13"))
STOP_TS = float(os.environ.get("RAGGEN_STOP_TS", "0"))
WMODE = "a" if os.environ.get("RAGGEN_APPEND") == "1" else "w"
TEACHER = os.environ.get("QUBI_TEACHER_CHAT_URL", "http://localhost:9000/v1/chat/completions")
MODEL = os.environ["QUBI_VLLM_MODEL"]
TOPK = int(os.environ.get("RAGGEN_TOPK", "5"))
GROUND_THR = float(os.environ.get("RAGGEN_GROUND_THR", "0.55"))  # 학습용 엄격 그라운딩
GEN_ALL = os.environ.get("RAGGEN_GEN_ALL", "0") == "1"   # 1=모든질문 생성(GPU풀=옛 generate-for-all); 0=direct-gen(grounded만)
ANSWERABILITY = os.environ.get("RAGGEN_ANSWERABILITY", "0") == "1"   # 1=답변가능성 2-pass 판정(문서에 답 실재 확인) 켬; 0=기존(리랭커 관련도만)
GEN_MAXTOK = int(os.environ.get("RAGGEN_MAXTOK", "2560"))        # 완전 길이(프로덕션 700~1200자 제한 우회)
GEN_TEMP = float(os.environ.get("RAGGEN_TEMP", "0.3"))
_OUTDIR = os.environ.get("RAGGEN_OUTDIR", "")
if _OUTDIR:
    os.makedirs(_OUTDIR, exist_ok=True)
    OUT_SFT = _OUTDIR + "/rag_sft_hard.jsonl"
    OUT_DPO = _OUTDIR + "/rag_dpo_hard.jsonl"
    OUT_RAW = _OUTDIR + "/rag_grounded_hard.jsonl"
else:
    OUT_SFT = BASE + "/training/rag_sft_hard.jsonl"
    OUT_DPO = BASE + "/training/rag_dpo_hard.jsonl"
    OUT_RAW = BASE + "/generated/rag_grounded_hard.jsonl"

SYSTEM_PROMPT = (
    "당신은 통신 전문가입니다. [참고 문서]가 주어지면 그 내용을 근거로 답하고,\n"
    "주어지지 않으면 보유 지식으로 답하세요. 사실에 기반해 정확한 한국어로 작성하세요.\n"
    "[참고 문서]가 주어진 경우, 답변의 각 핵심 사실·수치·규격 뒤에\n"
    "반드시 [출처 N] 라벨로 근거 출처를 명시하세요.\n"
    "/no_think"
)
GEN_STRICT_SYS = (
    "당신은 통신 전문가입니다. 아래 [참고 문서]에 실제로 명시된 내용만으로 답하세요.\n"
    "엄격 규칙(위반 절대 금지):\n"
    "- 문서에 없는 수치·값·규격·파라미터·시간·주기를 만들어내지 마세요.\n"
    "- 문서에 실제로 등장하지 않는 출처([TS xxx], [RFC], §section, 조항번호)를 인용하지 마세요.\n"
    "- 문서로 뒷받침되지 않는 단정·인과·추론을 추가하지 마세요. 보유 지식으로 보완하지 마세요.\n"
    "- 문서가 부분적으로만 답하면 그 부분만 답하고, 없는 내용은 서술하지 마세요.\n"
    "인용 규칙(필수):\n"
    "- 답변의 각 핵심 사실·수치·규격 뒤에 반드시 [출처 N] 라벨을 붙이세요.\n"
    "- N 은 위 [참고 문서]에 표시된 번호를 그대로 씁니다. 번호를 지어내지 마세요.\n"
    "- 근거가 여러 개면 [출처 1][출처 3] 처럼 나열하세요.\n"
    "- 문장 하나하나가 아니라, 사실 단위로 붙이면 됩니다.\n"
    "문서 근거에 충실하게, 정확한 한국어로 답하세요.\n/no_think"
)
REFUSALS = [
    "제공된 참고 문서에서 이 질문에 대한 근거를 찾지 못했습니다. 정확한 수치나 조항은 해당 3GPP/표준 규격 문서를 직접 확인하시기 바랍니다.",
    "근거 없이 특정 spec 값이나 조항 번호를 단정하기는 어렵습니다. 정확한 값은 해당 규격을 직접 확인하시길 권장드립니다.",
    "확인 가능한 근거가 없어 이 질문에 대해 정확한 답을 드리기 어렵습니다. 신뢰할 수 있는 규격·자료를 확인하시길 권장드립니다.",
]
REFUSE_KEYS = ["확인이 어렵", "확인하기 어렵", "찾지 못했", "찾을 수 없", "근거가 없", "근거를 찾",
               "정보가 없", "답변드리기 어렵", "확인되지 않", "제공된 문서에선 확인", "답변을 보류", "알 수 없"]
_WS = re.compile(r"\s+")
SRC_RE = re.compile(r"\[출처\s*(\d+)\]")
BRACKET_RE = re.compile(r"\[([^\[\]\n]{2,70})\]")
ANYCITE_RE = re.compile(r"\[[^\[\]\n]{2,70}\]|(?:TS|TR)\s?\d{2}\.\d{3}|RFC\s?\d{3,5}|§", re.I)
_NUM_RE = re.compile(r"\b(\d{2}\.\d{3})\b")
_RFC_RE = re.compile(r"RFC\s?(\d{3,5})", re.I)


def qhash(q): return hashlib.sha1(_WS.sub(" ", (q or "").strip()).encode()).hexdigest()[:16]
def is_refusal(a): return any(k in a for k in REFUSE_KEYS)
def _norm(s): return re.sub(r"[\s:·\-_()]+", "", (s or "").lower())


def citation_check(ans, ctx):
    """② 답의 모든 [...] 인용이 컨텍스트의 출처에 실재하는가 (날조 출처 하드 reject).
    [출처N] 인덱스 / TS·RFC 번호 / 출처명(텍스트북·arXiv·O-RAN WG·제목) 전부 컨텍스트 대조."""
    valid_idx = set(SRC_RE.findall(ctx))
    cn = _norm(ctx)
    # 프로즈(비괄호) TS/TR/RFC 규격번호 날조 검사 — 컨텍스트 미존재시 하드 reject
    for _num in set(re.findall(r"(?:TS|TR)\s?(\d{2}\.\d{3})", ans, re.I)):
        if _num not in ctx:
            return False, "fab_spec_prose:" + _num
    for _rn in set(re.findall(r"RFC\s?(\d{3,5})", ans, re.I)):
        if _rn not in ctx:
            return False, "fab_rfc_prose:" + _rn
    for raw in BRACKET_RE.findall(ans):
        c = raw.strip()
        m = re.match(r"출처\s*(\d+)", c)
        if m:
            if m.group(1) not in valid_idx:
                return False, "bad_src:" + c[:24]
            continue
        secm = re.search(r"§\s*([0-9]+(?:\.[0-9]+)+)", c)   # § 조항 정밀검증(날조 섹션 하드 reject)
        if secm and secm.group(1) not in ctx:
            return False, "fab_section:" + secm.group(1)
        nm = _NUM_RE.search(c)          # TS/TR 번호 (예: 28.552)
        if nm:
            if nm.group(1) not in ctx:
                return False, "fab_spec:" + nm.group(1)
            continue
        rfc = _RFC_RE.search(c)
        if rfc:
            if rfc.group(1) not in ctx:
                return False, "fab_rfc:" + rfc.group(1)
            continue
        # 수학/LaTeX 대괄호는 인용 아님 → skip (오탐 주범: [\\kappa], 행렬 [w_{n,1}...], [\\tau,\\nu])
        if re.search(r"[\\{}$^_|]", c):
            continue
        name = re.split(r"§", c)[0].strip()
        # 진짜 출처명(앵커 有)만 검증 — 앵커가 컨텍스트에 없으면 날조. 앵커 없는 설명/제목은 인용 아님→skip
        _anc = re.search(r"o-?ran\s*wg\s*\d+|o-?ran\b|텍스트북|textbook|ar\s?xiv|트러블슈팅|rfc\s*\d+|3gpp", name, re.I)
        if _anc:
            _av = _norm(_anc.group(0))
            if _av and _av not in cn:
                return False, "fab_cite:" + name[:28]
    return True, "ok"

def numeric_check(ans, ctx, q):
    """L2 수치 검증(배포 NumericalVerifier 재사용) — 소스와 불일치하는 수치(source_match=False)면 reject.
    질문 수치·상식 상수·허용오차(dB±0.5 등)는 verify_all 내부에서 FP 회피."""
    if _NUMV is None:
        return True, "skip"
    try:
        rep = _NUMV.verify_all(ans, sources=[{"content": ctx}], query=q)
        if getattr(rep, "mismatched", None):
            mm = rep.mismatched[0]
            return False, f"num:{mm.value}{mm.unit}"
    except Exception:
        return True, "err"
    return True, "ok"


def load_done_hashes():
    """이미 처리된 질문(question_hash) — RAGGEN_APPEND=1일 때 중복재생성 방지."""
    done = set()
    if os.environ.get("RAGGEN_APPEND") == "1" and os.path.exists(OUT_SFT):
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
    _P = os.environ.get("RAGGEN_POOL", "")
    if _P:
        # 외부 질문 파일(정제본) 사용 — distillation 글롭을 타지 않는다
        for l in open(_P, encoding="utf-8"):
            if not l.strip():
                continue
            try:
                q = (json.loads(l).get("question") or "").strip()
            except Exception:
                continue
            k = _WS.sub(" ", q.lower())
            if len(q) > 8 and k not in seen and qhash(q) not in done:
                seen.add(k)
                pool.append(q)
        random.Random(SEED).shuffle(pool)
        pool = pool[:MAXQ]
        print("  풀(외부): %s -> %d건 (기처리 %d건 제외)" % (_P, len(pool), len(done)), flush=True)
        return pool
    p = BASE + "/training/auto_improvement/overrefusal_targets.jsonl"
    if os.path.exists(p):
        for l in open(p, encoding="utf-8"):
            try:
                q = (json.loads(l).get("query") or "").strip()
            except Exception:
                continue
            k = _WS.sub(" ", q.lower())
            if len(q) > 8 and k not in seen and qhash(q) not in done:
                seen.add(k); pool.append(q)
    n_over = len(pool)
    combi = re.compile(r"시나리오에서|동작할 때|관점에서|트레이드오프|정량적으로|표준 한계와 구현 한계|"
                       r"사례를 들어|최적화하기 위한|분석하고 설계|사이의 상호작용|어떤 영향을 주는지")
    fill = []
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
            if combi.search(q):     # 조합형 템플릿 질문 제외(파라메트릭-이탈 유발)
                continue
            k = _WS.sub(" ", q.lower())
            if len(q) > 8 and k not in seen and qhash(q) not in done:
                seen.add(k); fill.append(q)
        fh.close()
    random.Random(SEED).shuffle(fill)
    pool += fill
    pool = pool[:MAXQ]
    print(f"  풀: over-refusal {n_over} + distillation {len(pool)-n_over} = {len(pool)} (기처리 {len(done)}건 제외)", flush=True)
    return pool


async def faithful(client, q, ctx, ans):
    """①④ 충실성 + 관련성 + 완결성 3종 판정."""
    prompt = (f"[참고 문서]\n{ctx}\n\n[질문]\n{q}\n\n[답변]\n{ans}\n\n"
              "아래 3가지를 모두 만족하면 PASS, 하나라도 위반이면 FAIL:\n"
              "1. 충실성: 답의 모든 사실·수치·값·정의·규격이 참고 문서와 정확히 일치(문서와 다른 수치·정의·약어확장, 문서에 없는 내용 추가 시 FAIL)\n"
              "1b. 인용 진실성: 답이 인용한 출처가 전부 참고 문서에 실제 있는 것(텍스트북·arXiv·다른 TS 등 문서에 없는 출처를 인용하면 FAIL)\n"
              "2. 관련성: 참고 문서가 질문 주제와 실제 관련 있음(엉뚱·무관 문서에 억지로 답하면 FAIL)\n"
              "3. 완결성: 답이 질문에 실제로 답함(회피·동문서답·주제이탈이면 FAIL)\n"
              'JSON 한 줄로만: {"verdict":"PASS|FAIL","reason":"간단히"}\n/no_think')
    body = {"model": MODEL, "messages": [
        {"role": "system", "content": "당신은 엄격한 검증자입니다. JSON 한 줄로만 답하세요."},
        {"role": "user", "content": prompt}], "temperature": 0.0, "max_tokens": 80,
        "chat_template_kwargs": {"enable_thinking": False}}
    try:
        r = await client.post(TEACHER, json=body)
        t = r.json()["choices"][0]["message"]["content"]
        if "</think>" in t:
            t = t.split("</think>")[-1]
        v = "PASS" if re.search(r"PASS", t, re.I) and not re.search(r"FAIL", t, re.I) else "FAIL"
        return v, t.strip()[:160]
    except Exception:
        return "ERR", "err"


async def gen_answer(client, q, ctx):
    """Teacher 직접 생성 — 클린 프롬프트+완전 길이(프로덕션 가드/700~1200자 제한 우회).
    확증: svc.chat 대비 judge PASS 10%->89%, 가드 거절 6->0 (ab_directgen 실측)."""
    user = f"다음 참고 문서를 근거로 질문에 답하세요.\n\n[참고 문서]\n{ctx}\n\n[질문]\n{q}"
    body = {"model": MODEL, "messages": [
        {"role": "system", "content": GEN_STRICT_SYS},
        {"role": "user", "content": user}],
        "temperature": GEN_TEMP, "max_tokens": GEN_MAXTOK,
        "chat_template_kwargs": {"enable_thinking": False}}
    r = await client.post(TEACHER, json=body)
    return r.json()["choices"][0]["message"]["content"] or ""


async def _severe_check(client, q, ctx, ans, seed):
    """치명적 결함(날조인용/틀린수치/모순) 1패스. SEVERE면 True."""
    prompt = ("[참고 문서]\n" + ctx[:6000] + "\n\n[질문]\n" + q + "\n\n[답변]\n" + ans[:3000] + "\n\n"
        "[답변]에 다음 '치명적 결함'이 하나라도 있으면 SEVERE, 없으면 OK 로 판정하세요:\n"
        "(a)문서에 실제로 없는 출처/조항/규격번호를 인용(날조 인용),\n"
        "(b)문서에 없거나 문서와 다른 수치·값·범위를 단정,\n"
        "(c)문서 내용과 모순되는 주장.\n"
        "주의: 문서에 없어도 통신상식으로 맞는 일반 부연은 OK. 오직 날조·오류·모순만 SEVERE.\n"
        'JSON 한 줄: {"verdict":"OK|SEVERE"}\n/no_think')
    body = {"model": MODEL, "messages": [
        {"role": "system", "content": "치명적 결함(날조인용·틀린수치·문서모순)만 판정. JSON 한 줄만."},
        {"role": "user", "content": prompt}], "temperature": 0.0, "max_tokens": 40,
        "chat_template_kwargs": {"enable_thinking": False}, "seed": seed}
    try:
        r = await client.post(TEACHER, json=body)
        t = r.json()["choices"][0]["message"]["content"]
        if "</think>" in t: t = t.split("</think>")[-1]
        return bool(re.search(r"SEVERE", t, re.I))
    except Exception:
        return True  # 실패시 보수적으로 SEVERE 취급(reject)


async def adversarial_grounded(client, q, ctx, ans):
    """SEVERE-집중 2-pass 게이트 — 날조인용/틀린수치/모순 중 하나라도면 False(reject).
    정확한 부연(MINOR)은 통과(정확성+수율 균형). SEVERE 실측 7.7% 근거."""
    if await _severe_check(client, q, ctx, ans, 11):
        return False
    if await _severe_check(client, q, ctx, ans, 97):
        return False
    return True


async def one(svc, client, sem, q, S, fsft, fdpo, fraw, rng):
    async with sem:
        S["proc"] += 1
        # 검색: 프로덕션 retrieval 재사용 -> 그라운딩 게이트(rerank>=THR)
        try:
            results = svc.hybrid_search(q, top_k=TOPK) or []
        except Exception:
            S["err"] += 1
            return
        top_rr = max((_r.get("rerank_score", -9.0) for _r in results), default=-9.0)
        _low = top_rr < GROUND_THR
        if _low and not GEN_ALL:
            S["fallback"] += 1
            return
        ctx = svc._build_context(results)
        if len(ctx) < 100:
            S["nocontext"] += 1
            return
        # answerability 게이트 (RAGGEN_ANSWERABILITY=1, 기본 OFF): 리랭커 관련도만으로는
        #    문서에 질문의 답이 실제로 있는지 못 봄 -> 2-pass 엄격 판정, NO면 생성 스킵.
        if ANSWERABILITY and not await rs._answerability_grounded(q, results):
            S["answ_fail"] = S.get("answ_fail", 0) + 1
            return
        if _low:
            S["lowground"] = S.get("lowground", 0) + 1   # GEN_ALL 모드서 저근거 생성분
        else:
            S["grounded"] += 1
        # 답변: Teacher 직접 생성(클린 프롬프트/완전 길이 - 가드·길이제한 우회)
        try:
            ans = (await gen_answer(client, q, ctx)).strip()
        except Exception:
            S["err"] += 1
            return
        if len(ans) < 50 or is_refusal(ans):
            S["refused"] += 1
            return
        cited = bool(ANYCITE_RE.search(ans))
        user = f"다음 참고 문서를 근거로 질문에 답하세요.\n\n[참고 문서]\n{ctx}\n\n[질문]\n{q}"
        # ② 결정론 검사 (모든 [...] 인용이 컨텍스트 실재인지 — 날조 출처 하드 reject)
        det_ok, det_reason = citation_check(ans, ctx)
        if not det_ok:
            S["det_fail"] += 1
            fraw.write(json.dumps({"q": q, "verdict": "DET_FAIL", "det": det_reason,
                       "cited": cited, "answer": ans[:400]}, ensure_ascii=False) + "\n"); fraw.flush()
            return
        num_ok, num_reason = numeric_check(ans, ctx, q)
        if not num_ok:
            S["num_fail"] += 1
            fraw.write(json.dumps({"q": q, "verdict": "NUM_FAIL", "num": num_reason,
                       "answer": ans[:400]}, ensure_ascii=False) + "\n"); fraw.flush()
            return
        # ①④ LLM 3종 판정
        v, reason = await faithful(client, q, ctx, ans)
        fraw.write(json.dumps({"q": q, "verdict": v, "det": "ok", "cited": cited,
                   "reason": reason, "answer": ans[:400], "ctxlen": len(ctx)}, ensure_ascii=False) + "\n"); fraw.flush()
        if v != "PASS":
            S["llm_fail"] += 1
            return
        # ④b 적대적 그라운딩 검증 (자기채점 관대함 상쇄 — 문서 미지지 주장 하드 reject)
        if not await adversarial_grounded(client, q, ctx, ans):
            S["adv_fail"] += 1
            fraw.write(json.dumps({"q": q, "verdict": "ADV_FAIL", "answer": ans[:400]},
                       ensure_ascii=False) + "\n"); fraw.flush()
            return
        S["clean"] += 1
        if cited:
            S["clean_cited"] += 1
        fsft.write(json.dumps({"messages": [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": user},
            {"role": "assistant", "content": ans}],
            "category": "rag_grounded", "question_hash": qhash(q)}, ensure_ascii=False) + "\n"); fsft.flush()
        fdpo.write(json.dumps({
            "prompt": [{"role": "system", "content": SYSTEM_PROMPT}, {"role": "user", "content": user}],
            "chosen": [{"role": "assistant", "content": ans}],
            "rejected": [{"role": "assistant", "content": rng.choice(REFUSALS)}],
            "pair_type": "answer_grounded", "question_hash": qhash(q)}, ensure_ascii=False) + "\n"); fdpo.flush()


async def main():
    rng = random.Random(7)
    pool = load_pool()
    print(f"=== RAG-그라운디드(하드닝): target clean={TARGET}, C={C}, 임계값=0.55 ===", flush=True)
    svc = RAGService(); await svc.initialize()
    print("RAGService 초기화 완료", flush=True)
    S = {k: 0 for k in ["proc", "fallback", "refused", "nocontext", "grounded", "det_fail", "num_fail", "llm_fail", "clean", "clean_cited", "adv_fail", "err", "answ_fail"]}
    sem = asyncio.Semaphore(C)
    fsft = open(OUT_SFT, WMODE, encoding="utf-8")
    fdpo = open(OUT_DPO, WMODE, encoding="utf-8")
    fraw = open(OUT_RAW, WMODE, encoding="utf-8")
    t0 = time.time()
    async with httpx.AsyncClient(timeout=180) as client:
        for i in range(0, len(pool), CHUNK):
            if S["clean"] >= TARGET:
                break
            if STOP_TS and time.time() >= STOP_TS:
                print("  STOP_TS 도달 — 종료", flush=True)
                break
            chunk = pool[i:i + CHUNK]
            await asyncio.gather(*[one(svc, client, sem, q, S, fsft, fdpo, fraw, rng) for q in chunk])
            print(f"  proc={S['proc']} grounded={S['grounded']} det_fail={S['det_fail']} "
                  f"llm_fail={S['llm_fail']} clean={S['clean']}/{TARGET} | {(time.time()-t0)/60:.1f}min", flush=True)
    for f in (fsft, fdpo, fraw):
        f.close()
    gr = S["grounded"]
    print(f"\n=== 완료 ({(time.time()-t0)/60:.1f}분) ===", flush=True)
    print(f"  처리={S['proc']} fallback={S['fallback']} answ_fail={S['answ_fail']} refused={S['refused']} nocontext={S['nocontext']} err={S['err']}", flush=True)
    print(f"  grounded={gr}  결정론FAIL={S['det_fail']}  수치FAIL={S['num_fail']}  LLM FAIL={S['llm_fail']}  적대FAIL={S['adv_fail']}  ★clean={S['clean']}", flush=True)
    if gr:
        print(f"  결정론 reject율={100*S['det_fail']/gr:.1f}%  최종 clean율(grounded중)={100*S['clean']/gr:.1f}%", flush=True)
    if S["clean"]:
        print(f"  clean 중 인용포함={S['clean_cited']}/{S['clean']}={100*S['clean_cited']/S['clean']:.0f}%", flush=True)
    print(f"  SFT={S['clean']} → {OUT_SFT}  /  감사용 → {OUT_RAW}", flush=True)


if __name__ == "__main__":
    asyncio.run(main())
