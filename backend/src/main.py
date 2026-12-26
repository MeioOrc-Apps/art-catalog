import os
import secrets
from contextlib import asynccontextmanager
from pathlib import Path

import structlog
from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from slowapi import _rate_limit_exceeded_handler
from slowapi.errors import RateLimitExceeded
from starlette.middleware.base import BaseHTTPMiddleware
from uvicorn.middleware.proxy_headers import ProxyHeadersMiddleware

from src.artworks.router import router as artworks_router
from src.auth.manager import current_active_user
from src.auth.models import User
from src.auth.routes import router as auth_router
from src.collections.router import router as collections_router
from src.common.rate_limit import limiter
from src.core.config import settings

logger = structlog.get_logger()

_CSRF_SAFE_METHODS = {"GET", "HEAD", "OPTIONS", "TRACE"}
_CSRF_EXEMPT_PATHS = {
    "/auth/login",
    "/auth/register-with-invite",
    "/auth/forgot-password",
    "/auth/reset-password",
    "/api/health",
}


class CSRFMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        if request.method not in _CSRF_SAFE_METHODS and request.url.path not in _CSRF_EXEMPT_PATHS:
            csrf_cookie = request.cookies.get(f"{settings.COOKIE_NAME}_csrf")
            csrf_header = request.headers.get("X-CSRF-Token")
            if not csrf_cookie or not csrf_header:
                return JSONResponse({"detail": "CSRF_TOKEN_MISSING"}, status_code=403)
            if not secrets.compare_digest(csrf_cookie, csrf_header):
                return JSONResponse({"detail": "CSRF_TOKEN_INVALID"}, status_code=403)
        return await call_next(request)


class SecurityHeadersMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; "
            "img-src 'self' data: blob:; "
            "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; "
            "font-src 'self' https://fonts.gstatic.com; "
            "script-src 'self'; "
            "connect-src 'self'; "
            "frame-ancestors 'none'"
        )
        return response


@asynccontextmanager
async def lifespan(_: FastAPI):
    logger.info("api_started", environment=settings.ENVIRONMENT)
    await _bootstrap_first_admin()
    await _recover_stuck_artists()
    yield


async def _recover_stuck_artists() -> None:
    from sqlalchemy import update

    from src.artworks.models import Artist
    from src.core import database

    try:
        async with database.async_session_maker() as session:
            result = await session.execute(
                update(Artist)
                .where(Artist.sync_status == "processing")
                .values(
                    sync_status="error",
                    sync_error="Busca interrompida por reinício do servidor. Clique em Atualizar para tentar novamente.",
                )
            )
            await session.commit()
            if result.rowcount:
                logger.info("recovered_stuck_artists", count=result.rowcount)
    except Exception as exc:
        logger.warning("recover_stuck_artists_failed", error=str(exc))


async def _bootstrap_first_admin() -> None:
    import uuid

    from fastapi_users.password import PasswordHelper
    from sqlalchemy import select

    from src.auth.models import User
    from src.core import database
    from src.core.config import settings

    email = settings.FIRST_ADMIN_EMAIL
    password = settings.FIRST_ADMIN_PASSWORD

    if not email or not password:
        return

    async with database.async_session_maker() as session:
        result = await session.execute(select(User).where(User.email == email))
        if result.scalar_one_or_none() is not None:
            logger.info("first_admin_already_exists", email=email)
            return

        helper = PasswordHelper()
        user = User(
            id=uuid.uuid4(),
            email=email,
            hashed_password=helper.hash(password),
            username=email.split("@")[0],
            role="admin",
            is_active=True,
            is_superuser=True,
            is_verified=True,
        )
        session.add(user)
        await session.commit()
        logger.info("first_admin_created", email=email, user_id=str(user.id))


app = FastAPI(
    title="Atelier",
    version="0.1.0",
    lifespan=lifespan,
    docs_url="/api/docs" if settings.ENVIRONMENT != "production" else None,
    redoc_url="/api/redoc" if settings.ENVIRONMENT != "production" else None,
    openapi_url="/api/openapi.json" if settings.ENVIRONMENT != "production" else None,
)

app.state.limiter = limiter
app.add_exception_handler(RateLimitExceeded, _rate_limit_exceeded_handler)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.CORS_ORIGINS,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["Content-Type", "Authorization", "X-CSRF-Token"],
)
app.add_middleware(SecurityHeadersMiddleware)
app.add_middleware(CSRFMiddleware)
app.add_middleware(ProxyHeadersMiddleware, trusted_hosts=settings.TRUSTED_PROXY_IPS)

app.include_router(auth_router)
app.include_router(artworks_router)
app.include_router(collections_router)

_images_base = Path(settings.images_dir).resolve()
_images_base.mkdir(parents=True, exist_ok=True)


@app.get("/images/{path:path}")
async def serve_image(path: str, user: User = Depends(current_active_user)):
    full_path = (_images_base / path).resolve()
    if not full_path.is_relative_to(_images_base):
        raise HTTPException(403)
    if not full_path.is_file():
        raise HTTPException(404)
    return FileResponse(full_path, headers={"Cache-Control": "private, max-age=86400"})


@app.get("/api/health")
async def health() -> dict:
    version = os.getenv("APP_VERSION", "unknown")
    return {"status": "ok", "app": "Atelier", "version": version}
