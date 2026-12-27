"""Stage 7: приложение стартует с окружением из .env.example.

Без файла .env и без переменных, заданных руками — так выглядит свежий клон и
образ Docker. Оба первых теста были красными до исправления: в .env.example не
было WORKSPACE_AUTH_MODE, а режим по умолчанию (strict) без WORKSPACE_TOKENS
не стартует.
"""
from __future__ import annotations

import sys
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE))

from scripts.smoke_quickstart import boot_from_env_example, parse_env_file


def test_env_example_is_consistent_with_boot_rules():
    from app.config import parse_workspace_tokens

    env = parse_env_file(BASE / ".env.example")
    mode = env.get("WORKSPACE_AUTH_MODE", "strict")
    assert mode in ("strict", "demo")
    # strict без токенов не стартует: пример обязан быть согласованным с кодом
    parse_workspace_tokens(mode, env.get("WORKSPACE_TOKENS", ""))


def test_app_imports_with_env_example_only(tmp_path):
    code, out, err = boot_from_env_example(workdir=tmp_path)
    assert code == 0, (err or out)[-1500:]


def test_env_example_has_no_active_secrets():
    """Ключи и токены в примере — только закомментированные."""
    env = parse_env_file(BASE / ".env.example")
    active = [k for k in env if k.endswith("_API_KEY") or k == "WORKSPACE_TOKENS"]
    assert active == [], f"в .env.example есть активные секреты: {active}"
