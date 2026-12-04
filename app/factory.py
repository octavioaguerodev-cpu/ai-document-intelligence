"""Application factory. Import this from tests; ``app.main`` wires it for uvicorn."""

from __future__ import annotations

import hmac
import logging
import uuid
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import text

from app import __version__
from app.api.auth import router as auth_router
from app.api.routes import router as api_router
from app.config import Settings
from app.db import Database
from app.services.llm.base import LLMProvider
from app.state import AppState

# Public API endpoints (the SPA shell is public by design; the client guard
# handles the login page). Everything else under /api requires the token.
PUBLIC_PREFIXES = (
    "/api/docs",
    "/api/auth/session",
)

# The document viewer is embedded in a same-origin iframe, so frames must be
# allowed from 'self'. No third-party scripts or styles are used.
CSP = (
    "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
    "img-src 'self' data:; frame-src 'self'; object-src 'none'; "
    "base-uri 'none'; form-action 'self'"
)


def create_app(
    settings: Settings | None = None,
    *,
    db: Database | None = None,
    provider: LLMProvider | None = None,
) -> FastAPI:
    settings = settings or Settings()
    state = AppState.build(settings, db=db, provider=provider)
    if settings.auto_create_schema:
        state.db.create_all()

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        if settings.seed_demo_on_start:
            created = _seed_demo_on_start(state)
            if created:
                logging.getLogger("app.demo").info("Seeded %s demo documents", created)
        yield
        close = getattr(state.provider, "close", None)
        if callable(close):
            close()
        state.db.dispose()

    app = FastAPI(
        title=settings.app_name,
        version=__version__,
        description=(
            "Invoice extraction with schema-constrained output, deterministic validation, "
            "human review and auditable exports."
        ),
        lifespan=lifespan,
        docs_url="/api/docs",
        redoc_url=None,
        openapi_url="/openapi.json",
    )
    app.state.ctx = state
    app.include_router(auth_router)
    app.include_router(api_router)
    _register_spa(app, settings)

    @app.get("/", include_in_schema=False)
    def root():
        return RedirectResponse("/app/", status_code=307)

    @app.get("/login", include_in_schema=False)
    def login_redirect():
        return RedirectResponse("/app/login", status_code=307)

    @app.get("/documents/{document_id}", include_in_schema=False)
    def document_redirect(document_id: str):
        return RedirectResponse(f"/app/documents/{document_id}", status_code=307)

    @app.get("/metrics", include_in_schema=False)
    def metrics_redirect():
        return RedirectResponse("/app/metrics", status_code=307)

    @app.middleware("http")
    async def trace_middleware(request: Request, call_next):
        request.state.trace_id = uuid.uuid4().hex
        response = await call_next(request)
        response.headers["X-Request-ID"] = request.state.trace_id
        return response

    @app.middleware("http")
    async def security_headers(request: Request, call_next):
        response = await call_next(request)
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("Referrer-Policy", "same-origin")
        response.headers.setdefault("X-Frame-Options", "SAMEORIGIN")
        if not request.url.path.startswith(("/api/", "/static/")):
            response.headers.setdefault("Content-Security-Policy", CSP)
        return response

    @app.middleware("http")
    async def auth_middleware(request: Request, call_next):
        if not settings.auth_token:
            return await call_next(request)
        path = request.url.path
        # Only the API is protected. The SPA shell and its client-side routes
        # are public; the SPA redirects to /app/login when the session is missing.
        if not path.startswith("/api/") or path.startswith(PUBLIC_PREFIXES):
            return await call_next(request)

        provided = request.cookies.get("di_auth", "")
        header = request.headers.get("authorization", "")
        if header.lower().startswith("bearer "):
            provided = header[7:].strip()
        if provided and hmac.compare_digest(provided, settings.auth_token):
            return await call_next(request)

        return JSONResponse(
            {"detail": "Not authenticated"},
            status_code=401,
            headers={"WWW-Authenticate": "Bearer"},
        )

    @app.get("/healthz", include_in_schema=False)
    def healthz():
        try:
            with state.db.session() as session:
                session.execute(text("SELECT 1"))
        except Exception:
            return JSONResponse({"status": "degraded", "database": "error"}, status_code=503)
        return {
            "status": "ok",
            "database": "ok",
            "provider": getattr(state.provider, "name", "unknown"),
        }

    app.state.settings = settings
    return app


def _seed_demo_on_start(state: AppState) -> int:
    from app.services.demo import seed_demo

    with state.db.session() as session:
        return seed_demo(
            session,
            settings=state.settings,
            storage=state.storage,
            provider=state.provider,
        )


def _register_spa(app: FastAPI, settings: Settings) -> None:
    """Serve the built Quasar SPA at /app with history-mode fallback.

    The SPA is the only UI; ``/`` redirects to it.
    """
    dist = settings.spa_dir
    index = dist / "index.html"

    if not index.is_file():

        @app.get("/app", include_in_schema=False)
        @app.get("/app/{path:path}", include_in_schema=False)
        def spa_not_built(path: str = ""):
            return JSONResponse(
                {
                    "detail": (
                        "The SPA is not built. Run `cd frontend && npm install && npm run build`."
                    )
                },
                status_code=503,
            )

        return

    assets = dist / "assets"
    if assets.is_dir():
        app.mount("/app/assets", StaticFiles(directory=str(assets)), name="spa-assets")

    root = dist.resolve()

    @app.get("/app", include_in_schema=False)
    def spa_root():
        return RedirectResponse("/app/", status_code=307)

    @app.get("/app/{path:path}", include_in_schema=False)
    def spa_entry(path: str):
        if path:
            candidate = (root / path).resolve()
            if not candidate.is_relative_to(root):
                raise HTTPException(status_code=404)
            if candidate.is_file():
                return FileResponse(candidate)
        # Vue Router history mode: unknown paths render the app shell.
        return FileResponse(index)
