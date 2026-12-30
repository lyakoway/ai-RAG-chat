"""Stage 14.1–14.2: readiness и /api/metrics (формат Prometheus, без зависимостей).

Метрики — in-process и глобальные: сброс в начале каждого теста этого модуля.
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE))

import pytest

from app.metrics import reset_metrics


@pytest.fixture(autouse=True)
def _fresh_metrics():
    reset_metrics()
    yield
    reset_metrics()


class TestReady:
    def test_ready_returns_checks(self, client):
        r = client.get("/api/ready")
        assert r.status_code == 200
        body = r.json()
        assert body["status"] == "ready"
        assert set(body["checks"]) >= {"db", "vectorstore", "embeddings"}

    def test_ready_503_when_vectorstore_fails(self, client, monkeypatch):
        from app.core import vectorstore

        def boom():
            raise RuntimeError("collection gone")

        monkeypatch.setattr(vectorstore, "_collection", boom)
        r = client.get("/api/ready")
        assert r.status_code == 503
        assert "vectorstore" in r.json()["failed"]
        # ни секретов, ни путей в ответе
        assert "RuntimeError" not in r.text and "/" not in r.text.split("failed")[1]


class TestMetrics:
    def test_counter_grows_by_three(self, client):
        for _ in range(3):
            client.get("/api/health")
        body = client.get("/api/metrics").text
        line = re.search(r'rag_http_requests_total\{route="/api/health",status="200"\} (\d+)', body)
        assert line, "нет счётчика /api/health в выводе"
        assert int(line.group(1)) == 3

    def test_metrics_endpoint_itself_is_not_counted(self, client):
        client.get("/api/health")
        body_before = client.get("/api/metrics").text
        client.get("/api/metrics")
        body_after = client.get("/api/metrics").text
        assert 'route="/api/metrics"' not in body_after
        # вывод стабилен: повторный запрос не меняет счётчики
        assert body_after == body_before

    def test_output_is_prometheus_text_format(self, client):
        client.get("/api/health")
        body = client.get("/api/metrics").text
        line_re = re.compile(r"^[a-z_]+(\{[a-z_]+=\"[^\"]*\"(,[a-z_]+=\"[^\"]*\")*)?\} -?\d+(\.\d+)?$", re.M)
        data_lines = [l for l in body.splitlines() if l and not l.startswith("#")]
        assert data_lines, "нет строк данных"
        for line in data_lines:
            assert line_re.match(line), f"строка не по формату name{labels} value: {line!r}"

    def test_histogram_lines_present(self, client):
        client.get("/api/health")
        body = client.get("/api/metrics").text
        assert 'rag_request_latency_seconds_bucket{route="/api/health",le="+Inf"}' in body
        assert 'rag_request_latency_seconds_sum{route="/api/health"}' in body
        assert 'rag_request_latency_seconds_count{route="/api/health"} 1' in body

    def test_route_is_template_not_url_with_id(self, client, demo_loaded):
        doc_id = demo_loaded[0]["id"]
        client.get(f"/api/documents/{doc_id}")
        body = client.get("/api/metrics").text
        assert doc_id not in body
        assert 'route="/api/documents/{document_id}"' in body
