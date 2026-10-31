"""FastAPI app: one loopback process serves the API and the static frontend."""

import asyncio
import contextlib
import time
from collections.abc import Awaitable, Callable
from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import FileResponse

from backend.app.guard import LocalGuardMiddleware
from backend.app.hearing import PAUSE_BETWEEN_BILLS
from backend.app.hearing_service import HearingService
from backend.app.routes import build_router, register_error_handlers
from backend.app.routes_hearing import build_hearing_router
from backend.app.schedule import HearingDay
from backend.app.service import PacketService
from backend.app.services.fetcher import DocumentFetcher
from backend.app.settings import ServiceSettings
from backend.app.store import ResultStore

FRONTEND_DIR = Path(__file__).resolve().parents[2] / "frontend"
STATIC_FILES = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/app.js": ("app.js", "text/javascript; charset=utf-8"),
    "/checklist.js": ("checklist.js", "text/javascript; charset=utf-8"),
    "/hearing.js": ("hearing.js", "text/javascript; charset=utf-8"),
    "/hearing.css": ("hearing.css", "text/css; charset=utf-8"),
    "/styles.css": ("styles.css", "text/css; charset=utf-8"),
}


def create_app(
    settings: ServiceSettings | None = None,
    *,
    fetcher_factory: Callable[[], DocumentFetcher] | None = None,
    resolver: Callable[[str], Awaitable[str]] | None = None,
    schedule_fetcher: Callable[[str], Awaitable[HearingDay]] | None = None,
    hearing_pause: float = PAUSE_BETWEEN_BILLS,
    clock: Callable[[], float] = time.monotonic,
    frontend_dir: Path = FRONTEND_DIR,
) -> FastAPI:
    settings = settings or ServiceSettings()
    for name, _ in STATIC_FILES.values():
        if not (frontend_dir / name).is_file():
            raise RuntimeError(f"Frontend file missing: {frontend_dir / name}")
    store = ResultStore(settings, clock)
    service = PacketService(settings, store, fetcher_factory, resolver)
    hearings = HearingService(settings, store, fetcher_factory, schedule_fetcher, hearing_pause)

    @contextlib.asynccontextmanager
    async def lifespan(app):
        async def sweep():
            while True:
                await asyncio.sleep(settings.cleanup_interval_seconds)
                store.purge()

        task = asyncio.create_task(sweep())
        try:
            yield
        finally:
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await task

    app = FastAPI(
        title="Nebraska Bill Packet",
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
        lifespan=lifespan,
    )
    app.state.service = service
    app.state.hearings = hearings
    app.state.store = store
    register_error_handlers(app)
    app.include_router(build_router(service))
    app.include_router(build_hearing_router(hearings))

    def make_handler(filename: str, media: str):
        async def handler():
            return FileResponse(frontend_dir / filename, media_type=media)

        return handler

    for route, (filename, media) in STATIC_FILES.items():
        app.add_api_route(route, make_handler(filename, media), methods=["GET"])
    app.add_middleware(LocalGuardMiddleware, settings=settings)
    return app
