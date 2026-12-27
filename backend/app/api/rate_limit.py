"""In-process sliding-window rate limiting per (kind, workspace_id).

Решения D4/D5 (docs/roadmap-strengthening.md): ключ — не IP, потому что за
прокси (HF Spaces, nginx) все посетители demo-режима и так один workspace, а
X-Forwarded-For подделывается. Состояние в памяти процесса: приложение
поддерживает один uvicorn worker (in-memory rate limit, кэш BM25, lru_cache),
несколько процессов не поддерживаются — каждый получил бы свой лимит.
"""
from __future__ import annotations

import time
from collections import defaultdict, deque
from collections.abc import Callable

from fastapi import Depends, HTTPException

from app.api.deps import WorkspaceContext, get_workspace
from app.config import get_settings

WINDOW_S = 60.0


class SlidingWindowLimiter:
    def __init__(self, limit_per_min: int, clock: Callable[[], float] = time.monotonic) -> None:
        self.limit = limit_per_min
        self.clock = clock
        self._hits: dict[str, deque[float]] = defaultdict(deque)

    def check(self, key: str) -> tuple[bool, float]:
        """(разрешено, секунд до повторной попытки)."""
        now = self.clock()
        q = self._hits[key]
        while q and q[0] <= now - WINDOW_S:
            q.popleft()
        if len(q) < self.limit:
            q.append(now)
            return True, 0.0
        return False, max(1.0, WINDOW_S - (now - q[0]))


_limiters: dict[str, SlidingWindowLimiter] = {}


def _kind_limit(kind: str) -> int:
    return getattr(get_settings(), f"rate_limit_{kind}_per_min")


def _limiter_for(kind: str) -> SlidingWindowLimiter:
    """Лимитер пересоздаётся, если лимит в настройках изменился (конфиг/тесты)."""
    limit = _kind_limit(kind)
    limiter = _limiters.get(kind)
    if limiter is None or limiter.limit != limit:
        limiter = SlidingWindowLimiter(limit)
        _limiters[kind] = limiter
    return limiter


def reset() -> None:
    """Очищает счётчики: тесты и смена конфигурации."""
    _limiters.clear()


def rate_limit(kind: str):
    """Фабрика зависимости FastAPI: 429 + Retry-After при превышении лимита.

    kind — "chat" | "upload" | "search"; лимит читается из настроек на каждый
    запрос (rate_limit_<kind>_per_min).
    """

    def dependency(ws: WorkspaceContext = Depends(get_workspace)) -> None:
        settings = get_settings()
        if not settings.rate_limit_enabled:
            return
        allowed, retry_after = _limiter_for(kind).check(f"{kind}:{ws.workspace_id}")
        if not allowed:
            raise HTTPException(
                status_code=429,
                detail=(f"Слишком много запросов. Подождите {int(retry_after)} с "
                        "и попробуйте снова."),
                headers={"Retry-After": str(int(retry_after))},
            )

    return dependency
