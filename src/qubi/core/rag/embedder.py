"""BGE-M3 임베딩 생성기 - 텍스트를 밀집 벡터로 변환.

BAAI/bge-m3 모델을 사용하여 1024차원 벡터를 생성한다.
Dense + Sparse(BM25) 하이브리드 검색을 위한 임베딩을 지원한다.
"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING

import numpy as np

if TYPE_CHECKING:
    from sentence_transformers import SentenceTransformer

logger = logging.getLogger(__name__)


class Embedder:
    """BGE-M3 텍스트 임베딩 생성기."""

    def __init__(
        self,
        model_name: str = "BAAI/bge-m3",
        device: str = "cuda",
        batch_size: int = 64,
        use_fp16: bool = True,
    ) -> None:
        """임베딩 모델 초기화.

        Args:
            model_name: 임베딩 모델 이름 (기본: BGE-M3).
            device: 추론 디바이스.
            batch_size: 배치 처리 크기.
            use_fp16: FP16 사용 여부 (GPU 메모리 절약).
        """
        self._model_name = model_name
        self._device = device
        self._batch_size = batch_size
        self._use_fp16 = use_fp16
        self._model: SentenceTransformer | None = None
        self._dimension: int = 1024  # BGE-M3 기본

    def load_model(self) -> None:
        """임베딩 모델을 로드. CUDA OOM 시 CPU로 자동 폴백."""
        if self._model is not None:
            return

        from sentence_transformers import SentenceTransformer

        logger.info("임베딩 모델 로드 시작: %s (device=%s)", self._model_name, self._device)
        try:
            self._model = SentenceTransformer(self._model_name, device=self._device)
            if self._use_fp16 and self._device.startswith("cuda"):
                self._model.half()
                logger.info("FP16 모드 활성화")
        except Exception as e:
            # CUDA OOM 또는 device 로드 실패 → CPU 폴백 (vLLM 공유 GPU 환경 대비)
            err_text = str(e)
            if self._device.startswith("cuda") and (
                "out of memory" in err_text.lower() or "cuda" in err_text.lower()
            ):
                logger.warning("CUDA 로드 실패 (%.80s)... CPU로 폴백", err_text)
                self._model = None
                try:
                    import torch
                    torch.cuda.empty_cache()
                except Exception:
                    pass
                self._device = "cpu"
                self._use_fp16 = False
                self._model = SentenceTransformer(self._model_name, device="cpu")
            else:
                raise

        # 차원 확인
        test_emb = self._model.encode(["test"], normalize_embeddings=True)
        self._dimension = len(test_emb[0])
        logger.info("임베딩 모델 로드 완료: dim=%d (device=%s)", self._dimension, self._device)

    def _ensure_loaded(self) -> SentenceTransformer:
        if self._model is None:
            self.load_model()
        assert self._model is not None
        return self._model

    def embed_query(self, query: str) -> np.ndarray:
        """단일 쿼리를 벡터로 변환.

        Args:
            query: 임베딩할 쿼리 텍스트.

        Returns:
            정규화된 임베딩 벡터 (dim,).
        """
        model = self._ensure_loaded()
        embedding = model.encode(
            [query],
            normalize_embeddings=True,
            batch_size=1,
        )
        return embedding[0]

    def embed_documents(self, documents: list[str]) -> np.ndarray:
        """문서 목록을 벡터로 변환.

        Args:
            documents: 임베딩할 문서 텍스트 목록.

        Returns:
            정규화된 임베딩 벡터 행렬 (N x dim).
        """
        if not documents:
            return np.empty((0, self._dimension), dtype=np.float32)

        # 최종 방어: 모든 입력이 non-empty str인지 확인 + 제어문자 제거
        MAX_LEN = 8192  # BGE-M3 max context
        safe_documents: list[str] = []
        for d in documents:
            if d is None:
                s = "(empty)"
            elif isinstance(d, str):
                s = d
            else:
                try:
                    s = str(d)
                except Exception:
                    s = "(empty)"
            # NUL 및 불법 서로게이트/제어문자 제거 (BGE-M3 Rust tokenizer가 거부함)
            # 탭/개행은 유지, 그 외 U+0000~U+001F와 U+FFFE/FFFF 제거
            s = s.replace("\x00", "")
            s = "".join(
                ch for ch in s
                if ch in ("\t", "\n", "\r") or ord(ch) >= 0x20
            )
            # 인코딩 가능성 확인 (surrogate 등)
            try:
                s.encode("utf-8", errors="strict")
            except UnicodeEncodeError:
                s = s.encode("utf-8", errors="replace").decode("utf-8")
            if not s or not s.strip():
                s = "(empty)"
            # 너무 긴 텍스트는 잘라냄 (tokenizer overflow 방지)
            if len(s) > MAX_LEN * 4:
                s = s[:MAX_LEN * 4]
            safe_documents.append(s)

        model = self._ensure_loaded()

        # 첫 시도 — 전체 배치
        try:
            embeddings = model.encode(
                safe_documents,
                normalize_embeddings=True,
                batch_size=self._batch_size,
                show_progress_bar=len(safe_documents) > 100,
            )
            return np.asarray(embeddings, dtype=np.float32)
        except Exception as e:
            logger.warning("Batch embedding failed (%s); falling back to per-batch recovery", e)

        # 실패 시: 배치 단위로 나눠 진행, 실패 배치는 1개씩 쪼개서 재시도, 끝까지 실패하면 0 벡터
        all_embeddings: list[np.ndarray] = []
        failed_count = 0
        bs = self._batch_size
        for i in range(0, len(safe_documents), bs):
            batch = safe_documents[i:i + bs]
            try:
                embs = model.encode(batch, normalize_embeddings=True, batch_size=bs)
                all_embeddings.append(np.asarray(embs, dtype=np.float32))
            except Exception:
                # 항목별 재시도
                for j, item in enumerate(batch):
                    try:
                        embs_single = model.encode([item], normalize_embeddings=True)
                        all_embeddings.append(np.asarray(embs_single, dtype=np.float32))
                    except Exception as ie:
                        failed_count += 1
                        logger.warning("Skipping bad chunk at index %d: %s (preview=%r)",
                                       i + j, ie, item[:80])
                        # 0 벡터 (정규화된 dim짜리)
                        all_embeddings.append(np.zeros((1, self._dimension), dtype=np.float32))

        if failed_count:
            logger.warning("Per-chunk recovery: %d chunks replaced with zero vectors", failed_count)
        return np.vstack(all_embeddings)

    def embed_chunks(self, chunks: list[dict]) -> np.ndarray:
        """청크 목록에서 임베딩용 텍스트를 생성하고 벡터화.

        청크의 메타데이터(spec, section, title)를 포함하여 검색 품질을 높인다.

        Args:
            chunks: 청크 딕셔너리 목록 (content, spec, section, title 키 사용).

        Returns:
            임베딩 벡터 행렬 (N x dim).
        """
        texts = []
        for chunk in chunks:
            # 메타데이터 접두어로 검색 품질 향상
            # None-safety: 일부 파서가 None을 반환할 수 있으므로 str 캐스팅
            prefix_parts = []
            spec = chunk.get("spec") or ""
            section = chunk.get("section") or ""
            title = chunk.get("title") or ""
            if spec:
                prefix_parts.append(f"[{str(spec)}]")
            if section:
                prefix_parts.append(f"Section {str(section)}")
            if title:
                prefix_parts.append(str(title))

            prefix = " ".join(prefix_parts)
            content = str(chunk.get("content") or "")
            text = f"{prefix}: {content}" if prefix else content
            if not text.strip():
                text = "(empty)"  # 빈 청크는 임베딩 실패를 막기 위해 플레이스홀더
            texts.append(text)

        return self.embed_documents(texts)

    @property
    def dimension(self) -> int:
        """임베딩 벡터 차원."""
        return self._dimension

    @property
    def model_name(self) -> str:
        return self._model_name

    @property
    def is_loaded(self) -> bool:
        return self._model is not None
