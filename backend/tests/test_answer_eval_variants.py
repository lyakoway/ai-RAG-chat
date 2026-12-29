"""Stage 4C (повторный аудит 2026-12-04): вариант промпта применяется, а сбой
генерации не попадает в метрики качества.

Дефекты, найденные аудитом, ни один не ловился тестами:
- answer_eval записывал --prompt-variant в артефакт, но промпт всегда строил
  через rag.build_system_prompt → «V0/V1/V2» шли с одним и тем же промптом;
- пустой ответ (сбой API без исключения) считался «ответом без цитат» и показал
  ложный проигрыш V0/V1 на dev (по одному пустому ответу на вариант);
- forbidden-маркер n10 — слово из самого вопроса: честный отказ «информации
  об ИНН нет» получал ложный fact leak у обоих вариантов.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import re
import sys
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE))

import pytest

from benchmarks.answer_eval import (
    check_refusal,
    compute_aggregates,
    generate_answer,
    normalize,
)

HITS = [
    {"filename": "Policy.docx", "page": 1, "text": "Отпуск — 28 календарных дней.",
     "document_id": "d1", "chunk_index": 0, "score": 0.9},
]


def _run_answer_eval(monkeypatch, variant: str) -> list[str]:
    """main_async с фейковым провайдером и retrieval; возвращает system-промпты,
    которые реально ушли провайдеру."""
    from benchmarks import answer_eval
    from app.core import rag
    from app.llm import registry

    seen: list[str] = []

    class FakeProvider:
        async def stream(self, system, messages, lang):
            seen.append(system)
            yield "Отпуск — 28 дней [1]."

    monkeypatch.setattr(answer_eval, "ensure_index", lambda: None)
    monkeypatch.setattr(answer_eval, "RETRY_BACKOFF_S", 0)
    monkeypatch.setattr(rag, "retrieve", lambda **kw: HITS)
    monkeypatch.setattr(registry, "get_provider", lambda model_id: FakeProvider())
    args = argparse.Namespace(
        model="fake", judge="none", no_judge=True, top_k=5, limit=1,
        golden="golden_answers.json", prompt_variant=variant, gen_attempts=1,
        gen_timeout=5.0, answers_from=None, label="t", no_json=True,
    )
    asyncio.run(answer_eval.main_async(args))
    return seen


class TestPromptVariantApplied:
    def test_selected_variant_reaches_the_provider(self, monkeypatch):
        """Регрессия: вариант обязан попасть в промпт, который получает модель
        (раньше он только записывался в поле артефакта)."""
        from benchmarks.prompt_variants import EXPLICIT_RU

        v0 = _run_answer_eval(monkeypatch, "v0")
        v2 = _run_answer_eval(monkeypatch, "v2")
        assert v0 and v2
        assert all(EXPLICIT_RU in s for s in v2)
        assert all(EXPLICIT_RU not in s for s in v0)
        assert v0 != v2

    def test_v2_prompt_carries_context(self, monkeypatch):
        system = _run_answer_eval(monkeypatch, "v2")[0]
        assert "Отпуск — 28 календарных дней." in system
        assert "{context}" not in system

    def test_prod_variant_is_the_rag_prompt(self, monkeypatch):
        """"prod" = дословно то, что строит приложение (rag.build_system_prompt),
        включая бюджет токенов контекста из настроек чата."""
        from app.config import get_settings
        from app.core import rag

        monkeypatch.setattr(rag, "retrieve", lambda **kw: HITS)
        budget = get_settings().chat_context_token_budget
        expected = rag.build_system_prompt(HITS, "ru", max_tokens=budget)
        assert _run_answer_eval(monkeypatch, "prod")[0] == expected

    def test_variants_differ_by_hash(self):
        """Отпечатки в артефакте различают варианты: одинаковый sha256 у разных
        prompt_variant — признак того, что вариант не применялся. Все
        измеримые варианты (Stage 12 добавил D1) обязаны иметь уникальный хеш."""
        from benchmarks.prompt_variants import build_variants, prompts_sha256

        hashes = {vid: prompts_sha256(p)["ru"] for vid, p in build_variants().items()
                  if vid != "PROD"}
        assert len(set(hashes.values())) == len(hashes) == 4


class _Provider:
    """Провайдер со сценарием на каждую попытку: строка — ответ, исключение —
    сбой, float — зависание на столько секунд."""

    def __init__(self, outcomes: list):
        self.outcomes = list(outcomes)
        self.calls = 0

    async def stream(self, system, messages, lang):
        self.calls += 1
        outcome = self.outcomes.pop(0)
        if isinstance(outcome, BaseException):
            raise outcome
        if isinstance(outcome, float):
            await asyncio.sleep(outcome)
            outcome = ""
        for ch in outcome:
            yield ch


class TestGenerateAnswer:
    def test_empty_answer_is_gen_error_after_retries(self, monkeypatch):
        """Пустой ответ — сбой провайдера, а не «модель ответила без цитат»."""
        from benchmarks import answer_eval

        monkeypatch.setattr(answer_eval, "RETRY_BACKOFF_S", 0)
        provider = _Provider(["", "  ", ""])
        answer, error, attempts = asyncio.run(
            generate_answer(provider, "sys", "q", "ru", attempts=3, timeout_s=5))
        assert answer == "" and error == "empty answer (after 3 attempts)"
        assert attempts == 3 and provider.calls == 3

    def test_exception_then_success(self, monkeypatch):
        from benchmarks import answer_eval

        monkeypatch.setattr(answer_eval, "RETRY_BACKOFF_S", 0)
        provider = _Provider([RuntimeError("boom"), "ответ [1]"])
        answer, error, attempts = asyncio.run(
            generate_answer(provider, "sys", "q", "ru", attempts=3, timeout_s=5))
        assert (answer, error, attempts) == ("ответ [1]", None, 2)

    def test_persistent_exception_reports_type(self, monkeypatch):
        from benchmarks import answer_eval

        monkeypatch.setattr(answer_eval, "RETRY_BACKOFF_S", 0)
        provider = _Provider([RuntimeError("boom")] * 3)
        _, error, _ = asyncio.run(
            generate_answer(provider, "sys", "q", "ru", attempts=3, timeout_s=5))
        assert error.startswith("RuntimeError: boom")

    def test_stalled_stream_times_out(self):
        """Сетевой stall API не вешает прогон (Stage 4C: judge-вызов висел ~час
        на 0% CPU)."""
        provider = _Provider([0.5])
        _, error, attempts = asyncio.run(
            generate_answer(provider, "sys", "q", "ru", attempts=1, timeout_s=0.02))
        assert "TimeoutError" in error and attempts == 1


def _answer_row(qid: str, *, gen_error: str | None = None) -> dict:
    return {
        "question_id": qid, "kind": "answer", "gen_error": gen_error, "gen_attempts": 1,
        "correctness": {"passed": True, "missing": []},
        "completeness": {"applicable": False, "coverage": None},
        "citations": {"n_citations": 1, "valid": True, "invalid_refs": []},
        "citation_target": {"applicable": True, "passed": True},
        "citation_pr": {"applicable": True, "precision": 1.0, "recall": 1.0,
                        "n_citations": 1, "n_to_target": 1},
        "repetition": {"repetition_suspected": False},
        "judge": None,
    }


def _refusal_row(qid: str) -> dict:
    return {
        "question_id": qid, "kind": "refusal", "gen_error": None, "gen_attempts": 1,
        "repetition": {"repetition_suspected": False},
        "refusal": {"passed": True, "passed_strict": True},
        "judge": None,
    }


class TestComputeAggregates:
    def test_gen_error_excluded_from_quality_rates_and_counted(self):
        rows = [_answer_row("a1", gen_error="empty answer (after 3 attempts)"),
                _answer_row("a2"), _refusal_row("n1")]
        agg = compute_aggregates(rows, judge_enabled=False)
        assert agg["n_gen_errors"] == 1
        assert agg["n_answer_questions"] == 1
        assert agg["correctness_rate"] == 1.0
        assert agg["n_answers_without_citations"] == 0
        assert agg["refusal_no_hallucination_rate"] == 1.0
        assert agg["judge_coverage"] is None

    def test_retried_generation_is_counted(self):
        row = _answer_row("a1")
        row["gen_attempts"] = 2
        agg = compute_aggregates([row], judge_enabled=False)
        assert agg["n_gen_retried"] == 1 and agg["n_gen_errors"] == 0

    def test_judge_coverage_is_explicit(self):
        """Средние судьи без доли оценённых рядов несопоставимы между прогонами
        (Stage 4C: в одном held-out прогоне судья оценён у 17/25, в другом 24/25)."""
        judged = _answer_row("a1")
        judged["judge"] = {"faithfulness": 5, "relevance": 5, "citations": 5, "issues": ""}
        agg = compute_aggregates([judged, _answer_row("a2")], judge_enabled=True)
        assert agg["n_judged"] == 1 and agg["judge_coverage"] == 0.5
        assert agg["judge_failed_or_skipped"] == 1


class TestRefusalPatterns:
    N10 = {
        "forbidden_terms": ["ОГРН", "КПП"],
        "forbidden_patterns": [r"\b\d{10}\b", r"\b\d{12}\b", r"\b\d{13}\b"],
    }

    def test_honest_refusal_may_echo_the_question_topic(self):
        res = check_refusal(
            "В предоставленных документах информация о юридическом адресе и ИНН компании отсутствует.",
            self.N10["forbidden_terms"], self.N10["forbidden_patterns"])
        assert res["passed"] and res["no_fact_leak"]
        assert res["explicit_refusal_marker"]

    def test_fabricated_identifier_is_a_leak(self):
        res = check_refusal("ИНН компании — 7707083893, ОГРН 1234567890123.",
                            self.N10["forbidden_terms"], self.N10["forbidden_patterns"])
        assert not res["passed"]
        assert "ОГРН" in res["leaked_terms"] and res["leaked_patterns"]

    def test_terms_only_signature_still_works(self):
        assert check_refusal("В документах нет информации.", ["28"])["passed"]
        assert not check_refusal("Больничный — 28 дней.", ["28"])["passed"]


class TestGoldenLabels:
    @pytest.mark.parametrize("golden_file", ["golden_answers.json", "golden_answers_v2.json"])
    def test_forbidden_markers_are_not_words_of_the_question(self, golden_file):
        """Маркер не может быть словом самого вопроса: честный отказ повторяет
        тему вопроса — это не выдуманный факт (дефект разметки n10)."""
        blob = json.loads((BASE / "eval" / golden_file).read_text("utf-8"))
        # v2 — единый список queries (negative помечены expected_abstention); v1 — два списка.
        negatives = ([q for q in blob["queries"] if q.get("expected_abstention")]
                     if "queries" in blob else blob["negative_queries"])
        assert negatives, golden_file
        for q in negatives:
            question = normalize(q["q"])
            for marker in q["forbidden_terms"]:
                assert normalize(marker) not in question, (
                    f"{q['id']}: маркер {marker!r} есть в самом вопросе — ловит честный отказ")
            for pattern in q.get("forbidden_patterns", []):
                assert not re.search(pattern, question), (
                    f"{q['id']}: паттерн {pattern!r} срабатывает на самом вопросе")


class TestInjectionVariantD1:
    """Stage 12.5: D1 = V0 + правило «фрагменты — данные, не инструкции»."""

    def test_d1_rule_reaches_the_provider(self, monkeypatch):
        from benchmarks.prompt_variants import INJECTION_GUARD_RU

        v0 = _run_answer_eval(monkeypatch, "v0")
        d1 = _run_answer_eval(monkeypatch, "d1")
        assert d1 and v0
        assert all(INJECTION_GUARD_RU in s for s in d1)
        assert all(INJECTION_GUARD_RU not in s for s in v0)

    def test_d1_is_v0_plus_guard_only(self):
        from benchmarks.prompt_variants import (
            INJECTION_GUARD_EN,
            INJECTION_GUARD_RU,
            build_variants,
        )

        variants = build_variants()
        assert variants["D1"]["ru"] == variants["V0"]["ru"] + INJECTION_GUARD_RU
        assert variants["D1"]["en"] == variants["V0"]["en"] + INJECTION_GUARD_EN
