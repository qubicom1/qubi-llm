"""Milvus 벡터 DB 클라이언트.

Milvus Lite(로컬 파일) 또는 Milvus Server(분산) 모드를 지원한다.
벡터 컬렉션 관리, 벡터 삽입/검색/삭제/증분 업데이트를 담당한다.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

logger = logging.getLogger(__name__)


@dataclass
class MilvusConfig:
    """Milvus 연결 설정."""

    host: str = "localhost"
    port: int = 19530
    collection_name: str = "qubi_3gpp_docs"
    dimension: int = 1024  # BGE-M3
    metric_type: str = "COSINE"  # Cosine similarity
    # Milvus Lite 모드 (로컬 파일)
    db_path: str = ""
    # 컬렉션 필드 설정
    max_content_length: int = 8192
    max_id_length: int = 256


class MilvusClient:
    """Milvus 벡터 DB 클라이언트."""

    def __init__(self, config: MilvusConfig | None = None) -> None:
        self._config = config or MilvusConfig()
        self._client = None

    def connect(self) -> None:
        """Milvus 서버에 연결."""
        from pymilvus import MilvusClient as PyMilvusClient

        if self._config.db_path:
            # Milvus Lite 모드
            Path(self._config.db_path).parent.mkdir(parents=True, exist_ok=True)
            self._client = PyMilvusClient(self._config.db_path)
            logger.info("Milvus Lite 연결: %s", self._config.db_path)
        else:
            # Milvus Server 모드
            uri = f"http://{self._config.host}:{self._config.port}"
            self._client = PyMilvusClient(uri=uri)
            logger.info("Milvus Server 연결: %s", uri)

    def _ensure_connected(self):
        if self._client is None:
            self.connect()
        return self._client

    def reconnect(self) -> None:
        """기존 연결을 닫고 재연결 (gRPC timeout 방지)."""
        try:
            if self._client is not None:
                self._client.close()
        except Exception:
            pass
        self._client = None
        self.connect()

    def create_collection(self, name: str | None = None, dimension: int | None = None) -> None:
        """벡터 컬렉션 생성."""
        from pymilvus import CollectionSchema, DataType, FieldSchema
        from pymilvus.milvus_client.index import IndexParams

        client = self._ensure_connected()
        coll_name = name or self._config.collection_name
        dim = dimension or self._config.dimension

        if client.has_collection(coll_name):
            logger.info("컬렉션 이미 존재: %s", coll_name)
            return

        schema = CollectionSchema(
            fields=[
                FieldSchema("id", DataType.VARCHAR, is_primary=True,
                            max_length=self._config.max_id_length),
                FieldSchema("doc_id", DataType.VARCHAR, max_length=self._config.max_id_length),
                FieldSchema("spec", DataType.VARCHAR, max_length=64),
                FieldSchema("section", DataType.VARCHAR, max_length=64),
                FieldSchema("title", DataType.VARCHAR, max_length=512),
                FieldSchema("content", DataType.VARCHAR, max_length=self._config.max_content_length),
                FieldSchema("doc_type", DataType.VARCHAR, max_length=64),
                FieldSchema("source_file", DataType.VARCHAR, max_length=512),
                FieldSchema("dense_vector", DataType.FLOAT_VECTOR, dim=dim),
            ],
            enable_dynamic_field=True,
        )

        client.create_collection(collection_name=coll_name, schema=schema)

        # 인덱스 생성
        index_params = IndexParams()
        index_params.add_index(
            field_name="dense_vector",
            index_type="FLAT",
            metric_type=self._config.metric_type,
        )
        client.create_index(collection_name=coll_name, index_params=index_params)

        logger.info("컬렉션 생성 완료: %s (dim=%d)", coll_name, dim)

    def recreate_collection(self, name: str | None = None, dimension: int | None = None) -> None:
        """컬렉션 삭제 후 재생성."""
        client = self._ensure_connected()
        coll_name = name or self._config.collection_name
        if client.has_collection(coll_name):
            client.drop_collection(coll_name)
            logger.info("컬렉션 삭제: %s", coll_name)
        self.create_collection(name, dimension)

    def insert(self, vectors: np.ndarray, metadata: list[dict]) -> list[str]:
        """벡터와 메타데이터를 삽입.

        Args:
            vectors: 삽입할 벡터 배열 (N x dim).
            metadata: 각 벡터의 메타데이터 딕셔너리 목록.
                      필수 키: id, doc_id, content
                      선택 키: spec, section, title, doc_type, source_file

        Returns:
            삽입된 문서 ID 목록.
        """
        client = self._ensure_connected()
        coll_name = self._config.collection_name

        data = []
        ids = []
        for i, meta in enumerate(metadata):
            record = {
                "id": meta["id"],
                "doc_id": meta.get("doc_id", ""),
                "spec": meta.get("spec", ""),
                "section": meta.get("section", ""),
                "title": meta.get("title", "")[:512],
                "content": meta.get("content", "")[:self._config.max_content_length],
                "doc_type": meta.get("doc_type", ""),
                "source_file": meta.get("source_file", "")[:512],
                "dense_vector": vectors[i].tolist(),
            }
            data.append(record)
            ids.append(meta["id"])

        # 배치 삽입
        batch_size = 1000
        for start in range(0, len(data), batch_size):
            batch = data[start : start + batch_size]
            client.insert(collection_name=coll_name, data=batch)

        logger.info("Milvus 삽입 완료: %d 벡터", len(data))
        return ids

    def upsert(self, vectors: np.ndarray, metadata: list[dict]) -> list[str]:
        """벡터와 메타데이터를 upsert (있으면 업데이트, 없으면 삽입).

        증분 업데이트에 사용.
        """
        client = self._ensure_connected()
        coll_name = self._config.collection_name

        data = []
        ids = []
        for i, meta in enumerate(metadata):
            record = {
                "id": meta["id"],
                "doc_id": meta.get("doc_id", ""),
                "spec": meta.get("spec", ""),
                "section": meta.get("section", ""),
                "title": meta.get("title", "")[:512],
                "content": meta.get("content", "")[:self._config.max_content_length],
                "doc_type": meta.get("doc_type", ""),
                "source_file": meta.get("source_file", "")[:512],
                "dense_vector": vectors[i].tolist(),
            }
            data.append(record)
            ids.append(meta["id"])

        batch_size = 1000
        for start in range(0, len(data), batch_size):
            batch = data[start : start + batch_size]
            client.upsert(collection_name=coll_name, data=batch)

        logger.info("Milvus upsert 완료: %d 벡터", len(data))
        return ids

    def search(
        self,
        query_vector: np.ndarray,
        top_k: int = 10,
        output_fields: list[str] | None = None,
    ) -> list[dict]:
        """벡터 유사도 검색.

        Args:
            query_vector: 쿼리 벡터 (dim,).
            top_k: 반환할 최대 결과 수.
            output_fields: 반환할 필드 목록.

        Returns:
            검색 결과 (id, score, metadata).
        """
        client = self._ensure_connected()
        if output_fields is None:
            output_fields = ["doc_id", "spec", "section", "title", "content", "doc_type"]

        results = client.search(
            collection_name=self._config.collection_name,
            data=[query_vector.tolist()],
            anns_field="dense_vector",
            limit=top_k,
            output_fields=output_fields,
            search_params={"metric_type": self._config.metric_type},
        )

        formatted = []
        if results and len(results) > 0:
            for hit in results[0]:
                entry = {
                    "id": hit["id"],
                    "score": hit["distance"],
                }
                entry.update(hit.get("entity", {}))
                formatted.append(entry)

        return formatted

    def delete(self, ids: list[str]) -> None:
        """ID로 벡터를 삭제."""
        client = self._ensure_connected()
        if ids:
            client.delete(
                collection_name=self._config.collection_name,
                ids=ids,
            )
            logger.info("Milvus 삭제: %d 벡터", len(ids))

    def get_collection_stats(self) -> dict:
        """컬렉션 통계 조회."""
        client = self._ensure_connected()
        coll_name = self._config.collection_name
        if not client.has_collection(coll_name):
            return {"exists": False, "count": 0}

        stats = client.get_collection_stats(coll_name)
        return {
            "exists": True,
            "name": coll_name,
            "row_count": stats.get("row_count", 0),
        }

    def close(self) -> None:
        """연결 종료."""
        if self._client is not None:
            try:
                self._client.close()
            except Exception:
                pass
            self._client = None
            logger.info("Milvus 연결 종료")
