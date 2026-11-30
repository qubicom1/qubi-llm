#!/usr/bin/env python3
"""Stage 1 (v2): Clean and quality-filter existing telecom Q&A dataset."""

import json
import re
import hashlib
from pathlib import Path
from collections import Counter

INPUT_PATH = Path("data/training/telecom_qa_dataset.jsonl")
OUTPUT_PATH = Path("data/training/telecom_qa_cleaned.jsonl")
STATS_PATH = Path("data/training/cleaning_stats.json")

# Quality thresholds
MIN_INSTRUCTION_LEN = 20
MIN_OUTPUT_LEN = 80
MAX_OUTPUT_LEN = 8000
MIN_KOREAN_RATIO = 0.05  # At least 5% Korean chars (for Korean Q&A)

# Garbled text patterns - mixed encoding artifacts
GARBLED_PATTERNS = [
    r'무버ILITY',           # MOBILITY encoding issue
    r'[가-힣]+[A-Z]{3,}[가-힣]+',  # Korean-ENGLISH-Korean mixed garble
    r'[\x00-\x08\x0b\x0c\x0e-\x1f]',  # Control characters
    r'(?:�|ï¿½|â€™|â€œ|â€)',  # UTF-8 decoding artifacts
    r'(.)\1{10,}',          # Character repeated 10+ times
    r'(?:={10,}|_{10,}|-{10,})',  # Long separator lines
]

# Low quality indicators
LOW_QUALITY_PATTERNS = [
    r'^(?:네|예|아니오|맞습니다|그렇습니다)[.\s]*$',  # Too-short affirmative answers
    r'(?:I cannot|I don\'t have|I\'m not sure|잘 모르겠)',  # Refusal/uncertainty
    r'(?:위의|위에서|위 텍스트|위 문서|위 내용).*(?:에 따르면|에서)',  # References to "above text" (artifact)
    r'^\s*(?:TODO|FIXME|TBD)',  # Placeholder text
]

# High value keywords for telecom domain
TELECOM_KEYWORDS = [
    '3GPP', '5G', 'NR', 'LTE', 'gNB', 'eNB', 'UE', 'AMF', 'SMF', 'UPF',
    'PDCP', 'RLC', 'MAC', 'PHY', 'RRC', 'NAS', 'NGAP', 'XnAP', 'F1AP',
    'SSB', 'CORESET', 'BWP', 'HARQ', 'CSI', 'MIMO', 'beamforming',
    'handover', 'registration', 'PDU', 'QoS', '5QI', 'S-NSSAI',
    'RSRP', 'RSRQ', 'SINR', 'CQI', 'MCS', 'BLER', 'throughput',
    'O-RAN', 'RIC', 'xApp', 'fronthaul', 'midhaul', 'backhaul',
    'path loss', 'link budget', 'EIRP', 'antenna gain', 'dBm', 'dB',
    'carrier aggregation', 'dual connectivity', 'network slicing',
    'TS 23', 'TS 36', 'TS 38', 'RFC', 'ITU-R',
    '주파수', '대역폭', '기지국', '단말', '핸드오버', '등록', '세션',
    '프로토콜', '인터페이스', '아키텍처', '네트워크', '슬라이싱',
]


def has_garbled_text(text: str) -> bool:
    """Check if text contains garbled/encoding artifacts."""
    for pattern in GARBLED_PATTERNS:
        if re.search(pattern, text):
            return True
    return False


def is_low_quality(instruction: str, output: str) -> bool:
    """Check if Q&A pair is low quality."""
    for pattern in LOW_QUALITY_PATTERNS:
        if re.search(pattern, output, re.IGNORECASE):
            return True

    # Check for excessive repetition in output
    words = output.split()
    if len(words) > 10:
        word_counts = Counter(words)
        most_common_ratio = word_counts.most_common(1)[0][1] / len(words)
        if most_common_ratio > 0.3:  # Single word is 30%+ of output
            return True

    return False


def compute_quality_score(instruction: str, output: str) -> float:
    """Compute quality score (0-1) for a Q&A pair."""
    score = 0.0
    combined = instruction + " " + output

    # Length scoring (longer, more detailed answers score higher)
    if len(output) > 200:
        score += 0.15
    if len(output) > 500:
        score += 0.10
    if len(output) > 1000:
        score += 0.05

    # Telecom keyword density
    keyword_count = sum(1 for kw in TELECOM_KEYWORDS if kw.lower() in combined.lower())
    keyword_score = min(keyword_count / 8, 1.0) * 0.3  # Max 0.3 from keywords
    score += keyword_score

    # Has specific references (출처, TS, RFC, etc.)
    if re.search(r'(?:출처|TS\s*\d|RFC\s*\d|3GPP|spec)', combined, re.IGNORECASE):
        score += 0.1

    # Question diversity (has question mark, technical terms)
    if '?' in instruction or '?' in instruction:
        score += 0.05

    # Has structured content (bullet points, numbered lists, formulas)
    if re.search(r'(?:\d+[.)]|\-\s|•|※|→|=)', output):
        score += 0.1

    # Has calculations or formulas
    if re.search(r'(?:=\s*\d|dB|MHz|GHz|msec|ms\b|Gbps|Mbps)', output):
        score += 0.1

    # Penalize very short outputs
    if len(output) < 150:
        score -= 0.15

    return min(max(score, 0.0), 1.0)


def normalize_text(text: str) -> str:
    """Normalize text - fix common encoding issues."""
    # Fix common garbled Korean-English mixes
    fixes = {
        '무버ILITY': 'Mobility (이동성)',
        '시그널LING': 'Signalling (시그널링)',
    }
    for old, new in fixes.items():
        text = text.replace(old, new)

    # Normalize whitespace
    text = re.sub(r'\n{3,}', '\n\n', text)
    text = re.sub(r'[ \t]{3,}', ' ', text)

    return text.strip()


def deduplicate_by_similarity(data: list[dict]) -> list[dict]:
    """Remove near-duplicate entries based on instruction similarity."""
    seen_hashes = set()
    unique = []

    for item in data:
        # Normalize for comparison: lowercase, remove spaces/punctuation
        norm_inst = re.sub(r'[^\w가-힣]', '', item['instruction'].lower())
        # Use first 100 chars for fuzzy dedup
        short_hash = hashlib.md5(norm_inst[:100].encode()).hexdigest()

        if short_hash not in seen_hashes:
            seen_hashes.add(short_hash)
            unique.append(item)

    return unique


def main():
    print("=" * 60)
    print("Stage 1 (v2): Dataset Cleaning & Quality Filtering")
    print("=" * 60)

    # Load data
    data = []
    with open(INPUT_PATH, 'r', encoding='utf-8') as f:
        for line in f:
            line = line.strip()
            if line:
                try:
                    data.append(json.loads(line))
                except json.JSONDecodeError:
                    continue

    print(f"Loaded {len(data)} raw Q&A pairs")

    stats = {
        'total_raw': len(data),
        'removed_garbled': 0,
        'removed_too_short': 0,
        'removed_low_quality': 0,
        'removed_duplicate': 0,
        'removed_no_fields': 0,
    }

    # Step 1: Basic field validation
    valid = []
    for item in data:
        if 'instruction' in item and 'output' in item:
            valid.append(item)
        else:
            stats['removed_no_fields'] += 1
    print(f"  After field validation: {len(valid)}")

    # Step 2: Remove garbled text
    clean = []
    for item in valid:
        if has_garbled_text(item['instruction']) or has_garbled_text(item['output']):
            # Try to fix first
            item['instruction'] = normalize_text(item['instruction'])
            item['output'] = normalize_text(item['output'])
            # Re-check after fix
            if has_garbled_text(item['instruction']) or has_garbled_text(item['output']):
                stats['removed_garbled'] += 1
                continue
        else:
            item['instruction'] = normalize_text(item['instruction'])
            item['output'] = normalize_text(item['output'])
        clean.append(item)
    print(f"  After garbled text removal: {len(clean)}")

    # Step 3: Length filtering
    length_ok = []
    for item in clean:
        if len(item['instruction']) < MIN_INSTRUCTION_LEN:
            stats['removed_too_short'] += 1
        elif len(item['output']) < MIN_OUTPUT_LEN:
            stats['removed_too_short'] += 1
        elif len(item['output']) > MAX_OUTPUT_LEN:
            stats['removed_too_short'] += 1
        else:
            length_ok.append(item)
    print(f"  After length filtering: {len(length_ok)}")

    # Step 4: Low quality removal
    quality_ok = []
    for item in length_ok:
        if is_low_quality(item['instruction'], item['output']):
            stats['removed_low_quality'] += 1
        else:
            quality_ok.append(item)
    print(f"  After quality filtering: {len(quality_ok)}")

    # Step 5: Quality scoring
    scored = []
    for item in quality_ok:
        score = compute_quality_score(item['instruction'], item['output'])
        item['_quality_score'] = score
        scored.append(item)

    # Remove bottom 10% by quality score
    scored.sort(key=lambda x: x['_quality_score'], reverse=True)
    cutoff_idx = int(len(scored) * 0.90)
    quality_filtered = scored[:cutoff_idx]
    stats['removed_low_quality'] += len(scored) - cutoff_idx
    print(f"  After quality score filtering (top 90%): {len(quality_filtered)}")

    # Step 6: Deduplication
    deduped = deduplicate_by_similarity(quality_filtered)
    stats['removed_duplicate'] = len(quality_filtered) - len(deduped)
    print(f"  After deduplication: {len(deduped)}")

    # Remove internal scoring field
    for item in deduped:
        item.pop('_quality_score', None)

    stats['total_clean'] = len(deduped)
    stats['retention_rate'] = f"{len(deduped)/len(data)*100:.1f}%"

    # Save cleaned dataset
    with open(OUTPUT_PATH, 'w', encoding='utf-8') as f:
        for item in deduped:
            f.write(json.dumps(item, ensure_ascii=False) + '\n')

    # Save stats
    with open(STATS_PATH, 'w', encoding='utf-8') as f:
        json.dump(stats, f, ensure_ascii=False, indent=2)

    # Print summary
    print(f"\n{'='*60}")
    print("Cleaning Summary")
    print(f"{'='*60}")
    print(f"  Raw input:           {stats['total_raw']:,}")
    print(f"  Removed (garbled):   {stats['removed_garbled']:,}")
    print(f"  Removed (too short): {stats['removed_too_short']:,}")
    print(f"  Removed (low qual):  {stats['removed_low_quality']:,}")
    print(f"  Removed (duplicate): {stats['removed_duplicate']:,}")
    print(f"  Final clean:         {stats['total_clean']:,}")
    print(f"  Retention rate:      {stats['retention_rate']}")
    print(f"\n  Saved to: {OUTPUT_PATH}")

    # Quality distribution
    scores = [compute_quality_score(item['instruction'], item['output']) for item in deduped]
    avg_score = sum(scores) / len(scores) if scores else 0
    print(f"  Average quality score: {avg_score:.3f}")


if __name__ == '__main__':
    main()
