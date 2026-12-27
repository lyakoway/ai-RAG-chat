"""Smoke-test запущенного приложения: путь пользователя после запуска образа.

Проверяет то же, что сделает человек после `docker run`: health → список моделей
→ загрузка демо-пака → все документы ready → в логах контейнера нет Traceback.
Загрузка демо проверяет fastembed и Chroma внутри контейнера.

Запуск (из backend/):
    python scripts/smoke_docker.py <image>                              # нужен docker CLI
    python scripts/smoke_docker.py --base-url http://127.0.0.1:18090     # уже запущенный инстанс

CI (из корня репозитория; скрипту нужен только stdlib):
    python backend/scripts/smoke_docker.py ai-rag-chat:ci --boot-timeout 300 --ingest-timeout 600

Таймауты стоит увеличивать там, где модель эмбеддингов скачивается при первом
запросе (свежий контейнер): щедрый таймаут не скрывает провал, лишь позже его показывает.
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time
import urllib.error
import urllib.request

CONTAINER_PORT = 7860  # порт образа (HF Spaces / CMD в Dockerfile)


class SmokeError(Exception):
    pass


def _request(base_url: str, path: str, *, method: str = "GET",
             headers: dict[str, str] | None = None, timeout: float = 15.0):
    req = urllib.request.Request(base_url.rstrip("/") + path, method=method, headers=headers or {})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        body = resp.read().decode("utf-8")
    return resp.status, (json.loads(body) if body else None)


def _wait_get(base_url: str, path: str, timeout_s: float, step_s: float = 2.0,
              headers: dict[str, str] | None = None):
    """Ждёт успешного GET; возвращает (status, body)."""
    deadline = time.monotonic() + timeout_s
    last: Exception | None = None
    while True:
        try:
            return _request(base_url, path, headers=headers)
        except (urllib.error.URLError, OSError, ValueError) as exc:
            last = exc
            if time.monotonic() >= deadline:
                raise SmokeError(f"no response on {path} within {timeout_s:.0f}s: {last}") from exc
            time.sleep(step_s)


def check_instance(base_url: str, *, headers: dict[str, str] | None = None,
                   boot_timeout_s: float = 120.0, ingest_timeout_s: float = 300.0) -> dict:
    """Путь пользователя по HTTP. Бросает SmokeError на первом расхождении."""
    _, health = _wait_get(base_url, "/api/health", boot_timeout_s, headers=headers)
    if not isinstance(health, dict) or health.get("status") != "ok":
        raise SmokeError(f"unexpected health body: {health!r}")

    _, models = _request(base_url, "/api/models", headers=headers)
    if "mock" not in {m.get("id") for m in models or []}:
        raise SmokeError("model list has no offline demo model")

    status, _ = _request(base_url, "/api/documents/demo", method="POST", headers=headers)
    if status != 201:
        raise SmokeError(f"POST /api/documents/demo returned {status}")
    _, docs = _request(base_url, "/api/documents", headers=headers)
    if not docs:
        raise SmokeError("no documents after POST /api/documents/demo")

    deadline = time.monotonic() + ingest_timeout_s
    while any(d["status"] == "processing" for d in docs) and time.monotonic() < deadline:
        time.sleep(2.0)
        _, docs = _request(base_url, "/api/documents", headers=headers)
    not_ready = [d for d in docs if d["status"] != "ready"]
    if not_ready:
        raise SmokeError("documents not ready: " + "; ".join(
            f"{d['filename']}: {d['status']} {d.get('error') or ''}".strip() for d in not_ready))
    return {"health": health.get("status"), "models": len(models), "documents_ready": len(docs)}


def _container_logs(name: str) -> str:
    proc = subprocess.run(["docker", "logs", name], capture_output=True, text=True)
    return proc.stdout + proc.stderr


def run_container_smoke(image: str, *, port: int = 18080,
                        boot_timeout_s: float = 120.0, ingest_timeout_s: float = 300.0) -> dict:
    """Поднимает контейнер с окружением образа (без ключей и без .env) и проверяет его."""
    name = f"ai-rag-smoke-{int(time.time())}"
    subprocess.run(
        ["docker", "run", "-d", "--name", name, "-p", f"{port}:{CONTAINER_PORT}", image],
        check=True, capture_output=True, text=True,
    )
    try:
        summary = check_instance(f"http://127.0.0.1:{port}", boot_timeout_s=boot_timeout_s,
                                 ingest_timeout_s=ingest_timeout_s)
    except SmokeError:
        print("\n".join(_container_logs(name).splitlines()[-60:]), file=sys.stderr)
        raise
    finally:
        # Логи — до удаления контейнера: Traceback в логах считается провалом.
        logs = _container_logs(name)
        subprocess.run(["docker", "rm", "-f", name], capture_output=True)
    if "Traceback" in logs:
        raise SmokeError("Traceback in container logs")
    return summary


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("image", nargs="?", help="локальный образ Docker")
    p.add_argument("--base-url", default=None, help="проверить уже запущенный инстанс")
    p.add_argument("--port", type=int, default=18080, help="хост-порт для контейнера")
    p.add_argument("--boot-timeout", type=float, default=120.0,
                   help="секунд на доступность /api/health")
    p.add_argument("--ingest-timeout", type=float, default=300.0,
                   help="секунд на перевод демо-документов в ready")
    args = p.parse_args()
    try:
        if args.base_url:
            summary = check_instance(args.base_url, boot_timeout_s=args.boot_timeout,
                                     ingest_timeout_s=args.ingest_timeout)
            label = "SMOKE OK"
        elif args.image:
            summary = run_container_smoke(args.image, port=args.port, boot_timeout_s=args.boot_timeout,
                                          ingest_timeout_s=args.ingest_timeout)
            label = "DOCKER SMOKE OK"
        else:
            p.error("укажите образ или --base-url")
        for key, value in summary.items():
            print(f"{key}: {value}")
        print(label)
        return 0
    except (SmokeError, subprocess.CalledProcessError) as exc:
        print(f"SMOKE FAILED: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
