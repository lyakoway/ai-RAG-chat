"""Gate-вердикт по артефактам answer_eval (--prompt-variant).

Применяет select_candidate из citation_experiment к сохранённым прогонам:
один артефакт = один прогон одного варианта на одном наборе. Несколько
прогонов варианта агрегируются: rates — среднее, coverage — медиана
(генерация стохастична, вердикт по одному прогону неустойчив — ADR-004).

Отказывается оценивать сравнение, которое таковым не является:
- артефакт помечен status: invalidated*;
- prompt_variant / prompt_sha256 отсутствуют (--answers-from: промпт неизвестен);
- у разных вариантов одинаковый prompt_sha256 — вариант не применялся;
- есть gen_error-ряды — знаменатели вариантов различаются.

Запуск (из backend/):
    .venv/bin/python benchmarks/citation_gate.py --glob "../results/*_answer_eval_gate_r*_*.json"
    .venv/bin/python benchmarks/citation_gate.py ../results/a.json ../results/b.json --no-json
"""
from __future__ import annotations

import argparse
import glob
import json
import statistics
import sys
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent  # backend/
sys.path.insert(0, str(BASE))

from benchmarks.citation_experiment import select_candidate  # noqa: E402


def load_runs(paths: list[str]) -> dict[str, list[dict]]:
    """variant → список артефактов (каждый со своим именем файла)."""
    runs: dict[str, list[dict]] = {}
    for path in paths:
        blob = json.loads(Path(path).read_text(encoding="utf-8"))
        variant = (blob.get("prompt_variant") or "").upper()
        # Имя файла — всегда от инструмента: одноимённое поле артефакта не подменяет его.
        runs.setdefault(variant, []).append({**blob, "file": Path(path).name})
    return runs


def comparability_problems(runs: dict[str, list[dict]]) -> list[str]:
    """Причины, по которым вердикт из этих артефактов выводить нельзя."""
    problems: list[str] = []
    hashes: dict[str, set[str]] = {}
    datasets: set[str] = set()
    for variant, artifacts in runs.items():
        if not variant:
            problems.append("есть артефакт без prompt_variant (ответы из файла — промпт неизвестен)")
            continue
        for a in artifacts:
            status = a.get("status")
            if status:
                problems.append(f"{a['file']}: status={status}")
            sha = (a.get("prompt_sha256") or {}).get("ru")
            if not sha:
                problems.append(f"{a['file']}: нет prompt_sha256 — неизвестно, какой промпт применён")
            else:
                hashes.setdefault(sha, set()).add(variant)
            datasets.add(a.get("golden_file") or "")
            aggs = a.get("aggregates") or {}
            if any(aggs.get(k) is None for k in (
                    "correctness_rate", "refusal_no_hallucination_rate",
                    "citation_validity_rate", "n_answers_with_citations")):
                problems.append(f"{a['file']}: нет обязательных агрегатов — набор без answer/refusal-вопросов?")
            n_errors = aggs.get("n_gen_errors")
            if n_errors:
                problems.append(f"{a['file']}: n_gen_errors={n_errors} — знаменатели вариантов различаются")
    for sha, variants in hashes.items():
        if len(variants) > 1:
            problems.append(
                f"варианты {sorted(variants)} имеют одинаковый prompt_sha256 {sha} — вариант не применялся")
    if len(datasets) > 1:
        problems.append(f"артефакты на разных наборах: {sorted(datasets)}")
    return problems


def summarize(runs: dict[str, list[dict]]) -> dict[str, dict]:
    """Формат select_candidate: rates — среднее по прогонам, coverage — медиана."""
    out: dict[str, dict] = {}
    for variant, artifacts in runs.items():
        if not variant:
            continue
        aggs = [a["aggregates"] for a in artifacts]
        out[variant] = {
            "correctness_rate": round(statistics.fmean(a["correctness_rate"] for a in aggs), 4),
            "refusal_pass_rate": round(statistics.fmean(a["refusal_no_hallucination_rate"] for a in aggs), 4),
            "citation_validity_rate": round(statistics.fmean(a["citation_validity_rate"] for a in aggs), 4),
            "n_answers_with_citations": statistics.median(
                a["n_answers_with_citations"] for a in aggs),
            "n_runs": len(aggs),
        }
    return out


def gate_verdict(runs: dict[str, list[dict]]) -> dict:
    problems = comparability_problems(runs)
    summary = summarize(runs)
    if problems or "V0" not in summary:
        return {"summary": summary, "problems": problems, "chosen_variant": None,
                "reason": "вердикт не выводится: сравнение некорректно" if problems
                else "вердикт не выводится: нет baseline V0"}
    order = ("V0",) + tuple(v for v in sorted(summary) if v != "V0")
    chosen, reason = select_candidate(summary, order)
    return {"summary": summary, "problems": problems, "chosen_variant": chosen, "reason": reason}


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("paths", nargs="*", help="артефакты answer_eval (*.json)")
    p.add_argument("--glob", default=None, help="маска файлов вместо явных путей")
    p.add_argument("--label", default="")
    p.add_argument("--no-json", action="store_true")
    args = p.parse_args()

    paths = sorted(glob.glob(args.glob)) if args.glob else list(args.paths)
    if not paths:
        sys.exit("Нет артефактов — укажите пути или --glob")
    runs = load_runs(paths)
    verdict = gate_verdict(runs)

    print(f"Артефактов: {len(paths)} | вариантов: {len(verdict['summary'])}")
    print("{:<6} {:>10} {:>10} {:>10} {:>12} {:>6}".format(
        "var", "correct", "refusal", "validity", "cited(med)", "runs"))
    for variant, s in sorted(verdict["summary"].items()):
        print("{:<6} {:>10} {:>10} {:>10} {:>12} {:>6}".format(
            variant, s["correctness_rate"], s["refusal_pass_rate"],
            s["citation_validity_rate"], s["n_answers_with_citations"], s["n_runs"]))
    if verdict["problems"]:
        print("\nСравнение некорректно:")
        for item in verdict["problems"]:
            print(f"  - {item}")
    print(f"\nВердикт: {verdict['chosen_variant']} — {verdict['reason']}")

    if not args.no_json:
        from benchmarks.metrics import command_line, git_commit, iso_utc, save_results

        payload = {
            "benchmark": "citation_gate",
            "date_utc": iso_utc(),
            "git_commit": git_commit(),
            "command": command_line(),
            "inputs": paths,
            **verdict,
        }
        label = f"_{args.label}" if args.label else ""
        print(f"Сохранено: {save_results(payload, f'citation_gate{label}', fmt=['json'])}")


if __name__ == "__main__":
    main()
