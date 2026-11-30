"""문서 파서 - PDF, 텍스트, 3GPP ZIP 문서를 구조화된 텍스트로 변환.

pymupdf(fitz)를 사용하여 PDF에서 텍스트, 테이블, 메타데이터를 추출하고,
3GPP 규격 문서의 섹션 구조를 인식한다.
"""

from __future__ import annotations

import logging
import re
import zipfile
from dataclasses import dataclass, field
from pathlib import Path

logger = logging.getLogger(__name__)


@dataclass
class ParsedDocument:
    """파싱된 문서."""

    title: str
    content: str
    sections: list[dict] = field(default_factory=list)
    tables: list[dict] = field(default_factory=list)
    figures: list[dict] = field(default_factory=list)
    metadata: dict = field(default_factory=dict)
    doc_type: str = ""
    source_path: str = ""


# 3GPP 섹션 헤딩 패턴
_3GPP_SECTION_RE = re.compile(
    r"^(\d+(?:\.\d+)*)\s+(.+)$", re.MULTILINE
)

# 테이블 감지 패턴
_TABLE_HEADER_RE = re.compile(
    r"^Table\s+(\d+(?:\.\d+)*(?:-\d+)?)\s*[:\-–]\s*(.+)$", re.MULTILINE | re.IGNORECASE
)

# Figure 감지 패턴
_FIGURE_RE = re.compile(
    r"^Figure\s+(\d+(?:\.\d+)*(?:-\d+)?)\s*[:\-–]\s*(.+)$", re.MULTILINE | re.IGNORECASE
)


class DocumentParser:
    """멀티포맷 문서 파서."""

    def parse(self, file_path: str, *, doc_type: str = "auto") -> ParsedDocument:
        """파일을 파싱하여 구조화된 문서로 변환."""
        path = Path(file_path)
        if not path.exists():
            raise FileNotFoundError(f"파일 없음: {file_path}")

        if doc_type == "auto":
            doc_type = self._detect_type(path)

        if doc_type == "3gpp":
            return self.parse_3gpp(file_path)
        elif doc_type == "pdf":
            return self.parse_pdf(file_path)
        elif doc_type == "ietf_rfc":
            return self.parse_rfc_text(file_path)
        elif doc_type in ("txt", "text"):
            return self.parse_text(file_path)
        else:
            # 확장자 기반 폴백
            suffix = path.suffix.lower()
            if suffix == ".pdf":
                return self.parse_pdf(file_path)
            elif suffix == ".zip":
                return self.parse_3gpp(file_path)
            elif suffix == ".txt":
                return self.parse_text(file_path)
            else:
                return self.parse_text(file_path)

    def _detect_type(self, path: Path) -> str:
        suffix = path.suffix.lower()
        name_lower = str(path).lower()
        if "3gpp" in name_lower or suffix == ".zip":
            return "3gpp"
        if "rfc" in name_lower and suffix == ".txt":
            return "ietf_rfc"
        if "itu-r" in name_lower or "itu_r" in name_lower:
            return "pdf"
        if "oran" in name_lower or "o-ran" in name_lower:
            return "pdf"
        if "arxiv" in name_lower:
            return "pdf"
        if suffix == ".pdf":
            return "pdf"
        if suffix == ".txt":
            # 뉴스/블로그 텍스트 파일
            return "text"
        return "text"

    def parse_pdf(self, file_path: str) -> ParsedDocument:
        """PDF 문서 파싱 (pymupdf 사용)."""
        import fitz  # pymupdf

        path = Path(file_path)
        doc = fitz.open(str(path))

        full_text_parts: list[str] = []
        tables: list[dict] = []
        figures: list[dict] = []

        metadata = {
            "page_count": doc.page_count,
            "title": doc.metadata.get("title", ""),
            "author": doc.metadata.get("author", ""),
            "format": doc.metadata.get("format", ""),
            "source_file": str(path.name),
        }

        for page_num in range(doc.page_count):
            page = doc[page_num]
            text = page.get_text("text")
            if text.strip():
                full_text_parts.append(text)

            # 테이블 추출 시도 (pymupdf의 find_tables)
            try:
                page_tables = page.find_tables()
                for t_idx, table in enumerate(page_tables.tables):
                    table_data = table.extract()
                    if table_data:
                        tables.append({
                            "page": page_num + 1,
                            "index": t_idx,
                            "data": table_data,
                            "text": self._table_to_text(table_data),
                        })
            except Exception:
                pass  # 테이블 추출 실패 시 무시

        doc.close()

        full_text = "\n".join(full_text_parts)

        # 섹션 추출
        sections = self._extract_sections(full_text)

        # 테이블/Figure 캡션 추출
        for m in _TABLE_HEADER_RE.finditer(full_text):
            # 이미 추출된 테이블과 매칭 시도
            pass

        for m in _FIGURE_RE.finditer(full_text):
            figures.append({
                "id": m.group(1),
                "caption": m.group(2).strip(),
            })

        title = metadata.get("title", "") or (sections[0]["title"] if sections else path.stem)

        return ParsedDocument(
            title=title,
            content=full_text,
            sections=sections,
            tables=tables,
            figures=figures,
            metadata=metadata,
            doc_type="pdf",
            source_path=str(path),
        )

    def parse_3gpp(self, file_path: str) -> ParsedDocument:
        """3GPP 표준 문서 전용 파서. ZIP 내부의 DOC/PDF를 추출 후 파싱."""
        path = Path(file_path)

        # ZIP 파일이면 내부 PDF/DOC 추출
        if path.suffix.lower() == ".zip":
            return self._parse_3gpp_zip(path)

        # PDF면 직접 파싱
        if path.suffix.lower() == ".pdf":
            doc = self.parse_pdf(file_path)
            doc.doc_type = "3gpp"
            doc.metadata["spec_info"] = self._extract_spec_info(path.name)
            return doc

        return self.parse_text(file_path)

    def _parse_3gpp_zip(self, zip_path: Path) -> ParsedDocument:
        """3GPP ZIP 파일 내부의 문서를 추출하고 파싱."""
        extract_dir = zip_path.parent / f".{zip_path.stem}_extracted"
        extract_dir.mkdir(parents=True, exist_ok=True)

        try:
            with zipfile.ZipFile(zip_path, "r") as zf:
                zf.extractall(extract_dir)

            # ZIP 내부에서 PDF 우선, 없으면 DOC 찾기
            pdfs = list(extract_dir.rglob("*.pdf"))
            docs = list(extract_dir.rglob("*.doc")) + list(extract_dir.rglob("*.docx"))

            if pdfs:
                result = self.parse_pdf(str(pdfs[0]))
            elif docs:
                # DOC 파일은 텍스트 추출 시도
                result = self._parse_doc_fallback(docs[0])
            else:
                # 텍스트 파일 찾기
                txts = list(extract_dir.rglob("*.txt"))
                if txts:
                    result = self.parse_text(str(txts[0]))
                else:
                    result = ParsedDocument(
                        title=zip_path.stem,
                        content="",
                        doc_type="3gpp",
                        source_path=str(zip_path),
                    )

            result.doc_type = "3gpp"
            result.source_path = str(zip_path)
            result.metadata["spec_info"] = self._extract_spec_info(zip_path.name)
            return result

        except zipfile.BadZipFile:
            logger.warning("잘못된 ZIP 파일: %s", zip_path)
            return ParsedDocument(
                title=zip_path.stem,
                content="",
                doc_type="3gpp",
                source_path=str(zip_path),
                metadata={"error": "bad_zip"},
            )

    def _parse_doc_fallback(self, doc_path: Path) -> ParsedDocument:
        """DOC/DOCX 텍스트 추출."""
        suffix = doc_path.suffix.lower()

        # DOCX: python-docx로 정확한 텍스트 추출
        if suffix == ".docx":
            return self._parse_docx(doc_path)

        # 레거시 DOC: 바이너리 텍스트 추출 시도
        try:
            raw = doc_path.read_bytes()
            text_parts = []
            for chunk in raw.split(b"\x00"):
                try:
                    decoded = chunk.decode("utf-8", errors="ignore")
                    cleaned = "".join(c for c in decoded if c.isprintable() or c in "\n\t ")
                    if len(cleaned) > 20:
                        text_parts.append(cleaned)
                except Exception:
                    pass

            content = "\n".join(text_parts)
            return ParsedDocument(
                title=doc_path.stem,
                content=content,
                sections=self._extract_sections(content),
                doc_type="3gpp",
                source_path=str(doc_path),
            )
        except Exception as e:
            logger.warning("DOC 파싱 실패: %s - %s", doc_path, e)
            return ParsedDocument(
                title=doc_path.stem, content="", doc_type="3gpp",
                source_path=str(doc_path),
            )

    def _parse_docx(self, doc_path: Path) -> ParsedDocument:
        """DOCX 파일을 python-docx로 파싱."""
        try:
            from docx import Document as DocxDocument

            doc = DocxDocument(str(doc_path))
            paragraphs = []
            title = doc_path.stem

            # 제목 추출 시도 (첫 번째 Heading 1 또는 Title 스타일)
            for para in doc.paragraphs:
                text = para.text.strip()
                if not text:
                    continue
                style_name = (para.style.name or "").lower()
                if not title or title == doc_path.stem:
                    if "title" in style_name or "heading 1" in style_name:
                        title = text
                paragraphs.append(text)

            # 테이블 텍스트 추출
            tables = []
            for t_idx, table in enumerate(doc.tables):
                rows_text = []
                for row in table.rows:
                    cells = [cell.text.strip() for cell in row.cells]
                    rows_text.append(" | ".join(cells))
                table_text = "\n".join(rows_text)
                if table_text.strip():
                    tables.append({
                        "index": t_idx,
                        "data": [[cell.text for cell in row.cells] for row in table.rows],
                        "text": table_text,
                    })

            content = "\n".join(paragraphs)
            sections = self._extract_sections(content)

            return ParsedDocument(
                title=title,
                content=content,
                sections=sections,
                tables=tables,
                doc_type="3gpp",
                source_path=str(doc_path),
                metadata={"source_file": doc_path.name},
            )
        except Exception as e:
            logger.warning("DOCX 파싱 실패: %s - %s", doc_path, e)
            return ParsedDocument(
                title=doc_path.stem, content="", doc_type="3gpp",
                source_path=str(doc_path),
            )

    def parse_rfc_text(self, file_path: str) -> ParsedDocument:
        """IETF RFC 텍스트 문서 파싱."""
        path = Path(file_path)
        content = path.read_text(encoding="utf-8", errors="replace")

        # RFC 메타데이터 추출
        metadata: dict = {"source_file": path.name}

        # RFC 번호
        rfc_match = re.search(r"RFC\s+(\d+)", content[:500])
        if rfc_match:
            metadata["rfc_number"] = int(rfc_match.group(1))

        # 제목 추출 (보통 처음 몇 줄에 있음)
        title = path.stem
        lines = content.split("\n")
        for line in lines[:30]:
            stripped = line.strip()
            if stripped and len(stripped) > 10 and not stripped.startswith("Request"):
                if not re.match(r"^(RFC|Network|Internet|Category|ISSN|Updates|Obsoletes)", stripped):
                    title = stripped
                    break

        # 페이지 구분자 제거 (폼피드)
        content = content.replace("\x0c", "\n")

        # 헤더/푸터 정리
        content = re.sub(
            r"\n\S+.*\[Page \d+\]\s*\n",
            "\n",
            content,
        )

        # 섹션 추출
        sections = self._extract_sections(content)

        return ParsedDocument(
            title=title,
            content=content,
            sections=sections,
            metadata=metadata,
            doc_type="ietf_rfc",
            source_path=str(path),
        )

    def parse_text(self, file_path: str) -> ParsedDocument:
        """일반 텍스트 파싱."""
        path = Path(file_path)
        content = path.read_text(encoding="utf-8", errors="replace")
        sections = self._extract_sections(content)
        return ParsedDocument(
            title=path.stem,
            content=content,
            sections=sections,
            metadata={"source_file": path.name},
            doc_type="text",
            source_path=str(path),
        )

    # ─── 유틸리티 ────────────────────────────────────────────────

    def _extract_sections(self, text: str) -> list[dict]:
        """텍스트에서 섹션 구조 추출."""
        sections: list[dict] = []
        matches = list(_3GPP_SECTION_RE.finditer(text))

        for i, m in enumerate(matches):
            section_num = m.group(1)
            section_title = m.group(2).strip()

            # 섹션 내용: 현재 매치부터 다음 매치까지
            start = m.end()
            end = matches[i + 1].start() if i + 1 < len(matches) else len(text)
            section_content = text[start:end].strip()

            # 너무 깊은 섹션 번호(5단계 이상)나 짧은 제목은 스킵
            depth = section_num.count(".")
            if depth > 4 or len(section_title) < 2:
                continue

            sections.append({
                "number": section_num,
                "title": section_title,
                "content": section_content[:5000],  # 컨텐츠 제한
                "depth": depth,
            })

        return sections

    def _extract_spec_info(self, filename: str) -> dict:
        """파일명에서 3GPP 규격 정보 추출."""
        info: dict = {"filename": filename}
        # e.g., 38211-h70.zip → spec=38.211, release=17
        match = re.match(r"(\d{2})(\d{3})-?([a-z])(\d+)", filename, re.IGNORECASE)
        if match:
            series = match.group(1)
            num = match.group(2)
            release_letter = match.group(3).lower()
            sub_version = match.group(4)
            info["spec"] = f"{series}.{num}"
            letter_to_release = {
                "f": 15, "g": 16, "h": 17, "i": 18,
                "j": 19, "k": 20,
            }
            info["release"] = letter_to_release.get(release_letter, 0)
            info["version"] = f"{release_letter}{sub_version}"
        return info

    @staticmethod
    def _table_to_text(table_data: list[list]) -> str:
        """테이블 데이터를 텍스트로 변환."""
        if not table_data:
            return ""
        lines = []
        for row in table_data:
            cells = [str(c) if c is not None else "" for c in row]
            lines.append(" | ".join(cells))
        return "\n".join(lines)
