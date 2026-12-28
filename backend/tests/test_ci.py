"""Stage 10A.1 (решение D7): формулы Wilson/bootstrap и почему bootstrap не годится для долей.

Ожидаемые значения интервалов посчитаны независимо от реализации
(формула Wilson из учебника, вручную).
"""
import sys
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE))

import pytest

from benchmarks.ci import bootstrap_ci, wilson_ci


class TestWilsonCi:
    def test_five_of_five(self):
        lo, hi = wilson_ci(5, 5)
        assert abs(lo - 0.5655) <= 0.002
        assert abs(hi - 1.0) <= 0.002

    def test_demo_corpus_recall_41_of_47(self):
        """Recall@1 87.2% демо-корпуса (артефакт 2026-10-27)."""
        lo, hi = wilson_ci(41, 47)
        assert abs(lo - 0.7483) <= 0.003
        assert abs(hi - 0.9402) <= 0.003

    def test_twenty_of_twenty(self):
        lo, hi = wilson_ci(20, 20)
        assert abs(lo - 0.8389) <= 0.002
        assert abs(hi - 1.0) <= 0.002

    def test_zero_n_raises(self):
        with pytest.raises(ValueError):
            wilson_ci(1, 0)

    def test_interval_contains_point_estimate(self):
        lo, hi = wilson_ci(7, 13)
        assert lo <= 7 / 13 <= hi

    def test_zero_successes(self):
        lo, hi = wilson_ci(0, 10)
        assert lo == 0.0 and 0 < hi < 0.35


class TestBootstrapCi:
    def test_deterministic_by_seed(self):
        values = [0.3, 0.7, 0.5, 0.9, 0.1, 0.2, 0.8]
        assert bootstrap_ci(values, seed=7) == bootstrap_ci(values, seed=7)

    def test_empty_values_raise(self):
        with pytest.raises(ValueError):
            bootstrap_ci([])

    def test_constant_list_has_zero_width(self):
        res = bootstrap_ci([2.5] * 8)
        assert res["lo"] == res["hi"] == 2.5

    def test_all_ones_is_the_reason_for_d7(self):
        """Bootstrap на доле «5 из 5» даёт [1.0, 1.0] — интервал нулевой ширины,
        ложная уверенность. Wilson на тех же данных даёт [0.566, 1.0].
        Поэтому доли считаются только через wilson_ci."""
        assert bootstrap_ci([1.0] * 5) == {"lo": 1.0, "hi": 1.0}
