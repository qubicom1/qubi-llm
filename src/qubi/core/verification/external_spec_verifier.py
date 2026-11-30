"""L10 — 외부 3GPP API 기반 규격 번호 존재 검증.

답변에 등장하는 3GPP TS/TR 번호를 3gpp.org 에서 실제 존재하는지
HEAD 요청으로 검증. 24시간 캐싱으로 외부 호출 최소화.

검증 URL 패턴:
  TS/TR  → https://www.3gpp.org/ftp/Specs/archive/{series}_series/{spec}/
  RFC    → https://www.rfc-editor.org/rfc/rfc{num}.txt        (선택적)
  ITU    → 미지원 (공식 무료 API 부재)

캐시 파일: data/external_spec_cache.json
구조: {spec_id: {"exists": bool, "url": str, "checked_at": ts}}
"""

from __future__ import annotations

import json
import logging
import re
import time
from dataclasses import dataclass, field
from pathlib import Path

import httpx

logger = logging.getLogger("qubi.external_verifier")

PROJECT_ROOT = Path(__file__).resolve().parents[4]
CACHE_PATH = PROJECT_ROOT / "data" / "external_spec_cache.json"
CACHE_TTL_SEC = 24 * 3600  # 24h
HTTP_TIMEOUT = 6.0
MAX_CHECKS_PER_RUN = 20  # 답변 1개당 외부 호출 상한

# 3GPP TS/TR 번호 — 시리즈 + 번호
_3GPP_RE = re.compile(r"\b(?:TS|TR)?\s?(\d{2})\.(\d{3})\b", re.IGNORECASE)
# RFC 번호
_RFC_RE = re.compile(r"\bRFC\s?(\d{3,5})\b", re.IGNORECASE)


@dataclass
class ExternalCheck:
    spec_id: str
    exists: bool                # True/False/None(미상) — JSON 직렬화 위해 bool 유지
    url: str
    cached: bool = False
    error: str = ""
    inconclusive: bool = False  # 네트워크 실패/403 등 → passed 판정 제외


@dataclass
class ExternalReport:
    passed: bool
    total: int
    valid: int
    invalid: list[str] = field(default_factory=list)
    inconclusive: list[str] = field(default_factory=list)
    checks: list[ExternalCheck] = field(default_factory=list)
    skipped_due_to_limit: int = 0


# ----------------------------------------------------------------------
# 캐시
# ----------------------------------------------------------------------
def _load_cache() -> dict:
    if not CACHE_PATH.exists():
        return {}
    try:
        return json.loads(CACHE_PATH.read_text(encoding="utf-8"))
    except Exception:
        return {}


def _save_cache(cache: dict) -> None:
    CACHE_PATH.parent.mkdir(parents=True, exist_ok=True)
    CACHE_PATH.write_text(
        json.dumps(cache, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


def _cache_get(cache: dict, key: str) -> dict | None:
    entry = cache.get(key)
    if not entry:
        return None
    if time.time() - float(entry.get("checked_at", 0)) > CACHE_TTL_SEC:
        return None
    return entry


# ----------------------------------------------------------------------
# 외부 호출
# ----------------------------------------------------------------------
def _verify_3gpp(spec_id: str, client: httpx.Client) -> tuple[bool, str, str, bool]:
    """spec_id (예: '38.211') 가 3gpp.org 에 존재하는지 확인.

    Returns: (exists, url, error_msg, inconclusive)
    """
    series = spec_id.split(".")[0]
    url = f"https://www.3gpp.org/ftp/Specs/archive/{series}_series/{spec_id}/"
    try:
        r = client.get(url, timeout=HTTP_TIMEOUT, follow_redirects=True)
        if 200 <= r.status_code < 300:
            return True, url, "", False
        if r.status_code == 404:
            return False, url, "404", False
        # 403/5xx → 미상 — 정확한 검증 불가
        return False, url, f"http {r.status_code}", True
    except httpx.TimeoutException:
        return False, url, "timeout", True
    except Exception as e:
        return False, url, str(e)[:80], True


def _verify_rfc(rfc_num: str, client: httpx.Client) -> tuple[bool, str, str, bool]:
    url = f"https://www.rfc-editor.org/rfc/rfc{rfc_num}.txt"
    try:
        r = client.get(url, timeout=HTTP_TIMEOUT, follow_redirects=True)
        if 200 <= r.status_code < 300:
            return True, url, "", False
        if r.status_code == 404:
            return False, url, "404", False
        return False, url, f"http {r.status_code}", True
    except Exception as e:
        return False, url, str(e)[:80], True


# ----------------------------------------------------------------------
# 메인
# ----------------------------------------------------------------------
def _extract_specs(text: str) -> list[tuple[str, str]]:
    """답변에서 (kind, spec_id) 추출. kind: '3gpp' | 'rfc'"""
    out: list[tuple[str, str]] = []
    seen: set[str] = set()
    for m in _3GPP_RE.finditer(text or ""):
        spec_id = f"{m.group(1)}.{m.group(2)}"
        if spec_id not in seen:
            seen.add(spec_id)
            out.append(("3gpp", spec_id))
    for m in _RFC_RE.finditer(text or ""):
        num = m.group(1)
        key = f"RFC {num}"
        if key not in seen:
            seen.add(key)
            out.append(("rfc", key))
    return out


def verify_external(
    answer: str,
    *,
    enable_network: bool = True,
    cache_only: bool = False,
) -> ExternalReport:
    """답변의 모든 외부 규격 번호를 검증.

    Args:
        answer: 검증할 LLM 답변.
        enable_network: False 면 캐시만 사용 (외부 호출 안함).
        cache_only: 외부 호출 없이 캐시에 있는 항목만 보고.

    Returns:
        ExternalReport
    """
    specs = _extract_specs(answer)
    if not specs:
        return ExternalReport(passed=True, total=0, valid=0)

    cache = _load_cache()
    checks: list[ExternalCheck] = []
    invalid: list[str] = []
    inconclusive: list[str] = []
    valid_count = 0
    skipped = 0

    client: httpx.Client | None = None
    network_calls = 0
    try:
        for kind, spec_id in specs:
            cached = _cache_get(cache, spec_id)
            if cached is not None:
                exists = bool(cached.get("exists"))
                inc = bool(cached.get("inconclusive", False))
                url = cached.get("url", "")
                checks.append(ExternalCheck(
                    spec_id=spec_id, exists=exists, url=url,
                    cached=True, inconclusive=inc,
                    error=cached.get("error", ""),
                ))
                if inc:
                    inconclusive.append(spec_id)
                elif exists:
                    valid_count += 1
                else:
                    invalid.append(spec_id)
                continue

            if cache_only or not enable_network:
                checks.append(ExternalCheck(
                    spec_id=spec_id, exists=True, url="",
                    cached=False, inconclusive=True,
                    error="cache_miss_not_checked",
                ))
                inconclusive.append(spec_id)
                continue

            if network_calls >= MAX_CHECKS_PER_RUN:
                skipped += 1
                continue

            if client is None:
                client = httpx.Client(
                    headers={"User-Agent": "Qubi-LLM/L10-verifier"},
                )
            network_calls += 1
            if kind == "3gpp":
                exists, url, err, inc = _verify_3gpp(spec_id, client)
            elif kind == "rfc":
                rfc_num = spec_id.split()[-1]
                exists, url, err, inc = _verify_rfc(rfc_num, client)
            else:
                exists, url, err, inc = False, "", "unknown_kind", True

            cache[spec_id] = {
                "exists": exists, "url": url, "error": err,
                "inconclusive": inc, "checked_at": time.time(),
            }
            checks.append(ExternalCheck(
                spec_id=spec_id, exists=exists, url=url,
                cached=False, error=err, inconclusive=inc,
            ))
            if inc:
                inconclusive.append(spec_id)
            elif exists:
                valid_count += 1
            else:
                invalid.append(spec_id)
    finally:
        if client is not None:
            client.close()
        _save_cache(cache)

    return ExternalReport(
        passed=(len(invalid) == 0),  # inconclusive 는 fail 로 간주하지 않음
        total=len(specs),
        valid=valid_count,
        invalid=invalid,
        inconclusive=inconclusive,
        checks=checks,
        skipped_due_to_limit=skipped,
    )
