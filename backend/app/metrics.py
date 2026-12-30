"""In-process metrics in the Prometheus text-exposition format (Stage 14.2).

Без новых зависимостей: счётчики и гистограмма — обычные словари под замком.
Однопроцессность приложения (один uvicorn worker) делает этого достаточно;
несколько процессов дали бы каждому свой срез — как и rate limit (Stage 9).
"""
from __future__ import annotations

import threading
from collections import defaultdict

_lock = threading.Lock()

# (route, status) -> count
REQUEST_COUNTS: dict[tuple[str, str], int] = defaultdict(int)

# Ведро верхней границей: latency <= bound. Последнее «ведро» — +Inf.
LATENCY_BUCKETS: tuple[float, ...] = (
    0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0, 15.0, 60.0, 180.0,
)
# route -> counts по ведрам (длина = len(buckets) + 1 для +Inf)
_LATENCY_BUCKETS: dict[str, list[int]] = defaultdict(
    lambda: [0] * (len(LATENCY_BUCKETS) + 1))
_LATENCY_SUM: dict[str, float] = defaultdict(float)
_LATENCY_COUNT: dict[str, int] = defaultdict(int)


def observe_request(route: str, status: int, latency_seconds: float) -> None:
    """Записывает один HTTP-запрос (route — шаблон пути, не URL с id)."""
    bucket_counts = _LATENCY_BUCKETS[route]  # defaultdict: заводит и под lock не нужен для аллокации
    with _lock:
        REQUEST_COUNTS[(route, str(status))] += 1
        idx = len(LATENCY_BUCKETS)  # +Inf по умолчанию
        for i, bound in enumerate(LATENCY_BUCKETS):
            if latency_seconds <= bound:
                idx = i
                break
        bucket_counts[idx] += 1
        _LATENCY_SUM[route] += latency_seconds
        _LATENCY_COUNT[route] += 1


def render_prometheus() -> str:
    """Текст в формате Prometheus text exposition (UTF-8, строки name{labels} value)."""
    lines: list[str] = []
    with _lock:
        lines.append("# HELP rag_http_requests_total Total HTTP requests by route and status.")
        lines.append("# TYPE rag_http_requests_total counter")
        for (route, status), count in sorted(REQUEST_COUNTS.items()):
            lines.append(f'rag_http_requests_total{{route="{route}",status="{status}"}} {count}')

        routes = sorted(set(_LATENCY_BUCKETS) | set(_LATENCY_COUNT))
        if routes:
            lines.append("# HELP rag_request_latency_seconds Request latency in seconds.")
            lines.append("# TYPE rag_request_latency_seconds histogram")
        for route in routes:
            bucket_counts = _LATENCY_BUCKETS[route]
            cumulative = 0
            for i, bound in enumerate(LATENCY_BUCKETS):
                cumulative += bucket_counts[i]
                lines.append(
                    f'rag_request_latency_seconds_bucket{{route="{route}",le="{_fmt_bound(bound)}"}} {cumulative}')
            lines.append(
                f'rag_request_latency_seconds_bucket{{route="{route}",le="+Inf"}} {sum(bucket_counts)}')
            lines.append(f'rag_request_latency_seconds_sum{{route="{route}"}} {_LATENCY_SUM[route]:.6f}')
            lines.append(f'rag_request_latency_seconds_count{{route="{route}"}} {_LATENCY_COUNT[route]}')
    return "\n".join(lines) + "\n"


def _fmt_bound(bound: float) -> str:
    """le без хвостового нуля: 0.005 / 0.25 / 1 / 180."""
    return str(int(bound)) if bound == int(bound) else str(bound)


def reset_metrics() -> None:
    """Сброс всех счётчиков (тесты)."""
    with _lock:
        REQUEST_COUNTS.clear()
        _LATENCY_BUCKETS.clear()
        _LATENCY_SUM.clear()
        _LATENCY_COUNT.clear()
