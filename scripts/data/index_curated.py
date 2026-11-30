# -*- coding: utf-8 -*-
"""data/raw/curated/*.md 를 qubi_3gpp_docs 컬렉션에 인덱싱(증분 upsert).
DB 경로는 QUBI_INDEX_DB 로 지정(복사본 검증 후 프로덕션). index_extra_specs.py 패턴."""
import sys, os, time, logging
from pathlib import Path

ROOT = Path(".")
sys.path.insert(0, str(ROOT / "src"))
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
log = logging.getLogger("idx_curated")

from qubi.core.data.chunker import ChunkStrategy, DocumentChunker
from qubi.core.data.indexer import MultiStoreIndexer
from qubi.core.data.parser import DocumentParser
from qubi.core.db.milvus_client import MilvusClient, MilvusConfig
from qubi.core.rag.embedder import Embedder

COLLECTION = "qubi_3gpp_docs"
DB_PATH = os.environ.get("QUBI_INDEX_DB", str(ROOT / "data" / "milvus_qubi.db"))
CURATED_DIR = ROOT / "data" / "raw" / "curated"


def main():
    parser = DocumentParser()
    chunker = DocumentChunker(strategy=ChunkStrategy.SEMANTIC, chunk_size=512, chunk_overlap=64)
    embedder = Embedder(model_name="BAAI/bge-m3", device="cuda", batch_size=64)
    milvus = MilvusClient(config=MilvusConfig(collection_name=COLLECTION, db_path=DB_PATH, dimension=1024))

    files = sorted(CURATED_DIR.glob("*.md"))
    print("DB:", DB_PATH)
    print("files:", [f.name for f in files])
    if not files:
        print("no .md files"); return 1

    embedder.load_model()
    milvus.connect()
    milvus.create_collection()
    indexer = MultiStoreIndexer(milvus_client=milvus, embedder=embedder)

    all_chunks = []
    for f in files:
        doc = parser.parse(str(f), doc_type="text")
        if not doc.content.strip():
            print("empty:", f.name); continue
        doc_dict = {
            "title": doc.title or f.stem,
            "content": doc.content,
            "sections": getattr(doc, "sections", []) or [],
            "tables": getattr(doc, "tables", []) or [],
            "doc_type": "curated",
            "source_path": str(f),
            "metadata": {"spec_info": {"spec": "curated"}},
        }
        chunks = chunker.chunk_with_tables(doc_dict)
        for c in chunks:
            all_chunks.append({
                "id": c.chunk_id, "doc_id": c.doc_id, "spec": "curated",
                "section": c.section, "title": c.title, "content": c.content,
                "doc_type": "curated", "source_file": f.name,
            })
        print("  %s: %d chunks" % (f.name, len(chunks)))

    print("=== indexing %d chunks ===" % len(all_chunks))
    t0 = time.time()
    res = indexer.index(all_chunks, upsert=True)
    print("done: milvus_indexed=%d errors=%d total=%d %.1fs"
          % (res.milvus_indexed, len(res.errors), res.total_chunks, time.time() - t0))
    for e in res.errors[:5]:
        print("  err:", e)
    print("stats:", milvus.get_collection_stats())
    return 0


if __name__ == "__main__":
    sys.exit(main())
