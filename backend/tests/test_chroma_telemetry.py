"""Telemetry Chroma отключена явно: операции не пишут ERROR в лог.

chromadb 0.5.x на каждую операцию вызывает capture() у реализации телеметрии.
Флаг anonymized_telemetry=False гасит отправку (posthog.disabled), но вызов
остаётся, и с posthog 7.x (chromadb не ограничивает версию сверху) он падает:
«Failed to send telemetry event …» на каждую операцию — ERROR-шум в логах
production, маскирующий настоящие ошибки.
"""
from __future__ import annotations

import logging
import sys
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE))

import chromadb

from app.core.chroma_settings import chroma_settings


def test_chroma_operations_do_not_log_telemetry_errors(tmp_path, caplog):
    client = chromadb.PersistentClient(
        path=str(tmp_path / "chroma"), settings=chroma_settings()
    )
    with caplog.at_level(logging.WARNING, logger="chromadb"):
        col = client.get_or_create_collection(
            "telemetry_silence_test", metadata={"hnsw:space": "cosine"}
        )
        col.add(ids=["a"], embeddings=[[0.1, 0.2]], documents=["x"])
        col.get(ids=["a"])
        assert col.query(query_embeddings=[[0.1, 0.2]], n_results=1)["ids"] == [["a"]]
    telemetry_logs = [r for r in caplog.records if "telemetry" in r.getMessage().lower()]
    assert telemetry_logs == [], [r.getMessage() for r in telemetry_logs]
