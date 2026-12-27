"""Stage 8: серверные лимиты входа (решения D5, D6).

Лимиты проверяет схема до любой работы обработчика: слишком большой или
пустой запрос получает 422 и не доходит до retrieval и LLM. Устаревший
двоичный формат отклоняется сразу с подсказкой, а не ошибкой обработки.
"""
import io

import pytest

from app.config import get_settings

DOCX_MIME = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"


def _docx_bytes(text: str) -> bytes:
    from docx import Document

    buf = io.BytesIO()
    document = Document()
    document.add_paragraph(text)
    document.save(buf)
    return buf.getvalue()


def _chat(client, **overrides):
    body = {"message": "Сколько дней отпуска?", "model": "mock", **overrides}
    return client.post("/api/chat", json=body)


def _sse_events(text: str) -> list[tuple[str, dict]]:
    import json

    events = []
    for frame in text.split("\n\n"):
        event, data = None, None
        for line in frame.split("\n"):
            if line.startswith("event:"):
                event = line[6:].strip()
            elif line.startswith("data:"):
                data = line[5:].strip()
        if event and data:
            events.append((event, json.loads(data)))
    return events


class TestChatRequestLimits:
    def test_message_over_limit_is_rejected(self, client):
        limit = get_settings().chat_message_max_chars
        assert _chat(client, message="а" * (limit + 1)).status_code == 422

    def test_message_at_limit_is_answered(self, client, demo_loaded):
        limit = get_settings().chat_message_max_chars
        r = _chat(client, message="а" * limit)
        assert r.status_code == 200
        assert "event: done" in r.text

    @pytest.mark.parametrize("message", ["", "   ", " \n\t "])
    def test_empty_or_whitespace_message_is_rejected(self, client, message):
        assert _chat(client, message=message).status_code == 422

    def test_message_is_stored_trimmed(self, client, demo_loaded):
        r = _chat(client, message="  Сколько дней отпуска?  \n")
        assert r.status_code == 200
        conv_id = dict(_sse_events(r.text))["sources"]["conversation_id"]
        first = client.get(f"/api/conversations/{conv_id}").json()["messages"][0]
        assert first["content"] == "Сколько дней отпуска?"

    def test_long_category_is_rejected(self, client):
        assert _chat(client, category="x" * 129).status_code == 422

    def test_too_many_document_ids_are_rejected(self, client):
        ids = [f"doc-{i}" for i in range(51)]
        assert _chat(client, document_ids=ids).status_code == 422


class TestSearchQueryLimit:
    def test_query_over_limit_is_rejected(self, client):
        r = client.get("/api/search", params={"q": "a" * 1001})
        assert r.status_code == 422

    def test_query_at_limit_is_answered(self, client, demo_loaded):
        r = client.get("/api/search", params={"q": "a" * 1000})
        assert r.status_code == 200


class TestLegacyFormats:
    """Решение D6: .doc/.xls не принимаются — пользователю говорят, как сохранить."""

    @pytest.mark.parametrize("name, modern", [("old.doc", ".docx"), ("old.xls", ".xlsx")])
    def test_legacy_format_is_rejected_with_hint(self, client, name, modern):
        legacy = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1legacy binary office"
        r = client.post(
            "/api/documents",
            files={"file": (name, legacy, "application/octet-stream")},
        )
        assert r.status_code == 400
        assert modern in r.json()["detail"]

    def test_modern_format_is_still_accepted(self, client):
        r = client.post(
            "/api/documents",
            files={"file": ("limits.docx", _docx_bytes("Текст документа для проверки лимитов"), DOCX_MIME)},
        )
        assert r.status_code == 201
