"""Production-стражи: agent-режим чата (повторный аудит Stage 4C, 2026-12-04).

Аудит нашёл дефект, который не ловился тестами: agent-режим падал с NameError —
_gen_agent ссылался на `ws` из функции chat (замыкание осталось после правки
Stage 4B/4), каждый запрос получал «Ошибка агента». Через маршрут проверялся
только RAG-режим. Страж промпта (production == измеренный вариант) — в
test_citation_experiment.py::TestPromptVariants.
"""
from __future__ import annotations

import io
import json

WS_A = "ws-agent-a"
WS_B = "ws-agent-b"
DOCX_MIME = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
SECRET_MARKER = "Омега-секрет-77777"


def _docx_bytes(text: str) -> bytes:
    from docx import Document

    buf = io.BytesIO()
    d = Document()
    d.add_paragraph(text)
    d.save(buf)
    return buf.getvalue()


def _upload(client, ws: str, filename: str, text: str) -> dict:
    r = client.post(
        "/api/documents",
        files={"file": (filename, _docx_bytes(text), DOCX_MIME)},
        data={"category": "General"},
        headers={"X-Workspace": ws},
    )
    assert r.status_code == 201, r.text
    return r.json()


def _chat_mode(client, ws: str, mode: str, message: str) -> dict:
    """SSE чата в заданном режиме: порядок событий + последние data каждого типа."""
    payload = {"message": message, "model": "mock", "mode": mode}
    seen: list[str] = []
    last: dict[str, dict] = {}
    with client.stream("POST", "/api/chat", json=payload,
                       headers={"X-Workspace": ws}) as resp:
        assert resp.status_code == 200
        event = None
        for line in resp.iter_lines():
            if line.startswith("event:"):
                event = line.split(":", 1)[1].strip()
                seen.append(event)
            elif line.startswith("data:") and event:
                last[event] = json.loads(line[5:].strip())
    return {"seen": seen, "last": last}


class TestAgentModeChat:
    def test_agent_mode_streams_answer_without_error(self, client):
        """Регрессия: agent-режим обязан пройти цикл инструмент → ответ без
        события error (NameError на ws)."""
        res = _chat_mode(client, WS_A, "agent", "вопрос по документам")
        assert "error" not in res["last"], res["last"].get("error")
        assert {"agent_step", "sources", "token", "done"} <= set(res["seen"])

    def test_agent_mode_retrieval_is_workspace_scoped(self, client):
        """workspace_id доходит до инструментов агента: в источниках ws_a нет
        документа ws_b, в источниках ws_b он есть."""
        _upload(client, WS_A, "agent-own.docx", "Альфа-заметка-11111 внутренний документ.")
        _upload(client, WS_B, "agent-secret.docx", f"{SECRET_MARKER}: уникальный факт ws_b.")

        own = _chat_mode(client, WS_A, "agent", SECRET_MARKER)
        foreign = _chat_mode(client, WS_B, "agent", SECRET_MARKER)

        assert "error" not in own["last"] and "error" not in foreign["last"]
        names_a = {s["filename"] for s in own["last"]["sources"]["sources"]}
        names_b = {s["filename"] for s in foreign["last"]["sources"]["sources"]}
        assert "agent-secret.docx" not in names_a
        assert "agent-secret.docx" in names_b
