"""Сверка чисел в документах с артефактами (Stage 16.1).

docs/claims.json — список утверждений: строка «rendered» в документе обязана
совпадать со значением, вычисленным из артефакта (select + path + format).
Правило этапа: расходится — правится ДОКУМЕНТ, а не артефакт; если правка
документа меняет смысл вывода — эскалация (стоп-правило Stage 16).

Специальный источник «pytest:collect-only» — живой подсчёт собранных тестов
(README обещает «392 pytest tests» — это проверяется, а не декларируется).

Запуск (из backend/):
    .venv/bin/python benchmarks/doc_audit.py            # печать сводки, exit 1 при расхождении
"""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parent.parent
ROOT = BACKEND.parent


def format_value(value, fmt: str) -> str:
    """percent1 — доля в проценты с одним знаком (0.8723 → «87.2%»);
    int — целое; raw — как хранится (0.9255 → «0.9255»)."""
    if fmt == "percent1":
        return f"{round(value * 100, 1):g}%"
    if fmt == "int":
        return str(int(value))
    if fmt == "raw":
        return str(value)
    raise ValueError(f"неизвестный формат: {fmt!r}")


def get_value(blob, select: dict | None, path: str):
    """Значение по path (точки — вложенность). select фильтрует список:
    {"key": "strategy", "value": "hybrid", "in": "results"} — «in» задаёт
    путь к списку внутри артефакта (ключи выписываются из фактического
    артефакта, не угадываются)."""
    node = blob
    if select:
        if select.get("in"):
            for part in select["in"].split("."):
                node = node[part]
        key, expected = select["key"], select["value"]
        node = next(item for item in node if item.get(key) == expected)
    for part in path.split("."):
        node = node[part]
    return node


def pytest_collected_count() -> int:
    """Живой подсчёт: pytest --collect-only -q, строки с '::' — это тесты."""
    proc = subprocess.run(
        [sys.executable, "-m", "pytest", "--collect-only", "-q", str(BACKEND)],
        capture_output=True, text=True, timeout=120,
    )
    return sum(1 for line in proc.stdout.splitlines() if "::" in line)


def load_artifact_value(artifact: str, select: dict | None, path: str):
    if artifact == "pytest:collect-only":
        return pytest_collected_count()
    blob = json.loads((ROOT / artifact).read_text(encoding="utf-8"))
    return get_value(blob, select, path)


def audit(claims: list[dict], *, root: Path = ROOT) -> list[str]:
    """Возвращает список расхождений (пустой список — всё сходится)."""
    failures: list[str] = []
    for claim in claims:
        doc_path = root / claim["doc"]
        try:
            doc_text = doc_path.read_text(encoding="utf-8")
        except OSError as exc:
            failures.append(f"{claim['doc']}: документ не читается ({exc})")
            continue
        try:
            value = load_artifact_value(claim["artifact"], claim.get("select"), claim["path"])
            rendered = format_value(value, claim["format"])
        except Exception as exc:  # noqa: BLE001 — артефакт/путь сломаны: это тоже расхождение
            failures.append(
                f"{claim['doc']}: артефакт {claim['artifact']} ({claim['path']}) не читается: {exc}")
            continue
        if rendered not in doc_text:
            failures.append(
                f"{claim['doc']}: «{rendered}» (из {claim['artifact']} → {claim['path']}) "
                f"не найдено в документе; в claims записано «{claim['rendered']}»")
    return failures


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--claims", default=str(ROOT / "docs" / "claims.json"))
    args = p.parse_args()

    claims = json.loads(Path(args.claims).read_text(encoding="utf-8"))["claims"]
    failures = audit(claims)
    print(f"Утверждений: {len(claims)} | расхождений: {len(failures)}")
    for failure in failures:
        print(f"  ✗ {failure}")
    if failures:
        print("\nПравило Stage 16: расходится — правится документ, а не артефакт.")
        return 1
    print("Все числа документов сходятся с артефактами.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
