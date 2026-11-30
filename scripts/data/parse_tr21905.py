#!/usr/bin/env python3
"""TR 21.905 (3GPP Vocabulary) 에서 약어 목록을 추출.

Sec 3.2 "Abbreviations" 섹션의 테이블/단락에서 약어 패턴을 추출해
`src/qubi/core/verification/acronym_registry_official.py` 에 `OFFICIAL_3GPP_ACRONYMS`
frozenset을 생성한다. 기존 `acronym_registry.py`의 `KNOWN_3GPP_ACRONYMS`에 합집합으로 추가된다.

사용:
    python scripts/data/parse_tr21905.py
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]
TR21905_DIR = PROJECT_ROOT / "data" / "raw" / "3gpp" / "21.905"
# 여러 릴리즈(f=Rel-15, g=Rel-16, h=Rel-17, i=Rel-18)를 합집합 처리.
ZIP_CANDIDATES = [
    "21905-i00.zip", "21905-h20.zip", "21905-g10.zip", "21905-f20.zip",
]
OUT_PATH = PROJECT_ROOT / "src" / "qubi" / "core" / "verification" / "acronym_registry_official.py"

# ACRONYM 패턴: 대문자·숫자·+·-·/로 구성, 2~16 char (느슨)
# TR 21.905 의 Abbreviations 섹션은 "ABC\t<설명>" 형태
_ACRONYM_LINE = re.compile(
    r"^\s*"
    r"(?P<acr>[A-Z0-9][A-Z0-9/+\-]{0,14}[A-Z0-9])"   # 2~16 chars
    r"\s+"
    r"(?P<def>[A-Z][A-Za-z0-9,\-\s/\(\)'\.]{3,})"     # 정의
    r"\s*$"
)


def _unzip_docx(zip_path: Path) -> Path:
    """Qubi-LLM 3GPP ZIP 내부의 .docx를 /tmp로 추출."""
    import zipfile
    import tempfile

    dest = Path(tempfile.mkdtemp(prefix="tr21905_"))
    with zipfile.ZipFile(zip_path) as zf:
        zf.extractall(dest)
    docx_files = list(dest.glob("*.docx"))
    if not docx_files:
        raise RuntimeError(f"No .docx inside {zip_path}")
    return docx_files[0]


def _extract_all_text(docx_path: Path) -> str:
    """python-docx로 문서 전체 텍스트 + 테이블 셀을 순서대로 뽑아냄."""
    import docx
    doc = docx.Document(str(docx_path))

    lines: list[str] = []
    # 단락
    for p in doc.paragraphs:
        t = p.text.strip()
        if t:
            lines.append(t)
    # 테이블 — 각 셀을 탭 구분 한 줄로
    for table in doc.tables:
        for row in table.rows:
            cells = [c.text.strip() for c in row.cells]
            cells = [c for c in cells if c]
            if cells:
                lines.append("\t".join(cells))
    return "\n".join(lines)


def _find_abbreviations_section(text: str) -> str:
    """3.2 Abbreviations 섹션만 뽑아냄."""
    # 섹션 시작: "3.2  Abbreviations" (여러 공백 가능)
    m = re.search(r"^\s*3\.2\s+Abbreviations\b", text, flags=re.MULTILINE)
    if not m:
        # fallback: "Abbreviations" 단독 제목
        m = re.search(r"^\s*Abbreviations\s*$", text, flags=re.MULTILINE)
    if not m:
        return ""
    start = m.end()
    # 다음 섹션: "3.3" / "4 " 등 숫자 시작 헤더
    rest = text[start:]
    m2 = re.search(r"^\s*(3\.3\b|4\s+[A-Z]|Annex\b)", rest, flags=re.MULTILINE)
    end = m2.start() if m2 else min(len(rest), 200_000)
    return rest[:end]


_ACR_TOKEN = re.compile(r"^[A-Z0-9][A-Z0-9/+\-]{0,14}[A-Z0-9]$")


def _is_acr_token(left: str) -> bool:
    if len(left) < 2 or len(left) > 16:
        return False
    if not _ACR_TOKEN.match(left):
        return False
    # 숫자만 / 기호만
    if left.replace("-", "").replace("/", "").isdigit():
        return False
    return True


def _is_definition(right: str) -> bool:
    if len(right) < 3:
        return False
    # 영어/한국어/프랑스 액센트 등 관대하게 허용
    return True


def extract_acronyms(docx_zip: Path) -> set[str]:
    """TR 21.905 에서 약어를 최대한 포괄적으로 추출.

    3가지 소스 조합:
      (1) 테이블 행 (cells[0]=약어, cells[1]=정의)
      (2) 단락 텍스트 "ABC\\tdefinition" 또는 "ABC  definition"
      (3) 섹션 3.2 이후 텍스트 일반 라인
    """
    import docx as _docx_mod

    docx_path = _unzip_docx(docx_zip)
    doc = _docx_mod.Document(str(docx_path))

    acronyms: set[str] = set()

    # (1) 모든 테이블의 행 직접 순회
    for table in doc.tables:
        for row in table.rows:
            cells = [c.text.strip() for c in row.cells]
            if len(cells) < 2:
                continue
            left, right = cells[0], cells[1]
            if _is_acr_token(left) and _is_definition(right):
                acronyms.add(left)

    # (2) + (3) 본문 텍스트에서 라인 단위 파싱
    text = _extract_all_text(docx_path)
    section = _find_abbreviations_section(text) or text
    for line in section.splitlines():
        line = line.strip()
        if not line:
            continue
        if "\t" in line:
            left, _, right = line.partition("\t")
            left = left.strip()
            right = right.strip()
        else:
            parts = line.split(None, 1)
            if len(parts) != 2:
                continue
            left, right = parts[0].strip(), parts[1].strip()
        if _is_acr_token(left) and _is_definition(right):
            acronyms.add(left)

    return acronyms


def write_registry(acronyms: set[str], source_files: list[str] | None = None) -> None:
    sorted_acr = sorted(acronyms)
    src_desc = ", ".join(source_files) if source_files else "21905-*.zip"
    content_lines = [
        '"""TR 21.905 에서 자동 추출된 공식 3GPP 약어 사전.',
        "",
        f"생성: {src_desc} — 총 {len(sorted_acr)}개 약어.",
        "수동 수정 금지. 업데이트 시 `scripts/data/parse_tr21905.py` 재실행.",
        '"""',
        "",
        "from __future__ import annotations",
        "",
        "OFFICIAL_3GPP_ACRONYMS: frozenset[str] = frozenset({",
    ]
    # 20개씩 묶어서 라인 분할
    for i in range(0, len(sorted_acr), 10):
        batch = sorted_acr[i:i + 10]
        content_lines.append("    " + ", ".join(repr(a) for a in batch) + ",")
    content_lines.append("})")
    content_lines.append("")

    OUT_PATH.write_text("\n".join(content_lines), encoding="utf-8")


def main() -> int:
    combined: set[str] = set()
    parsed_files: list[str] = []
    for name in ZIP_CANDIDATES:
        path = TR21905_DIR / name
        if not path.exists():
            print(f"  (skip, missing: {path.name})")
            continue
        try:
            acr = extract_acronyms(path)
            print(f"  {path.name}: {len(acr)} acronyms")
            combined |= acr
            parsed_files.append(path.name)
        except Exception as e:
            print(f"  ERR {path.name}: {e}", file=sys.stderr)

    if not combined:
        print("No acronyms extracted", file=sys.stderr)
        return 1

    print(f"Combined (all releases): {len(combined)} unique acronyms")
    sample = sorted(combined)[:20]
    print("Sample:", sample)

    write_registry(combined, parsed_files)
    print(f"Wrote {OUT_PATH}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
