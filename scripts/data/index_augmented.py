#!/usr/bin/env python3
"""통합 보강 인덱서.

대상:
  - data/raw/ietf/*.txt (RFCs) → spec="RFC <N>"
  - data/raw/textbook/*.txt    → spec="텍스트북:<카테고리>"
  - data/raw/troubleshooting/*.txt (신규 300번대 사례) → spec="트러블슈팅:<카테고리>"
  - data/raw/oran/*.txt        → spec="O-RAN WG<N>" (upsert)

기존 파일(Milvus에 이미 있는)은 upsert=True 로 덮어쓰기.

사전 조건: FastAPI(:8888) 정지 (Milvus file lock).
"""
from __future__ import annotations

import hashlib
import logging
import re
import sys
import time
from datetime import datetime
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(PROJECT_ROOT / "src"))

RAW_DIR = PROJECT_ROOT / "data" / "raw"

ORAN_SPEC_MAP = {
    "oran_wg1_": "O-RAN WG1",
    "oran_wg2_": "O-RAN WG2",
    "oran_wg3_": "O-RAN WG3",
    "oran_wg4_": "O-RAN WG4",
    "oran_wg5_": "O-RAN WG5",
    "oran_wg6_": "O-RAN WG6",
    "oran_wg7_": "O-RAN WG7",
    "oran_wg10_": "O-RAN WG10",
    "oran_wg11_": "O-RAN WG11",
    "oran_smo_": "O-RAN SMO",
    "oran_tifg_": "O-RAN TIFG",
}


def oran_spec_for(filename: str) -> str:
    for pfx, spec in ORAN_SPEC_MAP.items():
        if filename.startswith(pfx):
            return spec
    return "O-RAN"


def textbook_spec_for(filename: str) -> str:
    # 파일명 prefix = 카테고리
    cat = filename.split("_", 1)[0]
    mapping = {
        "rf": "텍스트북: RF 기초",
        "gen": "텍스트북: 세대 비교",
        "ran": "텍스트북: RAN 아키텍처",
        "core": "텍스트북: 코어 네트워크",
        "trans": "텍스트북: 전송망",
        "proto": "텍스트북: 프로토콜",
        "sec": "텍스트북: 보안",
        "kpi": "텍스트북: KPI/계산",
        "adv": "텍스트북: 고급 주제",
    }
    return mapping.get(cat, "텍스트북")


def trouble_spec_for(filename: str) -> str:
    cat = filename.split("_", 1)[0]
    mapping = {
        "rach": "트러블슈팅: RACH",
        "handover": "트러블슈팅: 핸드오버",
        "rlf": "트러블슈팅: RLF",
        "throughput": "트러블슈팅: 처리량",
        "interference": "트러블슈팅: 간섭",
        "attach": "트러블슈팅: Attach/등록",
        "pdu": "트러블슈팅: PDU 세션",
        "qos": "트러블슈팅: QoS/슬라이싱",
        "beam": "트러블슈팅: 빔 관리",
        "misc": "트러블슈팅: 기타",
    }
    return mapping.get(cat, "트러블슈팅")


def rfc_spec_for(filename: str) -> str:
    m = re.match(r"rfc(\d+)\.txt$", filename)
    if m:
        return f"RFC {m.group(1)}"
    return "RFC"


def estimate_tokens(text: str) -> int:
    return max(len(text.split()) + len(text) // 4, 1)


CHUNK_MAX = 512
CHUNK_OVERLAP = 64


def extract_title(text: str, filename: str) -> str:
    # "# Title"  혹은 "   Title"  첫 의미줄
    m = re.search(r"^#\s+(.+)$", text, re.MULTILINE)
    if m:
        return m.group(1).strip()[:200]
    # RFC: 상단 RFC 표제 줄
    m = re.search(r"^Request for Comments:\s*\d+.*?$\s*^.*?$\s*^\s*(.+?)\s*$", text, re.MULTILINE)
    if m:
        return m.group(1).strip()[:200]
    return filename[:50]


def chunk_text(text: str, doc_id: str, spec: str, title: str,
               doc_type: str, source_file: str) -> list[dict]:
    """단일 문서 → 청크 dict 리스트."""
    text = text.strip()
    if not text:
        return []
    # 큰 문서(특히 RFC)는 섹션으로 먼저 분할
    sections = re.split(r"\n(?=\d+(?:\.\d+)*\.?\s)", text)
    if len(sections) == 1:
        sections = re.split(r"\n\n+", text)

    chunks: list[dict] = []
    idx = 0

    def flush_content(content: str, section_no: str = "") -> None:
        nonlocal idx
        content = content.strip()
        if not content:
            return
        # 문장 단위 재분할
        sentences = re.split(r"(?<=[\.!?])\s+(?=[A-Z0-9가-힣\-])", content)
        cur: list[str] = []
        cur_tok = 0

        def push() -> None:
            nonlocal cur, cur_tok, idx
            if not cur:
                return
            body = " ".join(cur).strip()
            if len(body) < 30:
                cur = []
                cur_tok = 0
                return
            cid = hashlib.md5(f"{doc_id}_{idx}".encode()).hexdigest()[:16]
            chunks.append({
                "id": f"{doc_id}_{cid}",
                "doc_id": doc_id,
                "spec": spec,
                "section": section_no,
                "title": title,
                "content": body,
                "doc_type": doc_type,
                "source_file": source_file,
            })
            idx += 1
            # 오버랩 유지
            keep: list[str] = []
            keep_t = 0
            for s in reversed(cur):
                t = estimate_tokens(s)
                if keep_t + t > CHUNK_OVERLAP:
                    break
                keep.insert(0, s)
                keep_t += t
            cur = keep
            cur_tok = keep_t

        for s in sentences:
            st = estimate_tokens(s)
            if cur_tok + st > CHUNK_MAX and cur:
                push()
            cur.append(s)
            cur_tok += st
        push()

    for sec in sections:
        # 섹션 헤더 감지
        m = re.match(r"^(\d+(?:\.\d+)*\.?)\s+(.{0,120})", sec)
        sec_no = m.group(1).rstrip(".") if m else ""
        flush_content(sec, sec_no)

    return chunks


def load_ietf() -> list[dict]:
    d = RAW_DIR / "ietf"
    if not d.exists():
        return []
    all_chunks: list[dict] = []
    for f in sorted(d.glob("*.txt")):
        text = f.read_text(encoding="utf-8", errors="replace")
        if len(text) < 500:
            continue
        # RFC는 첫 1000줄 정도의 핵심만 (RFC 본문은 수십~수백 KB, 전체 인덱싱 부담 큼)
        # 기술 요약: 제목 + 초록(Abstract) + 앞부분 3~5개 섹션
        head = "\n".join(text.splitlines()[:400])
        spec = rfc_spec_for(f.name)
        doc_id = f.stem
        title = extract_title(head, f.name)
        all_chunks.extend(chunk_text(head, doc_id, spec, title, "ietf_rfc", f.name))
    return all_chunks


def load_textbook() -> list[dict]:
    d = RAW_DIR / "textbook"
    if not d.exists():
        return []
    all_chunks: list[dict] = []
    for f in sorted(d.glob("*.txt")):
        text = f.read_text(encoding="utf-8", errors="replace")
        spec = textbook_spec_for(f.name)
        doc_id = f.stem
        title = extract_title(text, f.name)
        all_chunks.extend(chunk_text(text, doc_id, spec, title, "textbook", f.name))
    return all_chunks


def load_troubleshooting_new() -> list[dict]:
    """300번대 신규 사례만 인덱싱 (기존 001~101은 이미 Milvus에 있을 가능성)."""
    d = RAW_DIR / "troubleshooting"
    if not d.exists():
        return []
    all_chunks: list[dict] = []
    for f in sorted(d.glob("*.txt")):
        # 300번대만 선택
        m = re.match(r"(\w+)_(\d{3})_", f.name)
        if not m or not (300 <= int(m.group(2)) < 400):
            continue
        text = f.read_text(encoding="utf-8", errors="replace")
        spec = trouble_spec_for(f.name)
        doc_id = f.stem
        title = extract_title(text, f.name)
        all_chunks.extend(chunk_text(text, doc_id, spec, title, "troubleshooting", f.name))
    return all_chunks


def load_oran() -> list[dict]:
    """O-RAN 재인덱싱은 이전 라운드에서 완료. 변경분만 필요 시 추가."""
    return []


def main() -> int:
    log_dir = PROJECT_ROOT / "logs"
    log_dir.mkdir(exist_ok=True)
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    lf = log_dir / f"index_augmented_{ts}.log"
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        handlers=[logging.FileHandler(lf, encoding="utf-8"), logging.StreamHandler(sys.stdout)],
    )
    log = logging.getLogger("idx")
    t0 = time.time()

    log.info("=== 로드 단계 ===")
    ietf = load_ietf(); log.info("IETF RFC chunks: %d", len(ietf))
    tb = load_textbook(); log.info("Textbook chunks: %d", len(tb))
    tr = load_troubleshooting_new(); log.info("Troubleshooting(new) chunks: %d", len(tr))
    oran = load_oran()
    all_chunks = ietf + tb + tr + oran
    log.info("TOTAL chunks: %d", len(all_chunks))

    if not all_chunks:
        log.error("청크 없음")
        return 1

    from qubi.core.db.milvus_client import MilvusClient, MilvusConfig
    from qubi.core.rag.embedder import Embedder
    from qubi.core.data.indexer import MultiStoreIndexer

    embedder = Embedder(model_name="BAAI/bge-m3", device="cuda", batch_size=64)
    milvus = MilvusClient(config=MilvusConfig(
        collection_name="qubi_3gpp_docs",
        db_path=str(PROJECT_ROOT / "data" / "milvus_qubi.db"),
        dimension=1024,
    ))
    indexer = MultiStoreIndexer(milvus_client=milvus, embedder=embedder)
    embedder.load_model()
    milvus.connect()
    milvus.create_collection()

    try:
        before = milvus.get_collection_stats().get("row_count", -1)
    except Exception:
        before = -1
    log.info("인덱싱 전 row_count=%s", before)

    # 임베딩이 오래 걸리니 배치 단위로 분할
    BATCH = 500
    total_indexed = 0
    errors: list[str] = []
    for i in range(0, len(all_chunks), BATCH):
        batch = all_chunks[i:i + BATCH]
        log.info("배치 %d/%d (%d청크)", i // BATCH + 1, (len(all_chunks) - 1) // BATCH + 1, len(batch))
        res = indexer.index(batch, upsert=True)
        total_indexed += res.milvus_indexed
        errors.extend(res.errors)
        log.info("  → indexed=%d cumulative=%d errors=%d",
                 res.milvus_indexed, total_indexed, len(res.errors))

    try:
        after = milvus.get_collection_stats().get("row_count", -1)
    except Exception:
        after = -1
    delta = (after - before) if before >= 0 and after >= 0 else "?"
    log.info("인덱싱 후 row_count=%s (증가 %s)", after, delta)
    for e in errors[:5]:
        log.warning("  ERR: %s", e[:200])

    try:
        milvus.close()
    except Exception:
        pass

    log.info("DONE — elapsed=%.1fs, total_indexed=%d", time.time() - t0, total_indexed)
    return 0 if total_indexed > 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
