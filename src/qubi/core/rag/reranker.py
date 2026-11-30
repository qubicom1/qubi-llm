"""Cross-Encoder 기반 재순위기.

검색된 문서를 질의와의 관련성 기준으로 재순위화하여
LLM 컨텍스트에 포함할 최종 문서를 선별한다.
구현: sentence-transformers CrossEncoder (BAAI/bge-reranker-v2-m3, 다국어).
"""

import logging
from dataclasses import dataclass

logger = logging.getLogger("qubi.reranker")


@dataclass
class RerankResult:
    """재순위 결과."""

    doc_id: str
    content: str
    original_score: float
    rerank_score: float
    metadata: dict


class CrossEncoderReranker:
    """Cross-Encoder 모델을 사용한 문서 재순위기."""

    def __init__(
        self,
        model_name: str = "BAAI/bge-reranker-v2-m3",
        device: str = "cuda",
        max_length: int = 512,
    ) -> None:
        """재순위기 초기화.

        Args:
            model_name: Cross-Encoder 모델 이름.
            device: 추론 디바이스 ('cuda' 또는 'cpu').
            max_length: 입력 최대 토큰 길이.
        """
        self._model_name = model_name
        self._device = device
        self._max_length = max_length
        self._model = None

    def load_model(self) -> None:
        """Cross-Encoder 모델을 로드 (idempotent)."""
        if self._model is not None:
            return
        from sentence_transformers import CrossEncoder

        self._model = CrossEncoder(
            self._model_name, max_length=self._max_length, device=self._device
        )
        logger.info("리랭커 로드 완료: %s (%s)", self._model_name, self._device)

    def is_ready(self) -> bool:
        return self._model is not None

    def score(self, query: str, contents: list[str]) -> list[float]:
        """질의-문서 쌍 관련성 점수 리스트 반환 (입력 순서 보존)."""
        if self._model is None:
            self.load_model()
        if not contents:
            return []
        pairs = [[query, (c or "")[:2000]] for c in contents]
        return [float(s) for s in self._model.predict(pairs)]

    def rerank(
        self,
        query: str,
        documents: list[dict],
        *,
        top_k: int = 5,
    ) -> list[RerankResult]:
        """문서를 질의 관련성 기준으로 재순위.

        Args:
            query: 사용자 질의.
            documents: 재순위할 문서 목록 (각 dict 는 'content','doc_id','fused_score' 보유 가정).
            top_k: 상위 K개 문서만 반환 (0/None 이면 전체).

        Returns:
            rerank_score 내림차순 RerankResult 목록.
        """
        scores = self.score(query, [d.get("content", "") for d in documents])
        out = [
            RerankResult(
                doc_id=d.get("doc_id", ""),
                content=d.get("content", ""),
                original_score=float(d.get("fused_score", 0.0) or 0.0),
                rerank_score=float(s),
                metadata=d,
            )
            for d, s in zip(documents, scores)
        ]
        out.sort(key=lambda r: r.rerank_score, reverse=True)
        return out[:top_k] if top_k else out
