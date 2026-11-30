"""문서 청킹기 - 3GPP/IETF 문서를 시맨틱 단위 청크로 분할.

섹션 기반, 시맨틱, 고정 크기 등 다양한 청킹 전략을 지원하며,
통신 문서의 특성(표, 수식, 절차 등)을 고려한다.
"""

from __future__ import annotations

import hashlib
import logging
import re
from dataclasses import dataclass, field
from enum import Enum

logger = logging.getLogger(__name__)


class ChunkStrategy(Enum):
    """청킹 전략."""

    FIXED_SIZE = "fixed_size"
    SEMANTIC = "semantic"
    SECTION_BASED = "section_based"
    RECURSIVE = "recursive"


@dataclass
class Chunk:
    """문서 청크."""

    content: str
    chunk_id: str = ""
    doc_id: str = ""
    section: str = ""
    title: str = ""
    start_idx: int = 0
    end_idx: int = 0
    metadata: dict = field(default_factory=dict)
    token_count: int = 0


# 문장 분리 패턴
_SENTENCE_SPLIT_RE = re.compile(r"(?<=[.!?])\s+(?=[A-Z가-힣])")

# 3GPP 표/절차 블록 패턴
_TABLE_BLOCK_RE = re.compile(
    r"(Table\s+\d+(?:\.\d+)*(?:-\d+)?\s*[:\-–].*?)(?=\n\n|\nTable\s|\nFigure\s|\n\d+\.\d+\s)",
    re.DOTALL | re.IGNORECASE,
)


def _estimate_tokens(text: str) -> int:
    """토큰 수 추정 (영문 ~0.75 words/token, 한글 ~1.5 chars/token)."""
    words = len(text.split())
    # 한글 비율 추정
    korean_chars = sum(1 for c in text if "\uac00" <= c <= "\ud7a3")
    english_tokens = int((words - korean_chars * 0.3) / 0.75)
    korean_tokens = int(korean_chars / 1.5)
    return max(english_tokens + korean_tokens, 1)


class DocumentChunker:
    """문서 청킹기."""

    def __init__(
        self,
        strategy: ChunkStrategy = ChunkStrategy.SEMANTIC,
        chunk_size: int = 512,
        chunk_overlap: int = 64,
        min_chunk_size: int = 3,
    ) -> None:
        self._strategy = strategy
        self._chunk_size = chunk_size
        self._chunk_overlap = chunk_overlap
        self._min_chunk_size = min_chunk_size

    def chunk(self, document: dict) -> list[Chunk]:
        """문서를 청크로 분할.

        Args:
            document: ParsedDocument를 dict로 변환한 것.
                      필수 키: content, title, metadata
                      선택 키: sections, tables, doc_type, source_path

        Returns:
            청크 목록.
        """
        doc_type = document.get("doc_type", "")
        if doc_type in ("3gpp", "ietf_rfc") and document.get("sections"):
            return self._chunk_by_sections(document)

        if self._strategy == ChunkStrategy.SECTION_BASED:
            return self._chunk_by_sections(document)
        elif self._strategy == ChunkStrategy.SEMANTIC:
            return self._chunk_semantic(document)
        elif self._strategy == ChunkStrategy.FIXED_SIZE:
            return self._chunk_fixed_size(document)
        else:  # RECURSIVE
            return self._chunk_recursive(document)

    def chunk_with_tables(self, document: dict) -> list[Chunk]:
        """표를 포함한 문서를 청킹. 표는 하나의 청크로 유지."""
        chunks = self.chunk(document)

        # 테이블 청크 추가
        tables = document.get("tables", [])
        doc_id = self._make_doc_id(document)

        for i, table in enumerate(tables):
            table_text = table.get("text", "")
            if not table_text or _estimate_tokens(table_text) < self._min_chunk_size:
                continue
            chunks.append(Chunk(
                content=table_text,
                chunk_id=f"{doc_id}_table{i}",
                doc_id=doc_id,
                section=f"Table {table.get('page', '')}",
                title=f"Table (page {table.get('page', 'N/A')})",
                token_count=_estimate_tokens(table_text),
                metadata={
                    "type": "table",
                    "page": table.get("page"),
                    **document.get("metadata", {}),
                },
            ))

        return chunks

    def _chunk_by_sections(self, document: dict) -> list[Chunk]:
        """섹션 기반 청킹: 3GPP/RFC 섹션 구조를 유지."""
        chunks: list[Chunk] = []
        doc_id = self._make_doc_id(document)
        sections = document.get("sections", [])

        if not sections:
            return self._chunk_semantic(document)

        for i, section in enumerate(sections):
            section_content = section.get("content", "").strip()
            section_num = section.get("number", str(i))
            section_title = section.get("title", "")

            if not section_content:
                continue

            tokens = _estimate_tokens(section_content)

            if tokens <= self._chunk_size:
                # 섹션이 충분히 작으면 하나의 청크
                if tokens >= self._min_chunk_size:
                    chunks.append(self._make_chunk(
                        content=section_content,
                        doc_id=doc_id,
                        chunk_idx=len(chunks),
                        section=section_num,
                        title=section_title,
                        metadata=document.get("metadata", {}),
                    ))
            else:
                # 섹션이 크면 문단/문장 단위로 서브 청킹
                sub_chunks = self._split_large_section(
                    section_content, doc_id, len(chunks),
                    section_num, section_title,
                    document.get("metadata", {}),
                )
                chunks.extend(sub_chunks)

        # 섹션 밖의 내용이 있을 수 있으므로 체크
        if not chunks:
            return self._chunk_semantic(document)

        return chunks

    def _chunk_semantic(self, document: dict) -> list[Chunk]:
        """시맨틱 청킹: 문장 경계 존중, 의미 단위 유지."""
        content = document.get("content", "")
        if not content.strip():
            return []

        doc_id = self._make_doc_id(document)
        chunks: list[Chunk] = []

        # 문단 분리
        paragraphs = re.split(r"\n\s*\n", content)

        current_parts: list[str] = []
        current_tokens = 0

        for para in paragraphs:
            para = para.strip()
            if not para:
                continue

            para_tokens = _estimate_tokens(para)

            # 현재 누적 + 새 문단이 한도 초과 시 flush
            if current_tokens + para_tokens > self._chunk_size and current_parts:
                chunk_text = "\n\n".join(current_parts)
                if _estimate_tokens(chunk_text) >= self._min_chunk_size:
                    chunks.append(self._make_chunk(
                        content=chunk_text,
                        doc_id=doc_id,
                        chunk_idx=len(chunks),
                        section="",
                        title=document.get("title", ""),
                        metadata=document.get("metadata", {}),
                    ))

                # 오버랩: 마지막 문단을 다음 청크에도 포함
                if self._chunk_overlap > 0 and current_parts:
                    overlap_text = current_parts[-1]
                    current_parts = [overlap_text]
                    current_tokens = _estimate_tokens(overlap_text)
                else:
                    current_parts = []
                    current_tokens = 0

            # 문단 자체가 너무 크면 문장 분리
            if para_tokens > self._chunk_size:
                sentences = _SENTENCE_SPLIT_RE.split(para)
                for sent in sentences:
                    sent_tokens = _estimate_tokens(sent)
                    if current_tokens + sent_tokens > self._chunk_size and current_parts:
                        chunk_text = "\n\n".join(current_parts)
                        if _estimate_tokens(chunk_text) >= self._min_chunk_size:
                            chunks.append(self._make_chunk(
                                content=chunk_text,
                                doc_id=doc_id,
                                chunk_idx=len(chunks),
                                section="",
                                title=document.get("title", ""),
                                metadata=document.get("metadata", {}),
                            ))
                        current_parts = []
                        current_tokens = 0
                    current_parts.append(sent)
                    current_tokens += sent_tokens
            else:
                current_parts.append(para)
                current_tokens += para_tokens

        # 남은 부분
        if current_parts:
            chunk_text = "\n\n".join(current_parts)
            if _estimate_tokens(chunk_text) >= self._min_chunk_size:
                chunks.append(self._make_chunk(
                    content=chunk_text,
                    doc_id=doc_id,
                    chunk_idx=len(chunks),
                    section="",
                    title=document.get("title", ""),
                    metadata=document.get("metadata", {}),
                ))

        return chunks

    def _chunk_fixed_size(self, document: dict) -> list[Chunk]:
        """고정 크기 청킹 (단어 기반)."""
        content = document.get("content", "")
        if not content.strip():
            return []

        doc_id = self._make_doc_id(document)
        words = content.split()
        chunks: list[Chunk] = []

        # chunk_size를 단어 수로 변환 (대략 0.75 words/token)
        words_per_chunk = int(self._chunk_size * 0.75)
        overlap_words = int(self._chunk_overlap * 0.75)

        i = 0
        while i < len(words):
            end = min(i + words_per_chunk, len(words))
            chunk_text = " ".join(words[i:end])

            chunks.append(self._make_chunk(
                content=chunk_text,
                doc_id=doc_id,
                chunk_idx=len(chunks),
                section="",
                title=document.get("title", ""),
                metadata=document.get("metadata", {}),
                start_idx=i,
                end_idx=end,
            ))

            i = end - overlap_words if overlap_words > 0 else end

        return chunks

    def _chunk_recursive(self, document: dict) -> list[Chunk]:
        """재귀 청킹: 큰 단위 → 작은 단위 순서로 분할."""
        # 섹션이 있으면 섹션 기반, 없으면 시맨틱
        if document.get("sections"):
            return self._chunk_by_sections(document)
        return self._chunk_semantic(document)

    def _split_large_section(
        self,
        content: str,
        doc_id: str,
        chunk_offset: int,
        section: str,
        title: str,
        metadata: dict,
    ) -> list[Chunk]:
        """큰 섹션을 문장 경계에서 분할."""
        chunks: list[Chunk] = []
        sentences = _SENTENCE_SPLIT_RE.split(content)

        current: list[str] = []
        current_tokens = 0

        for sent in sentences:
            sent = sent.strip()
            if not sent:
                continue
            sent_tokens = _estimate_tokens(sent)

            if current_tokens + sent_tokens > self._chunk_size and current:
                chunk_text = " ".join(current)
                chunks.append(self._make_chunk(
                    content=chunk_text,
                    doc_id=doc_id,
                    chunk_idx=chunk_offset + len(chunks),
                    section=section,
                    title=title,
                    metadata=metadata,
                ))
                # 오버랩
                if self._chunk_overlap > 0 and current:
                    overlap = current[-1:]
                    current = overlap
                    current_tokens = _estimate_tokens(" ".join(overlap))
                else:
                    current = []
                    current_tokens = 0

            current.append(sent)
            current_tokens += sent_tokens

        if current:
            chunk_text = " ".join(current)
            if _estimate_tokens(chunk_text) >= self._min_chunk_size:
                chunks.append(self._make_chunk(
                    content=chunk_text,
                    doc_id=doc_id,
                    chunk_idx=chunk_offset + len(chunks),
                    section=section,
                    title=title,
                    metadata=metadata,
                ))

        return chunks

    def _make_chunk(
        self,
        content: str,
        doc_id: str,
        chunk_idx: int,
        section: str,
        title: str,
        metadata: dict,
        start_idx: int = 0,
        end_idx: int = 0,
    ) -> Chunk:
        chunk_id = f"{doc_id}_chunk{chunk_idx}"
        return Chunk(
            content=content,
            chunk_id=chunk_id,
            doc_id=doc_id,
            section=section,
            title=title,
            start_idx=start_idx,
            end_idx=end_idx,
            token_count=_estimate_tokens(content),
            metadata=metadata,
        )

    @staticmethod
    def _make_doc_id(document: dict) -> str:
        """문서 고유 ID 생성."""
        source = document.get("source_path", "") or document.get("title", "unknown")
        return hashlib.md5(source.encode()).hexdigest()[:12]
