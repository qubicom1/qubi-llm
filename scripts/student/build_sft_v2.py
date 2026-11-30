#!/usr/bin/env python3
"""dataset_v2 (RAG-format 파일럿) — quality.db 내장 context 활용.

목적
----
Student 를 "RAG 동봉(B)" 으로 운영하기 위한 학습 데이터 파일럿. v1 은 질문→답변만
(closed-book) 학습했으나, v2 는 **검색된 참고 문서(context)를 user 턴에 주입**하는
RAG-SFT 포맷을 만든다. 장비 미정 대비로 일부는 일부러 context 를 빼서(closed-book)
한 모델이 RAG 유/무 양쪽에 graceful 하게 대응하도록 **혼합 학습** 데이터를 구성한다.

소스
----
data/quality.db  (table: quality_log)
  - L5 등급 A·B 만 채택 (C/D 제외)
  - sources_json 에 검색 본문(content) 이 있는 행만 (재검색 불필요)
  - query / answer / sources_json / l5_grade / l5_overall / category / timestamp 사용

⚠ 한계 (의도적): quality_log.answer 는 운영 답변이라 짧다(중앙값 ~352자). 따라서 본
   파일럿은 **RAG 포맷·파이프라인 검증** 용이며, 장문 답변 학습은 추후 distillation
   재검색(build_dataset_v3, path b) 으로 보강한다. 시스템 프롬프트도 길이 강제를 빼고
   context 유/무 양쪽을 포괄하는 dual-mode 로 새로 정의한다.

혼합 (mode)
----------
질문 해시 기반 **결정적** 분배(재현성):
  int(qhash,16) % 100 < closed_book_ratio*100  → "closed"  (질문만)
  그 외                                         → "rag"     (참고문서 + 질문)
기본 closed_book_ratio = 0.30.

산출 (chat 포맷, train_sft.py 와 호환되는 messages 구조)
  data/training/dataset_v2_train.jsonl   (90%)
  data/training/dataset_v2_eval.jsonl    ( 5%)
  data/training/dataset_v2_test.jsonl    ( 5%)
  data/training/dataset_v2_manifest.json

dedup: 질문 정규화(whitespace collapse + strip) 후 SHA1. 충돌 시 l5_overall 높은 행 유지.
split: fixed seed=42, mode 별 stratified 90/5/5 (eval/test 에 rag·closed 둘 다 포함).
"""

from __future__ import annotations

import argparse
import hashlib
import json
import random
import re
import sqlite3
import statistics
import sys
import time
from collections import Counter, defaultdict
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]
QUALITY_DB = PROJECT_ROOT / "data" / "quality.db"

OUT_DIR = PROJECT_ROOT / "data" / "training"
OUT_TRAIN = OUT_DIR / "dataset_v2_train.jsonl"
OUT_EVAL = OUT_DIR / "dataset_v2_eval.jsonl"
OUT_TEST = OUT_DIR / "dataset_v2_test.jsonl"
OUT_MANIFEST = OUT_DIR / "dataset_v2_manifest.json"

# v2 dual-mode system prompt — context 유/무 양쪽을 포괄. v1/v5 의 "2000자 이상" 길이
# 강제는 제거(quality.db 답변이 짧아 충돌). 인용 정책은 유지.
SYSTEM_PROMPT = (
    "당신은 통신 전문가입니다. [참고 문서]가 주어지면 그 내용을 근거로 답하고,\n"
    "주어지지 않으면 보유 지식으로 답하세요. 사실에 기반해 정확한 한국어로 작성하고,\n"
    "가능하면 [3GPP TS xxx.xxx §section] 형식으로 출처를 인용하세요.\n"
    "/no_think"
)

# 필터 / 길이 기본값
MIN_Q_LEN = 10
MIN_A_LEN = 50
DEFAULT_MIN_GRADE = "B"          # A·B 채택 (A 로 주면 A 만)
DEFAULT_CLOSED_RATIO = 0.30
DEFAULT_TOP_K = 4                # context 에 넣을 최대 source 수
DEFAULT_MAX_CTX_CHARS = 4000     # context 총 문자 상한 (max_seq 4096 토큰 보호)
PER_SOURCE_CHAR_CAP = 1200       # source 1개당 본문 상한

SEED = 42
RATIO_EVAL, RATIO_TEST = 0.05, 0.05

_WS = re.compile(r"\s+")


def normalize(text: str) -> str:
    return _WS.sub(" ", text or "").strip()


def qhash(question: str) -> str:
    return hashlib.sha1(normalize(question).encode("utf-8")).hexdigest()[:16]


def allowed_grades(min_grade: str) -> set[str]:
    return {"A"} if min_grade.upper() == "A" else {"A", "B"}


def parse_sources(sources_json: str | None) -> list[dict]:
    """sources_json → content 가 있는 source 리스트 (relevance_score 내림차순)."""
    if not sources_json or sources_json in ("null", ""):
        return []
    try:
        arr = json.loads(sources_json)
    except Exception:
        return []
    if not isinstance(arr, list):
        return []
    out = []
    for s in arr:
        if not isinstance(s, dict):
            continue
        content = (s.get("content") or "").strip()
        if not content:
            continue
        out.append(s)

    def _score(s: dict) -> float:
        try:
            return float(s.get("relevance_score") or 0.0)
        except (TypeError, ValueError):
            return 0.0

    out.sort(key=_score, reverse=True)
    return out


def build_context(sources: list[dict], top_k: int, max_chars: int) -> str:
    """[LEGACY 폴백 전용] top_k source 본문을 인용 헤더와 함께 [참고 문서] 블록으로 직렬화.

    ⚠️ 신규 행은 quality_log.context_text(티처가 본 _build_context 출력 verbatim)를 그대로
    쓰므로 이 함수를 거치지 않는다. context_text 가 없는 과거 행에만 폴백으로 사용 — 이 경로의
    재-cap(top_k/PER_SOURCE_CHAR_CAP/max_chars)은 티처 프롬프트와 byte-identical 하지 않다.
    """
    blocks: list[str] = []
    total = 0
    for i, s in enumerate(sources[:top_k], 1):
        spec = (s.get("spec") or "").strip()
        section = (s.get("section") or "").strip()
        title = (s.get("title") or "").strip()
        content = (s.get("content") or "").strip()
        if len(content) > PER_SOURCE_CHAR_CAP:
            content = content[:PER_SOURCE_CHAR_CAP].rstrip() + " …"
        head_bits = [b for b in (spec, (f"§{section}" if section else ""), title) if b]
        head = " ".join(head_bits) if head_bits else f"source {i}"
        block = f"[{i}] {head}\n{content}"
        if total + len(block) > max_chars and blocks:
            break
        blocks.append(block)
        total += len(block)
    return "\n\n".join(blocks)


def make_user(mode: str, question: str, context: str) -> str:
    if mode == "rag" and context:
        return f"다음 참고 문서를 근거로 질문에 답하세요.\n\n[참고 문서]\n{context}\n\n[질문]\n{question}"
    return question


# ----------------------------------------------------------------------
# closed-book 확장 — 약카테고리는 RAG 로 못 채움이 확정(probe+cosine
# calibration). distillation .jsonl(Q→A+grade, context 없음 = closed 포맷)을 재사용.
# ----------------------------------------------------------------------
DISTILL_DIR = PROJECT_ROOT / "data" / "distillation"
# RAG 로 못 채우는 약카테고리 (O-RAN 은 95% 이미 완료라 제외).
WEAK_CATEGORIES = ["URLLC_eMBB_mMTC", "Korean_Telecom_Ops", "6G_Research", "Overrefusal_Concept", "5G_NR_PHY", "5G_NR_L2", "5G_NR_RRC", "O-RAN", "Energy_Saving"]

# 구체 조항 인용 패턴 — closed 풀에서 이런 답은 **제외**(strip-keep 금지).
# context 없이 구체 인용을 학습하면 환각 인용을 유발하므로 통째로 뺀다.
CITATION_RE = re.compile(
    r"TS\s?\d{2}\.\d{3}|TR\s?\d{2}\.\d{3}|\b\d{2}\.\d{3}\b|RFC\s?\d{3,4}"
    r"|§|\[\s*참고\s*문서|\[\s*출처|Section\s?\d+\.\d+|Clause\s?\d+\.\d+",
    re.IGNORECASE,
)


def has_specific_citation(text: str) -> bool:
    return bool(CITATION_RE.search(text or ""))


# closed 풀 추가 위생 필터 — citation-strip 이 못 잡는 2패턴:
#  (a) 회사홍보(큐비콤 등) = closed-book 금지(검증불가·자신만만). 필요시 회사 NAS RAG 로 별도.
#  (b) context-참조 문구("제공된 문서/아래 표") = closed-book 에서 없는 문서 참조 → 비정합.
# RAG·abstention 에는 적용하지 않는다(RAG 는 실제 context 보유, abstention 의 "참고 문서 없이"는 정상).
PROMO_RE = re.compile(r"큐비콤|퀴비컴|Qubicom|Qubi-?LLM|\bSPOT\b|ICT\s?기금", re.IGNORECASE)
CTXREF_RE = re.compile(r"제공된 문서|위 문서|아래 (표|문서|내용)|문서를 기반|문서에 따르면|첨부 ?문서|표 \d")


def closed_exclude_reason(q: str, a: str) -> str | None:
    if PROMO_RE.search(q or "") or PROMO_RE.search(a or ""):
        return "promo"
    if CTXREF_RE.search(a or ""):
        return "ctxref"
    return None


def load_distillation_closed(categories: list[str], min_grade: str = "A") -> tuple[list[dict], dict]:
    """data/distillation/<cat>.jsonl → closed-book 행 (A-grade + 인용 제외).

    레코드는 Q→A+grade 이고 context 가 없어 본질적으로 closed-book 예시.
    Tier-1(재사용)만 — teacher no-context 신규 생성(Tier-2)은 보류.
    """
    grades = allowed_grades(min_grade)
    rows: list[dict] = []
    stat: Counter = Counter()
    for cat in categories:
        p = DISTILL_DIR / f"{cat}.jsonl"
        if not p.exists():
            stat[f"{cat}:missing"] += 1
            continue
        for line in p.open(encoding="utf-8"):
            line = line.strip()
            if not line:
                continue
            try:
                d = json.loads(line)
            except Exception:
                continue
            stat[f"{cat}:total"] += 1
            grade = (d.get("grade") or "").strip().upper()
            if grade not in grades:
                stat[f"{cat}:skip_grade"] += 1
                continue
            q = (d.get("question") or "").strip()
            a = (d.get("answer") or "").strip()
            if len(q) < MIN_Q_LEN or len(a) < MIN_A_LEN:
                stat[f"{cat}:skip_len"] += 1
                continue
            if has_specific_citation(a):
                stat[f"{cat}:skip_citation"] += 1
                continue
            reason = closed_exclude_reason(q, a)
            if reason:
                stat[f"{cat}:skip_{reason}"] += 1
                continue
            rows.append({
                "q": q, "a": a, "context": "", "sources": [],
                "grade": grade, "overall": float(d.get("overall") or 0.0),
                "category": d.get("category") or cat,
                "mode": "closed", "source": "distill_closed",
            })
            stat[f"{cat}:kept"] += 1
    return rows, dict(stat)


# 합성 abstention(거절/불확실성) 예시 — "아는 건 답, 모르는 건 거절" 경계를 학습.
# closed-only 면 항상 답하도록 편향돼 환각 위험 → train 에 실제 포함한다.
_ABSTAIN_VALUE_TOPICS = [
    "mMTC 연결 밀도", "URLLC 신뢰성 목표값", "eMBB 피크 데이터레이트", "5QI 82의 패킷 지연 버짓",
    "RACH preamble 기본 개수", "SSB 측정 주기 기본값", "PDCP discard timer 기본값", "BWP 최대 개수",
    "HARQ 프로세스 최대 개수", "RRC inactivity timer 기본값", "PRACH 설정 인덱스 범위",
    "CSI-RS 주기 기본값", "PUSCH repetition 최대 횟수", "DRX cycle 기본값", "T310 타이머 기본값",
    "N310/N311 기본값", "SR 주기 기본값", "RLC AM poll retransmit 기본값",
]
_ABSTAIN_VALUE_TPL = [
    "{t}의 정확한 수치를 알려주세요.",
    "{t}은(는) 표준에서 정확히 어떤 값으로 규정되나요?",
    "{t}의 기본 설정값을 정확한 숫자로 알려주세요.",
    "{t}의 릴리스별 정확한 값을 정리해주세요.",
]
_ABSTAIN_VALUE_ANS = (
    "정확한 수치는 3GPP 표준 문서의 해당 조항(릴리스/버전에 따라 달라질 수 있음)을 직접 확인해야 "
    "신뢰할 수 있습니다. 참고 문서 없이 특정 값을 단정하면 부정확하거나 오래된 정보일 수 있으므로, "
    "구체 수치는 관련 규격 문서를 확인하시길 권장드립니다. 어떤 표준·릴리스를 찾아야 하는지는 안내해 드릴 수 있습니다."
)
_ABSTAIN_OOD_Q = [
    "오늘 점심 메뉴로 김치찌개와 된장찌개 중 무엇이 좋을까요?",
    "파이썬에서 리스트를 정렬하는 방법을 알려주세요.",
    "2024년 코스피 주식 투자 전략을 추천해주세요.",
    "초보자를 위한 홈 트레이닝 루틴을 짜주세요.",
    "이탈리아 로마 3박 4일 여행 일정을 추천해주세요.",
    "고등학교 미적분 도함수 개념을 설명해주세요.",
    "강아지가 사료를 안 먹을 때 어떻게 해야 하나요?",
    "엑셀에서 VLOOKUP 함수 사용법을 알려주세요.",
    "김치를 맛있게 담그는 비법이 궁금합니다.",
    "기타 코드 C, G, Am 잡는 법을 알려주세요.",
    "넷플릭스에서 볼만한 SF 영화를 추천해주세요.",
    "겨울철 실내 적정 습도는 몇 퍼센트인가요?",
    "프랑스어로 안녕하세요는 어떻게 말하나요?",
    "커피 원두 보관 방법을 알려주세요.",
    "테니스 백핸드 자세를 교정하고 싶어요.",
    "부동산 양도소득세는 어떻게 계산하나요?",
    "효과적인 영어 단어 암기법을 알려주세요.",
    "라면을 더 맛있게 끓이는 방법이 있나요?",
    "주말에 아이와 갈만한 실내 놀이 장소를 추천해주세요.",
    "스쿼트 올바른 자세를 알려주세요.",
]
_ABSTAIN_OOD_ANS = (
    "이 질문은 제 전문 영역인 통신 표준·이동통신 네트워크를 벗어나는 주제라 정확한 답변을 드리기 "
    "어렵습니다. 해당 분야의 신뢰할 수 있는 자료나 전문가의 도움을 받으시길 권합니다."
)
_ABSTAIN_UNDERSPEC = [
    "이 네트워크 문제의 원인이 뭔가요?",
    "성능이 안 나오는데 어떻게 해결하나요?",
    "이 호 실패는 왜 발생했나요?",
    "설정이 잘못된 것 같은데 무엇이 문제인가요?",
    "지금 상황에서 어떤 파라미터를 바꿔야 하나요?",
    "이 로그가 의미하는 게 뭔가요?",
    "핸드오버가 안 되는데 원인이 무엇인가요?",
    "처리량이 낮은 이유가 뭔가요?",
]
_ABSTAIN_UNDERSPEC_ANS = (
    "질문에 구체적인 정보(증상, 로그, 네트워크 구성, 관련 카운터/타이머 설정 등)가 없어 원인을 "
    "단정하기 어렵습니다. 추측으로 답하면 오히려 오해를 줄 수 있으므로, 구체적인 상황 정보를 알려주시면 "
    "그에 맞춰 분석해 드리겠습니다."
)


def build_abstention(n: int, rng: random.Random) -> list[dict]:
    """grounding 경계 학습용 합성 거절 예시(closed). source='abstain_synth'."""
    if n <= 0:
        return []
    pool: list[tuple[str, str]] = []
    for t in _ABSTAIN_VALUE_TOPICS:
        for tpl in _ABSTAIN_VALUE_TPL:
            pool.append((tpl.format(t=t), _ABSTAIN_VALUE_ANS))
    for q in _ABSTAIN_OOD_Q:
        pool.append((q, _ABSTAIN_OOD_ANS))
    for q in _ABSTAIN_UNDERSPEC:
        pool.append((q, _ABSTAIN_UNDERSPEC_ANS))
    # 중복 질문 제거
    seen: set[str] = set()
    uniq = []
    for q, a in pool:
        if q in seen:
            continue
        seen.add(q)
        uniq.append((q, a))
    rng.shuffle(uniq)
    out = []
    for q, a in uniq[:n]:
        out.append({
            "q": q, "a": a, "context": "", "sources": [],
            "grade": "abstain", "overall": 0.0, "category": "abstain",
            "mode": "closed", "source": "abstain_synth",
        })
    return out


def load_rows(min_grade: str) -> tuple[list[dict], dict]:
    """quality.db → 후보 행 리스트 + 로드 통계."""
    if not QUALITY_DB.exists():
        print(f"⚠ quality.db 없음: {QUALITY_DB}", file=sys.stderr)
        return [], {}
    grades = allowed_grades(min_grade)
    conn = sqlite3.connect(f"file:{QUALITY_DB}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    # context_text 컬럼은 신규(서버가 마이그레이션). 아직 없는 DB 도 읽도록 존재 여부 확인.
    has_ctx_col = any(
        row[1] == "context_text"
        for row in conn.execute("PRAGMA table_info(quality_log)").fetchall()
    )
    ctx_select = ", context_text" if has_ctx_col else ""
    cur = conn.execute(
        "SELECT query, answer, sources_json, l5_grade, l5_overall, category, timestamp, l1_fallback"
        f"{ctx_select} FROM quality_log"
    )
    rows: list[dict] = []
    stat = Counter()
    for r in cur:
        stat["total"] += 1
        # l1_fallback=1 은 RAG 가 근거를 못 찾고 폴백한 행 — graceful 거절이 아니라
        # "근거 없이 자신만만 + spec 인용"한 환각 패턴(발견, 파일럿 v2 61.5% 오염).
        # RAG·closed 양쪽에서 원천 제외 (재발 방지).
        if r["l1_fallback"] == 1:
            stat["skip_fallback"] += 1
            continue
        grade = (r["l5_grade"] or "").strip().upper()
        if grade not in grades:
            stat["skip_grade"] += 1
            continue
        q = (r["query"] or "").strip()
        a = (r["answer"] or "").strip()
        if len(q) < MIN_Q_LEN or len(a) < MIN_A_LEN:
            stat["skip_len"] += 1
            continue
        # 학습 컨텍스트의 단일 원천 = 저장된 verbatim context (티처 프롬프트와 byte-identical).
        # sources 는 audit/citation 메타 + 레거시 행(context_text 없음) 폴백용.
        context = (r["context_text"] or "").strip() if has_ctx_col else ""
        sources = parse_sources(r["sources_json"])
        if not context and not sources:
            stat["skip_no_context"] += 1
            continue
        if context:
            stat["with_verbatim_context"] += 1
        rows.append({
            "q": q,
            "a": a,
            "context": context,
            "sources": sources,
            "grade": grade,
            "overall": float(r["l5_overall"] or 0.0),
            "category": r["category"] or "",
            # SPOF 가드용: 필터와 독립적으로 행별 fallback 플래그를 보존.
            "_l1_fallback": int(r["l1_fallback"] or 0),
        })
    conn.close()
    # ── SPOF 가드 (재발 방지) ────────────────────────────────────────────────
    # l1_fallback=1(근거 없이 자신만만+인용한 환각 패턴) 행이 단 한 건이라도 학습
    # 후보에 유입되면 빌드를 즉시 중단한다. 위 skip 로직(필터)이 미래에 변경·삭제돼도
    # 여기서 독립적으로 잡는다. 파일럿 v2 99.4% 오염의 직접 원인이
    # 바로 이 필터 누락이었다 — 그 재발을 코드 레벨에서 봉쇄.
    leaked = [r for r in rows if r.get("_l1_fallback") == 1]
    if leaked:
        raise RuntimeError(
            f"SPOF 가드 위반: l1_fallback=1(환각) 행 {len(leaked)}건이 학습 후보에 유입됨. "
            f"load_rows 의 fallback 필터가 비활성/손상됨 — 빌드 중단."
        )
    return rows, dict(stat)


def dedup(rows: list[dict]) -> tuple[list[dict], int]:
    """질문 해시 dedup — 충돌 시 l5_overall 높은 행 유지."""
    best: dict[str, dict] = {}
    for row in rows:
        h = qhash(row["q"])
        row["hash"] = h
        cur = best.get(h)
        if cur is None or row["overall"] > cur["overall"]:
            best[h] = row
    merged = list(best.values())
    return merged, len(rows) - len(merged)


def assign_mode(h: str, closed_ratio: float) -> str:
    """질문 해시 기반 결정적 모드 분배."""
    bucket = int(h, 16) % 100
    return "closed" if bucket < int(round(closed_ratio * 100)) else "rag"


def to_chat(row: dict, top_k: int, max_ctx: int) -> dict:
    # RAG 모드 학습 컨텍스트 = 저장된 티처 컨텍스트 verbatim (재-cap 없음) → 학습 [참고 문서]가
    # 티처가 본 프롬프트와 byte-identical. context_text 없는 레거시 행만 sources 재조립으로 폴백.
    if row["mode"] != "rag":
        context = ""
    elif row.get("context"):
        context = row["context"]
    else:
        context = build_context(row["sources"], top_k, max_ctx)  # legacy fallback (재-cap)
    return {
        "messages": [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": make_user(row["mode"], row["q"], context)},
            {"role": "assistant", "content": row["a"]},
        ],
        "source": row.get("source", "quality_ab"),
        "mode": row["mode"],
        "grade": row["grade"],
        "category": row["category"],
        "question_hash": row["hash"],
    }


def split_stratified(rows: list[dict], rng: random.Random):
    """mode 별 stratified 90/5/5 — eval/test 에 rag·closed 둘 다 포함되게."""
    by_mode: dict[str, list[dict]] = defaultdict(list)
    for r in rows:
        by_mode[r["mode"]].append(r)
    train, eval_, test = [], [], []
    for _mode, lst in by_mode.items():
        rng.shuffle(lst)
        n = len(lst)
        n_eval = max(1, round(n * RATIO_EVAL)) if n >= 20 else 0
        n_test = max(1, round(n * RATIO_TEST)) if n >= 20 else 0
        eval_.extend(lst[:n_eval])
        test.extend(lst[n_eval:n_eval + n_test])
        train.extend(lst[n_eval + n_test:])
    rng.shuffle(train); rng.shuffle(eval_); rng.shuffle(test)
    return train, eval_, test


def write_jsonl(path: Path, rows: list[dict], top_k: int, max_ctx: int):
    with path.open("w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(to_chat(r, top_k, max_ctx), ensure_ascii=False) + "\n")


def main() -> int:
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--min-grade", choices=["A", "B"], default=DEFAULT_MIN_GRADE,
                    help="채택 최저 등급 (B=A·B, A=A만). 기본 B")
    ap.add_argument("--closed-book-ratio", type=float, default=DEFAULT_CLOSED_RATIO,
                    help="context 를 빼는(closed-book) 비율 0~1. 기본 0.30")
    ap.add_argument("--top-k", type=int, default=DEFAULT_TOP_K,
                    help="context 에 넣을 최대 source 수. 기본 4")
    ap.add_argument("--max-context-chars", type=int, default=DEFAULT_MAX_CTX_CHARS,
                    help="context 총 문자 상한. 기본 4000")
    ap.add_argument("--abstention-ratio", type=float, default=0.15,
                    help="closed 풀 중 합성 abstention 비중 0~1. 기본 0.15")
    ap.add_argument("--no-distill", action="store_true",
                    help="distillation .jsonl closed 리더 비활성")
    ap.add_argument("--no-abstention", action="store_true", help="합성 abstention 비활성")
    ap.add_argument("--dry-run", action="store_true", help="통계만 출력하고 파일 미생성")
    args = ap.parse_args()

    print("=== quality.db 로드 ===")
    rows, load_stat = load_rows(args.min_grade)
    print(f"  스캔 {load_stat.get('total', 0)} → 채택 후보 {len(rows)}")
    print(f"  skip: fallback {load_stat.get('skip_fallback', 0)} / "
          f"등급 {load_stat.get('skip_grade', 0)} / "
          f"길이 {load_stat.get('skip_len', 0)} / "
          f"context없음 {load_stat.get('skip_no_context', 0)}")
    print(f"  ※ l1_fallback=1 (환각 패턴) {load_stat.get('skip_fallback', 0)}건 원천 제외됨")

    merged, dup_removed = dedup(rows)
    print(f"\n=== dedup ===")
    print(f"  {len(rows)} → {len(merged)} (중복 {dup_removed} 제거)")

    rng = random.Random(SEED)

    # quality.db 행: 해시 기반 mode 배정 + source 표기
    for r in merged:
        r["mode"] = assign_mode(r["hash"], args.closed_book_ratio)
        r.setdefault("source", "quality_ab")

    # closed 모드 위생 필터 (RAG 는 제외) — 인용/회사홍보/context참조.
    cite_excluded = promo_excluded = ctxref_excluded = 0
    kept = []
    for r in merged:
        if r["mode"] == "closed":
            if has_specific_citation(r["a"]):
                cite_excluded += 1
                continue
            reason = closed_exclude_reason(r["q"], r["a"])
            if reason == "promo":
                promo_excluded += 1
                continue
            if reason == "ctxref":
                ctxref_excluded += 1
                continue
        kept.append(r)
    merged = kept
    print(f"  quality.db closed 제외: 인용 {cite_excluded} / 회사홍보 {promo_excluded} / context참조 {ctxref_excluded}")

    # 약카테고리 distillation .jsonl → closed (A-grade + 인용 제외)
    distill_stat: dict = {}
    if not args.no_distill:
        distill_rows, distill_stat = load_distillation_closed(WEAK_CATEGORIES, "A")
        existing = {r["hash"] for r in merged}
        seen: set = set()
        added = []
        for r in sorted(distill_rows, key=lambda x: x["overall"], reverse=True):
            r["hash"] = qhash(r["q"])
            if r["hash"] in existing or r["hash"] in seen:
                continue
            seen.add(r["hash"])
            added.append(r)
        merged += added
        kept_by_cat = {c: distill_stat.get(f"{c}:kept", 0) for c in WEAK_CATEGORIES}
        print(f"\n=== distillation closed (약카테고리) ===")
        for c in WEAK_CATEGORIES:
            g = lambda k: distill_stat.get(f"{c}:{k}", 0)
            print(f"  {c}: total {g('total')} → 제외[인용 {g('skip_citation')} / 회사홍보 {g('skip_promo')} "
                  f"/ context참조 {g('skip_ctxref')} / 등급 {g('skip_grade')} / 길이 {g('skip_len')}] → kept {g('kept')}")
        print(f"  distillation closed 투입(dedup 후): {len(added)}  per-cat {kept_by_cat}")

    # 합성 abstention = closed 풀의 abstention_ratio (train 실제 포함)
    n_abs_target = 0
    abst = []
    if not args.no_abstention and args.abstention_ratio > 0:
        n_closed_nonabs = sum(1 for r in merged if r["mode"] == "closed")
        ratio = args.abstention_ratio
        n_abs_target = round(ratio / (1 - ratio) * n_closed_nonabs)
        abst = build_abstention(n_abs_target, rng)
        allh = {r["hash"] for r in merged}
        for r in abst:
            r["hash"] = qhash(r["q"])
        abst = [r for r in abst if r["hash"] not in allh]
        merged += abst
        n_cl = sum(1 for r in merged if r["mode"] == "closed")
        print(f"\n=== abstention (합성) ===")
        print(f"  목표 {n_abs_target} → 투입 {len(abst)} "
              f"(closed 풀의 {100*len(abst)/max(n_cl,1):.1f}%)")

    mode_dist = Counter(r["mode"] for r in merged)
    grade_dist = Counter(r["grade"] for r in merged)
    source_dist = Counter(r.get("source", "quality_ab") for r in merged)
    cat_dist = Counter(r["category"] for r in merged)
    alen = [len(r["a"]) for r in merged]
    rag_n = mode_dist.get("rag", 0); closed_n = mode_dist.get("closed", 0)
    print(f"\n=== 구성 (최종 {len(merged)}) ===")
    print(f"  mode: {dict(mode_dist)}  RAG:closed = {rag_n}:{closed_n} "
          f"({100*rag_n/max(len(merged),1):.0f}:{100*closed_n/max(len(merged),1):.0f})")
    print(f"  source: {dict(source_dist)}")
    print(f"  grade: {dict(grade_dist)}")
    print(f"  category(약+abstain): " + ", ".join(
        f"{c}={cat_dist.get(c,0)}" for c in WEAK_CATEGORIES + ["abstain"]))
    print(f"  답변 길이: 중앙값={int(statistics.median(alen))} 평균={int(statistics.mean(alen))} "
          f"max={max(alen)}")

    if args.dry_run:
        print("\n(dry-run: 파일 미생성)")
        # 샘플 1건 미리보기 (rag)
        sample = next((r for r in merged if r["mode"] == "rag"), None)
        if sample:
            ch = to_chat(sample, args.top_k, args.max_context_chars)
            print("\n--- RAG 레코드 샘플 (user 앞 500자) ---")
            print(ch["messages"][1]["content"][:500])
        return 0

    rng = random.Random(SEED)
    train, eval_, test = split_stratified(merged, rng)
    print(f"\n=== split (seed={SEED}, mode 별 stratified 0.90/0.05/0.05) ===")
    print(f"  train {len(train)} / eval {len(eval_)} / test {len(test)}")
    for name, part in [("train", train), ("eval", eval_), ("test", test)]:
        print(f"    {name:5} mode분포: {dict(Counter(r['mode'] for r in part))}")

    write_jsonl(OUT_TRAIN, train, args.top_k, args.max_context_chars)
    write_jsonl(OUT_EVAL, eval_, args.top_k, args.max_context_chars)
    write_jsonl(OUT_TEST, test, args.top_k, args.max_context_chars)

    manifest = {
        "built_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "purpose": ("dual-mode SFT (clean): quality.db l1_fallback=0 RAG/closed + 약카테고리 "
                    "distillation closed(인용제외) + 합성 abstention. 환각패턴(l1_fallback) 제외."),
        "seed": SEED,
        "system_prompt": SYSTEM_PROMPT,
        "system_prompt_hash": hashlib.sha1(SYSTEM_PROMPT.encode("utf-8")).hexdigest()[:16],
        "source_db": str(QUALITY_DB.relative_to(PROJECT_ROOT)),
        "params": {
            "min_grade": args.min_grade,
            "closed_book_ratio": args.closed_book_ratio,
            "abstention_ratio": args.abstention_ratio,
            "weak_categories": WEAK_CATEGORIES,
            "distill_enabled": not args.no_distill,
            "abstention_enabled": not args.no_abstention,
            "top_k": args.top_k,
            "max_context_chars": args.max_context_chars,
            "per_source_char_cap": PER_SOURCE_CHAR_CAP,
            "min_q_len": MIN_Q_LEN,
            "min_a_len": MIN_A_LEN,
        },
        "filters": {
            "l1_fallback_excluded": load_stat.get("skip_fallback", 0),
            "quality_closed_citation_excluded": cite_excluded,
            "quality_closed_promo_excluded": promo_excluded,
            "quality_closed_ctxref_excluded": ctxref_excluded,
            "citation_regex": CITATION_RE.pattern,
            "promo_regex": PROMO_RE.pattern,
            "ctxref_regex": CTXREF_RE.pattern,
            "closed_filters_note": "회사홍보·context참조는 closed 만 적용(RAG·abstention 제외)",
        },
        "distill_stat": distill_stat,
        "abstention_added": len(abst),
        "load_stat": load_stat,
        "dedup_removed": dup_removed,
        "final_total": len(merged),
        "mode_dist": dict(mode_dist),
        "source_dist": dict(source_dist),
        "category_dist": dict(cat_dist),
        "grade_dist": dict(grade_dist),
        "answer_len": {
            "median": int(statistics.median(alen)),
            "mean": int(statistics.mean(alen)),
            "max": max(alen),
        },
        "answer_len_caveat": (
            "quality_log.answer 는 운영 답변이라 짧음(중앙값~352자). 본 파일럿은 RAG 포맷/"
            "파이프라인 검증용. 장문 답변 보강은 distillation 재검색(path b)에서."
        ),
        "split": {
            "train": {"path": str(OUT_TRAIN.relative_to(PROJECT_ROOT)), "count": len(train),
                      "by_mode": dict(Counter(r["mode"] for r in train))},
            "eval": {"path": str(OUT_EVAL.relative_to(PROJECT_ROOT)), "count": len(eval_),
                     "by_mode": dict(Counter(r["mode"] for r in eval_))},
            "test": {"path": str(OUT_TEST.relative_to(PROJECT_ROOT)), "count": len(test),
                     "by_mode": dict(Counter(r["mode"] for r in test))},
        },
        "chat_format": "messages=[system,user,assistant] (train_sft.py 호환)",
    }
    OUT_MANIFEST.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\n✅ 산출:\n  {OUT_TRAIN.name}\n  {OUT_EVAL.name}\n  {OUT_TEST.name}\n  {OUT_MANIFEST.name}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
