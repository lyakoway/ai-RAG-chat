"""Confidence intervals for benchmark artifacts (решение D7, Stage 10A.1).

Wilson для долей: bootstrap при «5 из 5» даёт интервал нулевой ширины [1, 1] —
ложную уверенность (см. tests/test_ci.py::test_all_ones...); Wilson на тех же
данных честно даёт [0.566, 1.0]. Bootstrap — только для средних непрерывных
величин (латентность, токены).

Запуск (из backend/):
    .venv/bin/python benchmarks/ci.py --artifact ../results/<retrieval>.json --strategy hybrid --k 1
        # ряды rows[]: успех = error is None и rank <= k среди strategy-рядов
    .venv/bin/python benchmarks/ci.py --artifact ../results/<answer_eval>.json --metric correctness
        # ряды kind == "answer" без gen_error; успех = correctness.passed
"""
from __future__ import annotations

import argparse
import json
import math
import random
import sys
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent  # backend/
sys.path.insert(0, str(BASE))

Z_95 = 1.96


def wilson_ci(successes: int, n: int, z: float = Z_95) -> tuple[float, float]:
    """95%-интервал Wilson для доли (без scipy)."""
    if n <= 0:
        raise ValueError("n must be positive")
    p = successes / n
    denom = 1.0 + z * z / n
    center = (p + z * z / (2 * n)) / denom
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / denom
    return max(0.0, center - half), min(1.0, center + half)


def bootstrap_ci(values: list[float], n_boot: int = 10000, seed: int = 0) -> dict:
    """Percentile-bootstrap 95%-интервал для среднего непрерывной величины.

    Детерминирован по seed (random.Random, не глобальный random).
    """
    if not values:
        raise ValueError("values must not be empty")
    rng = random.Random(seed)
    n = len(values)
    means: list[float] = []
    for _ in range(n_boot):
        sample = [values[rng.randrange(n)] for _ in range(n)]
        means.append(sum(sample) / n)
    means.sort()
    return {"lo": means[int(0.025 * n_boot)], "hi": means[min(n_boot - 1, int(0.975 * n_boot))]}


def retrieval_successes(blob: dict, strategy: str, k: int) -> tuple[int, int]:
    """(успехи, всего) retrieval-артефакта для strategy: успех = error is None и rank <= k."""
    rows = [r for r in blob.get("rows", []) if r.get("strategy") == strategy]
    if not rows:
        raise SystemExit(f"нет рядов со strategy={strategy!r}")
    successes = sum(
        1 for r in rows
        if r.get("error") is None and isinstance(r.get("rank"), int) and r["rank"] <= k
    )
    return successes, len(rows)


def answer_successes(blob: dict, metric: str) -> tuple[int, int]:
    """(успехи, всего) answer_eval-артефакта: kind == "answer" без gen_error."""
    if metric != "correctness":
        raise SystemExit(f"метрика {metric!r} не поддерживается (correctness)")
    rows = [r for r in blob.get("rows", [])
            if r.get("kind") == "answer" and not r.get("gen_error")]
    if not rows:
        raise SystemExit("нет answer-рядов без gen_error")
    return sum(1 for r in rows if r["correctness"]["passed"]), len(rows)


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--artifact", required=True, help="JSON-артефакт benchmarks")
    p.add_argument("--strategy", help="retrieval-артефакт: фильтр rows[].strategy")
    p.add_argument("--k", type=int, help="retrieval: Recall@k")
    p.add_argument("--metric", help="answer_eval-артефакт: correctness")
    args = p.parse_args()

    blob = json.loads(Path(args.artifact).read_text(encoding="utf-8"))
    if args.strategy is not None:
        if args.k is None:
            sys.exit("--strategy требует --k")
        successes, n = retrieval_successes(blob, args.strategy, args.k)
        label = f"Recall@{args.k} [{args.strategy}]"
    elif args.metric:
        successes, n = answer_successes(blob, args.metric)
        label = args.metric
    else:
        sys.exit("укажите --strategy <s> --k <k> (retrieval) или --metric <m> (answer_eval)")

    lo, hi = wilson_ci(successes, n)
    print(f"{label}: {successes}/{n} = {successes / n:.3f}, 95% CI [{lo:.4f}, {hi:.4f}]")


if __name__ == "__main__":
    main()
