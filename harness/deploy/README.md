# Deploy FTP — Obi Modules API

Sube archivos al docroot Laravel de producción (`obi.trarocrm.cl`) por FTPS.

## Credenciales

Se leen de `Obi-Modules/.env.harness` (ignorado por git). El script carga
primero `Obi-Modules/.env` (copia de producción) y luego `.env.harness`:

```env
FTP_HOST=ftp.tusitioexpress.cl
FTP_USER=pablodev@obi.trarocrm.cl
FTP_PASSWORD=...
FTP_REMOTE_ROOT=/
DEPLOY_URL=https://obi.trarocrm.cl
```

También se pueden pasar como variables de entorno; si existen, tienen prioridad.

**No uses la cuenta del CRM** (`opencode@trarocrm.cl`): su raíz es el docroot del
CRM. El script verifica que el remoto tenga `config/api.php` y
`Modules/Core/module.json`; si no, aborta antes de escribir.

## Uso

Desde la raíz del repo (`Obi-Modules-Api/`):

```bash
# verificar que el FTP apunta a la API (no sube nada)
python harness/deploy/ftp_deploy.py --check

# archivos explícitos, relativos a Obi-Modules/
python harness/deploy/ftp_deploy.py Modules/Cases/app/Http/Controllers/CaseController.php

# cambios desde un commit/rama
python harness/deploy/ftp_deploy.py --from-git HEAD~1 --clear-cache --smoke

# ver sin subir
python harness/deploy/ftp_deploy.py --from-git origin/TraroCRM --dry-run
```

## Qué hace

1. Filtra archivos no desplegables (`.env`, tests, harness, vendor, storage, etc.).
2. Conecta por FTPS (TLS explícito).
3. Verifica el marcador del destino (`artisan`, `config/api.php`,
   `Modules/Core/module.json`).
4. Respalda cada archivo remoto en `%TEMP%/obi-deploy-backup-*`.
5. Sube y verifica SHA256 + tamaño.
6. Opcional: `--clear-cache`, `--migrate-status`, `--migrate`, `--smoke`.

## Flags

| Flag | Efecto |
|---|---|
| `--from-git BASE` | Detecta archivos con `git diff BASE...HEAD` |
| `--clear-cache` | Ejecuta `optimize:clear` vía runner temporal |
| `--migrate-status` | Ejecuta `migrate:status` |
| `--migrate` | Ejecuta `migrate --force` en un path/conexión (requiere los flags de abajo) |
| `--migrate-path` | Path de migraciones (ej. `Modules/Cases/database/migrations`) |
| `--migrate-database` | Conexión de destino (ej. `cases_db`) |
| `--confirm-production` | Confirma operación contra producción |
| `--smoke` | Corre `harness/checks/api_smoke.py` al final |
| `--dry-run` | No conecta ni sube |
| `--check` | Conecta y verifica el destino, sin subir nada |
| `--verify-tls` | Valida el certificado FTPS (por defecto NO: el cert del hosting no coincide) |
| `--insecure-http` | No valida el certificado HTTPS del runner/smoke |
| `--allow-migrations` | Permite subir archivos de migración |
| `--allow-composer` | Permite subir `composer.json/lock` |
| `--remote-root` | Sobrescribe `FTP_REMOTE_ROOT` |
| `--env-file` | Sobrescribe la ruta del `.env` |

## Migraciones

- **Por defecto no se suben** archivos de `database/migrations/`.
- Para subirlos: `--allow-migrations`.
- Para ejecutarlos: `--migrate --confirm-production --allow-migrations --migrate-path Modules/Cases/database/migrations --migrate-database cases_db`.
- Antes de ejecutar, el script escanea todas las migraciones de ese path y aborta si encuentra
  `drop`, `truncate`, `rename`, `dropColumn`, `->change(...)`, `migrate:fresh`,
  etc.
- Si el cambio es riesgoso, **no uses `--migrate`**: prepara SQL seguro con
  backup + backfill + verificación (ver `harness/migrations/README.md`).

## Runner temporal

`remote_runner.php` se sube como `public/_obi_deploy_<random>.php`, se invoca
por HTTPS con un token aleatorio y se autodestruye. Acciones: `clear-cache`,
`migrate`, `migrate-status`. Si algo falla, el script intenta borrarlo por FTP.

## Limitaciones

- No se puede ejecutar `composer install` por FTP. Si cambian dependencias,
  coordina con acceso a consola.
- No se puede invalidar opcache de forma explícita; `optimize:clear` + la
  relectura de archivos suele bastar en LiteSpeed/PHP-FPM.
- No borra archivos remotos eliminados en el repo. Si una feature elimina un
  archivo, hay que borrarlo manualmente (con autorización) o dejar el huérfano.
