#!/usr/bin/env python3
"""Despliegue FTP para Obi Modules API.

Sube solo los archivos indicados al docroot de producción, con respaldo local,
verificación SHA256 y (opcional) limpieza de cachés / migraciones aditivas /
smoke test.

Las credenciales NO viven en este archivo. Se leen del .env de la aplicación:

  Obi-Modules/.env
    FTP_HOST
    FTP_USER
    FTP_PASSWORD
    FTP_REMOTE_ROOT   (default "/")
    DEPLOY_URL        (ej. https://obi.trarocrm.cl)

Uso:
    python harness/deploy/ftp_deploy.py Modules/Cases/app/Http/Controllers/CaseController.php
    python harness/deploy/ftp_deploy.py --from-git HEAD~1 --clear-cache --smoke
    python harness/deploy/ftp_deploy.py --from-git origin/TraroCRM --dry-run

Seguridad:
- El script se niega a escribir si el destino remoto no tiene
  config/api.php + Modules/Core/module.json (evita subir al CRM por error).
- Nunca borra archivos remotos, salvo el runner temporal que él mismo crea.
- Nunca sube .env, vendor, node_modules, storage, tests ni dumps.
"""

from __future__ import annotations

import argparse
import hashlib
import io
import os
import re
import secrets
import ssl
import subprocess
import sys
import tempfile
import urllib.parse
import urllib.request
from datetime import datetime
from ftplib import FTP_TLS
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
LARAVEL_ROOT = REPO_ROOT / "Obi-Modules"
HARNESS_ROOT = REPO_ROOT / "harness"
DEFAULT_ENV_FILE = LARAVEL_ROOT / ".env"
HARNESS_ENV_FILE = LARAVEL_ROOT / ".env.harness"

SKIP_DIRS = (
    ".git/",
    ".idea/",
    "node_modules/",
    "vendor/",
    "tests/",
    "harness/",
    "storage/",
    "public/build/",
    "stubs/",
)

SKIP_FILES = {
    ".env",
    ".env-local",
    ".env.example",
    "AGENTS.md",
    "README.md",
    "phpunit.xml",
    "package.json",
    "package-lock.json",
    "vite.config.js",
    "vite-module-loader.js",
}

RUNTIME_PREFIXES = (
    "app/",
    "bootstrap/",
    "config/",
    "database/",
    "Modules/",
    "public/",
    "resources/",
    "routes/",
    "lang/",
)

FORBIDDEN_MIGRATION_PATTERNS = [
    r"\bdropColumn\b",
    r"\bdropIfExists\b",
    r"\bdrop\s*\(",
    r"\btruncate\s*\(",
    r"\brenameColumn\b",
    r"\brename\s*\(",
    r"migrate\s*:\s*fresh",
    r"migrate\s*:\s*refresh",
    r"db\s*:\s*wipe",
    r"->change\s*\(",
]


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


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def normalize_relative(raw: str) -> str | None:
    value = raw.replace("\\", "/").strip()
    if not value:
        return None

    candidate = Path(value)
    if candidate.is_absolute():
        for root in (LARAVEL_ROOT, REPO_ROOT):
            try:
                value = candidate.resolve().relative_to(root.resolve()).as_posix()
                break
            except ValueError:
                continue
        else:
            return None

    value = value.lstrip("./")
    if value.startswith("Obi-Modules/"):
        value = value[len("Obi-Modules/") :]
    return value or None


def should_skip(relative: str, allow_migrations: bool, allow_composer: bool) -> bool:
    if relative in SKIP_FILES:
        return True
    if relative.startswith(".env"):
        return True
    if any(relative.startswith(prefix) for prefix in SKIP_DIRS):
        return True
    if not any(relative.startswith(prefix) for prefix in RUNTIME_PREFIXES):
        return True

    is_migration = bool(re.search(r"(^|/)database/migrations/", relative))
    if is_migration and not allow_migrations:
        return True

    if relative in {"composer.json", "composer.lock"} and not allow_composer:
        return True

    if re.search(r"Modules/[^/]+/tests/", relative):
        return True
    if re.search(r"Modules/[^/]+/database/(factories|seeders)/", relative):
        return True

    return False


def collect_from_git(base: str) -> list[str]:
    result = subprocess.run(
        ["git", "-C", str(REPO_ROOT), "diff", "--name-only", f"{base}...HEAD"],
        check=False,
        capture_output=True,
        text=True,
    )
    if result.returncode != 0:
        raise RuntimeError(result.stderr.strip() or f"git diff falló para {base}")

    files: list[str] = []
    for line in result.stdout.splitlines():
        relative = normalize_relative(line)
        if relative:
            files.append(relative)
    return files


def dedupe(items: list[str]) -> list[str]:
    seen: set[str] = set()
    output: list[str] = []
    for item in items:
        if item not in seen:
            seen.add(item)
            output.append(item)
    return output


def remote_join(root: str, relative: str) -> str:
    root = "/" + root.strip("/") if root.strip("/") else ""
    return f"{root}/{relative.lstrip('/')}"


def remote_read(ftp: FTP_TLS, path: str) -> bytes | None:
    buffer = io.BytesIO()
    try:
        ftp.retrbinary("RETR " + path, buffer.write)
        return buffer.getvalue()
    except Exception:
        return None


def remote_exists(ftp: FTP_TLS, path: str) -> bool:
    if remote_read(ftp, path) is not None:
        return True
    try:
        ftp.size(path)
        return True
    except Exception:
        return False


def ensure_remote_dir(ftp: FTP_TLS, path: str) -> None:
    parts = path.split("/")[:-1]
    current = ""
    for part in parts:
        if not part:
            continue
        current = part if current == "" else f"{current}/{part}"
        try:
            ftp.mkd(current)
        except Exception:
            pass


def connect_ftp(host: str, user: str, password: str, insecure: bool) -> FTP_TLS:
    context = ssl.create_default_context()
    if insecure:
        context.check_hostname = False
        context.verify_mode = ssl.CERT_NONE

    ftp = FTP_TLS(context=context, timeout=60)
    ftp.encoding = "utf-8"
    ftp.connect(host, 21)
    ftp.login(user, password)
    ftp.prot_p()
    ftp.set_pasv(True)
    return ftp


def verify_remote_target(ftp: FTP_TLS, remote_root: str) -> list[str]:
    required = ["artisan", "config/api.php", "Modules/Core/module.json"]
    missing = [path for path in required if remote_read(ftp, remote_join(remote_root, path)) is None]
    return missing


def scan_migrations(files: list[str]) -> list[tuple[str, str]]:
    findings: list[tuple[str, str]] = []
    for relative in files:
        if not re.search(r"(^|/)database/migrations/.*\.php$", relative):
            continue
        local = LARAVEL_ROOT / relative
        if not local.is_file():
            continue
        text = local.read_text(encoding="utf-8", errors="ignore")
        # El down() puede tener dropColumn/dropIfExists legítimos; solo
        # revisamos lo que se ejecuta en up().
        up_only = re.split(r"function\s+down\s*\(", text, maxsplit=1, flags=re.IGNORECASE)[0]
        for pattern in FORBIDDEN_MIGRATION_PATTERNS:
            if re.search(pattern, up_only, re.IGNORECASE):
                findings.append((relative, pattern))
    return findings


def run_remote_action(
    ftp: FTP_TLS,
    remote_root: str,
    deploy_url: str,
    action: str,
    insecure_http: bool,
    extra: dict[str, str] | None = None,
) -> int:
    if not deploy_url:
        print("FALLO: falta DEPLOY_URL en .env para ejecutar acciones remotas.")
        return 2

    token = secrets.token_hex(24)
    filename = f"_obi_deploy_{token[:16]}.php"
    remote_path = remote_join(remote_root, f"public/{filename}")
    local_template = HARNESS_ROOT / "deploy" / "remote_runner.php"

    if not local_template.is_file():
        print(f"FALLO: no existe {local_template}")
        return 2

    content = local_template.read_text(encoding="utf-8").replace("__TOKEN__", token).encode("utf-8")
    ensure_remote_dir(ftp, remote_path)
    ftp.storbinary("STOR " + remote_path, io.BytesIO(content))
    uploaded = remote_read(ftp, remote_path)
    if uploaded != content:
        print("FALLO: el runner remoto no se subió correctamente.")
        try:
            ftp.delete(remote_path)
        except Exception:
            pass
        return 1

    url = deploy_url.rstrip("/") + "/" + filename
    payload = {"token": token, "action": action}
    if extra:
        payload.update(extra)
    data = urllib.parse.urlencode(payload).encode("utf-8")
    context = ssl.create_default_context()
    if insecure_http:
        context.check_hostname = False
        context.verify_mode = ssl.CERT_NONE

    request = urllib.request.Request(
        url,
        data=data,
        headers={"Content-Type": "application/x-www-form-urlencoded"},
        method="POST",
    )

    try:
        with urllib.request.urlopen(request, context=context, timeout=180) as response:
            body = response.read(8000).decode("utf-8", "replace")
            print(body)
            return 0 if response.status < 400 else 1
    except Exception as exc:
        print(f"FALLO al ejecutar '{action}' en {url}: {exc}")
        return 1
    finally:
        try:
            ftp.delete(remote_path)
        except Exception:
            pass


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description="Despliegue FTP de Obi Modules API")
    parser.add_argument("files", nargs="*", help="Archivos relativos a Obi-Modules/")
    parser.add_argument("--from-git", metavar="BASE", help="Detecta archivos cambiados desde BASE (ej. HEAD~1)")
    parser.add_argument("--clear-cache", action="store_true", help="Ejecuta optimize:clear en producción")
    parser.add_argument("--migrate", action="store_true", help="Ejecuta migraciones aditivas de un path/conexión")
    parser.add_argument("--migrate-path", help="Path de migraciones, ej. Modules/Cases/database/migrations")
    parser.add_argument("--migrate-database", help="Conexión de destino, ej. cases_db")
    parser.add_argument("--migrate-status", action="store_true", help="Muestra migrate:status en producción")
    parser.add_argument("--confirm-production", action="store_true", help="Confirma que se opera contra producción")
    parser.add_argument("--smoke", action="store_true", help="Ejecuta harness/checks/api_smoke.py al final")
    parser.add_argument("--dry-run", action="store_true", help="Muestra lo que haría sin conectarse")
    parser.add_argument("--check", action="store_true", help="Conecta y verifica el destino, sin subir nada")
    parser.add_argument(
        "--verify-tls",
        action="store_true",
        help="Valida el certificado FTPS (por defecto no: el cert del hosting no coincide con ftp.tusitioexpress.cl)",
    )
    parser.add_argument("--insecure-http", action="store_true", help="No valida el certificado HTTPS del runner/smoke")
    parser.add_argument("--allow-migrations", action="store_true", help="Permite subir archivos de migración")
    parser.add_argument("--allow-composer", action="store_true", help="Permite subir composer.json/lock")
    parser.add_argument("--remote-root", help="Sobrescribe FTP_REMOTE_ROOT")
    parser.add_argument("--env-file", help="Sobrescribe la ruta de Obi-Modules/.env")
    args = parser.parse_args(argv)

    # El certificado del hosting no coincide con ftp.tusitioexpress.cl; por
    # defecto FTPS va sin validación. Usa --verify-tls cuando el cert sea válido.
    ftp_insecure = not args.verify_tls
    http_insecure = args.insecure_http

    env_file = Path(args.env_file).expanduser() if args.env_file else DEFAULT_ENV_FILE
    load_env_file(env_file)
    if not args.env_file:
        load_env_file(HARNESS_ENV_FILE)

    raw_files: list[str] = list(args.files)
    if args.from_git:
        try:
            raw_files.extend(collect_from_git(args.from_git))
        except RuntimeError as exc:
            print(f"FALLO: {exc}")
            return 2

    files: list[str] = []
    skipped: list[str] = []
    for raw in dedupe(raw_files):
        relative = normalize_relative(raw)
        if not relative:
            skipped.append(raw)
            continue
        if should_skip(relative, args.allow_migrations, args.allow_composer):
            skipped.append(relative)
            continue
        if not (LARAVEL_ROOT / relative).is_file():
            print(f"AVISO: no existe localmente, se omite: {relative}")
            skipped.append(relative)
            continue
        files.append(relative)

    if not files and not args.check:
        print("No hay archivos para desplegar.")
        if skipped:
            print("Omitidos:")
            for item in skipped:
                print("  -", item)
        return 0

    if files:
        print("Archivos a desplegar:")
        for relative in files:
            print("  -", relative)
        if skipped:
            print("Omitidos:")
            for item in skipped:
                print("  -", item)

    if args.migrate:
        if not args.confirm_production:
            print("FALLO: --migrate exige --confirm-production.")
            return 2
        if not args.allow_migrations:
            print("FALLO: --migrate exige --allow-migrations para revisar/subir las migraciones.")
            return 2
        if not args.migrate_path or not args.migrate_database:
            print("FALLO: --migrate exige --migrate-path y --migrate-database.")
            print("Ejemplo: --migrate-path Modules/Cases/database/migrations --migrate-database cases_db")
            return 2

        migrate_path = Path(args.migrate_path.replace("\\", "/").strip("/"))
        local_migrations_dir = LARAVEL_ROOT / migrate_path
        if not local_migrations_dir.is_dir():
            print(f"FALLO: no existe el path de migraciones {local_migrations_dir}")
            return 2

        all_migrations = [
            path.relative_to(LARAVEL_ROOT).as_posix()
            for path in local_migrations_dir.rglob("*.php")
        ]
        risky = scan_migrations(dedupe(files + all_migrations))
        if risky:
            print("FALLO: se detectaron operaciones riesgosas en migraciones:")
            for relative, pattern in risky:
                print(f"  - {relative} ({pattern})")
            print("Corrige la migración o resuelve el cambio con SQL seguro (harness/migrations/README.md).")
            return 2

    if args.dry_run:
        print("Dry-run: no se subió nada.")
        return 0

    host = env("FTP_HOST")
    user = env("FTP_USER")
    password = env("FTP_PASSWORD")
    remote_root = args.remote_root or env("FTP_REMOTE_ROOT", "/")
    deploy_url = env("DEPLOY_URL")

    if not host or not user or not password:
        print("FALLO: faltan FTP_HOST, FTP_USER o FTP_PASSWORD en el .env.")
        print("La cuenta FTP del CRM no sirve para obi.trarocrm.cl; completa la cuenta de la API.")
        return 2

    try:
        ftp = connect_ftp(host, user, password, insecure=ftp_insecure)
    except Exception as exc:
        print(f"FALLO al conectar por FTP: {exc}")
        return 2

    try:
        missing = verify_remote_target(ftp, remote_root)
        if missing:
            print("FALLO: el destino FTP no parece ser la API OBI.")
            print("Faltan en el remoto:", ", ".join(missing))
            print("No se subió nada. Revisa FTP_REMOTE_ROOT o la cuenta FTP.")
            return 2

        if args.check:
            print(f"OK: destino FTP verificado ({host}:{remote_root}). No se subió nada.")
            return 0

        backup_dir = Path(tempfile.gettempdir()) / (
            "obi-deploy-backup-" + datetime.now().strftime("%Y%m%d-%H%M%S")
        )
        backup_dir.mkdir(parents=True, exist_ok=True)
        failures: list[tuple[str, str]] = []

        print(f"\nConectado a {host}; destino {remote_root}")
        for relative in files:
            local_path = LARAVEL_ROOT / relative
            remote_path = remote_join(remote_root, relative)
            local_data = local_path.read_bytes()
            local_hash = sha256(local_data)

            backup_path = backup_dir / relative
            backup_path.parent.mkdir(parents=True, exist_ok=True)
            old_data = remote_read(ftp, remote_path)
            if old_data is not None:
                backup_path.write_bytes(old_data)
                backup_note = f"backup {len(old_data)} bytes"
            else:
                backup_note = "sin backup remoto (archivo nuevo)"

            print(f"\n-> {relative}")
            print(f"   local  {len(local_data)} bytes  sha256={local_hash}")
            print(f"   {backup_note}")

            try:
                ensure_remote_dir(ftp, remote_path)
                ftp.storbinary(
                    "STOR " + remote_path,
                    io.BytesIO(local_data),
                    blocksize=1024 * 1024,
                )
                remote_data = remote_read(ftp, remote_path)
                if remote_data is None:
                    raise RuntimeError("no se pudo leer el archivo remoto después de subirlo")
                remote_hash = sha256(remote_data)
                remote_size = ftp.size(remote_path)
                print(f"   remoto {len(remote_data)} bytes  sha256={remote_hash}")
                if remote_hash != local_hash:
                    raise RuntimeError("hash remoto no coincide")
                if remote_size != len(local_data):
                    raise RuntimeError(f"size remoto {remote_size} != local {len(local_data)}")
                print("   OK")
            except Exception as exc:
                failures.append((relative, str(exc)))
                print("   FALLO:", exc)

        print("\nBackups locales:", backup_dir)

        if failures:
            print("\nFallos:")
            for relative, error in failures:
                print(" -", relative, ":", error)
            return 1

        print(f"\nDespliegue OK: {len(files)}/{len(files)} archivos verificados por SHA256.")

        if args.migrate_status:
            print("\n== migrate:status ==")
            extra = {}
            if args.migrate_database:
                extra["database"] = args.migrate_database
            if run_remote_action(
                ftp, remote_root, deploy_url, "migrate-status", http_insecure, extra
            ) != 0:
                return 1

        if args.migrate:
            print("\n== migrate --force ==")
            extra = {
                "path": args.migrate_path,
                "database": args.migrate_database,
            }
            if run_remote_action(
                ftp, remote_root, deploy_url, "migrate", http_insecure, extra
            ) != 0:
                return 1

        if args.clear_cache:
            print("\n== optimize:clear ==")
            if run_remote_action(ftp, remote_root, deploy_url, "clear-cache", http_insecure) != 0:
                return 1

        if args.smoke:
            print("\n== smoke test ==")
            smoke = HARNESS_ROOT / "checks" / "api_smoke.py"
            command = [sys.executable, str(smoke)]
            if http_insecure:
                command.append("--insecure")
            result = subprocess.run(command, check=False)
            if result.returncode != 0:
                return result.returncode

        return 0
    finally:
        try:
            ftp.quit()
        except Exception:
            pass


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
