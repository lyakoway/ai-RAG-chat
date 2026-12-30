"""FastAPI application entrypoint."""
from __future__ import annotations

import time
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles

from app.api.routes import chat, conversations, documents, models, ops, search
from app.config import get_settings
from app.db.session import init_db
from app.metrics import observe_request

settings = get_settings()


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    yield


app = FastAPI(title=settings.app_name, version="1.0.0", lifespan=lifespan)


@app.middleware("http")
async def http_metrics(request: Request, call_next):
    """Stage 14.2: счётчик и гистограмма latency на каждый запрос. Имя
    маршрута — шаблон из scope["route"].path (не URL с id); сам /api/metrics
    не учитывается, чтобы скрейп не раздувал свои же данные."""
    started = time.perf_counter()
    response = await call_next(request)
    route = getattr(request.scope.get("route"), "path", None) or "unmatched"
    if route != "/api/metrics":
        observe_request(route, response.status_code, time.perf_counter() - started)
    return response


app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(documents.router)
app.include_router(chat.router)
app.include_router(conversations.router)
app.include_router(conversations.feedback_router)
app.include_router(models.router)
app.include_router(search.router)
app.include_router(ops.router)


@app.get("/api/health")
def health() -> dict:
    return {"status": "ok", "app": settings.app_name}


# Serve the built frontend when it is present (single-container deploy, e.g.
# Render). Mounted last so it never shadows the /api routes above. In local
# dev this dir is absent, so the API runs alone and Vite/nginx serves the UI.
_STATIC_DIR = Path(__file__).resolve().parent.parent / "static"
if _STATIC_DIR.is_dir():
    app.mount("/", StaticFiles(directory=_STATIC_DIR, html=True), name="frontend")
