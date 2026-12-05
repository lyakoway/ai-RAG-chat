"""Stage 4C: gate-вердикт по артефактам answer_eval (benchmarks/citation_gate.py).

Вердикт выводится только из корректного сравнения. Регрессии повторного аудита
2026-12-04: артефакты с метками V0/V1/V2 шли с одним промптом (сравнивать было
нечего), а «проигрыш» вариантов создали пустые ответы API.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE))

from benchmarks.citation_gate import gate_verdict, load_runs


def _artifact(variant, sha, *, correct=1.0, refusal=1.0, validity=1.0, cited=12,
              gen_errors=0, status=None) -> dict:
    return {
        "file": f"{variant}_{sha}.json",
        "prompt_variant": variant,
        "golden_file": "golden_answers.json",
        "prompt_sha256": {"ru": sha, "en": sha + "-en"},
        "status": status,
        "aggregates": {
            "correctness_rate": correct,
            "refusal_no_hallucination_rate": refusal,
            "citation_validity_rate": validity,
            "n_answers_with_citations": cited,
            "n_gen_errors": gen_errors,
        },
    }


def _runs(*artifacts: dict) -> dict[str, list[dict]]:
    runs: dict[str, list[dict]] = {}
    for a in artifacts:
        runs.setdefault((a["prompt_variant"] or "").upper(), []).append(a)
    return runs


class TestGateVerdict:
    def test_equal_coverage_keeps_baseline(self):
        verdict = gate_verdict(_runs(_artifact("v0", "aaa"), _artifact("v2", "bbb")))
        assert verdict["problems"] == []
        assert verdict["chosen_variant"] == "V0"
        assert "не улучшил" in verdict["reason"]

    def test_higher_coverage_at_equal_quality_wins(self):
        verdict = gate_verdict(_runs(_artifact("v0", "aaa", cited=2), _artifact("v2", "bbb", cited=5)))
        assert verdict["chosen_variant"] == "V2"

    def test_refusal_regression_rejects_candidate(self):
        verdict = gate_verdict(_runs(_artifact("v0", "aaa", cited=2),
                                     _artifact("v2", "bbb", cited=5, refusal=0.8)))
        assert verdict["chosen_variant"] == "V0" and "refusal" in verdict["reason"]

    def test_several_runs_are_averaged(self):
        """Вердикт не должен зависеть от одного прогона: rates — среднее по прогонам."""
        v0 = [_artifact("v0", "aaa", cited=2), _artifact("v0", "aaa", cited=2, refusal=0.8)]
        v2 = [_artifact("v2", "bbb", cited=5), _artifact("v2", "bbb", cited=5)]
        verdict = gate_verdict({"V0": v0, "V2": v2})
        assert verdict["summary"]["V0"]["refusal_pass_rate"] == 0.9
        assert verdict["summary"]["V0"]["n_runs"] == 2
        assert verdict["chosen_variant"] == "V2"


class TestComparabilityGuards:
    def test_identical_prompt_hash_is_not_a_comparison(self):
        """Регрессия Stage 4C: варианты с одним промптом — не сравнение вариантов."""
        verdict = gate_verdict(_runs(_artifact("v0", "same"), _artifact("v1", "same"),
                                     _artifact("v2", "same")))
        assert verdict["chosen_variant"] is None
        assert any("одинаковый prompt_sha256" in p for p in verdict["problems"])

    def test_invalidated_artifact_is_refused(self):
        verdict = gate_verdict(_runs(_artifact("v0", "aaa"),
                                     _artifact("v2", "bbb", status="invalidated_x")))
        assert verdict["chosen_variant"] is None
        assert any("invalidated_x" in p for p in verdict["problems"])

    def test_missing_prompt_fingerprint_is_refused(self):
        unknown = _artifact(None, "bbb")
        unknown["prompt_sha256"] = None
        verdict = gate_verdict(_runs(_artifact("v0", "aaa"), unknown))
        assert verdict["chosen_variant"] is None
        assert any("без prompt_variant" in p for p in verdict["problems"])

    def test_gen_errors_change_denominators(self):
        verdict = gate_verdict(_runs(_artifact("v0", "aaa"), _artifact("v2", "bbb", gen_errors=1)))
        assert verdict["chosen_variant"] is None
        assert any("n_gen_errors" in p for p in verdict["problems"])


class TestLoadRuns:
    def test_groups_by_variant(self, tmp_path):
        for name, variant in (("a", "v0"), ("b", "v2"), ("c", "v0")):
            (tmp_path / f"{name}.json").write_text(
                json.dumps(_artifact(variant, name)), encoding="utf-8")
        runs = load_runs([str(p) for p in sorted(tmp_path.glob("*.json"))])
        assert set(runs) == {"V0", "V2"} and len(runs["V0"]) == 2
        assert runs["V0"][0]["file"] == "a.json"
