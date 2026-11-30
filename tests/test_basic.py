#!/usr/bin/env python3
"""Basic unit tests - no heavy dependencies."""
import sys
import time
import tempfile
import os

sys.path.insert(0, str(__import__('pathlib').Path(__file__).parent.parent / 'src'))

t0 = time.time()
errors = []

# Test 1: CrawlManifest
try:
    from qubi.core.data.crawler import CrawlManifest, CORE_3GPP_SPECS, CORE_IETF_RFCS
    m = CrawlManifest()
    assert m.is_new_or_updated("k1", 100)
    m.mark_downloaded("k1", "/p", 100, "h")
    assert not m.is_new_or_updated("k1", 100)
    assert m.is_new_or_updated("k1", 200)
    assert len(CORE_3GPP_SPECS) > 30
    assert len(CORE_IETF_RFCS) > 20
    print(f"[PASS] Crawler manifest tests")
except Exception as e:
    errors.append(f"Crawler: {e}")
    print(f"[FAIL] Crawler: {e}")

# Test 2: Parser
try:
    from qubi.core.data.parser import DocumentParser
    with tempfile.NamedTemporaryFile(mode='w', suffix='.txt', delete=False) as f:
        f.write("1 Introduction\nThis is the introduction text.\n\n2 Methods\nThis is the methods.\n")
        tf = f.name
    parser = DocumentParser()
    r = parser.parse(tf)
    assert r.content, "Content should not be empty"
    assert len(r.sections) >= 2, f"Expected >= 2 sections, got {len(r.sections)}"
    os.unlink(tf)

    info = parser._extract_spec_info("38211-h70.zip")
    assert info["spec"] == "38.211"
    assert info["release"] == 17
    print(f"[PASS] Parser tests")
except Exception as e:
    errors.append(f"Parser: {e}")
    print(f"[FAIL] Parser: {e}")

# Test 3: Chunker
try:
    from qubi.core.data.chunker import DocumentChunker, ChunkStrategy

    # Short doc
    chunker = DocumentChunker(chunk_size=512)
    doc = {
        'title': 'T', 'content': 'Short document content here for testing.',
        'sections': [], 'tables': [], 'doc_type': '3gpp',
        'source_path': '/test.txt', 'metadata': {},
    }
    chunks = chunker.chunk(doc)
    assert len(chunks) >= 1, f"Expected >= 1 chunk, got {len(chunks)}"

    # Section based
    sections = [
        {'number': '4.1', 'title': 'Cell Search', 'content': 'PSS and SSS detection method.', 'depth': 1},
        {'number': '4.2', 'title': 'RA Procedure', 'content': '4-step RACH procedure used.', 'depth': 1},
    ]
    doc2 = {
        'title': 'T', 'content': 'Full content', 'sections': sections,
        'tables': [], 'doc_type': '3gpp', 'source_path': '/t', 'metadata': {},
    }
    chunks2 = chunker.chunk(doc2)
    assert len(chunks2) >= 2, f"Expected >= 2 section chunks, got {len(chunks2)}"

    # Long doc
    chunker2 = DocumentChunker(chunk_size=50, min_chunk_size=3)
    long_text = ' '.join([f'Sentence number {i} here.' for i in range(100)])
    doc3 = {
        'title': 'T', 'content': long_text, 'sections': [], 'tables': [],
        'doc_type': '', 'source_path': '/t', 'metadata': {},
    }
    chunks3 = chunker2.chunk(doc3)
    assert len(chunks3) > 1, f"Expected > 1 chunk for long doc, got {len(chunks3)}"

    # Unique IDs
    ids = [c.chunk_id for c in chunks3]
    assert len(ids) == len(set(ids)), "Chunk IDs should be unique"

    # Fixed size
    chunker3 = DocumentChunker(strategy=ChunkStrategy.FIXED_SIZE, chunk_size=50, min_chunk_size=3)
    doc4 = {
        'title': 'T', 'content': ' '.join(['Word'] * 200),
        'sections': [], 'tables': [], 'doc_type': '', 'source_path': '/t', 'metadata': {},
    }
    chunks4 = chunker3.chunk(doc4)
    assert len(chunks4) > 1, f"Fixed size should split, got {len(chunks4)}"

    print(f"[PASS] Chunker tests")
except Exception as e:
    errors.append(f"Chunker: {e}")
    print(f"[FAIL] Chunker: {e}")

elapsed = time.time() - t0
if errors:
    print(f"\n{len(errors)} FAILURES in {elapsed:.1f}s")
    for e in errors:
        print(f"  - {e}")
    sys.exit(1)
else:
    print(f"\nALL BASIC TESTS PASSED in {elapsed:.1f}s")
    sys.exit(0)
