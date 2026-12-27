"""Stage 8.2 (решение D3): недоступная модель — явный HTTP 409, а не тихий ответ от mock.

Раньше /api/chat подменял недоступную модель демо-провайдером: пользователь не
мог отличить демо-ответ от настоящего, а диалог и сообщение уже были записаны.
"""
import asyncio
import time

from sqlalchemy import select

from app.db.models import Conversation, Message
from app.db.session import SessionLocal
from app.llm import registry


def _counts() -> tuple[int, int]:
    """(диалоги, сообщения) в хранилище тестов — до и после запроса."""
    db = SessionLocal()
    try:
        conversations = len(db.scalars(select(Conversation)).all())
        messages = len(db.scalars(select(Message)).all())
        return conversations, messages
    finally:
        db.close()


class TestUnavailableModel:
    def test_unavailable_model_returns_409_and_creates_nothing(self, client, monkeypatch):
        monkeypatch.setattr(registry.ZaiProvider, "available", lambda self: False)
        before = _counts()

        r = client.post(
            "/api/chat",
            json={"message": "Привет", "model": "zai:glm-5.3-flash"},
        )

        assert r.status_code == 409
        assert "недоступна" in r.json()["detail"]
        assert "GLM-5.3 Flash" in r.json()["detail"]  # имя модели, не внутренний id
        assert _counts() == before

    def test_unknown_model_returns_409(self, client):
        before = _counts()

        r = client.post(
            "/api/chat",
            json={"message": "Hi", "model": "nope:model", "lang": "en"},
        )

        assert r.status_code == 409
        detail = r.json()["detail"]
        assert "unavailable" in detail
        assert "nope:model" in detail  # неизвестному id нет имени — показываем сам id
        assert _counts() == before

    def test_foreign_conversation_with_unavailable_model_leaks_nothing(self, client, monkeypatch):
        """Проверка модели стоит до поиска диалога: ответ 409 одинаков для чужого id."""
        monkeypatch.setattr(registry.ZaiProvider, "available", lambda self: False)

        r = client.post(
            "/api/chat",
            json={
                "message": "Привет",
                "model": "zai:glm-5.3-flash",
                "conversation_id": "does-not-exist",
            },
        )

        assert r.status_code == 409


class TestResolveProvider:
    def test_resolve_never_falls_back_to_mock(self, monkeypatch):
        monkeypatch.setattr(registry.ZaiProvider, "available", lambda self: False)

        assert registry.resolve_provider("zai:glm-5.3-flash") is None
        assert registry.resolve_provider("nope:model") is None
        assert registry.resolve_provider("mock").provider == "mock"

    def test_get_provider_keeps_its_fallback(self, monkeypatch):
        """get_provider не меняется: им пользуются benchmarks (fallback на mock)."""
        monkeypatch.setattr(registry.ZaiProvider, "available", lambda self: False)

        assert registry.get_provider("zai:glm-5.3-flash").provider == "mock"
        assert registry.get_provider("nope:model").provider == "mock"

    def test_model_label(self):
        assert registry.model_label("mock") == "Demo (offline)"
        assert registry.model_label("nope:model") == "nope:model"


def _ticks_while_awaiting(run) -> tuple[int, object]:
    """Итерации ticker'а за время await run(): (итерации, результат run)."""

    async def main() -> tuple[int, object]:
        ticks = 0
        done = False

        async def ticker() -> None:
            nonlocal ticks
            while not done:
                ticks += 1
                await asyncio.sleep(0)

        async def task() -> object:
            nonlocal done
            try:
                return await run()
            finally:
                done = True

        result, _ = await asyncio.gather(task(), ticker())
        return ticks, result

    return asyncio.run(main())


def test_available_runs_off_event_loop(monkeypatch):
    """available() у Ollama делает HTTP-запрос: ожидание не должно останавливать loop."""
    def slow_available(self) -> bool:
        time.sleep(0.3)
        return True

    monkeypatch.setattr(registry.OllamaProvider, "available", slow_available)

    async def resolve():
        return await registry.aresolve_provider("ollama:llama3.1")

    ticks, provider = _ticks_while_awaiting(resolve)

    assert provider is not None and provider.provider == "ollama"
    assert ticks >= 5
