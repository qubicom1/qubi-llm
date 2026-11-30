"""데이터 수집/처리 파이프라인.

3GPP FTP, IETF RFC, ITU-R, O-RAN, arXiv, 뉴스, 벤더 블로그에서 문서를 수집하고,
파싱 → 시맨틱 청킹 → BGE-M3 임베딩 → Milvus 벡터DB 저장하는 ETL 파이프라인.
"""

from __future__ import annotations

import asyncio
import logging
import time
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path

from qubi.core.data.chunker import ChunkStrategy, DocumentChunker
from qubi.core.data.crawler import CORE_3GPP_SPECS, CORE_IETF_RFCS, DocumentCrawler
from qubi.core.data.indexer import MultiStoreIndexer
from qubi.core.data.parser import DocumentParser
from qubi.core.db.milvus_client import MilvusClient, MilvusConfig
from qubi.core.rag.embedder import Embedder

logger = logging.getLogger(__name__)


class PipelineStatus(Enum):
    """파이프라인 상태."""

    IDLE = "idle"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"


@dataclass
class PipelineResult:
    """파이프라인 실행 결과."""

    status: PipelineStatus
    documents_crawled: int = 0
    documents_parsed: int = 0
    chunks_created: int = 0
    vectors_indexed: int = 0
    errors: list[str] = field(default_factory=list)
    elapsed_seconds: float = 0.0
    # 문서별 상세
    details: list[dict] = field(default_factory=list)

    @property
    def documents_processed(self) -> int:
        return self.documents_parsed

    def summary(self) -> str:
        return (
            f"Pipeline {self.status.value}: "
            f"crawled={self.documents_crawled}, parsed={self.documents_parsed}, "
            f"chunks={self.chunks_created}, indexed={self.vectors_indexed}, "
            f"errors={len(self.errors)}, elapsed={self.elapsed_seconds:.1f}s"
        )


class DataPipeline:
    """문서 수집 → 파싱 → 청킹 → 임베딩 → 인덱싱 ETL 파이프라인."""

    def __init__(self, config: dict | None = None) -> None:
        self._config = config or {}

        # 기본 설정
        data_dir = self._config.get("data_dir", "./data/raw")
        milvus_db_path = self._config.get(
            "milvus_db_path", str(Path(data_dir).parent / "milvus_qubi.db")
        )
        embedding_model = self._config.get("embedding_model", "BAAI/bge-m3")
        embedding_device = self._config.get("embedding_device", "cuda")
        chunk_size = self._config.get("chunk_size", 512)
        chunk_overlap = self._config.get("chunk_overlap", 64)
        collection_name = self._config.get("collection_name", "qubi_3gpp_docs")

        # 컴포넌트 초기화
        self._crawler = DocumentCrawler(output_dir=data_dir)
        self._parser = DocumentParser()
        self._chunker = DocumentChunker(
            strategy=ChunkStrategy.SEMANTIC,
            chunk_size=chunk_size,
            chunk_overlap=chunk_overlap,
        )
        self._embedder = Embedder(
            model_name=embedding_model,
            device=embedding_device,
            batch_size=self._config.get("embedding_batch_size", 64),
        )

        milvus_config = MilvusConfig(
            collection_name=collection_name,
            db_path=milvus_db_path,
            dimension=1024,
        )
        self._milvus = MilvusClient(config=milvus_config)
        self._indexer = MultiStoreIndexer(
            milvus_client=self._milvus,
            embedder=self._embedder,
        )

    def run_full(
        self,
        *,
        specs: set[str] | None = None,
        releases: list[int] | None = None,
        rfc_numbers: list[int] | None = None,
        include_3gpp: bool = True,
        include_ietf: bool = True,
        include_itu_r: bool = True,
        include_oran: bool = True,
        include_arxiv: bool = True,
        include_news: bool = True,
        include_vendor_blogs: bool = True,
        recreate_collection: bool = False,
    ) -> PipelineResult:
        """전체 ETL 파이프라인 실행 (동기).

        모든 소스에서 문서 수집 → 파싱 → 청킹 → 임베딩 → Milvus 저장.

        Args:
            specs: 3GPP 스펙 번호 (None → 전체).
            releases: 3GPP 릴리즈 (None → 15~18).
            rfc_numbers: IETF RFC 번호 (None → 전체).
            include_3gpp: 3GPP 수집 포함 여부.
            include_ietf: IETF 수집 포함 여부.
            include_itu_r: ITU-R IMT-2030 수집 포함 여부.
            include_oran: O-RAN Alliance 수집 포함 여부.
            include_arxiv: arXiv 6G 논문 수집 포함 여부.
            include_news: 통신 뉴스 수집 포함 여부.
            include_vendor_blogs: 벤더 기술 블로그 수집 포함 여부.
            recreate_collection: True면 컬렉션 삭제 후 재생성.
        """
        t0 = time.time()
        result = PipelineResult(status=PipelineStatus.RUNNING)
        logger.info("=== 전체 파이프라인 시작 ===")

        try:
            # 1. 임베딩 모델 로드
            logger.info("[1/5] 임베딩 모델 로드")
            self._embedder.load_model()

            # 2. Milvus 컬렉션 준비
            logger.info("[2/5] Milvus 컬렉션 준비")
            self._milvus.connect()
            if recreate_collection:
                self._milvus.recreate_collection()
            else:
                self._milvus.create_collection()

            # 3. 크롤링
            logger.info("[3/5] 문서 크롤링 (전체 소스)")
            crawled_files: list[dict] = []

            if include_3gpp:
                gpp_results = self._crawler.crawl_3gpp_ftp(
                    specs=specs, releases=releases, incremental=True
                )
                for r in gpp_results:
                    if r.success and r.file_path:
                        crawled_files.append({
                            "path": r.file_path,
                            "doc_type": "3gpp",
                            "url": r.url,
                        })
                    elif not r.success:
                        result.errors.append(f"3GPP crawl fail: {r.url} - {r.error}")
                result.documents_crawled += sum(1 for r in gpp_results if r.success)

            if include_ietf:
                rfc_results = asyncio.run(
                    self._crawler.crawl_ietf_rfcs(rfc_numbers=rfc_numbers, incremental=True)
                )
                for r in rfc_results:
                    if r.success and r.file_path:
                        crawled_files.append({
                            "path": r.file_path,
                            "doc_type": "ietf_rfc",
                            "url": r.url,
                        })
                    elif not r.success:
                        result.errors.append(f"RFC crawl fail: {r.url} - {r.error}")
                result.documents_crawled += sum(1 for r in rfc_results if r.success)

            # ITU-R IMT-2030
            if include_itu_r:
                logger.info("ITU-R IMT-2030 크롤링...")
                itu_results = asyncio.run(self._crawler.crawl_itu_r(incremental=True))
                for r in itu_results:
                    if r.success and r.file_path:
                        crawled_files.append({
                            "path": r.file_path, "doc_type": "itu_r", "url": r.url,
                        })
                    elif not r.success:
                        result.errors.append(f"ITU-R crawl fail: {r.url} - {r.error}")
                result.documents_crawled += sum(1 for r in itu_results if r.success)

            # O-RAN Alliance
            if include_oran:
                logger.info("O-RAN Alliance 크롤링...")
                oran_results = asyncio.run(self._crawler.crawl_oran(incremental=True))
                for r in oran_results:
                    if r.success and r.file_path:
                        crawled_files.append({
                            "path": r.file_path, "doc_type": "oran", "url": r.url,
                        })
                    elif not r.success:
                        result.errors.append(f"O-RAN crawl fail: {r.url} - {r.error}")
                result.documents_crawled += sum(1 for r in oran_results if r.success)

            # arXiv 6G 논문
            if include_arxiv:
                logger.info("arXiv 6G 논문 크롤링...")
                arxiv_results = asyncio.run(self._crawler.crawl_arxiv(incremental=True))
                for r in arxiv_results:
                    if r.success and r.file_path:
                        crawled_files.append({
                            "path": r.file_path, "doc_type": "arxiv", "url": r.url,
                        })
                    elif not r.success:
                        result.errors.append(f"arXiv crawl fail: {r.url} - {r.error}")
                result.documents_crawled += sum(1 for r in arxiv_results if r.success)

            # 통신 뉴스
            if include_news:
                logger.info("통신 뉴스 크롤링...")
                news_results = asyncio.run(self._crawler.crawl_news(incremental=True))
                for r in news_results:
                    if r.success and r.file_path:
                        crawled_files.append({
                            "path": r.file_path, "doc_type": "news", "url": r.url,
                        })
                    elif not r.success:
                        result.errors.append(f"News crawl fail: {r.url} - {r.error}")
                result.documents_crawled += sum(1 for r in news_results if r.success)

            # 벤더 기술 블로그
            if include_vendor_blogs:
                logger.info("벤더 기술 블로그 크롤링...")
                vendor_results = asyncio.run(
                    self._crawler.crawl_vendor_blogs(incremental=True)
                )
                for r in vendor_results:
                    if r.success and r.file_path:
                        crawled_files.append({
                            "path": r.file_path, "doc_type": "vendor_blog", "url": r.url,
                        })
                    elif not r.success:
                        result.errors.append(f"Vendor crawl fail: {r.url} - {r.error}")
                result.documents_crawled += sum(1 for r in vendor_results if r.success)

            logger.info("크롤링 완료: %d 파일", len(crawled_files))

            # 4. 파싱 + 청킹
            logger.info("[4/5] 파싱 + 청킹")
            all_chunks: list[dict] = []

            for file_info in crawled_files:
                try:
                    parsed = self._parser.parse(
                        file_info["path"], doc_type=file_info["doc_type"]
                    )
                    if not parsed.content.strip():
                        continue
                    result.documents_parsed += 1

                    doc_dict = {
                        "title": parsed.title,
                        "content": parsed.content,
                        "sections": parsed.sections,
                        "tables": parsed.tables,
                        "doc_type": parsed.doc_type,
                        "source_path": parsed.source_path,
                        "metadata": parsed.metadata,
                    }

                    chunks = self._chunker.chunk_with_tables(doc_dict)
                    for chunk in chunks:
                        spec_info = parsed.metadata.get("spec_info", {})
                        all_chunks.append({
                            "id": chunk.chunk_id,
                            "doc_id": chunk.doc_id,
                            "spec": spec_info.get("spec", ""),
                            "section": chunk.section,
                            "title": chunk.title,
                            "content": chunk.content,
                            "doc_type": parsed.doc_type,
                            "source_file": Path(file_info["path"]).name,
                        })

                    result.details.append({
                        "file": file_info["path"],
                        "chunks": len(chunks),
                        "status": "ok",
                    })
                except Exception as e:
                    logger.error("파싱/청킹 실패: %s - %s", file_info["path"], e)
                    result.errors.append(f"Parse fail: {file_info['path']} - {e}")
                    result.details.append({
                        "file": file_info["path"],
                        "chunks": 0,
                        "status": f"error: {e}",
                    })

            result.chunks_created = len(all_chunks)
            logger.info("청킹 완료: %d 청크", len(all_chunks))

            # 5. 인덱싱 (gRPC 연결 끊김 방지를 위해 재연결)
            if all_chunks:
                logger.info("[5/5] 임베딩 + Milvus 인덱싱 (%d 청크)", len(all_chunks))
                if self._milvus is not None:
                    try:
                        self._milvus.reconnect()
                    except Exception:
                        pass
                index_result = self._indexer.index(all_chunks)
                result.vectors_indexed = index_result.milvus_indexed
                result.errors.extend(index_result.errors)
            else:
                logger.info("[5/5] 인덱싱 스킵 (새 청크 없음)")

            result.status = PipelineStatus.COMPLETED

        except Exception as e:
            logger.exception("파이프라인 실행 실패")
            result.status = PipelineStatus.FAILED
            result.errors.append(f"Pipeline error: {e}")
        finally:
            result.elapsed_seconds = time.time() - t0
            self._cleanup()

        logger.info("=== 파이프라인 완료: %s ===", result.summary())
        return result

    def run_incremental(
        self,
        *,
        include_3gpp: bool = True,
        include_ietf: bool = True,
        include_itu_r: bool = True,
        include_oran: bool = True,
        include_arxiv: bool = True,
        include_news: bool = True,
        include_vendor_blogs: bool = True,
    ) -> PipelineResult:
        """증분 업데이트 파이프라인. 신규/변경 문서만 처리.

        cron 스케줄러에서 호출하는 메서드.
        """
        t0 = time.time()
        result = PipelineResult(status=PipelineStatus.RUNNING)
        logger.info("=== 증분 업데이트 파이프라인 시작 ===")

        try:
            self._embedder.load_model()
            self._milvus.connect()
            self._milvus.create_collection()  # 없으면 생성

            crawled_files: list[dict] = []

            if include_3gpp:
                gpp_results = self._crawler.crawl_3gpp_ftp(incremental=True)
                for r in gpp_results:
                    if r.success and r.file_path:
                        crawled_files.append({
                            "path": r.file_path,
                            "doc_type": "3gpp",
                            "url": r.url,
                        })
                result.documents_crawled += sum(1 for r in gpp_results if r.success)

            if include_ietf:
                rfc_results = asyncio.run(
                    self._crawler.crawl_ietf_rfcs(incremental=True)
                )
                for r in rfc_results:
                    if r.success and r.file_path:
                        crawled_files.append({
                            "path": r.file_path,
                            "doc_type": "ietf_rfc",
                            "url": r.url,
                        })
                result.documents_crawled += sum(1 for r in rfc_results if r.success)

            # ITU-R
            if include_itu_r:
                itu_results = asyncio.run(self._crawler.crawl_itu_r(incremental=True))
                self._collect_crawl_results(itu_results, "itu_r", crawled_files, result)

            # O-RAN
            if include_oran:
                oran_results = asyncio.run(self._crawler.crawl_oran(incremental=True))
                self._collect_crawl_results(oran_results, "oran", crawled_files, result)

            # arXiv
            if include_arxiv:
                arxiv_results = asyncio.run(self._crawler.crawl_arxiv(incremental=True))
                self._collect_crawl_results(arxiv_results, "arxiv", crawled_files, result)

            # 뉴스
            if include_news:
                news_results = asyncio.run(self._crawler.crawl_news(incremental=True))
                self._collect_crawl_results(news_results, "news", crawled_files, result)

            # 벤더 블로그
            if include_vendor_blogs:
                vendor_results = asyncio.run(
                    self._crawler.crawl_vendor_blogs(incremental=True)
                )
                self._collect_crawl_results(vendor_results, "vendor_blog", crawled_files, result)

            if not crawled_files:
                logger.info("신규/변경 문서 없음")
                result.status = PipelineStatus.COMPLETED
                result.elapsed_seconds = time.time() - t0
                return result

            # 파싱 + 청킹
            all_chunks: list[dict] = []
            for file_info in crawled_files:
                try:
                    parsed = self._parser.parse(
                        file_info["path"], doc_type=file_info["doc_type"]
                    )
                    if not parsed.content.strip():
                        continue
                    result.documents_parsed += 1

                    doc_dict = {
                        "title": parsed.title,
                        "content": parsed.content,
                        "sections": parsed.sections,
                        "tables": parsed.tables,
                        "doc_type": parsed.doc_type,
                        "source_path": parsed.source_path,
                        "metadata": parsed.metadata,
                    }
                    chunks = self._chunker.chunk_with_tables(doc_dict)
                    for chunk in chunks:
                        spec_info = parsed.metadata.get("spec_info", {})
                        all_chunks.append({
                            "id": chunk.chunk_id,
                            "doc_id": chunk.doc_id,
                            "spec": spec_info.get("spec", ""),
                            "section": chunk.section,
                            "title": chunk.title,
                            "content": chunk.content,
                            "doc_type": parsed.doc_type,
                            "source_file": Path(file_info["path"]).name,
                        })
                except Exception as e:
                    result.errors.append(f"Parse fail: {file_info['path']} - {e}")

            result.chunks_created = len(all_chunks)

            # upsert 모드로 인덱싱 (크롤링으로 gRPC 연결이 끊길 수 있으므로 재연결)
            if all_chunks:
                if self._milvus is not None:
                    try:
                        self._milvus.reconnect()
                        logger.info("Milvus 재연결 완료 (인덱싱 전)")
                    except Exception as e:
                        logger.warning("Milvus 재연결 실패: %s", e)
                index_result = self._indexer.index(all_chunks, upsert=True)
                result.vectors_indexed = index_result.milvus_indexed
                result.errors.extend(index_result.errors)

            result.status = PipelineStatus.COMPLETED

        except Exception as e:
            logger.exception("증분 업데이트 실패")
            result.status = PipelineStatus.FAILED
            result.errors.append(f"Incremental error: {e}")
        finally:
            result.elapsed_seconds = time.time() - t0
            self._cleanup()

        logger.info("=== 증분 업데이트 완료: %s ===", result.summary())
        return result

    def run_local(self, source_path: str, *, doc_type: str = "auto") -> PipelineResult:
        """로컬 파일/디렉토리에서 파이프라인 실행."""
        t0 = time.time()
        result = PipelineResult(status=PipelineStatus.RUNNING)

        try:
            self._embedder.load_model()
            self._milvus.connect()
            self._milvus.create_collection()

            path = Path(source_path)
            files: list[str] = []
            if path.is_dir():
                files = [
                    str(f) for f in path.rglob("*")
                    if f.is_file() and f.suffix.lower() in {".pdf", ".txt", ".zip", ".md"}
                ]
            elif path.is_file():
                files = [str(path)]

            result.documents_crawled = len(files)
            all_chunks: list[dict] = []

            for file_path in files:
                try:
                    parsed = self._parser.parse(file_path, doc_type=doc_type)
                    if not parsed.content.strip():
                        continue
                    result.documents_parsed += 1

                    doc_dict = {
                        "title": parsed.title,
                        "content": parsed.content,
                        "sections": parsed.sections,
                        "tables": parsed.tables,
                        "doc_type": parsed.doc_type,
                        "source_path": parsed.source_path,
                        "metadata": parsed.metadata,
                    }
                    chunks = self._chunker.chunk_with_tables(doc_dict)
                    for chunk in chunks:
                        spec_info = parsed.metadata.get("spec_info", {})
                        all_chunks.append({
                            "id": chunk.chunk_id,
                            "doc_id": chunk.doc_id,
                            "spec": spec_info.get("spec", ""),
                            "section": chunk.section,
                            "title": chunk.title,
                            "content": chunk.content,
                            "doc_type": parsed.doc_type,
                            "source_file": Path(file_path).name,
                        })
                except Exception as e:
                    result.errors.append(f"Parse fail: {file_path} - {e}")

            result.chunks_created = len(all_chunks)

            if all_chunks:
                if self._milvus is not None:
                    try:
                        self._milvus.reconnect()
                    except Exception:
                        pass
                index_result = self._indexer.index(all_chunks)
                result.vectors_indexed = index_result.milvus_indexed
                result.errors.extend(index_result.errors)

            result.status = PipelineStatus.COMPLETED

        except Exception as e:
            result.status = PipelineStatus.FAILED
            result.errors.append(str(e))
        finally:
            result.elapsed_seconds = time.time() - t0
            self._cleanup()

        return result

    # 레거시 호환
    async def run(self, source_path: str, *, doc_type: str = "auto") -> PipelineResult:
        return self.run_local(source_path, doc_type=doc_type)

    async def run_incremental_async(self, source_path: str) -> PipelineResult:
        return self.run_incremental()

    @staticmethod
    def _collect_crawl_results(
        crawl_results: list,
        doc_type: str,
        crawled_files: list[dict],
        result: PipelineResult,
    ) -> None:
        """크롤링 결과를 수집하여 crawled_files에 추가."""
        for r in crawl_results:
            if r.success and r.file_path:
                crawled_files.append({
                    "path": r.file_path,
                    "doc_type": r.doc_type or doc_type,
                    "url": r.url,
                })
            elif not r.success and r.error:
                result.errors.append(f"{doc_type} crawl fail: {r.url} - {r.error}")
        result.documents_crawled += sum(1 for r in crawl_results if r.success)

    def _cleanup(self) -> None:
        try:
            self._milvus.close()
        except Exception:
            pass
        try:
            asyncio.run(self._crawler.close())
        except Exception:
            pass
