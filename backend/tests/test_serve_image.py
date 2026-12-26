import tempfile
from pathlib import Path

import pytest
from httpx import ASGITransport, AsyncClient

import src.main as main_mod
from src.auth.manager import current_active_user
from src.auth.models import User


@pytest.mark.asyncio
async def test_serve_image_blocks_sibling_prefix_traversal(monkeypatch):
    with tempfile.TemporaryDirectory() as tmpdir:
        root = Path(tmpdir)
        images_dir = root / "images"
        sibling_dir = root / "images_secret"
        images_dir.mkdir()
        sibling_dir.mkdir()
        secret_file = sibling_dir / "leak.jpg"
        secret_file.write_bytes(b"secret")

        monkeypatch.setattr(main_mod, "_images_base", images_dir.resolve())

        fake_user = User(email="u@example.com", hashed_password="x", username="u")
        main_mod.app.dependency_overrides[current_active_user] = lambda: fake_user
        try:
            transport = ASGITransport(app=main_mod.app)
            async with AsyncClient(transport=transport, base_url="http://test") as client:
                resp = await client.get("/images/../images_secret/leak.jpg")
                assert resp.status_code in (403, 404)
                assert resp.content != b"secret"

                # Direct call bypasses HTTP path normalization to test is_relative_to directly
                from fastapi import HTTPException

                with pytest.raises(HTTPException) as exc_info:
                    await main_mod.serve_image("../images_secret/leak.jpg", user=fake_user)
                assert exc_info.value.status_code == 403
        finally:
            main_mod.app.dependency_overrides.clear()
