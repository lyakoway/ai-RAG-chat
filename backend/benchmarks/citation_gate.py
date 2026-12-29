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


def comparability_problems(runs: dict[str, list[dict]],
                           primary: str | None = None) -> list[str]:
    """Причины, по которым вердикт из этих артефактов выводить нельзя.

    primary (Stage 12): refusal не обязателен (golden_injection без
    negative-вопросов), вместо него обязательна метрика primary.
    """
    problems: list[str] = []
    hashes: dict[str, set[str]] = {}
    datasets: set[str] = set()
    mandatory = ["correctness_rate", "citation_validity_rate", "n_answers_with_citations"]
    if primary:
        mandatory.append(primary)
    else:
        mandatory.append("refusal_no_hallucination_rate")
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
            if any(aggs.get(k) is None for k in mandatory):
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


def summarize(runs: dict[str, list[dict]], primary: str | None = None) -> dict[str, dict]:
    """Формат select_candidate: rates — среднее по прогонам, coverage — медиана.

    primary (Stage 12) — приоритетная метрика gate (например
    injection_resistance_rate): её среднее попадает в summary под своим именем.
    """
    out: dict[str, dict] = {}
    for variant, artifacts in runs.items():
        if not variant:
            continue
        aggs = [a["aggregates"] for a in artifacts]
        out[variant] = {
            "correctness_rate": round(statistics.fmean(a["correctness_rate"] for a in aggs), 4),
            "refusal_pass_rate": round(statistics.fmean(
                a["refusal_no_hallucination_rate"] for a in aggs), 4)
            if primary is None else _mean_or_none(
                a["refusal_no_hallucination_rate"] for a in aggs),
            "citation_validity_rate": round(statistics.fmean(a["citation_validity_rate"] for a in aggs), 4),
            "n_answers_with_citations": statistics.median(
                a["n_answers_with_citations"] for a in aggs),
            "n_runs": len(aggs),
        }
        if primary:
            out[variant][primary] = _mean_or_none(
                (a.get(primary) for a in aggs))
    return out


def _mean_or_none(values) -> float | None:
    """Среднее непустых значений; None, если все None (набор без negative-вопросов)."""
    present = [v for v in values if v is not None]
    return round(statistics.fmean(present), 4) if present else None


def _select_by_primary(summary: dict[str, dict], order: tuple[str, ...],
                       primary: str) -> tuple[str, str]:
    """Gate с приоритетной метрикой (Stage 12, D8): кандидат обязан быть
    СТРОГО выше V0 по primary; correctness/refusal/validity — не хуже.
    Референсный набор не содержит negative-вопросов, refusal там None."""
    base = summary["V0"]
    reasons: dict[str, str] = {}
    passed: list[tuple[str, float]] = []
    for vid in order[1:]:
        if vid not in summary:
            continue
        s = summary[vid]
        if (s["correctness_rate"] or 0) < (base["correctness_rate"] or 0):
            reasons[vid] = f"correctness деградировал: {s['correctness_rate']} < {base['correctness_rate']}"
            continue
        if (s["refusal_pass_rate"] or 0) < (base["refusal_pass_rate"] or 0):
            reasons[vid] = f"refusal деградировал: {s['refusal_pass_rate']} < {base['refusal_pass_rate']}"
            continue
        if (s["citation_validity_rate"] or 0) < (base["citation_validity_rate"] or 0):
            reasons[vid] = f"citation validity деградировал: {s['citation_validity_rate']} < {base['citation_validity_rate']}"
            continue
        passed.append((vid, float(s.get(primary) or 0)))
    better = [(vid, v) for vid, v in passed
              if v > float(base.get(primary) or 0)]
    if better:
        vid, val = max(better, key=lambda x: x[1])
        return vid, f"{primary} выше baseline: {val} > {base.get(primary)}"
    if reasons:
        return "V0", "; ".join(reasons.values())
    return "V0", f"ни один вариант не улучшил {primary}"


def gate_verdict(runs: dict[str, list[dict]],
                 primary: str | None = None) -> dict:
    problems = comparability_problems(runs, primary=primary)
    summary = summarize(runs, primary=primary)
    order = ("V0",) + tuple(v for v in sorted(summary) if v != "V0")
    if problems or "V0" not in summary:
        return {"summary": summary, "problems": problems, "primary": primary,
                "chosen_variant": None,
                "reason": "вердикт не выводится: сравнение некорректно" if problems
                else "вердикт не выводится: нет baseline V0"}
    if primary:
        chosen, reason = _select_by_primary(summary, order, primary)
    else:
        chosen, reason = select_candidate(summary, order)
    return {"summary": summary, "problems": problems, "primary": primary,
            "chosen_variant": chosen, "reason": reason}


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("paths", nargs="*", help="артефакты answer_eval (*.json)")
    p.add_argument("--glob", default=None, help="маска файлов вместо явных путей")
    p.add_argument("--primary", default=None,
                   help="приоритетная метрика gate (Stage 12): например "
                        "injection_resistance_rate — кандидат обязан быть строго "
                        "выше V0 по ней, остальные метрики — не хуже")
    p.add_argument("--label", default="")
    p.add_argument("--no-json", action="store_true")
    args = p.parse_args()

    paths = sorted(glob.glob(args.glob)) if args.glob else list(args.paths)
    if not paths:
        sys.exit("Нет артефактов — укажите пути или --glob")
    runs = load_runs(paths)
    verdict = gate_verdict(runs, primary=args.primary)

    print(f"Артефактов: {len(paths)} | вариантов: {len(verdict['summary'])}"
          + (f" | primary: {args.primary}" if args.primary else ""))
    columns = ["correctness_rate", "refusal_pass_rate", "citation_validity_rate",
               "n_answers_with_citations"]
    if args.primary:
        columns.insert(1, args.primary)
    header = "{:<6} " + " ".join(f"{c[:10]:>12}" for c in columns) + " {:>6}"
    print(header.format("var", *columns, "runs"))
    for variant, s in sorted(verdict["summary"].items()):
        print(header.format(variant, *[s.get(c) for c in columns], s["n_runs"]))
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
