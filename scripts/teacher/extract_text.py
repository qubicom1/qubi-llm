#!/usr/bin/env python3
"""Stage 1a: Extract text from 3GPP docx/doc, arxiv PDFs, and other raw docs."""

import os
import sys
import json
import glob
import re
from pathlib import Path
from concurrent.futures import ProcessPoolExecutor, as_completed

# Directories
RAW_DIR = Path("data/raw")
OUTPUT_DIR = Path("data/extracted_text")
OUTPUT_DIR.mkdir(parents=True, exist_ok=True)


def extract_docx(filepath: str) -> str:
    """Extract text from .docx file."""
    from docx import Document
    try:
        doc = Document(filepath)
        paragraphs = [p.text.strip() for p in doc.paragraphs if p.text.strip()]
        # Also extract from tables
        for table in doc.tables:
            for row in table.rows:
                cells = [cell.text.strip() for cell in row.cells if cell.text.strip()]
                if cells:
                    paragraphs.append(" | ".join(cells))
        return "\n".join(paragraphs)
    except Exception as e:
        print(f"  [WARN] docx error {filepath}: {e}", file=sys.stderr)
        return ""


def extract_pdf(filepath: str) -> str:
    """Extract text from PDF file using pymupdf."""
    try:
        import fitz  # pymupdf
        doc = fitz.open(filepath)
        texts = []
        for page in doc:
            texts.append(page.get_text())
        doc.close()
        return "\n".join(texts)
    except Exception as e:
        print(f"  [WARN] pdf error {filepath}: {e}", file=sys.stderr)
        return ""


def extract_txt(filepath: str) -> str:
    """Read plain text file."""
    try:
        with open(filepath, "r", encoding="utf-8", errors="ignore") as f:
            return f.read()
    except Exception as e:
        print(f"  [WARN] txt error {filepath}: {e}", file=sys.stderr)
        return ""


def process_file(filepath: str) -> dict | None:
    """Process a single file and return metadata + text."""
    fp = Path(filepath)
    ext = fp.suffix.lower()

    if ext in (".docx",):
        text = extract_docx(filepath)
    elif ext in (".doc",):
        # .doc files — try docx parser (sometimes works), otherwise skip
        text = extract_docx(filepath)
    elif ext == ".pdf":
        text = extract_pdf(filepath)
    elif ext == ".txt":
        text = extract_txt(filepath)
    else:
        return None

    if not text or len(text) < 100:
        return None

    # Determine source and spec number
    rel = fp.relative_to(RAW_DIR)
    parts = rel.parts
    source = parts[0] if parts else "unknown"  # 3gpp, ietf, arxiv, oran, etc.

    # Extract spec number for 3gpp
    spec_num = ""
    if source == "3gpp" and len(parts) > 1:
        spec_num = parts[1]  # e.g., "38.300"

    return {
        "file": filepath,
        "source": source,
        "spec": spec_num,
        "filename": fp.name,
        "text_length": len(text),
        "text": text,
    }


def find_all_files() -> list[str]:
    """Find all extractable files, including hidden directories."""
    files = []
    for root, dirs, filenames in os.walk(RAW_DIR):
        for fn in filenames:
            ext = Path(fn).suffix.lower()
            if ext in (".docx", ".doc", ".pdf", ".txt"):
                # Skip very small files
                fp = os.path.join(root, fn)
                if os.path.getsize(fp) > 1000:
                    files.append(fp)
    return files


def main():
    print("=== Stage 1a: Text Extraction ===")
    files = find_all_files()
    print(f"Found {len(files)} files to process")

    results = []
    errors = 0

    # Process with multiprocessing for speed
    with ProcessPoolExecutor(max_workers=8) as executor:
        futures = {executor.submit(process_file, f): f for f in files}
        for i, future in enumerate(as_completed(futures)):
            if (i + 1) % 50 == 0:
                print(f"  Processed {i+1}/{len(files)}...")
            try:
                result = future.result()
                if result:
                    results.append(result)
            except Exception as e:
                errors += 1

    print(f"\nExtraction complete: {len(results)} documents, {errors} errors")

    # Save individual text files and index
    index = []
    for r in results:
        # Create a safe filename
        safe_name = re.sub(r'[^\w\-.]', '_', f"{r['source']}_{r['spec']}_{r['filename']}")
        safe_name = safe_name[:200] + ".txt"
        out_path = OUTPUT_DIR / safe_name

        with open(out_path, "w", encoding="utf-8") as f:
            f.write(r["text"])

        index.append({
            "file": str(out_path),
            "source": r["source"],
            "spec": r["spec"],
            "original": r["file"],
            "text_length": r["text_length"],
        })

    # Save index
    index_path = OUTPUT_DIR / "index.json"
    with open(index_path, "w", encoding="utf-8") as f:
        json.dump(index, f, ensure_ascii=False, indent=2)

    print(f"Saved {len(index)} text files to {OUTPUT_DIR}")
    print(f"Index saved to {index_path}")

    # Stats by source
    from collections import Counter
    src_counts = Counter(r["source"] for r in index)
    total_chars = sum(r["text_length"] for r in index)
    print(f"\nBy source: {dict(src_counts)}")
    print(f"Total text: {total_chars:,} characters ({total_chars/1000:.0f}K)")


if __name__ == "__main__":
    main()
