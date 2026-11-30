"""NAS / 사내 문서 색인기.

지정한 디렉터리(들)를 재귀 스캔해 텍스트를 추출, 청크 분할, BGE-M3 임베딩 후
Milvus 컬렉션 ``qubi_company_docs`` 에 upsert.

지원 포맷:
    .txt / .md / .markdown / .rst / .csv : 텍스트 직접 (csv는 행 단위 join)
    .pdf                                 : PyMuPDF (fitz), fallback ``pdftotext``
    .docx                                : python-docx
    .doc                                 : libreoffice CLI 변환 → docx (best-effort)
    .xlsx / .xls                         : openpyxl / xlrd
    .pptx                                : python-pptx
    .hwp                                 : ``hwp5txt`` CLI (pyhwp)
    .hwpx                                : zip + xml (PreviewText.txt 또는 section*.xml)

다중 NAS 루트:
    ``index_directory`` 는 단일 경로 또는 경로 시퀀스를 받을 수 있다.
    ``--roots`` 인자나 ``QUBI_COMPANY_DOCS_ROOTS`` (콜론 구분) 환경변수.

증분 업데이트:
    상태 파일 ``data/company_indexer_state.json`` 에 (절대경로 → mtime, sha) 기록해
    변경된 파일만 재처리. 디스크에서 사라진 파일의 청크는 자동 stale-purge.

NAS 는 읽기 전용 마운트이므로 NAS 자체에 쓰기를 시도하지 않는다.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import shutil
import subprocess
import tempfile
import time
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable, Sequence

logger = logging.getLogger("qubi.company_indexer")

# 단일 루트 (back-compat). 새 코드는 DEFAULT_NAS_ROOTS 를 쓴다.
DEFAULT_NAS_ROOT = os.environ.get("QUBI_COMPANY_DOCS_ROOT", "data/company_docs")
DEFAULT_NAS_ROOTS: tuple[str, ...] = tuple(
    p.strip() for p in os.environ.get(
        "QUBI_COMPANY_DOCS_ROOTS",
        "data/company_docs",
    ).split(":") if p.strip()
)

ROOT_LABELS: dict[str, str] = {
    "data/company_docs": "사내문서",
    # 루트별 표시 이름은 QUBI_COMPANY_DOCS_LABELS(JSON {"경로": "이름"})로 덮어쓴다.
    **__import__("json").loads(os.environ.get("QUBI_COMPANY_DOCS_LABELS", "{}")),
}

COLLECTION_NAME = "qubi_company_docs"
STATE_PATH = Path(__file__).resolve().parents[4] / "data" / "company_indexer_state.json"

SUPPORTED_EXTENSIONS = {
    ".txt", ".md", ".markdown", ".rst", ".csv",
    ".pdf",
    ".docx", ".doc",
    ".xlsx", ".xls",
    ".pptx",
    ".hwp", ".hwpx",
}
MAX_FILE_BYTES = 200 * 1024 * 1024  # 200MB hard cap (NAS 에는 큰 슬라이드/엑셀이 흔함)
HWP5TXT_BIN = shutil.which("hwp5txt") or "hwp5txt"
SOFFICE_BIN = shutil.which("soffice") or "/usr/bin/soffice"


@dataclass
class IndexedFile:
    path: str
    sha: str
    mtime: float
    chunks: int
    error: str | None = None


def _read_state() -> dict:
    if STATE_PATH.exists():
        try:
            return json.loads(STATE_PATH.read_text(encoding="utf-8"))
        except Exception:
            return {}
    return {}


def _write_state(state: dict) -> None:
    STATE_PATH.parent.mkdir(parents=True, exist_ok=True)
    STATE_PATH.write_text(
        json.dumps(state, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


def _file_sha(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()[:16]


# ---------------------------------------------------------------------------
# 포맷별 텍스트 추출
# ---------------------------------------------------------------------------


def _extract_pdf(path: Path) -> str | None:
    try:
        import fitz  # PyMuPDF
        parts: list[str] = []
        with fitz.open(str(path)) as doc:
            for page in doc:
                parts.append(page.get_text("text"))
        text = "\n".join(parts)
        if text.strip():
            return text
    except Exception as e:
        logger.warning("PyMuPDF 실패 (%s): %s — pdftotext fallback", path, e)
    try:
        out = subprocess.run(
            ["pdftotext", "-layout", str(path), "-"],
            capture_output=True, timeout=120,
        )
        if out.returncode == 0:
            return out.stdout.decode("utf-8", errors="ignore")
        logger.warning("pdftotext 실패 %s: %s", path, out.stderr[:200])
    except FileNotFoundError:
        logger.warning("pdftotext 미설치")
    except Exception as e:
        logger.warning("pdftotext 예외 %s: %s", path, e)
    return None


def _extract_docx(path: Path) -> str | None:
    from docx import Document  # type: ignore
    doc = Document(str(path))
    parts: list[str] = []
    for p in doc.paragraphs:
        txt = p.text.strip()
        if txt:
            parts.append(txt)
    for table in doc.tables:
        for row in table.rows:
            cells = [c.text.strip() for c in row.cells if c.text.strip()]
            if cells:
                parts.append(" | ".join(cells))
    return "\n".join(parts) if parts else None


def _extract_doc_via_soffice(path: Path) -> str | None:
    """legacy .doc → libreoffice 로 .txt 변환."""
    if not Path(SOFFICE_BIN).exists():
        logger.info("soffice 없음 — .doc 건너뜀: %s", path)
        return None
    with tempfile.TemporaryDirectory() as td:
        try:
            r = subprocess.run(
                [SOFFICE_BIN, "--headless", "--convert-to", "txt:Text",
                 "--outdir", td, str(path)],
                capture_output=True, timeout=180,
            )
            if r.returncode != 0:
                logger.warning("soffice .doc 변환 실패 %s: %s",
                               path, r.stderr[:200].decode(errors="ignore"))
                return None
            out = Path(td) / (path.stem + ".txt")
            if out.exists():
                return out.read_text(encoding="utf-8", errors="ignore")
        except subprocess.TimeoutExpired:
            logger.warning("soffice timeout: %s", path)
        except Exception as e:
            logger.warning("soffice 예외 %s: %s", path, e)
    return None


def _extract_xlsx(path: Path) -> str | None:
    try:
        from openpyxl import load_workbook  # type: ignore
    except Exception as e:
        logger.warning("openpyxl 미설치: %s", e)
        return None
    parts: list[str] = []
    try:
        wb = load_workbook(str(path), data_only=True, read_only=True)
    except Exception as e:
        logger.warning("xlsx 열기 실패 %s: %s", path, e)
        return None
    try:
        for ws in wb.worksheets:
            parts.append(f"# Sheet: {ws.title}")
            row_count = 0
            for row in ws.iter_rows(values_only=True):
                cells = [str(v).strip() for v in row if v is not None and str(v).strip()]
                if cells:
                    parts.append(" | ".join(cells))
                    row_count += 1
                    if row_count > 5000:  # 매우 큰 시트 컷오프
                        parts.append(f"… (truncated at {row_count} rows)")
                        break
    finally:
        try: wb.close()
        except Exception: pass
    return "\n".join(parts) if parts else None


def _extract_xls(path: Path) -> str | None:
    try:
        import xlrd  # type: ignore
    except Exception as e:
        logger.warning("xlrd 미설치: %s", e)
        return None
    parts: list[str] = []
    try:
        wb = xlrd.open_workbook(str(path))
    except Exception as e:
        logger.warning("xls 열기 실패 %s: %s", path, e)
        return None
    for sh in wb.sheets():
        parts.append(f"# Sheet: {sh.name}")
        for r in range(sh.nrows):
            cells = [str(sh.cell_value(r, c)).strip()
                     for c in range(sh.ncols)
                     if str(sh.cell_value(r, c)).strip()]
            if cells:
                parts.append(" | ".join(cells))
    return "\n".join(parts) if parts else None


def _extract_pptx(path: Path) -> str | None:
    try:
        from pptx import Presentation  # type: ignore
    except Exception as e:
        logger.warning("python-pptx 미설치: %s", e)
        return None
    parts: list[str] = []
    try:
        prs = Presentation(str(path))
    except Exception as e:
        logger.warning("pptx 열기 실패 %s: %s", path, e)
        return None
    for i, slide in enumerate(prs.slides, 1):
        slide_parts: list[str] = []
        for shape in slide.shapes:
            try:
                if shape.has_text_frame:
                    for para in shape.text_frame.paragraphs:
                        line = "".join(run.text for run in para.runs).strip()
                        if line:
                            slide_parts.append(line)
                if getattr(shape, "has_table", False):
                    for row in shape.table.rows:
                        cells = [c.text.strip() for c in row.cells if c.text.strip()]
                        if cells:
                            slide_parts.append(" | ".join(cells))
            except Exception:
                continue
        if slide.has_notes_slide:
            try:
                notes = slide.notes_slide.notes_text_frame.text.strip()
                if notes:
                    slide_parts.append(f"[Notes] {notes}")
            except Exception:
                pass
        if slide_parts:
            parts.append(f"# Slide {i}\n" + "\n".join(slide_parts))
    return "\n\n".join(parts) if parts else None


def _extract_hwp(path: Path) -> str | None:
    """HWP 5.0 — pyhwp 의 ``hwp5txt`` CLI 사용."""
    if not Path(HWP5TXT_BIN).exists():
        logger.info("hwp5txt 없음 — .hwp 건너뜀: %s", path)
        return None
    try:
        r = subprocess.run(
            [HWP5TXT_BIN, str(path)],
            capture_output=True, timeout=120,
        )
        if r.returncode == 0:
            return r.stdout.decode("utf-8", errors="ignore")
        logger.warning("hwp5txt 실패 %s: %s", path,
                       r.stderr[:200].decode(errors="ignore"))
    except subprocess.TimeoutExpired:
        logger.warning("hwp5txt timeout: %s", path)
    except Exception as e:
        logger.warning("hwp5txt 예외 %s: %s", path, e)
    return None


def _extract_hwpx(path: Path) -> str | None:
    """HWPX(zip+xml) — section*.xml 의 텍스트 노드 추출."""
    import re
    parts: list[str] = []
    try:
        with zipfile.ZipFile(str(path)) as zf:
            section_names = sorted(
                n for n in zf.namelist()
                if n.startswith("Contents/section") and n.endswith(".xml")
            )
            if not section_names and "Preview/PrvText.txt" in zf.namelist():
                return zf.read("Preview/PrvText.txt").decode("utf-16", errors="ignore")
            tag_re = re.compile(r"<[^>]+>")
            for name in section_names:
                xml = zf.read(name).decode("utf-8", errors="ignore")
                # XML 태그 제거 — 빠른 텍스트만 추출 (정확하진 않지만 RAG용으로 충분)
                txt = tag_re.sub(" ", xml)
                txt = re.sub(r"\s+", " ", txt).strip()
                if txt:
                    parts.append(txt)
    except Exception as e:
        logger.warning("hwpx 추출 실패 %s: %s", path, e)
        return None
    return "\n".join(parts) if parts else None


def _extract_text(path: Path) -> str | None:
    ext = path.suffix.lower()
    try:
        if ext in (".txt", ".md", ".markdown", ".rst", ".csv"):
            return path.read_text(encoding="utf-8", errors="ignore")
        if ext == ".pdf":
            return _extract_pdf(path)
        if ext == ".docx":
            return _extract_docx(path)
        if ext == ".doc":
            return _extract_doc_via_soffice(path)
        if ext == ".xlsx":
            return _extract_xlsx(path)
        if ext == ".xls":
            return _extract_xls(path)
        if ext == ".pptx":
            return _extract_pptx(path)
        if ext == ".hwp":
            return _extract_hwp(path)
        if ext == ".hwpx":
            return _extract_hwpx(path)
    except Exception as e:
        logger.warning("텍스트 추출 실패 %s: %s", path, e)
    return None


# ---------------------------------------------------------------------------
# 메타/청킹
# ---------------------------------------------------------------------------


def _root_label(root: Path) -> str:
    return ROOT_LABELS.get(str(root), root.name or str(root))


def _build_doc_meta(path: Path, root: Path) -> tuple[str, str, str]:
    """파일 경로 → (doc_id, spec, title).

    spec  = "{루트라벨}/{첫째 서브디렉터리}" — 검색 결과 출처 표시용
    title = 파일명 (확장자 제외)
    doc_id = ``company_<sha1(절대경로)[:12]>``
    """
    try:
        rel = path.relative_to(root)
    except ValueError:
        rel = Path(path.name)
    parts = rel.parts
    label = _root_label(root)
    spec = f"{label}/{parts[0]}" if len(parts) > 1 else label
    title = path.stem
    doc_id = "company_" + hashlib.sha1(str(path.resolve()).encode("utf-8")).hexdigest()[:12]
    return doc_id, spec, title


def _section_for(path: Path, root: Path) -> str:
    """section = 루트 라벨 + 루트 기준 상대 경로 (UI 출처 표시)."""
    try:
        rel = path.relative_to(root)
    except ValueError:
        rel = Path(path.name)
    return f"{_root_label(root)}/{rel}"


def _chunk_text(text: str, *, target_chars: int = 1200, overlap_chars: int = 150) -> list[str]:
    if not text or not text.strip():
        return []
    paragraphs = [p.strip() for p in text.split("\n\n") if p.strip()]
    chunks: list[str] = []
    buf = ""
    for p in paragraphs:
        if len(buf) + len(p) + 2 <= target_chars:
            buf = (buf + "\n\n" + p) if buf else p
        else:
            if buf:
                chunks.append(buf)
            if len(p) > target_chars:
                start = 0
                while start < len(p):
                    end = min(start + target_chars, len(p))
                    chunks.append(p[start:end])
                    if end == len(p):
                        break
                    start = max(0, end - overlap_chars)
                buf = ""
            else:
                buf = p
    if buf:
        chunks.append(buf)
    return [c for c in chunks if len(c) > 50]


# ---------------------------------------------------------------------------
# Milvus / 워크
# ---------------------------------------------------------------------------


def _ensure_collection(milvus_client) -> None:
    if milvus_client.has_collection(COLLECTION_NAME):
        return
    from pymilvus import CollectionSchema, DataType, FieldSchema
    from pymilvus.milvus_client.index import IndexParams
    schema = CollectionSchema(
        fields=[
            FieldSchema("id", DataType.VARCHAR, is_primary=True, max_length=256),
            FieldSchema("doc_id", DataType.VARCHAR, max_length=256),
            FieldSchema("spec", DataType.VARCHAR, max_length=128),
            FieldSchema("section", DataType.VARCHAR, max_length=512),
            FieldSchema("title", DataType.VARCHAR, max_length=512),
            FieldSchema("content", DataType.VARCHAR, max_length=8192),
            FieldSchema("doc_type", DataType.VARCHAR, max_length=64),
            FieldSchema("source_file", DataType.VARCHAR, max_length=1024),
            FieldSchema("dense_vector", DataType.FLOAT_VECTOR, dim=1024),
        ],
        enable_dynamic_field=True,
    )
    milvus_client.create_collection(collection_name=COLLECTION_NAME, schema=schema)
    idx = IndexParams()
    idx.add_index(field_name="dense_vector", index_type="FLAT", metric_type="COSINE")
    milvus_client.create_index(collection_name=COLLECTION_NAME, index_params=idx)
    logger.info("컬렉션 생성: %s", COLLECTION_NAME)


# 색인 제외 패턴 (시놀로지/맥/윈도 임시 파일)
_SKIP_DIR_NAMES = {"#recycle", "@eaDir", "@Recycle", "$RECYCLE.BIN", ".Trash", ".Trashes"}
_SKIP_FILE_NAMES = {".DS_Store", "Thumbs.db", "desktop.ini"}


def _walk_files(root: Path) -> list[tuple[Path, Path]]:
    """``(file_path, owning_root)`` 튜플 리스트 반환."""
    out: list[tuple[Path, Path]] = []
    if not root.exists() or not root.is_dir():
        logger.warning("루트 없음/디렉터리 아님: %s", root)
        return out
    try:
        iterator = root.rglob("*")
    except Exception as e:
        logger.warning("rglob 실패 %s: %s", root, e)
        return out
    for p in iterator:
        try:
            if not p.is_file():
                continue
            if p.suffix.lower() not in SUPPORTED_EXTENSIONS:
                continue
            if p.name in _SKIP_FILE_NAMES:
                continue
            # 숨김/시스템 디렉터리 / 충돌본 / 휴지통 제외
            skip = False
            for part in p.relative_to(root).parts[:-1]:
                if part in _SKIP_DIR_NAMES or part.startswith("."):
                    skip = True
                    break
            if skip:
                continue
            if p.name.startswith("~$"):  # MS Office lock files
                continue
            try:
                size = p.stat().st_size
            except OSError as e:
                logger.warning("stat 실패 %s: %s", p, e)
                continue
            if size <= 0:
                continue
            if size > MAX_FILE_BYTES:
                logger.warning("크기 초과 — skip: %s (%d bytes)", p, size)
                continue
            out.append((p, root))
        except OSError as e:
            logger.warning("워크 중 OSError %s: %s", p, e)
            continue
    return out


def _normalize_roots(roots: str | Path | Sequence[str | Path] | None) -> list[Path]:
    if roots is None:
        roots = list(DEFAULT_NAS_ROOTS)
    if isinstance(roots, (str, Path)):
        roots = [roots]
    out: list[Path] = []
    for r in roots:
        rp = Path(r).resolve()
        if not rp.exists() or not rp.is_dir():
            logger.warning("루트 무시 (없음): %s", rp)
            continue
        out.append(rp)
    return out


def index_directory(
    roots: str | Path | Sequence[str | Path] | None = None,
    *,
    full_rebuild: bool = False,
    milvus_db_path: str | None = None,
    embed_model=None,
    milvus_client=None,
    max_files: int | None = None,
) -> dict:
    """루트(들)을 스캔해 변경된 파일만 색인.

    Args:
        roots: 단일 경로 또는 경로 시퀀스. None 이면 ``DEFAULT_NAS_ROOTS``.
        full_rebuild: True 면 컬렉션 drop 후 재구축.
        milvus_db_path: Milvus Lite 파일 경로 (None 이면 기본 위치).
        embed_model: 이미 로드된 SentenceTransformer (None 이면 직접 로드).
        milvus_client: 외부 MilvusClient (Milvus Lite 잠금 회피용).
        max_files: 한 번 실행에서 처리할 최대 신규/변경 파일 수 (None=무제한).
    """
    root_paths = _normalize_roots(roots)
    if not root_paths:
        return {"ok": False, "error": "유효한 루트 없음"}

    own_client = False
    if milvus_client is None:
        from pymilvus import MilvusClient
        if milvus_db_path is None:
            # 회사 컬렉션은 별도 DB 파일에 격리 — 인덱서 락이 표준 DB 에 영향 X.
            # 환경변수 QUBI_COMPANY_MILVUS_DB_PATH 로 위치 오버라이드 가능.
            milvus_db_path = os.environ.get(
                "QUBI_COMPANY_MILVUS_DB_PATH",
                str(Path(__file__).resolve().parents[4] / "data" / "milvus_company.db"),
            )
        client = MilvusClient(milvus_db_path)
        own_client = True
    else:
        client = milvus_client

    if full_rebuild and client.has_collection(COLLECTION_NAME):
        client.drop_collection(COLLECTION_NAME)
    _ensure_collection(client)

    own_model = False
    if embed_model is None:
        from sentence_transformers import SentenceTransformer
        try:
            embed_model = SentenceTransformer("BAAI/bge-m3", device="cuda")
            embed_model.half()
        except Exception as e:
            logger.warning("BGE-M3 GPU 로드 실패, CPU 시도: %s", e)
            embed_model = SentenceTransformer("BAAI/bge-m3", device="cpu")
        own_model = True

    state = {} if full_rebuild else _read_state()

    all_files: list[tuple[Path, Path]] = []
    for root in root_paths:
        t0 = time.time()
        files = _walk_files(root)
        logger.info("스캔 완료 %s: %d 후보 (%.1fs)", root, len(files), time.time() - t0)
        all_files.extend(files)

    stats = {
        "ok": True,
        "roots": [str(r) for r in root_paths],
        "scanned": len(all_files),
        "indexed": 0,
        "skipped_unchanged": 0,
        "failed": 0,
        "deleted_stale": 0,
        "details": [],
    }
    new_state: dict = {}
    seen_keys: set[str] = set()
    processed = 0

    for path, owning_root in all_files:
        key = str(path)  # 절대 경로
        seen_keys.add(key)
        rel_str = str(path.relative_to(owning_root))
        try:
            stat = path.stat()
            mtime = stat.st_mtime
            prev = state.get(key)
            # mtime 우선 비교 (CIFS 에서 sha 계산 비싸다)
            if prev and not full_rebuild and prev.get("mtime") == mtime and prev.get("size") == stat.st_size:
                new_state[key] = prev
                stats["skipped_unchanged"] += 1
                continue

            sha = _file_sha(path)
            if prev and prev.get("sha") == sha and not full_rebuild:
                # 내용 동일 — skip 하되 mtime 만 업데이트
                prev2 = dict(prev)
                prev2["mtime"] = mtime
                prev2["size"] = stat.st_size
                new_state[key] = prev2
                stats["skipped_unchanged"] += 1
                continue

            if max_files is not None and processed >= max_files:
                # 한도 도달 — 나머지는 다음 실행에서
                new_state[key] = prev or {"sha": "", "mtime": 0, "ids": []}
                continue

            text = _extract_text(path)
            if not text or not text.strip():
                stats["failed"] += 1
                stats["details"].append({"path": rel_str, "root": str(owning_root),
                                          "error": "텍스트 추출 실패 / 빈 파일"})
                continue

            chunks = _chunk_text(text)
            if not chunks:
                stats["failed"] += 1
                stats["details"].append({"path": rel_str, "root": str(owning_root),
                                          "error": "청크 분할 결과 없음"})
                continue

            doc_id, spec, title = _build_doc_meta(path, owning_root)
            section_path = _section_for(path, owning_root)

            if prev and prev.get("ids") and not full_rebuild:
                try:
                    client.delete(collection_name=COLLECTION_NAME, ids=prev["ids"])
                except Exception as e:
                    logger.warning("기존 청크 삭제 실패 %s: %s", rel_str, e)

            embeddings = embed_model.encode(
                chunks, normalize_embeddings=True, show_progress_bar=False,
            )
            data = []
            ids = []
            for i, (c, emb) in enumerate(zip(chunks, embeddings)):
                cid = f"{doc_id}_c{i:04d}"
                ids.append(cid)
                data.append({
                    "id": cid,
                    "doc_id": doc_id,
                    "spec": spec[:128],
                    "section": section_path[:512],
                    "title": title[:512],
                    "content": c[:8192],
                    "doc_type": "company",
                    "source_file": str(path)[:1024],
                    "dense_vector": emb.tolist(),
                })
            BATCH = 256
            for s in range(0, len(data), BATCH):
                client.insert(collection_name=COLLECTION_NAME, data=data[s:s + BATCH])

            new_state[key] = {
                "sha": sha, "mtime": mtime, "size": stat.st_size, "ids": ids,
            }
            stats["indexed"] += 1
            processed += 1
            stats["details"].append({"path": rel_str, "root": str(owning_root),
                                      "chunks": len(chunks)})
        except Exception as e:
            stats["failed"] += 1
            stats["details"].append({"path": rel_str, "root": str(owning_root),
                                      "error": str(e)})
            logger.exception("색인 실패 %s", rel_str)

    # Stale: state 에 있는데 어느 루트에도 없는 항목 → 삭제
    if not full_rebuild:
        for key, prev in state.items():
            if key in seen_keys:
                continue
            ids = (prev or {}).get("ids") or []
            if ids:
                try:
                    client.delete(collection_name=COLLECTION_NAME, ids=ids)
                    stats["deleted_stale"] += 1
                except Exception as e:
                    logger.warning("stale 삭제 실패 %s: %s", key, e)

    _write_state(new_state)

    try:
        coll_stats = client.get_collection_stats(COLLECTION_NAME)
        stats["collection"] = {
            "name": COLLECTION_NAME,
            "row_count": coll_stats.get("row_count", 0),
        }
    except Exception:
        pass

    if own_client:
        try: client.close()
        except Exception: pass
    if own_model:
        del embed_model

    stats["finished_at"] = time.time()
    return stats


def status() -> dict:
    state = _read_state()
    summary = {
        "files": len(state),
        "chunks": sum(len((v or {}).get("ids") or []) for v in state.values()),
        "state_path": str(STATE_PATH),
        "roots": list(DEFAULT_NAS_ROOTS),
    }
    try:
        from pymilvus import MilvusClient
        db_path = os.environ.get(
            "QUBI_COMPANY_MILVUS_DB_PATH",
            str(Path(__file__).resolve().parents[4] / "data" / "milvus_company.db"),
        )
        if not Path(db_path).exists():
            # 마이그레이션 전이면 unified DB 폴백
            legacy = str(Path(__file__).resolve().parents[4] / "data" / "milvus_qubi.db")
            db_path = legacy if Path(legacy).exists() else db_path
        c = MilvusClient(db_path)
        if c.has_collection(COLLECTION_NAME):
            cs = c.get_collection_stats(COLLECTION_NAME)
            summary["collection_row_count"] = cs.get("row_count", 0)
        else:
            summary["collection_row_count"] = 0
        c.close()
    except Exception as e:
        summary["error"] = str(e)
    return summary
