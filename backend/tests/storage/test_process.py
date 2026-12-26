import io
import shutil
import tempfile
from pathlib import Path

import httpx
import pytest
import respx
from httpx import AsyncClient
from PIL import Image

from src.search.base import ImageResult


def _jpeg_bytes(w: int, h: int, color: tuple[int, int, int] = (80, 120, 160)) -> bytes:
    img = Image.new("RGB", (w, h), color)
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=90)
    return buf.getvalue()


@pytest.mark.asyncio
class TestProcessMock:
    async def test_process_mock_url(self, monkeypatch):
        from src.storage.images import process

        tmp_dir = Path(tempfile.mkdtemp())

        import src.core.config as cfg
        monkeypatch.setattr(cfg.settings, "images_dir", str(tmp_dir))

        try:
            result = ImageResult(
                image_url="mock://abc/0.jpg",
                title="Test",
                page_url=None,
                width=1200,
                height=900,
            )
            known: set[str] = set()
            async with AsyncClient() as client:
                processed = await process(
                    result, artist_slug="egon-schiele",
                    known_phashes=known, client=client,
                )
            assert processed is not None
            assert processed.image_original.startswith("egon-schiele/")
            assert processed.image_thumb.startswith("egon-schiele/")
            assert processed.image_large.startswith("egon-schiele/")
            assert len(processed.dominant_colors) >= 1
            assert processed.phash is not None
            assert processed.phash in known
        finally:
            shutil.rmtree(tmp_dir, ignore_errors=True)


@pytest.mark.asyncio
class TestProcessDedup:
    async def test_dedup_returns_none_on_same_phash(self, monkeypatch):
        from src.storage.images import process

        tmp_dir = Path(tempfile.mkdtemp())

        import src.core.config as cfg
        monkeypatch.setattr(cfg.settings, "images_dir", str(tmp_dir))

        try:
            result = ImageResult(
                image_url="mock://abc/0.jpg",
                title="Test",
                page_url=None,
                width=1200,
                height=900,
            )
            known: set[str] = set()
            async with AsyncClient() as client:
                p1 = await process(
                    result, artist_slug="x", known_phashes=known,
                    client=client,
                )
                assert p1 is not None
                p2 = await process(
                    result, artist_slug="x", known_phashes=known,
                    client=client,
                )
                assert p2 is None
        finally:
            shutil.rmtree(tmp_dir, ignore_errors=True)


@pytest.mark.asyncio
class TestProcessDownloadResilience:
    async def test_falls_back_to_thumbnail_when_original_fails(self, monkeypatch):
        import src.core.config as cfg
        from src.storage.images import process

        tmp_dir = Path(tempfile.mkdtemp())
        monkeypatch.setattr(cfg.settings, "images_dir", str(tmp_dir))
        monkeypatch.setattr(cfg.settings, "min_image_width", 400)

        try:
            result = ImageResult(
                image_url="https://blocked.example/full.jpg",
                title="Portrait",
                page_url="https://blocked.example/work/1",
                width=1200,
                height=1600,
                fallback_image_url="https://imgs.search.brave.com/thumb.jpg",
            )
            with respx.mock(assert_all_called=False) as mock:
                mock.get("https://blocked.example/full.jpg").mock(
                    return_value=httpx.Response(403)
                )
                mock.get("https://imgs.search.brave.com/thumb.jpg").mock(
                    return_value=httpx.Response(
                        200,
                        content=_jpeg_bytes(500, 700),
                        headers={"Content-Type": "image/jpeg"},
                    )
                )
                async with AsyncClient() as client:
                    processed = await process(
                        result, artist_slug="ludovic-dubois", known_phashes=set(), client=client
                    )

            assert processed is not None
            assert processed.width == 500
            assert processed.height == 700
        finally:
            shutil.rmtree(tmp_dir, ignore_errors=True)

    async def test_accepts_portrait_with_height_ge_min_width(self, monkeypatch):
        import src.core.config as cfg
        from src.storage.images import process_raw_image

        tmp_dir = Path(tempfile.mkdtemp())
        monkeypatch.setattr(cfg.settings, "images_dir", str(tmp_dir))
        monkeypatch.setattr(cfg.settings, "min_image_width", 400)

        try:
            processed = await process_raw_image(
                _jpeg_bytes(320, 600),
                artist_slug="portrait-artist",
                known_phashes=set(),
                source_url="https://example.com/portrait.jpg",
            )
            assert processed is not None
            assert processed.width == 320
            assert processed.height == 600
        finally:
            shutil.rmtree(tmp_dir, ignore_errors=True)

    async def test_rejects_oversized_streaming_download(self, monkeypatch):
        import src.core.config as cfg
        from src.storage.images import process

        tmp_dir = Path(tempfile.mkdtemp())
        monkeypatch.setattr(cfg.settings, "images_dir", str(tmp_dir))
        monkeypatch.setattr(cfg.settings, "max_download_mb", 0)  # força limite = 0 bytes

        try:
            result = ImageResult(
                image_url="https://example.com/huge.jpg",
                title="Huge",
                page_url=None,
                width=2000,
                height=2000,
            )
            with respx.mock(assert_all_called=False) as mock:
                mock.get("https://example.com/huge.jpg").mock(
                    return_value=httpx.Response(
                        200,
                        content=_jpeg_bytes(600, 600),
                        headers={"Content-Type": "image/jpeg"},
                    )
                )
                async with AsyncClient() as client:
                    processed = await process(
                        result, artist_slug="big", known_phashes=set(), client=client
                    )
            assert processed is None
        finally:
            shutil.rmtree(tmp_dir, ignore_errors=True)
