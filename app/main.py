from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles

from app.config import settings
from app.db import db_is_connected, init_db
from app.errors import register_error_handlers
from app.routers import agent, approvals, catalog, evidence, ops, visits, voice

FRONTEND_DIST = Path(__file__).resolve().parent.parent / "frontend" / "dist"


@asynccontextmanager
async def lifespan(_: FastAPI):
    init_db()
    yield


def create_app() -> FastAPI:
    app = FastAPI(title="FieldOps AI", version="0.1.0", lifespan=lifespan)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origin_list,
        allow_methods=["*"],
        allow_headers=["*"],
        expose_headers=["X-Idempotent-Replay"],
    )
    register_error_handlers(app)
    for module in (catalog, evidence, visits, approvals, ops, agent, voice):
        app.include_router(module.router)

    @app.get("/health")
    def health() -> JSONResponse:
        connected = db_is_connected()
        body = {
            "status": "ok" if connected else "degraded",
            "db": "connected" if connected else "unavailable",
            "gemini_mode": settings.gemini_mode,
        }
        return JSONResponse(body, status_code=200 if connected else 503)

    # The built PWA (npm run build). Mounted last so /api and /health win; hash routing needs no fallback.
    if FRONTEND_DIST.is_dir():
        app.mount("/", StaticFiles(directory=FRONTEND_DIST, html=True), name="frontend")

    return app


app = create_app()
