"""Smoke проверки Quick start: приложение стартует с окружением из .env.example.

Без файла .env и без переменных, заданных руками — так выглядит свежий клон и
образ Docker. Приложение копируется во временный каталог, чтобы локальный
backend/.env не влиял на результат (в образе его нет).

Регрессия Stage 7: после введения strict-режима по умолчанию (Stage 4B) пример
окружения не задавал WORKSPACE_AUTH_MODE — приложение падало на старте с
ValueError, и это не ловилось ни одним тестом.

Запуск (из backend/):
    .venv/bin/python scripts/smoke_quickstart.py      # → IMPORT OK, код выхода 0
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent  # backend/

# Унаследуется от оболочки: минимум, нужный интерпретатору (без ключей провайдеров).
_PASSTHROUGH = ("PATH", "HOME", "LANG", "LC_ALL", "TMPDIR", "SSL_CERT_FILE",
                "REQUESTS_CA_BUNDLE")


def parse_env_file(path: Path) -> dict[str, str]:
    """KEY=VALUE из файла окружения; комментарии и пустые строки пропускаются."""
    out: dict[str, str] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            key, _, value = line.partition("=")
            out[key.strip()] = value.strip()
    return out


def boot_from_env_example(backend_dir: Path = BASE,
                          workdir: Path | None = None) -> tuple[int, str, str]:
    """Импортирует app.main в чистом каталоге с окружением из .env.example.

    workdir=None — использовать и удалить временный каталог; иначе работать в
    переданном каталоге (тесты). Возвращает (returncode, stdout, stderr).
    """
    cleanup = workdir is None
    root = Path(tempfile.mkdtemp(prefix="quickstart-")) if cleanup else workdir
    try:
        shutil.copytree(backend_dir / "app", root / "app",
                        ignore=shutil.ignore_patterns("__pycache__"))
        env = {key: os.environ[key] for key in _PASSTHROUGH if os.environ.get(key)}
        env.update(parse_env_file(backend_dir / ".env.example"))
        env.update({
            "UPLOAD_DIR": str(root / "uploads"),
            "CHROMA_DIR": str(root / "chroma"),
            "DATABASE_URL": f"sqlite:///{root / 'app.db'}",
        })
        proc = subprocess.run(
            [sys.executable, "-c", "import app.main"], cwd=root, env=env,
            capture_output=True, text=True, timeout=180,
        )
        return proc.returncode, proc.stdout, proc.stderr
    finally:
        if cleanup:
            shutil.rmtree(root, ignore_errors=True)


def main() -> int:
    code, out, err = boot_from_env_example()
    if code != 0:
        print("IMPORT FAILED")
        print((err or out)[-4000:])
        return 1
    print("IMPORT OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
