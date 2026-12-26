import asyncio
import hashlib
import io
import logging
import random
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlparse

import httpx
import imagehash
from colorthief import ColorThief
from PIL import Image as PILImage
from PIL import ImageOps

from src.core.config import settings
from src.search.base import ImageResult
from src.storage.paths import relative_path

logger = logging.getLogger(__name__)

# Proteção contra decompression bombs (imagens gigantes disfarçadas)
PILImage.MAX_IMAGE_PIXELS = 50_000_000

_REJECTED_CONTENT_TYPES = (
    "text/html",
    "application/json",
    "text/plain",
    "application/xml",
    "text/xml",
    "image/svg+xml",
)


@dataclass(frozen=True)
class ProcessedImage:
    image_original: str
    image_large: str
    image_thumb: str
    width: int
    height: int
    dominant_colors: list[list[int]]
    phash: str


def resize_variants(img: PILImage.Image) -> dict[str, io.BytesIO]:
    if img.mode != "RGB":
        img = img.convert("RGB")

    result = {}
    for variant, max_side, quality in [
        ("original", None, 95),
        ("large", 2000, 90),
        ("thumb", 400, 80),
    ]:
        out = img.copy()
        if max_side is not None:
            out.thumbnail((max_side, max_side), PILImage.Resampling.LANCZOS)
        buf = io.BytesIO()
        out.save(buf, "JPEG", quality=quality, optimize=True)
        buf.seek(0)
        result[variant] = buf

    return result


def _synthesize_mock_bytes(mock_url: str) -> bytes:
    seed = hash(mock_url) & 0xFFFFFFFF
    rng = random.Random(seed)
    w = 1200 + rng.randint(0, 100)
    h = 900 + rng.randint(0, 100)
    color = (rng.randint(20, 220), rng.randint(20, 220), rng.randint(20, 220))
    img = PILImage.new("RGB", (w, h), color)
    draw = __import__("PIL.ImageDraw", fromlist=["ImageDraw"]).Draw(img)
    for _ in range(rng.randint(3, 10)):
        x1 = rng.randint(0, w // 2)
        y1 = rng.randint(0, h // 2)
        x2 = rng.randint(w // 2, w)
        y2 = rng.randint(h // 2, h)
        rect_color = (rng.randint(20, 220), rng.randint(20, 220), rng.randint(20, 220))
        draw.rectangle([x1, y1, x2, y2], fill=rect_color)
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=90)
    return buf.getvalue()


def _extract_palette(thumb_path: Path, img: PILImage.Image) -> list[list[int]]:
    try:
        colors = ColorThief(str(thumb_path)).get_palette(color_count=5, quality=10)
        if colors:
            return [list(c) for c in colors]
    except Exception as exc:
        logger.debug("colorthief fallback para %s: %s", thumb_path, exc)

    # Fallback para imagens monocromáticas ou de 1 cor: cor média 1x1
    try:
        avg = img.resize((1, 1)).getpixel((0, 0))
        if isinstance(avg, tuple) and len(avg) >= 3:
            return [[int(avg[0]), int(avg[1]), int(avg[2])]]
    except Exception:
        pass
    return []


def _process_raw_image_sync(
    data: bytes,
    *,
    artist_slug: str,
    known_phashes: set[str],
    source_url: str,
    images_dir: str,
    min_image_width: int,
) -> ProcessedImage | None:
    try:
        img = PILImage.open(io.BytesIO(data))
        img = ImageOps.exif_transpose(img)

        longest = max(img.width, img.height)
        shortest = min(img.width, img.height)
        if longest < min_image_width or shortest < 150:
            logger.info(
                "skip (thumbnail/banner): %s (%dx%d)",
                source_url,
                img.width,
                img.height,
            )
            return None

        if img.mode != "RGB":
            img = img.convert("RGB")

        phash = str(imagehash.phash(img))
        if phash in known_phashes:
            logger.info("skip (dedup phash): %s", source_url)
            return None

        url_hash = hashlib.sha256(source_url.encode()).hexdigest()
        variants = resize_variants(img)

        abs_dir = Path(images_dir) / artist_slug / url_hash[:2]
        abs_dir.mkdir(parents=True, exist_ok=True)

        paths: dict[str, str] = {}
        for variant, buf in variants.items():
            rel = relative_path(artist_slug, source_url, variant)
            abs_path = Path(images_dir) / rel
            abs_path.parent.mkdir(parents=True, exist_ok=True)
            abs_path.write_bytes(buf.getvalue())
            paths[variant] = rel

        thumb_abs = Path(images_dir) / paths["thumb"]
        dominant_colors = _extract_palette(thumb_abs, img)

        return ProcessedImage(
            image_original=paths["original"],
            image_large=paths["large"],
            image_thumb=paths["thumb"],
            width=img.width,
            height=img.height,
            dominant_colors=dominant_colors,
            phash=phash,
        )
    except Exception as exc:
        logger.warning("failed processing %s: %s", source_url, exc)
        return None


async def process_raw_image(
    data: bytes,
    *,
    artist_slug: str,
    known_phashes: set[str],
    source_url: str,
) -> ProcessedImage | None:
    # Copia snapshot do set para uso thread-safe no to_thread
    snapshot_phashes = set(known_phashes)
    processed = await asyncio.to_thread(
        _process_raw_image_sync,
        data,
        artist_slug=artist_slug,
        known_phashes=snapshot_phashes,
        source_url=source_url,
        images_dir=settings.images_dir,
        min_image_width=settings.min_image_width,
    )
    if processed is not None:
        known_phashes.add(processed.phash)
    return processed


def _derive_referer(page_url: str | None, image_url: str) -> str | None:
    candidate = page_url if page_url and page_url.startswith(("http://", "https://")) else image_url
    try:
        parsed = urlparse(candidate)
        if parsed.scheme in ("http", "https") and parsed.netloc:
            return f"{parsed.scheme}://{parsed.netloc}/"
    except Exception:
        return None
    return None


async def _download_bytes(
    client: httpx.AsyncClient,
    url: str,
    referer: str | None = None,
) -> bytes | None:
    max_bytes = settings.max_download_mb * 1024 * 1024
    headers: dict[str, str] = {}
    if referer:
        headers["Referer"] = referer

    async with client.stream("GET", url, headers=headers) as resp:
        resp.raise_for_status()

        content_type = resp.headers.get("Content-Type", "").lower()
        if any(bad in content_type for bad in _REJECTED_CONTENT_TYPES):
            logger.info("skip (invalid content-type %r): %s", content_type, url)
            return None

        cl_header = resp.headers.get("Content-Length")
        if cl_header:
            try:
                if int(cl_header) > max_bytes:
                    logger.info("skip (too big by Content-Length): %s", url)
                    return None
            except ValueError:
                pass

        buf = bytearray()
        async for chunk in resp.aiter_bytes(chunk_size=65536):
            buf.extend(chunk)
            if len(buf) > max_bytes:
                logger.info("skip (too big while streaming): %s", url)
                return None

        return bytes(buf)


async def process(
    result: ImageResult,
    *,
    artist_slug: str,
    known_phashes: set[str],
    client: httpx.AsyncClient,
) -> ProcessedImage | None:
    if result.image_url.startswith("mock://"):
        data = await asyncio.to_thread(_synthesize_mock_bytes, result.image_url)
        return await process_raw_image(
            data,
            artist_slug=artist_slug,
            known_phashes=known_phashes,
            source_url=result.image_url,
        )

    candidates: list[tuple[str, str | None]] = [
        (result.image_url, _derive_referer(result.page_url, result.image_url))
    ]
    if (
        result.fallback_image_url
        and result.fallback_image_url != result.image_url
        and result.fallback_image_url.startswith(("http://", "https://"))
    ):
        candidates.append((result.fallback_image_url, None))

    for download_url, referer in candidates:
        try:
            data = await _download_bytes(client, download_url, referer=referer)
            if not data:
                continue
            processed = await process_raw_image(
                data,
                artist_slug=artist_slug,
                known_phashes=known_phashes,
                source_url=result.image_url,
            )
            if processed is not None:
                return processed
        except Exception as exc:
            logger.warning("failed downloading %s: %s", download_url, exc)

    return None
