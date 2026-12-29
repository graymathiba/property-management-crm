"""Iteration 7 smoke test: production hardening.

Verifies the health probe, the production security settings (loaded with
DEBUG off), and that the deployment artifacts are present.

    $env:DATABASE_URL="sqlite:///db.sqlite3"
    $env:DJANGO_ALLOWED_HOSTS="testserver,localhost,127.0.0.1"
    & ".venv\\Scripts\\python.exe" smoke_test_iter7.py
"""
import json
import os
import subprocess
import sys
from pathlib import Path

import django

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
os.environ["DATABASE_URL"] = "sqlite:///db.sqlite3"
os.environ["DJANGO_ALLOWED_HOSTS"] = "testserver,localhost,127.0.0.1"

django.setup()

from rest_framework.test import APIClient  # noqa: E402

BASE_DIR = Path(__file__).resolve().parent

PROBE = """
import django, os
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
django.setup()
from django.conf import settings
print(django.VERSION[:2])
assert settings.SECURE_SSL_REDIRECT is True
assert settings.SESSION_COOKIE_SECURE is True
assert settings.CSRF_COOKIE_SECURE is True
assert settings.SECURE_HSTS_SECONDS > 0
assert settings.SECURE_CONTENT_TYPE_NOSNIFF is True
assert settings.X_FRAME_OPTIONS == "DENY"
assert settings.SECURE_PROXY_SSL_HEADER == ("HTTP_X_FORWARDED_PROTO", "https")
print("PROD_SETTINGS_OK")
"""


def run(cmd, **env):
    full_env = {
        **os.environ,
        "DJANGO_SECRET_KEY": "iter7-secret-key-0123456789abcdef",
        "DATABASE_URL": "sqlite:///db.sqlite3",
        **env,
    }
    return subprocess.run(
        cmd, cwd=str(BASE_DIR), env=full_env, capture_output=True, text=True
    )


def main():
    # --- health probe (unauthenticated) ---
    client = APIClient()
    r = client.get("/health/")
    assert r.status_code == 200, r.content
    body = r.json()
    assert body["success"] is True, body
    assert body["data"]["status"] == "healthy", body
    assert body["data"]["checks"]["database"] == "ok", body

    # --- production security settings load with DEBUG off ---
    proc = run(
        [sys.executable, "-c", PROBE],
        DJANGO_DEBUG="False",
        DJANGO_SECURE_SSL_REDIRECT="True",
    )
    assert proc.returncode == 0, proc.stderr
    assert "PROD_SETTINGS_OK" in proc.stdout, proc.stdout

    # --- deploy check passes (warnings allowed) ---
    proc = run(
        [sys.executable, "manage.py", "check", "--deploy"],
        DJANGO_DEBUG="False",
    )
    assert proc.returncode == 0, proc.stderr + proc.stdout

    # --- deployment artifacts present ---
    for artifact in [
        "Dockerfile",
        "docker-compose.yml",
        ".dockerignore",
        "docker/entrypoint.sh",
        ".github/workflows/ci.yml",
    ]:
        assert (BASE_DIR / artifact).is_file(), f"missing artifact: {artifact}"

    # --- schema still builds clean ---
    proc = run([sys.executable, "manage.py", "spectacular", "--file", "schema.yml"])
    assert proc.returncode == 0, proc.stderr
    schema = (BASE_DIR / "schema.yml").read_text(encoding="utf-8")
    assert "/health/" in schema, "health endpoint missing from schema"

    print(
        "ITER7 SMOKE PASSED: health probe OK, production security settings "
        "enforced with DEBUG off, deploy check clean, container/CI artifacts "
        "present and schema includes /health/."
    )


if __name__ == "__main__":
    main()
