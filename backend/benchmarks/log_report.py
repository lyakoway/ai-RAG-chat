"""Сводка по логам chat_request (Stage 14.3).

Читает JSON-строки события {"event": "chat_request", ...} из файла или stdin
и печатает p50/p95 retrieval_ms / llm_ms / total_ms по (model, status) и
суммы токенов. Пишется эти поля уже сегодня (chat.py::_log_chat_request) —
отчёт читает их постфактум, без изменений в проде.

Запуск:
    .venv/bin/python benchmarks/log_report.py --file server.log
    tail -n 2000 server.log | .venv/bin/python benchmarks/log_report.py
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from benchmarks.metrics import percentile  # noqa: E402


def summarize_records(records: list[dict]) -> dict[tuple[str, str], dict]:
    """(model, status) → n, p50/p95 retrieval/llm/total, суммы токенов.

    None-поля (llm_ms при ошибке, usage без провайдера) не выдумываются: p50
    по пустому набору — None, суммы токенов без usage — 0.
    """
    grouped: dict[tuple[str, str], list[dict]] = {}
    for row in records:
        if row.get("event") != "chat_request":
            continue
        grouped.setdefault((row.get("model", "?"), row.get("status", "?")), []).append(row)

    out: dict[tuple[str, str], dict] = {}
    for key, rows in grouped.items():

        def pct(field: str) -> dict | None:
            values = [r[field] for r in rows if isinstance(r.get(field), (int, float))]
            if not values:
                return None
            return {"p50": percentile(values, 50), "p95": percentile(values, 95)}

        out[key] = {
            "n": len(rows),
            "retrieval_ms": pct("retrieval_ms"),
            "llm_ms": pct("llm_ms"),
            "total_ms": pct("total_ms"),
            "in_tokens_sum": sum(r.get("in_tokens") or 0 for r in rows),
            "out_tokens_sum": sum(r.get("out_tokens") or 0 for r in rows),
        }
    return out


def summarize_log_lines(text: str) -> dict[tuple[str, str], dict]:
    """Разбирает строки лога: не-JSON и чужие события пропускаются."""
    records: list[dict] = []
    for line in text.splitlines():
        line = line.strip()
        if not line.startswith("{"):
            continue
        try:
            records.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    return summarize_records(records)


def _print_table(summary: dict[tuple[str, str], dict]) -> None:
    print(f"{'model':<24} {'status':<10} {'n':>4}  "
          f"{'retr p50/p95':>16}  {'llm p50/p95':>16}  {'total p50/p95':>16}  {'in':>8} {'out':>8}")
    for (model, status), row in sorted(summary.items()):
        def fmt(cell: dict | None) -> str:
            if not cell:
                return "—"
            return f"{cell['p50']:g}/{cell['p95']:g}"

        print(f"{model:<24} {status:<10} {row['n']:>4}  "
              f"{fmt(row['retrieval_ms']):>16}  {fmt(row['llm_ms']):>16}  "
              f"{fmt(row['total_ms']):>16}  {row['in_tokens_sum']:>8} {row['out_tokens_sum']:>8}")


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--file", default=None, help="файл лога (по умолчанию stdin)")
    args = p.parse_args()

    if args.file:
        text = Path(args.file).read_text(encoding="utf-8", errors="replace")
    else:
        text = sys.stdin.read()
    summary = summarize_log_lines(text)
    if not summary:
        print("нет событий chat_request")
        return
    _print_table(summary)


if __name__ == "__main__":
    main()
