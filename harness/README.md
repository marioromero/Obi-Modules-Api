# Harness — Obi Modules API

Herramientas de apoyo para trabajar en este repositorio sin romper producción.
La app Laravel vive en `Obi-Modules/`.

## Contenido

```
harness/
├── checks/
│   └── api_smoke.py          # smoke test de los /ping-<modulo>
├── deploy/
│   ├── ftp_deploy.py         # sube archivos por FTPS + verifica SHA256
│   ├── remote_runner.php     # runner temporal (caché/migraciones)
│   └── README.md             # detalle del deploy
├── features/
│   ├── _template.md          # plantilla para documentar una característica
│   └── index.md              # índice de features
├── mcp/
│   └── mysql_env_mcp.cjs     # lanzador MCP MariaDB (solo lectura)
├── migrations/
│   └── README.md             # política de migraciones seguras
└── README.md
```

## Requisitos

- Node.js 18+ (probado con 24) para el MCP.
- Python 3.10+ para deploy/smoke (probado con 3.12).
- PHP 8.2+ y Composer **no están instalados en esta máquina Windows**; los tests
  `php artisan test` deben ejecutarse en un entorno que los tenga.
- Acceso FTPS a `obi.trarocrm.cl` (pendiente: ver “Bloqueo actual”).
- Acceso de red al MariaDB remoto `tusitioexpress.cl:3306`.

## `.env`

El archivo `Obi-Modules/.env` está en `.gitignore` y es la fuente de credenciales
para MCP/deploy/smoke. **Nunca se commitea.**

Si existe el `.env` real de producción, debe ser copia exacta del servidor. Si no
existe, se puede usar una copia local de trabajo, pero no se debe asumir que sus
valores son los de producción.

Variables relevantes:

```env
APP_URL=https://obi.trarocrm.cl
API_GATEWAY_PREFIX=obi/api
TRUSTED_INTERNAL_API_KEY=...
MCP_DB_HOST=tusitioexpress.cl

FTP_HOST=
FTP_USER=
FTP_PASSWORD=
FTP_REMOTE_ROOT=/
DEPLOY_URL=https://obi.trarocrm.cl

# Producción (una por módulo)
CASES_DB_HOST=...
CASES_DB_PORT=3306
CASES_DB_DATABASE=grupoint_obi_cases
CASES_DB_USERNAME=...
CASES_DB_PASSWORD=...

# QA (para pruebas aisladas)
QA_CASES_DB_HOST=...
QA_CASES_DB_DATABASE=grupoint_obi_cases_qa
QA_CASES_DB_USERNAME=...
QA_CASES_DB_PASSWORD=...
```

## MCP MariaDB (solo lectura)

El workspace `C:\Users\Dayshka\obitraro` tiene un `opencode.json` que registra
(usa rutas absolutas; si mueves la carpeta, actualízalas):

| MCP | Perfil | Base | Uso |
|---|---|---|---|
| `mysql_obi` | `obi` | `grupoint_obi_cases` | producción, solo lectura |
| `mysql_obi_qa` | `qa` | `grupoint_obi_cases_qa` | QA, solo lectura |
| `mysql_traro` | `traro` | `grupoint_traro` | CRM, solo lectura |

El lanzador lee `Obi-Modules/.env` y arranca
`@benborla29/mcp-server-mysql` con `ALLOW_INSERT/UPDATE/DELETE/DDL=false`.

Prueba manual del lanzador:

```bash
node harness/mcp/mysql_env_mcp.cjs obi
```

No imprime la contraseña; solo el perfil, la base y el host.

Consulta multi-base (el usuario `grupoint_obi` ve todas las `grupoint_obi_*`):

```sql
SELECT COUNT(*) FROM grupoint_obi_cases.cases;
SELECT COUNT(*) FROM grupoint_obi_users.users;
SELECT COUNT(*) FROM grupoint_obi_configurations.configurations;
```

## Deploy FTP

```bash
# archivos explícitos (relativos a Obi-Modules/)
python harness/deploy/ftp_deploy.py Modules/Cases/app/Http/Controllers/CaseController.php

# detectar cambios desde el último commit
python harness/deploy/ftp_deploy.py --from-git HEAD~1 --clear-cache --smoke

# solo ver qué haría
python harness/deploy/ftp_deploy.py --from-git origin/TraroCRM --dry-run
```

El script aborta si el destino remoto no tiene `config/api.php` +
`Modules/Core/module.json`; así se evita subir al CRM por error.

## Smoke test

```bash
python harness/checks/api_smoke.py
```

Verifica los 8 módulos con ruta `ping`:

```
/obi/api/banks/v1/ping-banks
/obi/api/cases/v1/ping-cases
...
```

## Feature log

Cada característica debe tener su archivo `harness/features/<slug>.md` con:

- objetivo y criterios de aceptación,
- archivos tocados,
- cambios de contrato API,
- cambios de BD (migración/SQL/nada),
- pruebas ejecutadas,
- deploy (archivos, caché, smoke),
- rollback.

Usa `harness/features/_template.md`.

## Bloqueo actual: FTP de la API

La única cuenta FTP disponible en el `.env` del CRM es
`opencode@trarocrm.cl`, y su raíz es el docroot del **CRM**, no el de
`obi.trarocrm.cl`. El deploy la rechaza. Falta:

- `FTP_HOST` / `FTP_USER` / `FTP_PASSWORD` de la cuenta de `obi.trarocrm.cl`.
- `FTP_REMOTE_ROOT` si la raíz FTP no es el directorio Laravel de la API.

Mientras no exista, se puede trabajar, commitear, pushear y consultar la BD por
MCP, pero **no se puede desplegar**. No uses la cuenta del CRM para “probar”:
sobrescribirías el CRM.

## Seguridad

- No commitees `.env`, `.env-local`, dumps ni credenciales.
- `.env-local` ya está trackeado y contiene credenciales QA + la key interna:
  es un riesgo. Rótalas y sácalo del repo cuando sea posible.
- No imprimas `FTP_PASSWORD` ni contraseñas de BD.
- El MCP es solo lectura; no ejecutes DML/DDL por ahí.
