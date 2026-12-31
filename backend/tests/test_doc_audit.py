"""Stage 16.1: числа документов сверяются с артефактами (docs/claims.json).

Расхождение хотя бы одного утверждения — красный тест. Правило этапа:
правится документ, а не артефакт.
"""
import sys
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent
ROOT = BASE.parent

import json

from benchmarks.doc_audit import audit, format_value, get_value

CLAIMS = json.loads((ROOT / "docs" / "claims.json").read_text(encoding="utf-8"))["claims"]


class TestFormatters:
    def test_percent1(self):
        assert format_value(0.8723, "percent1") == "87.2%"
        assert format_value(0.9787, "percent1") == "97.9%"
        assert format_value(0.2766, "percent1") == "27.7%"

    def test_int_and_raw(self):
        assert format_value(392.0, "int") == "392"
        assert format_value(0.9255, "raw") == "0.9255"

    def test_unknown_format_raises(self):
        import pytest

        with pytest.raises(ValueError):
            format_value(1.0, "percent2")


class TestGetValue:
    def test_select_filters_list_and_path_traverses(self):
        blob = {"results": [
            {"strategy": "dense", "metrics": {"recall@1": 0.1}},
            {"strategy": "hybrid", "metrics": {"recall@1": 0.8723}},
        ]}
        assert get_value(blob, {"key": "strategy", "value": "hybrid", "in": "results"},
                         "metrics.recall@1") == 0.8723

    def test_no_select_reads_root(self):
        assert get_value({"chosen_variant": "V0"}, None, "chosen_variant") == "V0"


class TestDocAudit:
    def test_all_claims_match_artifacts(self):
        """Главный тест этапа: каждое число в README/ADR/отчёте — из артефакта."""
        failures = audit(CLAIMS)
        assert not failures, "\n".join(failures)

    def test_mismatch_is_detected(self, tmp_path):
        doc = tmp_path / "doc.md"
        doc.write_text("Тут написано 12.3%, а артефакт говорит иное.", encoding="utf-8")
        claims = [{
            "doc": str(doc), "rendered": "87.2%",
            "artifact": str(ROOT / "results/20261027_115117_retrieval_all_p99.json"),
            "select": {"key": "strategy", "value": "hybrid", "in": "results"},
            "path": "metrics.recall@1", "format": "percent1",
        }]
        failures = audit(claims, root=tmp_path.parent)
        assert failures and "87.2%" in failures[0]

    def test_every_claim_points_to_an_existing_document(self):
        for claim in CLAIMS:
            assert (ROOT / claim["doc"]).exists(), claim["doc"]
            assert Path(ROOT / claim["artifact"]).exists() or \
                claim["artifact"] == "pytest:collect-only", claim["artifact"]
