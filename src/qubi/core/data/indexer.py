"""인덱서 - 청크를 벡터 DB에 인덱싱.

임베딩 생성 후 Milvus에 벡터 인덱싱한다.
증분 업데이트(upsert) 지원.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field

import numpy as np

from qubi.core.db.milvus_client import MilvusClient
from qubi.core.rag.embedder import Embedder

logger = logging.getLogger(__name__)


@dataclass
class IndexResult:
    """인덱싱 결과."""

    total_chunks: int
    milvus_indexed: int
    neo4j_indexed: int = 0
    elastic_indexed: int = 0
    errors: list[str] = field(default_factory=list)


class MultiStoreIndexer:
    """멀티 저장소 인덱서."""

    def __init__(
        self,
        milvus_client: MilvusClient | None = None,
        neo4j_client=None,
        elastic_client=None,
        embedder: Embedder | None = None,
    ) -> None:
        self._milvus = milvus_client
        self._neo4j = neo4j_client
        self._elastic = elastic_client
        self._embedder = embedder

    def index(self, chunks: list[dict], *, upsert: bool = False) -> IndexResult:
        """청크를 Milvus에 인덱싱 (동기).

        Args:
            chunks: 인덱싱할 청크 목록. 각 딕셔너리는 다음 키를 포함:
                    id, doc_id, content, spec, section, title, doc_type, source_file
            upsert: True면 기존 데이터 업데이트 (증분 업데이트용).

        Returns:
            인덱싱 결과.
        """
        if not chunks:
            return IndexResult(total_chunks=0, milvus_indexed=0)

        errors: list[str] = []
        milvus_count = 0

        # 임베딩 생성
        if self._embedder is None:
            errors.append("임베딩 모델이 설정되지 않음")
            return IndexResult(total_chunks=len(chunks), milvus_indexed=0, errors=errors)

        try:
            embeddings = self._embedder.embed_chunks(chunks)
            logger.info("임베딩 생성 완료: %d 청크, shape=%s", len(chunks), embeddings.shape)
        except Exception as e:
            errors.append(f"임베딩 생성 실패: {e}")
            return IndexResult(total_chunks=len(chunks), milvus_indexed=0, errors=errors)

        # Milvus 인덱싱 (임베딩 오래 걸릴 수 있으므로 연결 재확인)
        if self._milvus is not None:
            try:
                # 임베딩 시간이 길면 gRPC 연결이 끊길 수 있으므로 재연결
                self._milvus.reconnect()
                milvus_count = self._index_to_milvus(embeddings, chunks, upsert=upsert)
            except Exception as e:
                errors.append(f"Milvus 인덱싱 실패: {e}")
                logger.error("Milvus 인덱싱 실패: %s", e)

        return IndexResult(
            total_chunks=len(chunks),
            milvus_indexed=milvus_count,
            errors=errors,
        )

    def _index_to_milvus(
        self, embeddings: np.ndarray, chunks: list[dict], *, upsert: bool = False
    ) -> int:
        """Milvus에 벡터 인덱싱."""
        assert self._milvus is not None

        def _clean(value) -> str:
            """Milvus VARCHAR 필드용 안전한 UTF-8 문자열로 변환."""
            if value is None:
                return ""
            s = value if isinstance(value, str) else str(value)
            # NUL / 제어문자 / 서로게이트 제거
            s = s.replace("\x00", "")
            s = "".join(
                ch for ch in s
                if ch in ("\t", "\n", "\r") or 0x20 <= ord(ch) < 0xD800 or 0xE000 <= ord(ch)
            )
            # 최종 안전장치: utf-8 round-trip
            try:
                s.encode("utf-8", errors="strict")
            except UnicodeEncodeError:
                s = s.encode("utf-8", errors="replace").decode("utf-8")
            return s

        metadata = []
        for chunk in chunks:
            metadata.append({
                "id": _clean(chunk.get("id", "")),
                "doc_id": _clean(chunk.get("doc_id", "")),
                "spec": _clean(chunk.get("spec", "")),
                "section": _clean(chunk.get("section", "")),
                "title": _clean(chunk.get("title", "")),
                "content": _clean(chunk.get("content", "")),
                "doc_type": _clean(chunk.get("doc_type", "")),
                "source_file": _clean(chunk.get("source_file", "")),
            })

        if upsert:
            ids = self._milvus.upsert(embeddings, metadata)
        else:
            ids = self._milvus.insert(embeddings, metadata)

        return len(ids)

    async def index_to_neo4j(self, chunks: list[dict]) -> int:
        """Neo4j에 관계 그래프 인덱싱 (미래 확장용)."""
        return 0

    async def index_to_elasticsearch(self, chunks: list[dict]) -> int:
        """Elasticsearch에 전문 검색 인덱싱 (미래 확장용)."""
        return 0
