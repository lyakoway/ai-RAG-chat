"""Stage 9.4 (решения D4/D5): rate limiting по (kind, workspace_id).

Ключ — не IP: за прокси (HF Spaces, nginx) все посетители demo-режима и так
один workspace, а X-Forwarded-For подделывается. Лимитер — in-process:
один uvicorn worker (README документирует ограничение WEB_CONCURRENCY).
"""
import io

import pytest

from app.api.rate_limit import SlidingWindowLimiter
from app.config import get_settings

DOCX_MIME = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"


def _docx_bytes(text: str) -> bytes:
    from docx import Document

    buf = io.BytesIO()
    document = Document()
    document.add_paragraph(text)
    document.save(buf)
    return buf.getvalue()


class TestSlidingWindow:
    def test_allows_up_to_limit_then_rejects_with_retry(self):
        clock = {"now": 1000.0}
        limiter = SlidingWindowLimiter(3, clock=lambda: clock["now"])

        assert limiter.check("ws-a") == (True, 0.0)
        assert limiter.check("ws-a") == (True, 0.0)
        assert limiter.check("ws-a") == (True, 0.0)

        allowed, retry_after = limiter.check("ws-a")
        assert allowed is False
        assert 0 < retry_after <= 60

    def test_window_slides_after_a_minute(self):
        clock = {"now": 0.0}
        limiter = SlidingWindowLimiter(1, clock=lambda: clock["now"])

        assert limiter.check("ws-a")[0] is True
        assert limiter.check("ws-a")[0] is False

        clock["now"] = 61.0
        allowed, retry_after = limiter.check("ws-a")
        assert allowed is True
        assert retry_after == 0.0

    def test_keys_are_independent(self):
        limiter = SlidingWindowLimiter(1, clock=lambda: 0.0)

        assert limiter.check("ws-a")[0] is True
        assert limiter.check("ws-a")[0] is False
        assert limiter.check("ws-b")[0] is True


class TestApiLimits:
    def test_chat_limit_per_workspace(self, client, monkeypatch):
        monkeypatch.setattr(get_settings(), "rate_limit_chat_per_min", 2)

        for _ in range(2):
            assert client.post(
                "/api/chat", json={"message": "Вопрос для лимита", "model": "mock"},
            ).status_code == 200

        rejected = client.post("/api/chat", json={"message": "Ещё вопрос", "model": "mock"})
        assert rejected.status_code == 429
        retry_after = int(rejected.headers["Retry-After"])
        assert 1 <= retry_after <= 60

        # Другой workspace — свой бюджет.
        other = client.post(
            "/api/chat",
            json={"message": "Вопрос другого workspace", "model": "mock"},
            headers={"X-Workspace": "ws-rl-other"},
        )
        assert other.status_code == 200

    def test_disabled_limit_never_rejects(self, client, monkeypatch):
        monkeypatch.setattr(get_settings(), "rate_limit_chat_per_min", 1)
        monkeypatch.setattr(get_settings(), "rate_limit_enabled", False)

        for _ in range(5):
            r = client.post("/api/chat", json={"message": "Вопрос", "model": "mock"})
            assert r.status_code == 200

    def test_upload_limit(self, client, monkeypatch):
        monkeypatch.setattr(get_settings(), "rate_limit_upload_per_min", 2)
        payload = _docx_bytes("Документ для проверки лимита загрузок.")

        for i in range(2):
            assert client.post(
                "/api/documents",
                files={"file": (f"rl-{i}.docx", payload, DOCX_MIME)},
            ).status_code == 201

        rejected = client.post(
            "/api/documents",
            files={"file": ("rl-3.docx", payload, DOCX_MIME)},
        )
        assert rejected.status_code == 429
        assert "Retry-After" in rejected.headers
