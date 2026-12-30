"""Operations endpoints: readiness probe and Prometheus metrics (Stage 14).

/api/ready — глубокая проверка (SELECT 1, коллекция Chroma, флаг модели
эмбеддингов); /api/health остаётся лёгким liveness. /api/metrics отдаёт
text exposition; сам эндпоинт middleware не считает.
"""
from __future__ import annotations

from fastapi import APIRouter, Response
from fastapi.responses import JSONResponse
from sqlalchemy import text

from app.db.session import SessionLocal
from app.metrics import render_prometheus

router = APIRouter(prefix="/api", tags=["ops"])


@router.get("/ready")
def ready():
    checks: dict[str, str] = {}
    failed: list[str] = []

    db = SessionLocal()
    try:
        db.execute(text("SELECT 1"))
        checks["db"] = "ok"
    except Exception:  # noqa: BLE001 — имя проверки, не причина: без секретов и путей
        failed.append("db")
    finally:
        db.close()

    try:
        from app.core import vectorstore

        chunks = vectorstore._collection().count()
        checks["vectorstore"] = f"ok ({chunks} chunks)"
    except Exception:  # noqa: BLE001
        failed.append("vectorstore")

    try:
        from app.core.embeddings import get_embeddings

        loaded = get_embeddings.cache_info().currsize > 0
        # Информационный флаг, не провал: модель грузится лениво при первом
        # документе — свежий деплой legitimately отвечает not_loaded.
        checks["embeddings"] = "loaded" if loaded else "lazy (not loaded yet)"
    except Exception:  # noqa: BLE001
        checks["embeddings"] = "unknown"

    if failed:
        return JSONResponse(status_code=503, content={
            "status": "unavailable", "failed": failed})
    return {"status": "ready", "checks": checks}


@router.get("/metrics")
def metrics() -> Response:
    return Response(content=render_prometheus(), media_type="text/plain; version=0.0.4; charset=utf-8")
