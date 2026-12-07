#!/usr/bin/env python3
"""Smoke test de la API OBI en producción.

Lee el .env de Obi-Modules/ y consulta los endpoints /ping-<modulo> de cada
módulo. Verifica HTTP 200 y que el JSON devuelva el pong esperado.

Uso:
    python harness/checks/api_smoke.py
    python harness/checks/api_smoke.py --insecure
    python harness/checks/api_smoke.py --base-url https://obi.trarocrm.cl
"""

from __future__ import annotations

import argparse
import json
import os
import ssl
import sys
import urllib.error
import urllib.request
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_ENV_FILE = REPO_ROOT / "Obi-Modules" / ".env"
HARNESS_ENV_FILE = REPO_ROOT / "Obi-Modules" / ".env.harness"

PINGS = {
    "banks": "Banks",
    "cases": "Cases",
    "customers": "Customers",
    "geography": "Geography",
    "mailing": "Mailing",
    "reports": "Reports",
    "schedules": "Schedules",
    "users": "Users",
}


def load_env_file(path: Path) -> None:
    if not path.is_file():
        return
    for raw_line in path.read_text(encoding="utf-8", errors="ignore").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if key and key not in os.environ:
            os.environ[key] = value


def env(key: str, default: str = "") -> str:
    return os.environ.get(key, default).strip()


def module_version(module: str) -> str:
    return env(f"API_VERSION_{module.upper()}", env("API_VERSION", "v1"))


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description="Smoke test de Obi Modules API")
    parser.add_argument("--base-url", default="", help="Sobrescribe APP_URL/DEPLOY_URL")
    parser.add_argument("--env-file", default=str(DEFAULT_ENV_FILE))
    parser.add_argument("--insecure", action="store_true", help="No valida el certificado TLS")
    parser.add_argument("--timeout", type=float, default=30.0)
    args = parser.parse_args(argv)

    env_file = Path(args.env_file)
    load_env_file(env_file)
    if env_file.resolve() == DEFAULT_ENV_FILE.resolve():
        load_env_file(HARNESS_ENV_FILE)

    base_url = (args.base_url or env("SMOKE_BASE_URL") or env("APP_URL") or env("DEPLOY_URL")).rstrip("/")
    gateway = env("API_GATEWAY_PREFIX", "api").strip("/")
    api_key = env("TRUSTED_INTERNAL_API_KEY")

    if not base_url:
        print("FALLO: falta APP_URL/DEPLOY_URL/SMOKE_BASE_URL en .env")
        return 2
    if not api_key:
        print("FALLO: falta TRUSTED_INTERNAL_API_KEY en .env")
        return 2

    context = ssl.create_default_context()
    if args.insecure:
        context.check_hostname = False
        context.verify_mode = ssl.CERT_NONE

    failures: list[str] = []

    for module, expected in PINGS.items():
        version = module_version(module)
        url = f"{base_url}/{gateway}/{module}/{version}/ping-{module}"
        request = urllib.request.Request(
            url,
            headers={
                "Accept": "application/json",
                "X-Internal-Key": api_key,
                "User-Agent": "obi-api-smoke/1.0",
            },
            method="GET",
        )

        try:
            with urllib.request.urlopen(request, context=context, timeout=args.timeout) as response:
                body = response.read(2000).decode("utf-8", "replace")
                status = response.status
        except urllib.error.HTTPError as exc:
            body = exc.read(1000).decode("utf-8", "replace")
            status = exc.code
        except Exception as exc:
            print(f"FALLO {module:12s} {url} -> {exc.__class__.__name__}: {exc}")
            failures.append(module)
            continue

        pong = None
        try:
            payload = json.loads(body)
            pong = payload.get("pong")
        except Exception:
            pass

        if status == 200 and pong == expected:
            print(f"OK    {module:12s} {status} pong={pong}")
        else:
            print(f"FALLO {module:12s} {status} pong={pong!r} body={body[:200]!r}")
            failures.append(module)

    print()
    if failures:
        print(f"Smoke test FALLÓ: {len(failures)} módulo(s): {', '.join(failures)}")
        return 1

    print(f"Smoke test OK: {len(PINGS)} módulos respondieron.")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
