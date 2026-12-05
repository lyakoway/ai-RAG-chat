"""Настройки клиента ChromaDB: телеметрия выключена явно.

Клиент chromadb 0.5.x на каждую операцию вызывает capture() у реализации
ProductTelemetryClient (создание коллекции, add, query, get). Флаг
anonymized_telemetry=False гасит отправку глобальным posthog.disabled, но сам
вызов остаётся: chromadb не ограничивает версию posthog сверху, а в posthog 7.x
другая сигнатура capture() — вызов падает и пишет ERROR «Failed to send
telemetry event …» на каждый запрос. Здесь вызова нет вовсе, независимо от
версии posthog.
"""
from __future__ import annotations

from chromadb.config import Settings
from chromadb.telemetry.product import ProductTelemetryClient
from overrides import override  # зависимость chromadb; без декоратора класс не соберётся


class NoTelemetry(ProductTelemetryClient):
    """No-op реализация: подключается настройкой chroma_product_telemetry_impl."""

    @override
    def capture(self, event) -> None:
        return


def chroma_settings() -> Settings:
    """Settings для всех клиентов Chroma приложения (два флага — защита вглубь:
    отключён и сам механизм телеметрии, и его реализация)."""
    return Settings(
        anonymized_telemetry=False,
        chroma_product_telemetry_impl="app.core.chroma_settings.NoTelemetry",
    )
