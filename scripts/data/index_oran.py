#!/usr/bin/env python3
"""O-RAN fixtures 인덱싱 → Milvus.

data/raw/oran/ 의 .txt 파일을 파싱·청킹·임베딩하여 Milvus `qubi_3gpp_docs`
컬렉션에 업서트한다. 파일명 prefix(oran_wgN_*)를 보고 spec 필드("O-RAN WGn")를
결정하여 RAG 검색의 spec boost와 L3 검증 연계가 가능하도록 한다.

사전 조건: FastAPI(:8888) 프로세스가 정지 상태여야 한다 (Milvus file lock).

Usage:
    python3 scripts/data/index_oran.py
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

ORAN_DIR = PROJECT_ROOT / "data" / "raw" / "oran"

SPEC_MAP_BY_PREFIX = {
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
# 나머지(cross-cutting 파일) 기본값
SPEC_DEFAULT = "O-RAN"


def spec_for(filename: str) -> str:
    for prefix, spec in SPEC_MAP_BY_PREFIX.items():
        if filename.startswith(prefix):
            return spec
    return SPEC_DEFAULT


def estimate_tokens(text: str) -> int:
    """영/한 혼합 텍스트 토큰 수 대략 추정."""
    return max(len(text.split()) + len(text) // 4, 1)


CHUNK_MAX = 512
CHUNK_OVERLAP = 64


def chunk_file(filepath: Path) -> list[dict]:
    """파일 → 청크 dict 리스트."""
    text = filepath.read_text(encoding="utf-8", errors="replace")
    if not text.strip():
        return []

    doc_id = filepath.stem
    spec = spec_for(filepath.name)
    # 제목 = 첫 번째 '# ' 헤더
    m = re.search(r"^#\s+(.+)$", text, re.MULTILINE)
    title = m.group(1).strip() if m else filepath.stem

    # 문장 단위 분리
    sentences = re.split(r"(?<=[\.!?])\s+(?=[A-Z0-9가-힣\-])", text)
    chunks: list[dict] = []
    cur: list[str] = []
    cur_tokens = 0
    idx = 0

    def flush() -> None:
        nonlocal cur, cur_tokens, idx
        if not cur:
            return
        body = " ".join(cur).strip()
        if not body:
            cur = []
            cur_tokens = 0
            return
        cid = hashlib.md5(f"{doc_id}_{idx}".encode()).hexdigest()[:16]
        chunks.append({
            "id": f"{doc_id}_{cid}",
            "doc_id": doc_id,
            "spec": spec,
            "section": "",
            "title": title,
            "content": body,
            "doc_type": "oran",
            "source_file": filepath.name,
        })
        idx += 1
        # 오버랩: 마지막 문장 몇 개 유지
        keep: list[str] = []
        keep_tokens = 0
        for s in reversed(cur):
            t = estimate_tokens(s)
            if keep_tokens + t > CHUNK_OVERLAP:
                break
            keep.insert(0, s)
            keep_tokens += t
        cur = keep
        cur_tokens = keep_tokens

    for sent in sentences:
        st = estimate_tokens(sent)
        if cur_tokens + st > CHUNK_MAX and cur:
            flush()
        cur.append(sent)
        cur_tokens += st
    flush()
    return chunks


def main() -> int:
    log_dir = PROJECT_ROOT / "logs"
    log_dir.mkdir(exist_ok=True)
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    log_file = log_dir / f"index_oran_{ts}.log"
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        handlers=[logging.FileHandler(log_file, encoding="utf-8"), logging.StreamHandler(sys.stdout)],
    )
    log = logging.getLogger("index_oran")
    t0 = time.time()

    files = sorted(ORAN_DIR.glob("*.txt"))
    if not files:
        log.error("No .txt files in %s", ORAN_DIR)
        return 1

    log.info("O-RAN 입력 파일: %d개", len(files))

    all_chunks: list[dict] = []
    for f in files:
        cs = chunk_file(f)
        log.info("  %s → %d chunks (spec=%s)", f.name, len(cs), spec_for(f.name))
        all_chunks.extend(cs)
    log.info("총 청크: %d", len(all_chunks))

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

    log.info("임베딩 모델 로드 중…")
    embedder.load_model()
    log.info("Milvus 연결 중…")
    milvus.connect()
    milvus.create_collection()

    try:
        before = milvus.get_collection_stats().get("row_count", -1)
    except Exception as e:
        log.warning("stats before failed: %s", e)
        before = -1
    log.info("인덱싱 전 row_count=%s", before)

    res = indexer.index(all_chunks, upsert=True)
    log.info("indexer result: milvus_indexed=%d, errors=%d", res.milvus_indexed, len(res.errors))
    for e in res.errors[:10]:
        log.warning("  ERR: %s", e[:200])

    try:
        after = milvus.get_collection_stats().get("row_count", -1)
    except Exception as e:
        log.warning("stats after failed: %s", e)
        after = -1
    delta = (after - before) if before >= 0 and after >= 0 else "?"
    log.info("인덱싱 후 row_count=%s (증가 %s)", after, delta)

    try:
        milvus.close()
    except Exception:
        pass

    log.info("DONE — elapsed=%.1fs, chunks=%d, indexed=%d", time.time() - t0, len(all_chunks), res.milvus_indexed)
    return 0 if res.milvus_indexed > 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
