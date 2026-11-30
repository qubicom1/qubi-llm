"""3GPP 문서 재인덱싱 스크립트.

Milvus 컬렉션을 삭제/재생성하고, data/raw/3gpp 의 모든 ZIP(DOCX) 문서를
파싱 → 청킹 → BGE-M3 임베딩 → Milvus 저장한다.

각 spec 디렉토리에서 가장 최신 릴리즈(파일명 알파벳 순 마지막)만 사용.

Usage:
    python scripts/data/index_3gpp.py
"""

import logging
import sys
import time
from pathlib import Path

# 프로젝트 루트를 sys.path에 추가
ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

from qubi.core.data.parser import DocumentParser
from qubi.core.data.chunker import ChunkStrategy, DocumentChunker
from qubi.core.rag.embedder import Embedder
from qubi.core.db.milvus_client import MilvusClient, MilvusConfig

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger("reindex")

DATA_DIR = ROOT / "data" / "raw" / "3gpp"
DB_PATH = str(ROOT / "data" / "milvus_qubi.db")
COLLECTION = "qubi_3gpp_docs"


def pick_latest_zip(spec_dir: Path) -> Path | None:
    """spec 디렉토리에서 가장 최신 릴리즈 ZIP을 선택."""
    zips = sorted(spec_dir.glob("*.zip"))
    return zips[-1] if zips else None


def main():
    t0 = time.time()

    # ── 1. Milvus 컬렉션 재생성 ──
    logger.info("=== Step 1: Milvus 컬렉션 삭제/재생성 ===")
    milvus_cfg = MilvusConfig(
        collection_name=COLLECTION,
        db_path=DB_PATH,
        dimension=1024,
        metric_type="COSINE",
    )
    milvus = MilvusClient(config=milvus_cfg)
    milvus.connect()
    milvus.recreate_collection()
    stats = milvus.get_collection_stats()
    logger.info("컬렉션 재생성 완료: %s", stats)

    # ── 2. 파서/청커/임베더 준비 ──
    logger.info("=== Step 2: 컴포넌트 초기화 ===")
    parser = DocumentParser()
    chunker = DocumentChunker(
        strategy=ChunkStrategy.SEMANTIC,
        chunk_size=512,
        chunk_overlap=64,
    )
    embedder = Embedder(model_name="BAAI/bge-m3", device="cuda", batch_size=64)
    embedder.load_model()
    logger.info("BGE-M3 로드 완료 (dim=%d)", embedder.dimension)

    # ── 3. 3GPP 문서 파싱 + 청킹 ──
    logger.info("=== Step 3: 파싱 + 청킹 ===")
    spec_dirs = sorted(d for d in DATA_DIR.iterdir() if d.is_dir())
    logger.info("스펙 디렉토리: %d개", len(spec_dirs))

    all_chunks: list[dict] = []
    parsed_count = 0
    error_count = 0

    for spec_dir in spec_dirs:
        zip_path = pick_latest_zip(spec_dir)
        if zip_path is None:
            logger.warning("ZIP 없음: %s", spec_dir.name)
            continue

        try:
            parsed = parser.parse(str(zip_path), doc_type="3gpp")
            if not parsed.content.strip():
                logger.warning("빈 내용: %s", zip_path.name)
                error_count += 1
                continue

            parsed_count += 1

            doc_dict = {
                "title": parsed.title,
                "content": parsed.content,
                "sections": parsed.sections,
                "tables": parsed.tables,
                "doc_type": parsed.doc_type,
                "source_path": parsed.source_path,
                "metadata": parsed.metadata,
            }

            chunks = chunker.chunk_with_tables(doc_dict)
            spec_info = parsed.metadata.get("spec_info", {})
            spec_number = spec_info.get("spec", spec_dir.name)

            for chunk in chunks:
                all_chunks.append({
                    "id": chunk.chunk_id,
                    "doc_id": chunk.doc_id,
                    "spec": spec_number,
                    "section": chunk.section,
                    "title": chunk.title,
                    "content": chunk.content,
                    "doc_type": "3gpp",
                    "source_file": zip_path.name,
                })

            logger.info(
                "  %s (%s): %d 섹션, %d 청크",
                spec_dir.name, zip_path.name, len(parsed.sections), len(chunks),
            )

        except Exception as e:
            logger.error("파싱 실패: %s - %s", zip_path.name, e)
            error_count += 1

    logger.info(
        "파싱/청킹 완료: %d 문서 → %d 청크 (에러: %d)",
        parsed_count, len(all_chunks), error_count,
    )

    if not all_chunks:
        logger.error("청크가 없습니다. 종료합니다.")
        milvus.close()
        return

    # ── 4. 임베딩 + Milvus 저장 ──
    logger.info("=== Step 4: 임베딩 + Milvus 저장 (%d 청크) ===", len(all_chunks))

    # 배치로 임베딩 + 저장 (메모리 절약)
    batch_size = 200
    total_indexed = 0

    for start in range(0, len(all_chunks), batch_size):
        batch = all_chunks[start : start + batch_size]
        try:
            embeddings = embedder.embed_chunks(batch)
            milvus.reconnect()

            metadata = []
            for chunk in batch:
                metadata.append({
                    "id": chunk["id"],
                    "doc_id": chunk.get("doc_id", ""),
                    "spec": chunk.get("spec", ""),
                    "section": chunk.get("section", ""),
                    "title": chunk.get("title", ""),
                    "content": chunk.get("content", ""),
                    "doc_type": chunk.get("doc_type", ""),
                    "source_file": chunk.get("source_file", ""),
                })

            ids = milvus.insert(embeddings, metadata)
            total_indexed += len(ids)
            logger.info(
                "  배치 %d-%d: %d 벡터 저장",
                start, start + len(batch), len(ids),
            )
        except Exception as e:
            logger.error("배치 저장 실패 [%d-%d]: %s", start, start + len(batch), e)

    # ── 5. 결과 확인 ──
    logger.info("=== Step 5: 결과 확인 ===")
    milvus.reconnect()
    final_stats = milvus.get_collection_stats()
    logger.info("최종 컬렉션 통계: %s", final_stats)

    elapsed = time.time() - t0
    logger.info(
        "=== 완료: %d 문서, %d 청크, %d 벡터 저장, %.1f초 ===",
        parsed_count, len(all_chunks), total_indexed, elapsed,
    )

    milvus.close()


if __name__ == "__main__":
    main()
