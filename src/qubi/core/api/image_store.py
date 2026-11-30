"""이미지 업로드 및 분석 보조 모듈.

업로드된 이미지를 디스크에 저장하고, PIL 메타데이터/OCR을 추출해
LLM 프롬프트에 첨부할 텍스트 컨텍스트로 변환한다.
"""

from __future__ import annotations

import base64
import io
import logging
import time
import uuid
from dataclasses import dataclass
from pathlib import Path

from PIL import Image, ImageStat
from PIL.ExifTags import TAGS

logger = logging.getLogger("qubi.image")

UPLOAD_DIR = Path(__file__).resolve().parents[4] / "data" / "uploads"
UPLOAD_DIR.mkdir(parents=True, exist_ok=True)

ALLOWED_EXT = {"png", "jpg", "jpeg", "gif", "webp", "bmp"}
MAX_BYTES = 10 * 1024 * 1024  # 10MB


@dataclass
class StoredImage:
    image_id: str
    path: Path
    filename: str
    size_bytes: int
    width: int
    height: int
    description: str


def _safe_ext(filename: str) -> str:
    ext = (filename.rsplit(".", 1)[-1] if "." in filename else "").lower()
    return ext if ext in ALLOWED_EXT else "png"


def save_image(content: bytes, filename: str) -> StoredImage:
    """이미지 바이트를 저장하고 메타데이터/요약을 산출."""
    if len(content) > MAX_BYTES:
        raise ValueError(f"파일이 너무 큽니다 ({len(content)} bytes, 최대 {MAX_BYTES})")

    img_id = str(uuid.uuid4())
    ext = _safe_ext(filename)
    safe_name = f"{img_id}.{ext}"
    out_path = UPLOAD_DIR / safe_name
    out_path.write_bytes(content)

    width = height = 0
    description = ""
    try:
        with Image.open(io.BytesIO(content)) as im:
            im.load()
            width, height = im.size
            description = _describe_image(im, ext)
    except Exception as e:  # noqa: BLE001 — 손상된 이미지여도 업로드는 받음
        logger.warning("이미지 분석 실패 (%s): %s", filename, e)
        description = "이미지 분석에 실패했습니다."

    return StoredImage(
        image_id=img_id,
        path=out_path,
        filename=filename,
        size_bytes=len(content),
        width=width,
        height=height,
        description=description,
    )


def get_image(image_id: str) -> StoredImage | None:
    """ID 로 저장된 이미지를 조회 (확장자 자동 매칭)."""
    for ext in ALLOWED_EXT:
        p = UPLOAD_DIR / f"{image_id}.{ext}"
        if p.exists():
            try:
                with Image.open(p) as im:
                    im.load()
                    width, height = im.size
                    desc = _describe_image(im, ext)
                return StoredImage(
                    image_id=image_id,
                    path=p,
                    filename=p.name,
                    size_bytes=p.stat().st_size,
                    width=width,
                    height=height,
                    description=desc,
                )
            except Exception:
                pass
    return None


def encode_data_url(image_id: str) -> str | None:
    """이미지를 OpenAI Vision 호환 data URL 로 인코딩."""
    img = get_image(image_id)
    if not img:
        return None
    ext = img.path.suffix.lstrip(".").lower()
    mime = {
        "jpg": "image/jpeg",
        "jpeg": "image/jpeg",
        "png": "image/png",
        "gif": "image/gif",
        "webp": "image/webp",
        "bmp": "image/bmp",
    }.get(ext, "image/png")
    b64 = base64.b64encode(img.path.read_bytes()).decode()
    return f"data:{mime};base64,{b64}"


def _describe_image(im: Image.Image, ext: str) -> str:
    """LLM 프롬프트에 넣을 자연어 메타 요약."""
    width, height = im.size
    mode = im.mode
    aspect = "가로형" if width > height else ("세로형" if height > width else "정사각")
    parts: list[str] = [
        f"형식={ext.upper()}",
        f"크기={width}x{height}px ({aspect})",
        f"색상모드={mode}",
    ]

    # EXIF
    try:
        exif = getattr(im, "_getexif", lambda: None)()
        if exif:
            tags: dict[str, str] = {}
            for tid, val in exif.items():
                name = TAGS.get(tid, str(tid))
                if name in {"Make", "Model", "DateTime", "Software", "GPSInfo"}:
                    tags[name] = str(val)[:80]
            if tags:
                parts.append("EXIF=" + ", ".join(f"{k}:{v}" for k, v in tags.items()))
    except Exception:
        pass

    # 색상 통계 (이미지가 그래프인지 사진인지 구분에 도움)
    try:
        rgb = im.convert("RGB")
        stat = ImageStat.Stat(rgb)
        mean = stat.mean  # [R,G,B]
        stddev = stat.stddev
        avg = sum(mean) / 3.0
        contrast = sum(stddev) / 3.0
        tone = (
            "밝음" if avg > 180 else
            "어두움" if avg < 80 else
            "중간 톤"
        )
        complexity = (
            "고대비/높은 정보량" if contrast > 70 else
            "저대비/단조로움" if contrast < 25 else
            "중간 대비"
        )
        parts.append(f"평균밝기={avg:.0f}, 대비={contrast:.0f} ({tone}, {complexity})")
    except Exception:
        pass

    # OCR 시도 (pytesseract 가 있으면)
    try:
        import pytesseract  # type: ignore

        text = pytesseract.image_to_string(im, lang="kor+eng").strip()
        if text:
            parts.append("OCR 텍스트: " + text[:600].replace("\n", " "))
    except Exception:
        pass

    return " | ".join(parts)


def cleanup_old(max_age_days: int = 30) -> int:
    """30일 이상 된 업로드 파일 정리 (운영용)."""
    cutoff = time.time() - max_age_days * 86400
    removed = 0
    for f in UPLOAD_DIR.glob("*"):
        try:
            if f.is_file() and f.stat().st_mtime < cutoff:
                f.unlink()
                removed += 1
        except Exception:
            pass
    return removed
