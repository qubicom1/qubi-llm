#!/usr/bin/env python3
"""트러블슈팅 보강 인덱싱 — 200 LLM 사례 + 4 spec + 10 체크리스트 → Milvus.

API 가 정지된 상태에서 실행 (Milvus 파일 잠금).
"""

from __future__ import annotations

import datetime
import json
import logging
import sys
import time
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(PROJECT_ROOT / "src"))

# 이번 라운드 시작 — 이 이후 mtime 의 troubleshooting txt 만 신규로 처리
NEW_SINCE = datetime.datetime(2026, 4, 30, 17, 0, 0).timestamp()

# 이번 라운드 보강 spec
TARGET_SPECS = ["32.521", "28.552", "38.314", "32.860"]


def main() -> int:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )
    log = logging.getLogger("ts_ingest")

    from qubi.core.data.chunker import ChunkStrategy, DocumentChunker
    from qubi.core.data.indexer import MultiStoreIndexer
    from qubi.core.data.parser import DocumentParser
    from qubi.core.db.milvus_client import MilvusClient, MilvusConfig
    from qubi.core.rag.embedder import Embedder

    parser = DocumentParser()
    chunker = DocumentChunker(strategy=ChunkStrategy.SEMANTIC, chunk_size=512, chunk_overlap=64)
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

    files: list[dict] = []

    # 1) 4 spec — 이번 라운드만 (가장 최신 zip)
    spec_count = 0
    for spec in TARGET_SPECS:
        d = PROJECT_ROOT / "data" / "raw" / "3gpp" / spec
        if not d.exists():
            log.warning("spec dir missing: %s", spec)
            continue
        # 가장 최근 mtime 의 zip 1개만
        zips = sorted(d.glob("*.zip"), key=lambda p: p.stat().st_mtime, reverse=True)
        for z in zips[:1]:  # latest only
            files.append({"path": str(z), "doc_type": "3gpp", "spec_hint": spec})
            spec_count += 1

    # 2) troubleshooting 신규 (mtime > NEW_SINCE) — LLM 생성 사례 + 체크리스트
    ts_dir = PROJECT_ROOT / "data" / "raw" / "troubleshooting"
    case_count = 0
    if ts_dir.exists():
        for f in sorted(ts_dir.glob("*.txt")):
            try:
                if f.stat().st_mtime >= NEW_SINCE:
                    files.append({"path": str(f), "doc_type": "troubleshooting",
                                  "spec_hint": f"TS-CASE: {f.stem}"[:64]})
                    case_count += 1
            except Exception:
                pass

    log.info("타겟 파일: 3gpp_spec=%d / troubleshooting=%d / 총 %d",
             spec_count, case_count, len(files))

    all_chunks: list[dict] = []
    parsed = 0
    errors: list[str] = []
    t0 = time.time()
    for f in files:
        try:
            t_pdf = time.time()
            p = parser.parse(f["path"], doc_type=f["doc_type"])
            if not p.content.strip():
                continue
            parsed += 1
            spec_info = p.metadata.get("spec_info", {})
            spec_label = spec_info.get("spec", "") or f["spec_hint"]
            chunks = chunker.chunk_with_tables({
                "title": p.title, "content": p.content,
                "sections": p.sections, "tables": p.tables,
                "doc_type": p.doc_type, "source_path": p.source_path,
                "metadata": p.metadata,
            })
            for c in chunks:
                all_chunks.append({
                    "id": c.chunk_id, "doc_id": c.doc_id,
                    "spec": spec_label,
                    "section": c.section, "title": c.title,
                    "content": c.content, "doc_type": p.doc_type,
                    "source_file": Path(f["path"]).name,
                })
            if parsed % 20 == 0:
                log.info("[%d/%d] parsed (%.1fs/file avg)",
                         parsed, len(files), (time.time() - t0) / parsed)
        except Exception as e:
            errors.append(f"{Path(f['path']).name}: {e!s}")

    log.info("파싱 완료: %d files / %d chunks / %.1fs",
             parsed, len(all_chunks), time.time() - t0)

    indexed = 0
    if all_chunks:
        try:
            milvus.reconnect()
        except Exception:
            pass
        t1 = time.time()
        res = indexer.index(all_chunks, upsert=True)
        indexed = res.milvus_indexed
        errors.extend(res.errors)
        log.info("인덱싱 완료: %d 벡터 (%.1fs)",
                 indexed, time.time() - t1)
    try:
        milvus.close()
    except Exception:
        pass

    summary = {
        "files": len(files), "parsed": parsed,
        "chunks": len(all_chunks), "indexed": indexed,
        "errors": len(errors), "errors_head": errors[:5],
        "elapsed": round(time.time() - t0, 1),
        "spec_count": spec_count,
        "case_count": case_count,
    }
    out = PROJECT_ROOT / "logs" / "ingest_troubleshooting_latest.json"
    out.write_text(json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8")
    log.info("=== 완료: %s ===", summary)
    return 0


if __name__ == "__main__":
    sys.exit(main())
