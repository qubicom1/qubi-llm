#!/usr/bin/env python3
"""Distillation 데이터셋 버전 관리 — 동결(freeze) / 풀(pool) 분리.

배경 (최종 지시):
- distillation cron 은 계속 `data/distillation/<category>.jsonl` 에 누적(append).
- 특정 시점의 누적분을 불변(immutable) 스냅샷 `distillation_vN.jsonl` 로 동결.
- 동결 이후 새로 누적된 건은 `distillation_pool.jsonl` 로 분리 적재(파생 파일).
- 다음 학습 시점에 pool → distillation_v{N+1}.jsonl 로 다시 동결.

핵심 불변식:
- 동결 jsonl 은 생성 후 read-only(444). 절대 수정/append 안 함.
- pool = (현재 모든 카테고리 jsonl 라인) − (지금까지 동결된 모든 qid). 언제든 재생성 가능.
- qid(question_id) 기준 dedup. 카테고리 파일은 qid 멱등이라 중복은 거의 없으나 안전하게 처리.

서브커맨드:
    freeze <version>   현재 미동결 누적분을 distillation_<version>.jsonl 로 동결
    build-pool         distillation_pool.jsonl 재생성 (동결분 제외한 잔여 누적)
    status             동결 버전 목록 / 카운트 / 현재 pool 규모 출력

사용 예:
    python3 scripts/distill/versioning.py freeze v1
    python3 scripts/distill/versioning.py build-pool
    python3 scripts/distill/versioning.py status
"""

from __future__ import annotations

import argparse
import glob
import json
import os
import sys
import time
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]
DIST_DIR = PROJECT_ROOT / "data" / "distillation"
POOL_FILE = DIST_DIR / "distillation_pool.jsonl"

# 동결/파생 산출물은 카테고리 소스 파일이 아니므로 스캔에서 제외
NON_CATEGORY = {"kb_prefilter_cache.jsonl", "distillation_pool.jsonl"}


def _category_files() -> list[Path]:
    """현재 distillation 카테고리 출력 jsonl 목록 (동결/파생/캐시 제외)."""
    out = []
    for p in sorted(DIST_DIR.glob("*.jsonl")):
        name = p.name
        if name in NON_CATEGORY:
            continue
        if name.startswith("distillation_v"):  # 동결 스냅샷 제외
            continue
        out.append(p)
    return out


def _manifest_path(version: str) -> Path:
    return DIST_DIR / f"distillation_{version}.manifest.json"


def _snapshot_path(version: str) -> Path:
    return DIST_DIR / f"distillation_{version}.jsonl"


def _frozen_qids() -> tuple[set[str], list[dict]]:
    """지금까지 동결된 모든 버전의 qid 합집합 + 매니페스트 메타 목록."""
    qids: set[str] = set()
    metas: list[dict] = []
    for mp in sorted(DIST_DIR.glob("distillation_v*.manifest.json")):
        try:
            meta = json.loads(mp.read_text(encoding="utf-8"))
            qids.update(meta.get("question_ids", []))
            metas.append({k: v for k, v in meta.items() if k != "question_ids"})
        except Exception as e:
            print(f"  ⚠ 매니페스트 읽기 실패 {mp.name}: {e}", file=sys.stderr)
    return qids, metas


def _iter_category_lines():
    """(qid, category, raw_line) 제너레이터. qid 없는 라인은 skip."""
    for f in _category_files():
        with f.open(encoding="utf-8") as fh:
            for raw in fh:
                raw = raw.rstrip("\n")
                if not raw.strip():
                    continue
                try:
                    obj = json.loads(raw)
                except Exception:
                    continue
                qid = obj.get("question_id")
                if not qid:
                    continue
                yield qid, obj.get("category", f.stem), raw


def cmd_freeze(version: str) -> int:
    if not version.startswith("v"):
        version = "v" + version
    snap = _snapshot_path(version)
    man = _manifest_path(version)
    if snap.exists() or man.exists():
        print(f"❌ {version} 이미 존재 — 동결은 불변. 덮어쓰기 거부.\n   {snap}\n   {man}",
              file=sys.stderr)
        return 1

    already, _ = _frozen_qids()
    print(f"이미 동결된 qid: {len(already)}")

    seen: set[str] = set()
    by_cat: dict[str, int] = {}
    n = dup = 0
    new_qids: list[str] = []
    with snap.open("w", encoding="utf-8") as out:
        for qid, cat, raw in _iter_category_lines():
            if qid in already:        # 이전 버전에서 이미 동결됨 → pool 아님
                continue
            if qid in seen:           # 이번 스냅샷 내 중복
                dup += 1
                continue
            seen.add(qid)
            out.write(raw + "\n")
            new_qids.append(qid)
            by_cat[cat] = by_cat.get(cat, 0) + 1
            n += 1

    if n == 0:
        snap.unlink(missing_ok=True)
        print("동결할 신규 누적분이 없습니다 (pool 비어있음).")
        return 0

    manifest = {
        "version": version,
        "frozen_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "total": n,
        "duplicates_skipped": dup,
        "by_category": dict(sorted(by_cat.items())),
        "source_files": [f.name for f in _category_files()],
        "question_ids": sorted(new_qids),
    }
    man.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")

    # 불변성 강제: 스냅샷 read-only
    os.chmod(snap, 0o444)
    print(f"✅ 동결 완료: {snap.name}")
    print(f"   건수 {n} (중복 skip {dup}), read-only 설정")
    print(f"   매니페스트: {man.name}")
    print("   카테고리별:")
    for c, v in sorted(by_cat.items()):
        print(f"     {c:<26} {v}")
    return 0


def cmd_build_pool() -> int:
    frozen, metas = _frozen_qids()
    print(f"동결된 qid 합집합: {len(frozen)} (버전 {len(metas)}개)")

    seen: set[str] = set()
    by_cat: dict[str, int] = {}
    n = 0
    tmp = POOL_FILE.with_suffix(".jsonl.tmp")
    with tmp.open("w", encoding="utf-8") as out:
        for qid, cat, raw in _iter_category_lines():
            if qid in frozen or qid in seen:
                continue
            seen.add(qid)
            out.write(raw + "\n")
            by_cat[cat] = by_cat.get(cat, 0) + 1
            n += 1
    tmp.replace(POOL_FILE)  # 원자적 교체
    print(f"✅ pool 재생성: {POOL_FILE.name} — {n} 건 (동결 이후 누적분)")
    if by_cat:
        for c, v in sorted(by_cat.items()):
            print(f"     {c:<26} {v}")
    return 0


def cmd_status() -> int:
    frozen, metas = _frozen_qids()
    total_cat = sum(1 for _ in _iter_category_lines())
    print("=== Distillation 버전 현황 ===")
    print(f"카테고리 파일 총 누적: {total_cat}")
    print(f"동결 버전: {len(metas)}")
    for m in metas:
        print(f"  - {m.get('version')}: {m.get('total')} 건 (frozen_at {m.get('frozen_at')})")
    print(f"동결된 qid 합집합: {len(frozen)}")
    pool_n = sum(1 for _ in POOL_FILE.open(encoding="utf-8")) if POOL_FILE.exists() else 0
    print(f"현재 pool({POOL_FILE.name}): {pool_n} 건"
          + ("" if POOL_FILE.exists() else "  (아직 build-pool 안 함)"))
    print(f"미동결 누적 추정(파일−동결): {total_cat - len(frozen)}")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    pf = sub.add_parser("freeze", help="현재 미동결 누적분을 vN 으로 동결")
    pf.add_argument("version", help="버전 라벨 (예: v1, v2)")
    sub.add_parser("build-pool", help="distillation_pool.jsonl 재생성")
    sub.add_parser("status", help="버전 현황 출력")
    args = ap.parse_args()

    if not DIST_DIR.exists():
        print(f"❌ {DIST_DIR} 없음", file=sys.stderr)
        return 1

    if args.cmd == "freeze":
        return cmd_freeze(args.version)
    if args.cmd == "build-pool":
        return cmd_build_pool()
    if args.cmd == "status":
        return cmd_status()
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
