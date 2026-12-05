from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles

from .config import Settings, get_settings
from .db import Base, make_engine, make_session_factory
from .accounts import LoginGuard
from .routers import accounts, admin, discussion, past_questions, resources
from .security import RateLimiter
from .seed import seed_samples


SITE_FILE_TYPES = {".html", ".css", ".js", ".ico", ".png", ".jpg", ".jpeg", ".svg", ".webp", ".woff2"}


class SiteFiles(StaticFiles):
    """Serves the website, but only its own top-level pages, styles, scripts and images.

    FRONTEND_DIR is usually the folder that also CONTAINS this backend (FRONTEND_DIR=..), so a plain
    StaticFiles mount would publish backend/.env (the admin key), the database and uploaded files.
    This refuses sub-folders, dotfiles and any file type a website does not need."""

    async def get_response(self, path: str, scope):
        name = path.strip("/")
        if name not in ("", "."):
            p = Path(name)
            if len(p.parts) != 1 or name.startswith(".") or p.suffix.lower() not in SITE_FILE_TYPES:
                raise HTTPException(404)
        return await super().get_response(path, scope)


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()
    engine = make_engine(settings.database_url)
    session_factory = make_session_factory(engine)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        Base.metadata.create_all(engine)
        settings.upload_dir.mkdir(parents=True, exist_ok=True)
        if settings.show_samples:
            with session_factory() as db:
                seed_samples(db)
        yield
        engine.dispose()

    app = FastAPI(title="MTU Study Hub API", version="1.0.0", lifespan=lifespan)
    app.state.settings = settings
    app.state.session_factory = session_factory
    app.state.limiter = RateLimiter()
    app.state.auth_limiter = RateLimiter()
    app.state.login_guard = LoginGuard()

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_methods=["GET", "POST", "PUT", "DELETE"],
        allow_credentials=True,   # lets the login cookie travel when the pages run on another port (Live Server)
        allow_headers=["Content-Type", "X-Client-Id", "X-Admin-Key"],
        max_age=600,
    )

    @app.middleware("http")
    async def security_headers(request: Request, call_next):
        response = await call_next(request)
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("Referrer-Policy", "no-referrer")
        if request.url.path.startswith("/api/"):
            response.headers.setdefault("Cache-Control", "no-store")
        return response

    @app.get("/api/health", tags=["meta"])
    def health():
        return {"status": "ok"}

    for r in (past_questions.router, discussion.router, resources.router, admin.router, accounts.router):
        app.include_router(r)

    # Optional: serve the static frontend from the same server (set FRONTEND_DIR). Mounted last
    # so it never shadows /api.
    if settings.frontend_dir and Path(settings.frontend_dir).is_dir():
        app.mount("/", SiteFiles(directory=settings.frontend_dir, html=True), name="frontend")

    return app


app = create_app()
