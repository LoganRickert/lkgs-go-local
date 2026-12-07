"""LKGS Local API and the built web app."""

import asyncio
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from app.config import get_settings
from app.db import make_session_factory
from app.routers import devices, fonts, health, jobs, library, media, playlists, session, uploads
from app.routers import settings as settings_router
from app.services.discovery import scan
from app.services.jobs import start_worker, stop_worker


def create_app() -> FastAPI:
    settings = get_settings()
    settings.ensure_dirs()
    factory = make_session_factory(settings)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        app.state.settings = settings
        app.state.session_factory = factory
        if not settings.disable_worker:
            start_worker(factory, settings)
        task = None
        if not settings.disable_scan:
            task = asyncio.create_task(_scan_loop(app))
        yield
        if task is not None:
            task.cancel()
        stop_worker()

    app = FastAPI(title="LKGS Local", lifespan=lifespan)
    app.state.settings = settings
    app.state.session_factory = factory

    @app.middleware("http")
    async def limit_body(request: Request, call_next):
        length = request.headers.get("content-length")
        if length and not request.url.path.startswith("/api/uploads"):
            from app.services.settings_store import get_value

            session = factory()
            try:
                limit = int(get_value(session, "upload_max_bytes"))
            finally:
                session.close()
            if int(length) > limit:
                return JSONResponse(
                    status_code=413,
                    content={"detail": f"Upload is larger than {limit} bytes"},
                )
        return await call_next(request)

    app.include_router(health.router)
    app.include_router(session.router)
    app.include_router(devices.router)
    app.include_router(library.router)
    app.include_router(uploads.router)
    app.include_router(playlists.router)
    app.include_router(jobs.router)
    app.include_router(settings_router.router)
    app.include_router(media.router)
    app.include_router(fonts.router)

    static_dir = settings.static_dir
    if static_dir and Path(static_dir).is_dir():
        assets = Path(static_dir) / "assets"
        if assets.is_dir():
            app.mount("/assets", StaticFiles(directory=assets), name="assets")

        @app.get("/{full_path:path}")
        def spa(full_path: str):
            if full_path.startswith("api/") or full_path.startswith("media/"):
                raise HTTPException(status_code=404, detail="Not found")
            candidate = Path(static_dir) / full_path
            if full_path and candidate.is_file():
                return FileResponse(candidate)
            return FileResponse(Path(static_dir) / "index.html")

    return app


async def _scan_loop(app: FastAPI) -> None:
    while True:
        session = app.state.session_factory()
        try:
            scan(session)
            session.commit()
            from app.services.settings_store import get_value

            interval = int(get_value(session, "discovery_interval_seconds"))
        except Exception:
            session.rollback()
            interval = 300
        finally:
            session.close()
        await asyncio.sleep(max(interval, 30))


app = create_app()
