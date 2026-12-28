"""Stage 10A.2: --repeat N — N независимых генераций на вопрос.

Одним retrieval и промптом, разными генерациями: в артефакте repeats
(агрегаты каждого повтора), stability (доля повторов с пройденной главной
проверкой), aggregates — среднее по повторам. Потребители (citation_gate,
compare) читают aggregates — форма при --repeat 1 прежняя.
"""
from __future__ import annotations

import argparse
import asyncio
import sys
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE))

HITS = [
    {"filename": "Policy.docx", "page": 1, "text": "Отпуск — 28 календарных дней.",
     "document_id": "d1", "chunk_index": 0, "score": 0.9},
]

CORRECT = "Отпуск — 28 календарных дней [1]."
WRONG = "Зависит от грейда сотрудника."


class AlternatingProvider:
    """Чётный вызов — верный ответ, нечётный — неверный (стохастичность модели)."""

    def __init__(self) -> None:
        self.calls = 0

    async def stream(self, system, messages, lang):
        self.calls += 1
        text = CORRECT if self.calls % 2 else WRONG
        for ch in text:
            yield ch


class DyingEverySecondProvider:
    """Нечётный вызов — верный ответ, чётный — сбой генерации."""

    def __init__(self) -> None:
        self.calls = 0

    async def stream(self, system, messages, lang):
        self.calls += 1
        if self.calls % 2:
            for ch in CORRECT:
                yield ch
        else:
            raise RuntimeError("boom")


def _run(monkeypatch, repeat: int, provider) -> dict:
    from benchmarks import answer_eval
    from app.core import rag
    from app.llm import registry

    monkeypatch.setattr(answer_eval, "ensure_index", lambda: None)
    monkeypatch.setattr(answer_eval, "RETRY_BACKOFF_S", 0)
    monkeypatch.setattr(rag, "retrieve", lambda **kw: HITS)
    monkeypatch.setattr(registry, "get_provider", lambda model_id: provider)
    args = argparse.Namespace(
        model="fake", judge="none", no_judge=True, top_k=5, limit=1,
        golden="golden_answers.json", prompt_variant="v0", gen_attempts=1,
        gen_timeout=5.0, answers_from=None, label="t", no_json=True, repeat=repeat,
    )
    return asyncio.run(answer_eval.main_async(args))


class TestRepeat:
    def test_alternating_answers_give_stability_half(self, monkeypatch):
        out = _run(monkeypatch, repeat=2, provider=AlternatingProvider())

        assert out["stability"]["a1"] == 0.5
        assert out["repeats"][0]["correctness_rate"] == 1.0
        assert out["repeats"][1]["correctness_rate"] == 0.0
        assert out["aggregates"]["correctness_rate"] == 0.5  # среднее по повторам
        assert out["rows"][0]["repeat"] == 0 and out["rows"][1]["repeat"] == 1

    def test_repeat_one_keeps_artifact_shape(self, monkeypatch):
        out = _run(monkeypatch, repeat=1, provider=AlternatingProvider())

        assert out["repeats"] is None and out["stability"] is None
        assert out["aggregates"]["correctness_rate"] == 1.0
        assert all(r["repeat"] is None for r in out["rows"])

    def test_gen_error_counts_as_failed_repeat(self, monkeypatch):
        out = _run(monkeypatch, repeat=2, provider=DyingEverySecondProvider())

        assert out["stability"]["a1"] == 0.5
        # limit=1 оставляет a1 (answer) и n1 (refusal); провайдер падает на
        # каждом чётном вызове — в повторе 1 оба ряда с gen_error.
        assert out["repeats"][0]["n_gen_errors"] == 0
        assert out["repeats"][1]["n_gen_errors"] == 2
        assert out["aggregates"]["n_gen_errors"] == 1.0
        gen_errors = [r for r in out["rows"] if r["gen_error"]]
        assert {r["repeat"] for r in gen_errors} == {1}
