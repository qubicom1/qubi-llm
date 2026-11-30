"""RAG 데이터 파이프라인 통합 테스트.

크롤러, 파서, 청킹, 임베딩, Milvus 저장, 검색까지 전체 흐름을 테스트한다.
GPU가 없는 환경에서도 CPU 폴백으로 동작.
"""

from __future__ import annotations

import sys
import tempfile
from pathlib import Path

import numpy as np
import pytest

# 프로젝트 루트를 sys.path에 추가
PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(PROJECT_ROOT / "src"))

from qubi.core.data.chunker import Chunk, ChunkStrategy, DocumentChunker
from qubi.core.data.crawler import CORE_3GPP_SPECS, CORE_IETF_RFCS, CrawlManifest, DocumentCrawler
from qubi.core.data.parser import DocumentParser, ParsedDocument


# ─── Crawler Tests ───────────────────────────────────────────


class TestCrawlManifest:
    def test_manifest_new_file(self):
        m = CrawlManifest()
        assert m.is_new_or_updated("key1", 100)

    def test_manifest_same_size(self):
        m = CrawlManifest()
        m.mark_downloaded("key1", "/path", 100, "abc")
        assert not m.is_new_or_updated("key1", 100)

    def test_manifest_updated_size(self):
        m = CrawlManifest()
        m.mark_downloaded("key1", "/path", 100, "abc")
        assert m.is_new_or_updated("key1", 200)

    def test_manifest_save_load(self, tmp_path):
        m = CrawlManifest()
        m.mark_downloaded("k1", "/p1", 100, "hash1")
        path = tmp_path / "manifest.json"
        m.save(path)
        m2 = CrawlManifest.load(path)
        assert not m2.is_new_or_updated("k1", 100)


class TestCrawlerConfig:
    def test_core_specs_not_empty(self):
        assert len(CORE_3GPP_SPECS) > 30

    def test_core_rfcs_not_empty(self):
        assert len(CORE_IETF_RFCS) > 20

    def test_crawler_init(self, tmp_path):
        c = DocumentCrawler(output_dir=str(tmp_path / "data"))
        assert Path(c._output_dir).exists()


# ─── Parser Tests ────────────────────────────────────────────


class TestDocumentParser:
    def test_parse_text(self, tmp_path):
        txt_file = tmp_path / "test.txt"
        txt_file.write_text(
            "1 Introduction\nThis is the intro.\n\n2 Methods\nThis is the method.\n"
        )
        parser = DocumentParser()
        result = parser.parse(str(txt_file))
        assert isinstance(result, ParsedDocument)
        assert result.content
        assert len(result.sections) >= 2

    def test_parse_rfc_text(self, tmp_path):
        rfc_file = tmp_path / "rfc9999.txt"
        rfc_file.write_text(
            "RFC 9999\nTest RFC\n\n"
            "1 Introduction\nThis is an IETF RFC document.\n\n"
            "2 Protocol Description\nThe protocol works as follows.\n"
        )
        parser = DocumentParser()
        result = parser.parse(str(rfc_file), doc_type="ietf_rfc")
        assert result.doc_type == "ietf_rfc"
        assert result.metadata.get("rfc_number") == 9999

    def test_parse_3gpp_section_extraction(self, tmp_path):
        txt = tmp_path / "spec.txt"
        txt.write_text(
            "4.1 Cell search\n"
            "Cell search procedure involves PSS and SSS detection.\n\n"
            "4.2 Random Access\n"
            "The RA procedure consists of 4 steps.\n"
        )
        parser = DocumentParser()
        result = parser.parse(str(txt))
        assert len(result.sections) >= 2
        assert result.sections[0]["number"] == "4.1"

    def test_extract_spec_info(self):
        parser = DocumentParser()
        info = parser._extract_spec_info("38211-h70.zip")
        assert info["spec"] == "38.211"
        assert info["release"] == 17


# ─── Chunker Tests ───────────────────────────────────────────


class TestDocumentChunker:
    def _make_doc(self, content: str, sections=None) -> dict:
        return {
            "title": "Test Doc",
            "content": content,
            "sections": sections or [],
            "tables": [],
            "doc_type": "3gpp",
            "source_path": "/test.txt",
            "metadata": {},
        }

    def test_chunk_short_doc(self):
        chunker = DocumentChunker(chunk_size=512)
        doc = self._make_doc("Short document content.")
        chunks = chunker.chunk(doc)
        assert len(chunks) >= 1
        assert chunks[0].content == "Short document content."

    def test_chunk_long_doc(self):
        chunker = DocumentChunker(chunk_size=50, min_chunk_size=10)
        long_text = " ".join(["This is sentence number {}.".format(i) for i in range(100)])
        doc = self._make_doc(long_text)
        chunks = chunker.chunk(doc)
        assert len(chunks) > 1

    def test_chunk_with_sections(self):
        chunker = DocumentChunker(chunk_size=512)
        sections = [
            {"number": "4.1", "title": "Cell Search", "content": "PSS and SSS detection.", "depth": 1},
            {"number": "4.2", "title": "RA Procedure", "content": "4-step RACH procedure.", "depth": 1},
        ]
        doc = self._make_doc("Full content here", sections=sections)
        chunks = chunker.chunk(doc)
        assert len(chunks) >= 2
        assert any("4.1" in c.section for c in chunks)

    def test_chunk_with_tables(self):
        chunker = DocumentChunker(chunk_size=512)
        doc = self._make_doc("Main content.")
        doc["tables"] = [
            {"page": 1, "index": 0, "text": "Col1 | Col2\nVal1 | Val2\nVal3 | Val4\n" * 5}
        ]
        chunks = chunker.chunk_with_tables(doc)
        table_chunks = [c for c in chunks if c.metadata.get("type") == "table"]
        assert len(table_chunks) >= 1

    def test_chunk_ids_unique(self):
        chunker = DocumentChunker(chunk_size=50, min_chunk_size=10)
        long_text = " ".join(["Sentence {} here.".format(i) for i in range(50)])
        doc = self._make_doc(long_text)
        chunks = chunker.chunk(doc)
        ids = [c.chunk_id for c in chunks]
        assert len(ids) == len(set(ids))

    def test_fixed_size_strategy(self):
        chunker = DocumentChunker(
            strategy=ChunkStrategy.FIXED_SIZE, chunk_size=50, min_chunk_size=5
        )
        text = " ".join(["Word"] * 200)
        doc = self._make_doc(text)
        chunks = chunker.chunk(doc)
        assert len(chunks) > 1


# ─── Embedder Tests ──────────────────────────────────────────


class TestEmbedder:
    @pytest.fixture(scope="class")
    def embedder(self):
        """클래스 레벨 임베딩 모델 (한번만 로드)."""
        from qubi.core.rag.embedder import Embedder
        import torch
        device = "cuda" if torch.cuda.is_available() else "cpu"
        emb = Embedder(model_name="BAAI/bge-m3", device=device, batch_size=16)
        emb.load_model()
        return emb

    def test_dimension(self, embedder):
        assert embedder.dimension == 1024

    def test_embed_query(self, embedder):
        vec = embedder.embed_query("5G NR cell search procedure")
        assert vec.shape == (1024,)
        # 정규화 확인
        assert abs(np.linalg.norm(vec) - 1.0) < 0.01

    def test_embed_documents(self, embedder):
        docs = [
            "PSS and SSS detection in 5G NR",
            "Random access procedure 4-step RACH",
            "Network slicing with S-NSSAI",
        ]
        vecs = embedder.embed_documents(docs)
        assert vecs.shape == (3, 1024)

    def test_embed_chunks(self, embedder):
        chunks = [
            {"spec": "TS 38.213", "section": "4.1", "title": "Cell search", "content": "PSS SSS"},
            {"spec": "TS 38.321", "section": "5.1", "title": "RA procedure", "content": "RACH"},
        ]
        vecs = embedder.embed_chunks(chunks)
        assert vecs.shape == (2, 1024)

    def test_similar_docs_higher_score(self, embedder):
        q = embedder.embed_query("5G NR cell search PSS SSS")
        d1 = embedder.embed_query("Cell search uses PSS and SSS signals")
        d2 = embedder.embed_query("Database migration SQL query")
        sim1 = float(np.dot(q, d1))
        sim2 = float(np.dot(q, d2))
        assert sim1 > sim2  # 관련 문서가 더 높은 유사도


# ─── Milvus Tests ────────────────────────────────────────────


class TestMilvusClient:
    @pytest.fixture
    def milvus(self, tmp_path):
        from qubi.core.db.milvus_client import MilvusClient, MilvusConfig
        config = MilvusConfig(
            collection_name="test_collection",
            db_path=str(tmp_path / "test_milvus.db"),
            dimension=1024,
        )
        client = MilvusClient(config=config)
        client.connect()
        client.recreate_collection()
        yield client
        client.close()

    def test_create_collection(self, milvus):
        stats = milvus.get_collection_stats()
        assert stats["exists"]

    def test_insert_and_search(self, milvus):
        # 랜덤 벡터 삽입
        n = 10
        dim = 1024
        vectors = np.random.randn(n, dim).astype(np.float32)
        # 정규화
        norms = np.linalg.norm(vectors, axis=1, keepdims=True)
        vectors = vectors / norms

        metadata = []
        for i in range(n):
            metadata.append({
                "id": f"test_chunk_{i}",
                "doc_id": f"doc_{i}",
                "spec": "TS 38.211",
                "section": f"4.{i}",
                "title": f"Section {i}",
                "content": f"Test content for chunk {i}",
                "doc_type": "3gpp",
                "source_file": "test.pdf",
            })

        ids = milvus.insert(vectors, metadata)
        assert len(ids) == n

        # 검색
        query = vectors[0]
        results = milvus.search(query, top_k=3)
        assert len(results) > 0
        assert results[0]["id"] == "test_chunk_0"  # 자기 자신이 top-1

    def test_upsert(self, milvus):
        vec = np.random.randn(1, 1024).astype(np.float32)
        vec = vec / np.linalg.norm(vec)

        meta = [{
            "id": "upsert_test",
            "doc_id": "doc_u",
            "content": "original content",
        }]
        milvus.insert(vec, meta)

        # 같은 ID로 upsert
        meta[0]["content"] = "updated content"
        milvus.upsert(vec, meta)

        # 검색으로 확인
        results = milvus.search(vec[0], top_k=1, output_fields=["content"])
        assert len(results) > 0

    def test_delete(self, milvus):
        vec = np.random.randn(1, 1024).astype(np.float32)
        vec = vec / np.linalg.norm(vec)
        meta = [{"id": "del_test", "doc_id": "doc_d", "content": "to delete"}]
        milvus.insert(vec, meta)
        milvus.delete(["del_test"])


# ─── End-to-End Pipeline Test ────────────────────────────────


class TestEndToEnd:
    """파서 → 청킹 → 임베딩 → Milvus 저장 → 검색 전체 흐름."""

    def test_full_pipeline_local(self, tmp_path):
        from qubi.core.db.milvus_client import MilvusClient, MilvusConfig
        from qubi.core.rag.embedder import Embedder
        import torch

        # 1. 테스트 문서 생성 (3GPP 스타일)
        doc_dir = tmp_path / "docs"
        doc_dir.mkdir()
        test_doc = doc_dir / "test_spec.txt"
        test_doc.write_text(
            "4.1 Cell search\n"
            "Cell search is the procedure by which a UE acquires time and frequency "
            "synchronization with a cell and detects the physical layer cell identity. "
            "The cell search uses PSS, SSS, and PBCH DMRS. "
            "The PCI is calculated as NID_cell = 3 * NID_1 + NID_2.\n\n"
            "4.2 Random Access procedure\n"
            "The 4-step CBRA procedure: Msg1 PRACH preamble, Msg2 RAR, "
            "Msg3 RRC setup request, Msg4 contention resolution. "
            "NR also introduces 2-step RACH combining Msg1+Msg3 into MsgA.\n\n"
            "5.1 Network Slicing\n"
            "Network slicing uses S-NSSAI with SST and SD. "
            "Standard SST values: 1=eMBB, 2=URLLC, 3=MIoT, 4=V2X.\n"
        )

        # 2. 파싱
        parser = DocumentParser()
        parsed = parser.parse(str(test_doc))
        assert parsed.content
        assert len(parsed.sections) >= 3

        # 3. 청킹
        chunker = DocumentChunker(chunk_size=512, chunk_overlap=64)
        doc_dict = {
            "title": parsed.title,
            "content": parsed.content,
            "sections": parsed.sections,
            "tables": [],
            "doc_type": "3gpp",
            "source_path": str(test_doc),
            "metadata": {},
        }
        chunks = chunker.chunk(doc_dict)
        assert len(chunks) >= 2

        # 4. 임베딩
        device = "cuda" if torch.cuda.is_available() else "cpu"
        embedder = Embedder(model_name="BAAI/bge-m3", device=device, batch_size=16)
        embedder.load_model()

        chunk_dicts = []
        for c in chunks:
            chunk_dicts.append({
                "id": c.chunk_id,
                "doc_id": c.doc_id,
                "spec": "",
                "section": c.section,
                "title": c.title,
                "content": c.content,
                "doc_type": "3gpp",
                "source_file": "test_spec.txt",
            })

        embeddings = embedder.embed_chunks(chunk_dicts)
        assert embeddings.shape[0] == len(chunks)
        assert embeddings.shape[1] == 1024

        # 5. Milvus 저장
        milvus_config = MilvusConfig(
            collection_name="test_e2e",
            db_path=str(tmp_path / "e2e_milvus.db"),
            dimension=1024,
        )
        milvus = MilvusClient(config=milvus_config)
        milvus.connect()
        milvus.recreate_collection()
        milvus.insert(embeddings, chunk_dicts)

        # 6. 검색 테스트
        query_vec = embedder.embed_query("5G NR cell search PSS SSS")
        results = milvus.search(query_vec, top_k=3)

        assert len(results) > 0
        # top 결과에 cell search 관련 내용이 있어야 함
        top_content = results[0].get("content", "").lower()
        assert any(kw in top_content for kw in ["cell search", "pss", "sss", "pci"])

        # 7. 다른 쿼리로도 검색
        query_vec2 = embedder.embed_query("network slicing S-NSSAI SST")
        results2 = milvus.search(query_vec2, top_k=3)
        assert len(results2) > 0
        top2 = results2[0].get("content", "").lower()
        assert any(kw in top2 for kw in ["slicing", "nssai", "sst"])

        milvus.close()
