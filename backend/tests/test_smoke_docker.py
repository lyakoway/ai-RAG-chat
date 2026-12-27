"""Stage 7: smoke-проверка образа (scripts/smoke_docker.py) покрыта тестом.

CI запускает скрипт против собранного контейнера. Чтобы не отлаживать его по
красным прогонам CI, логика проверок гоняется здесь против живого uvicorn.
"""
from __future__ import annotations

import socket
import sys
import threading
import time
from pathlib import Path

import pytest
import uvicorn

BASE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE))

from scripts.smoke_docker import SmokeError, check_instance


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture()
def live_server(client):
    """Приложение тестового хранилища на живом порту (lifecycle уже выполнен TestClient)."""
    from app.main import app

    port = _free_port()
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port,
                                           log_level="warning", lifespan="off"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    deadline = time.monotonic() + 60
    while not server.started:
        if time.monotonic() > deadline or not thread.is_alive():
            raise RuntimeError("uvicorn did not start")
        time.sleep(0.05)
    yield f"http://127.0.0.1:{port}"
    server.should_exit = True
    thread.join(timeout=30)


class TestCheckInstance:
    def test_passes_against_running_app(self, live_server):
        summary = check_instance(live_server, headers={"X-Workspace": "ws-smoke"},
                                 boot_timeout_s=30, ingest_timeout_s=300)
        assert summary["health"] == "ok"
        assert summary["models"] >= 1
        assert summary["documents_ready"] >= 3

    def test_unreachable_instance_fails_fast(self):
        with pytest.raises(SmokeError, match="no response"):
            check_instance(f"http://127.0.0.1:{_free_port()}", boot_timeout_s=1.0)
