"""Stage 14.3: отчёт по логам chat_request — сводка latency по model/status."""
import json
import sys
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE))

from benchmarks.log_report import summarize_log_lines, summarize_records


def _record(model, status, retrieval_ms, llm_ms, total_ms, in_tokens=None, out_tokens=None):
    row = {
        "event": "chat_request",
        "model": model,
        "status": status,
        "retrieval_ms": retrieval_ms,
        "llm_ms": llm_ms,
        "total_ms": total_ms,
    }
    if in_tokens is not None:
        row["in_tokens"] = in_tokens
    if out_tokens is not None:
        row["out_tokens"] = out_tokens
    return row


FIXTURE = [
    _record("zai:glm-5.3-flash", "ok", 10.0, 200.0, 210.0, 500, 100),
    _record("zai:glm-5.3-flash", "ok", 20.0, 400.0, 420.0, 700, 150),
    _record("zai:glm-5.3-flash", "ok", 30.0, 600.0, 630.0, 900, 200),
    _record("mock", "ok", 5.0, 2.0, 7.0),
    _record("zai:glm-5.3-flash", "llm_error", 12.0, None, 12.0),
]


class TestLogReport:
    def test_summary_groups_by_model_and_status(self):
        summary = summarize_records(FIXTURE)
        assert set(summary) == {("zai:glm-5.3-flash", "ok"), ("mock", "ok"),
                                ("zai:glm-5.3-flash", "llm_error")}
        assert summary[("zai:glm-5.3-flash", "ok")]["n"] == 3
        assert summary[("mock", "ok")]["n"] == 1

    def test_percentiles_are_computed(self):
        summary = summarize_records(FIXTURE)
        row = summary[("zai:glm-5.3-flash", "ok")]
        # retrieval_ms [10, 20, 30]: p50 = 20; p95 — линейная интерполяция
        # (конвенция benchmarks.metrics.percentile, как во всех артефактах):
        # 10 + 0.95 * (30 - 10) = 29
        assert row["retrieval_ms"]["p50"] == 20.0
        assert row["retrieval_ms"]["p95"] == 29.0
        # total_ms [210, 420, 630]: p50 = 420
        assert row["total_ms"]["p50"] == 420.0
        assert row["llm_ms"]["p50"] == 400.0

    def test_llm_error_row_has_no_llm_latencies(self):
        summary = summarize_records(FIXTURE)
        row = summary[("zai:glm-5.3-flash", "llm_error")]
        assert row["llm_ms"] is None  # все llm_ms = None в этом ряде

    def test_token_sums(self):
        summary = summarize_records(FIXTURE)
        row = summary[("zai:glm-5.3-flash", "ok")]
        assert row["in_tokens_sum"] == 500 + 700 + 900
        assert row["out_tokens_sum"] == 100 + 150 + 200
        assert summary[("mock", "ok")]["in_tokens_sum"] == 0  # usage нет — сумма 0, не выдумка

    def test_parses_json_lines_from_text(self):
        text = "\n".join(json.dumps(r) for r in FIXTURE)
        summary = summarize_log_lines(text)
        assert set(summary) == {("zai:glm-5.3-flash", "ok"), ("mock", "ok"),
                                ("zai:glm-5.3-flash", "llm_error")}

    def test_non_chat_request_lines_are_skipped(self):
        text = "\n".join([
            json.dumps({"event": "other", "model": "x"}),
            "не JSON строка",
            json.dumps(_record("mock", "ok", 1.0, 1.0, 2.0)),
        ])
        summary = summarize_log_lines(text)
        assert set(summary) == {("mock", "ok")}
