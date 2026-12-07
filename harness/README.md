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
- Acceso FTPS a `obi.trarocrm.cl` (credenciales en `Obi-Modules/.env.harness`).
- Acceso de red al MariaDB remoto `tusitioexpress.cl:3306`.

## `.env`

Hay dos archivos, ambos en `.gitignore` y **nunca** se commitean:

- `Obi-Modules/.env`: **copia exacta del `.env` de producción** (descargado por FTP).
  Contiene las credenciales reales de las bases y la key interna.
- `Obi-Modules/.env.harness`: solo claves de herramienta que **no existen en
  producción**:

```env
MCP_DB_HOST=tusitioexpress.cl

FTP_HOST=ftp.tusitioexpress.cl
FTP_USER=pablodev@obi.trarocrm.cl
FTP_PASSWORD=...
FTP_REMOTE_ROOT=/
DEPLOY_URL=https://obi.trarocrm.cl
SMOKE_BASE_URL=https://obi.trarocrm.cl
```

Los scripts cargan `.env` y luego `.env.harness` (este último tiene prioridad).
Así el `.env` de producción se mantiene idéntico y las credenciales FTP no se
mezclan con la configuración de la aplicación.

No hay entorno QA: todo apunta a producción.

## MCP MariaDB (solo lectura)

El workspace `C:\Users\Dayshka\obitraro` tiene un `opencode.json` que registra
(usa rutas absolutas; si mueves la carpeta, actualízalas):

| MCP | Perfil | Base | Uso |
|---|---|---|---|
| `mysql_obi` | `obi` | `grupoint_obi_cases` | producción, solo lectura |
| `mysql_traro` | `traro` | `grupoint_traro` | CRM, solo lectura |

El lanzador lee `Obi-Modules/.env` + `.env.harness` y arranca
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

## FTP de la API (producción)

La cuenta está configurada en `Obi-Modules/.env.harness`:

- Host: `ftp.tusitioexpress.cl`
- Usuario: `pablodev@obi.trarocrm.cl`
- Raíz FTP: el directorio Laravel de la API (tiene `artisan`, `config/api.php`
  y `Modules/Core/module.json`).

Verifica el destino sin subir nada:

```bash
python harness/deploy/ftp_deploy.py --check
```

No uses la cuenta del CRM (`opencode@trarocrm.cl`): su raíz es el docroot del
CRM. El script detecta el destino incorrecto y aborta.

## Seguridad

- No commitees `.env`, `.env.harness`, `.env-local`, dumps ni credenciales.
- `.env-local` contenía credenciales históricas + la key interna. Ya está
  ignorado y fuera del índice, pero sigue en el historial: **rota esas
  credenciales**.
- No imprimas `FTP_PASSWORD` ni contraseñas de BD.
- El MCP es solo lectura; no ejecutes DML/DDL por ahí.
