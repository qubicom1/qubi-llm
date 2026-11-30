#!/usr/bin/env python3
"""Qubi-LLM 6G 최신 동향 크롤링 + 인덱싱.

3GPP 최신 릴리즈 노트 + ITU-R IMT-2030 문서 + arXiv 2025~2026 6G 논문을
수집해 RAG 인덱스에 추가한다.

Usage:
    python scripts/data/crawl_arxiv.py
    python scripts/data/crawl_arxiv.py --no-arxiv  # arXiv 제외
    python scripts/data/crawl_arxiv.py --max-papers 20  # 쿼리당 상한

실행:
    - 3GPP 뉴스/릴리즈 RSS 피드 크롤링
    - ITU-R IMT-2030 권고·리포트 PDF 다운로드
    - arXiv API로 2025~2026 6G 관련 논문 메타데이터 수집 + PDF 다운로드
    - 파싱 → BGE-M3 임베딩 → Milvus upsert 인덱싱
"""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import sys
import time
from datetime import datetime
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(PROJECT_ROOT / "src"))

LOG_DIR = PROJECT_ROOT / "logs"
RESULT_DIR = LOG_DIR / "update_results"


def setup_logging() -> Path:
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    RESULT_DIR.mkdir(parents=True, exist_ok=True)
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    log_file = LOG_DIR / f"crawl_6g_{timestamp}.log"
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        handlers=[
            logging.FileHandler(log_file, encoding="utf-8"),
            logging.StreamHandler(sys.stdout),
        ],
    )
    return log_file


async def crawl_arxiv(
    *,
    include_arxiv: bool = True,
    include_itu: bool = True,
    include_news: bool = True,
    max_papers_per_query: int = 15,
) -> dict:
    """6G 관련 3개 소스만 선별 크롤링."""
    from qubi.core.data.crawler import (
        ARXIV_6G_LATEST_QUERIES,
        DocumentCrawler,
    )

    data_dir = PROJECT_ROOT / "data" / "raw"
    crawler = DocumentCrawler(output_dir=str(data_dir))

    crawled_files: list[dict] = []
    errors: list[str] = []
    logger = logging.getLogger("crawl_6g")

    # 1. ITU-R IMT-2030
    if include_itu:
        try:
            logger.info(">>> ITU-R IMT-2030 문서 크롤링")
            itu_results = await crawler.crawl_itu_r(incremental=True)
            for r in itu_results:
                if r.success and r.file_path:
                    crawled_files.append({
                        "path": r.file_path, "doc_type": "itu_r", "url": r.url,
                    })
                elif r.error:
                    errors.append(f"ITU-R: {r.url} - {r.error}")
            logger.info("ITU-R 완료: %d 성공", sum(1 for r in itu_results if r.success))
        except Exception as e:
            logger.exception("ITU-R 크롤링 실패")
            errors.append(f"ITU-R fatal: {e}")

    # 2. 3GPP 최신 릴리즈 뉴스 + ITU-R 뉴스 + O-RAN 뉴스
    if include_news:
        try:
            logger.info(">>> 3GPP 릴리즈/ITU-R/O-RAN 뉴스 크롤링")
            from qubi.core.data.crawler import NEWS_FEEDS
            latest_news_feeds = {
                k: v for k, v in NEWS_FEEDS.items()
                if k in {"3gpp_news", "gsma", "light_reading", "fierce_wireless"}
            }
            news_results = await crawler.crawl_news(
                feeds=latest_news_feeds,
                max_articles_per_feed=30,
                incremental=True,
            )
            for r in news_results:
                if r.success and r.file_path:
                    crawled_files.append({
                        "path": r.file_path, "doc_type": "news", "url": r.url,
                    })
                elif r.error:
                    errors.append(f"News: {r.url[:80]} - {r.error}")
            logger.info("뉴스 완료: %d 성공", sum(1 for r in news_results if r.success))
        except Exception as e:
            logger.exception("뉴스 크롤링 실패")
            errors.append(f"News fatal: {e}")

    # 3. arXiv 2025-2026 6G 논문
    if include_arxiv:
        try:
            logger.info(">>> arXiv 2025-2026 6G 논문 크롤링 (쿼리당 최대 %d편)",
                        max_papers_per_query)
            arxiv_results = await crawler.crawl_arxiv(
                queries=ARXIV_6G_LATEST_QUERIES,
                max_results_per_query=max_papers_per_query,
                incremental=True,
            )
            for r in arxiv_results:
                if r.success and r.file_path:
                    crawled_files.append({
                        "path": r.file_path, "doc_type": "arxiv", "url": r.url,
                    })
                elif r.error:
                    errors.append(f"arXiv: {r.url[:80]} - {r.error}")
            logger.info("arXiv 완료: %d 성공", sum(1 for r in arxiv_results if r.success))
        except Exception as e:
            logger.exception("arXiv 크롤링 실패")
            errors.append(f"arXiv fatal: {e}")

    try:
        await crawler.close()
    except Exception:
        pass

    return {"files": crawled_files, "errors": errors}


def index_files(crawled_files: list[dict]) -> dict:
    """크롤링된 파일을 파싱 → 청킹 → 임베딩 → Milvus upsert."""
    if not crawled_files:
        return {"parsed": 0, "chunks": 0, "indexed": 0, "errors": []}

    logger = logging.getLogger("index_6g")
    from qubi.core.data.chunker import ChunkStrategy, DocumentChunker
    from qubi.core.data.indexer import MultiStoreIndexer
    from qubi.core.data.parser import DocumentParser
    from qubi.core.db.milvus_client import MilvusClient, MilvusConfig
    from qubi.core.rag.embedder import Embedder

    parser = DocumentParser()
    chunker = DocumentChunker(
        strategy=ChunkStrategy.SEMANTIC, chunk_size=512, chunk_overlap=64,
    )
    embedder = Embedder(
        model_name="BAAI/bge-m3", device="cuda", batch_size=64,
    )
    milvus = MilvusClient(config=MilvusConfig(
        collection_name="qubi_3gpp_docs",
        db_path=str(PROJECT_ROOT / "data" / "milvus_qubi.db"),
        dimension=1024,
    ))
    indexer = MultiStoreIndexer(milvus_client=milvus, embedder=embedder)

    embedder.load_model()
    milvus.connect()
    milvus.create_collection()

    all_chunks: list[dict] = []
    parsed_count = 0
    errors: list[str] = []

    for f in crawled_files:
        try:
            parsed = parser.parse(f["path"], doc_type=f["doc_type"])
            if not parsed.content.strip():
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
            for c in chunks:
                spec_info = parsed.metadata.get("spec_info", {})
                all_chunks.append({
                    "id": c.chunk_id,
                    "doc_id": c.doc_id,
                    "spec": spec_info.get("spec", ""),
                    "section": c.section,
                    "title": c.title,
                    "content": c.content,
                    "doc_type": parsed.doc_type,
                    "source_file": Path(f["path"]).name,
                })
        except Exception as e:
            errors.append(f"Parse: {f['path']} - {e}")

    indexed = 0
    if all_chunks:
        logger.info("임베딩 + 인덱싱 (%d 청크)", len(all_chunks))
        try:
            milvus.reconnect()
        except Exception:
            pass
        res = indexer.index(all_chunks, upsert=True)
        indexed = res.milvus_indexed
        errors.extend(res.errors)

    try:
        milvus.close()
    except Exception:
        pass

    return {
        "parsed": parsed_count,
        "chunks": len(all_chunks),
        "indexed": indexed,
        "errors": errors,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="6G 최신 동향 크롤링")
    parser.add_argument("--no-arxiv", action="store_true", help="arXiv 제외")
    parser.add_argument("--no-itu", action="store_true", help="ITU-R 제외")
    parser.add_argument("--no-news", action="store_true", help="뉴스 제외")
    parser.add_argument("--no-index", action="store_true", help="인덱싱 건너뛰기")
    parser.add_argument("--max-papers", type=int, default=15, help="arXiv 쿼리당 최대 논문 수")
    args = parser.parse_args()

    log_file = setup_logging()
    logger = logging.getLogger("crawl_6g")
    logger.info("=" * 60)
    logger.info("6G 최신 동향 크롤링 시작")
    logger.info("=" * 60)

    t0 = time.time()
    crawl_result = asyncio.run(crawl_arxiv(
        include_arxiv=not args.no_arxiv,
        include_itu=not args.no_itu,
        include_news=not args.no_news,
        max_papers_per_query=args.max_papers,
    ))
    crawl_elapsed = time.time() - t0

    logger.info("크롤링 완료: %d 파일, 오류 %d건 (%.1fs)",
                len(crawl_result["files"]), len(crawl_result["errors"]), crawl_elapsed)

    # 인덱싱
    index_result = {"parsed": 0, "chunks": 0, "indexed": 0, "errors": []}
    if not args.no_index and crawl_result["files"]:
        t1 = time.time()
        index_result = index_files(crawl_result["files"])
        logger.info("인덱싱 완료: %d 청크 → %d 벡터 (%.1fs)",
                    index_result["chunks"], index_result["indexed"], time.time() - t1)

    summary = {
        "timestamp": datetime.now().isoformat(),
        "crawled_files": len(crawl_result["files"]),
        "crawl_errors": len(crawl_result["errors"]),
        "parsed": index_result["parsed"],
        "chunks": index_result["chunks"],
        "indexed_vectors": index_result["indexed"],
        "index_errors": len(index_result["errors"]),
        "total_elapsed_seconds": round(time.time() - t0, 1),
        "log_file": str(log_file),
        "first_errors": (crawl_result["errors"] + index_result["errors"])[:20],
    }

    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    out = RESULT_DIR / f"crawl_6g_{ts}.json"
    out.write_text(json.dumps(summary, indent=2, ensure_ascii=False))
    logger.info("결과: %s", out)
    logger.info("=" * 60)
    for k, v in summary.items():
        if k != "first_errors":
            logger.info("  %s: %s", k, v)
    logger.info("=" * 60)

    return 0 if crawl_result["files"] else 1


if __name__ == "__main__":
    sys.exit(main())
