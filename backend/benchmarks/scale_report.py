"""Markdown-таблицы scale-прогонов retrieval (Stage 11.2/11.6).

Читает артефакты retrieval_eval с метками scale_<N>_<stage> и печатает по
каждому stage таблицу: N → R@1, R@3, MRR@5, p50 (dense | bm25 | hybrid) с
интервалом Wilson для долей (решение D7). Если есть «до» и «после» — сводная
таблица с дельтами.

Запуск (из backend/):
    .venv/bin/python benchmarks/scale_report.py                       # всё найденное
    .venv/bin/python benchmarks/scale_report.py --glob "../results/*scale_*.json"
"""
from __future__ import annotations

import argparse
import glob
import json
import re
import sys
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE))

from benchmarks.ci import wilson_ci  # noqa: E402

_LABEL_RE = re.compile(r"scale_(\d+)_(before|after)")
_STRATEGIES = ("dense", "bm25", "hybrid")


def load_scale_artifacts(glob_pattern: str) -> dict[tuple[int, str], dict]:
    """(N, stage) → артефакт; имя файла — источник истины (не поля артефакта)."""
    out: dict[tuple[int, str], dict] = {}
    for path in sorted(glob.glob(glob_pattern)):
        m = _LABEL_RE.search(Path(path).name)
        if not m:
            continue
        blob = json.loads(Path(path).read_text(encoding="utf-8"))
        if blob.get("benchmark") != "retrieval_eval":
            continue
        out[(int(m.group(1)), m.group(2))] = {**blob, "file": Path(path).name}
    return out


def _share(rows: list[dict], strategy: str, k: int) -> tuple[int, int]:
    """(успехи, всего) для Recall@k стратегии: успех = error is None и rank <= k."""
    subset = [r for r in rows if r.get("strategy") == strategy]
    successes = sum(
        1 for r in subset
        if r.get("error") is None and isinstance(r.get("rank"), int) and r["rank"] <= k
    )
    return successes, len(subset)


def _p50(artifact: dict, strategy: str) -> float | None:
    for r in artifact.get("results", []):
        if r.get("strategy") == strategy:
            return (r.get("latency") or {}).get("p50_ms")
    return None


def print_stage_table(stage: str, artifacts: dict[tuple[int, str], dict]) -> None:
    sizes = sorted(n for (n, s) in artifacts if s == stage)
    if not sizes:
        return
    print(f"\n### Stage «{stage}»\n")
    print("| N | R@1 dense | R@1 bm25 | R@1 hybrid | R@3 hybrid | MRR@5 hybrid "
          "| p50 dense, мс | p50 bm25, мс | p50 hybrid, мс |")
    print("|---:|---|---|---|---|---|---|---|---|")
    for n in sizes:
        artifact = artifacts[(n, stage)]
        rows = artifact.get("rows", [])
        cells = []
        for strategy in _STRATEGIES:
            ok, total = _share(rows, strategy, 1)
            lo, hi = wilson_ci(ok, total)
            cells.append(f"{ok}/{total} = {ok / total:.3f} [{lo:.3f}, {hi:.3f}]")
        ok3, _ = _share(rows, "hybrid", 3)
        hybrid = next((r for r in artifact.get("results", []) if r["strategy"] == "hybrid"), {})
        cells.append(f"{ok3}/{hybrid.get('n_queries', '—')} = {hybrid.get('metrics', {}).get('recall@3', '—')}")
        cells.append(f"{hybrid.get('metrics', {}).get('mrr@5', '—')}")
        for strategy in _STRATEGIES:
            p50 = _p50(artifact, strategy)
            cells.append("—" if p50 is None else f"{p50:.1f}")
        print(f"| {n} | " + " | ".join(cells) + " |")


def print_compare(artifacts: dict[tuple[int, str], dict]) -> None:
    sizes = sorted({n for (n, s) in artifacts if s == "before"} & {n for (n, s) in artifacts if s == "after"})
    if not sizes:
        return
    print("\n### До/после (R@1 hybrid и MRR@5 hybrid)\n")
    print("| N | R@1 до | R@1 после | Δ | MRR@5 до | MRR@5 после |")
    print("|---:|---|---|---|---|---|")
    for n in sizes:
        cells = []
        for metric, key in (("recall@1", "R@1"), ("mrr@5", "MRR@5")):
            values = []
            for stage in ("before", "after"):
                res = next((r for r in artifacts[(n, stage)].get("results", [])
                            if r["strategy"] == "hybrid"), {})
                values.append(res.get("metrics", {}).get(metric))
            cells.append(values)
        r1_b, r1_a = cells[0]
        print(f"| {n} | {r1_b} | {r1_a} | {round(r1_a - r1_b, 4):+} "
              f"| {cells[1][0]} | {cells[1][1]} |")


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--glob", default="../results/*scale_*.json")
    args = p.parse_args()

    artifacts = load_scale_artifacts(args.glob)
    if not artifacts:
        sys.exit(f"нет артефактов по маске {args.glob!r}")
    print(f"Артефактов: {len(artifacts)}")
    for stage in ("before", "after"):
        print_stage_table(stage, artifacts)
    print_compare(artifacts)


if __name__ == "__main__":
    main()
