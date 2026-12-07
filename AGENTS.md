# Obi Modules API — Harness para agentes

> **Rama de producción:** `TraroCRM` (la rama `main` está desactualizada desde jun-2025).
> **Aplicación Laravel:** `Obi-Modules/` (todos los comandos `php artisan` / `composer` se ejecutan ahí).
> **Producción:** `https://obi.trarocrm.cl` — no hay staging.
> **Detalle operativo:** `harness/README.md`.

Este archivo es la fuente de verdad para cualquier sesión que modifique o agregue
características en este repositorio. Léelo completo antes de tocar código.

---

## 1. Reglas no negociables

1. **Cada característica termina en commit + push.**
   - Trabaja en `feature/<nombre-corto>` creada desde `TraroCRM`.
   - Commits atómicos y descriptivos (`feat(cases): ...`, `fix(banks): ...`).
   - `git push -u origin feature/<nombre-corto>` **antes** de dar la tarea por terminada.
   - Para desplegar, integra la rama en `TraroCRM` (`git checkout TraroCRM && git merge --no-ff feature/<nombre>`) y `git push origin TraroCRM`.
   - Nunca `push --force` sobre `main` ni `TraroCRM`.
   - Nunca commitear `.env`, `.env-local`, credenciales, dumps, `vendor/`, `node_modules/` ni `storage/`.
2. **Todo se despliega directo a producción por FTP.**
   - Usa `python harness/deploy/ftp_deploy.py ...` (ver §6).
   - Sube solo los archivos de la característica; verifica SHA256; limpia cachés; ejecuta smoke test.
   - El deploy se rechaza si el destino FTP no es la API (marcador `config/api.php` + `Modules/Core/module.json`).
3. **La base de datos remota se consulta por MCP, siempre en solo lectura.**
   - `mysql_obi` (producción) y `mysql_traro` (CRM).
   - Nunca `INSERT`, `UPDATE`, `DELETE`, `ALTER`, `DROP` ni `TRUNCATE` desde MCP.
4. **Migraciones: no destructivas y solo si son inofensivas.**
   - Permitido: crear tablas nuevas en la BD del módulo, columnas nullable nuevas con guardas, índices no únicos y vistas.
   - Prohibido: `migrate:fresh`, `migrate:refresh`, `migrate:reset`, `db:wipe`, `db:wipe-all`, `project:reset`, `drop`, `truncate`, `rename`, `dropColumn`, cambiar tipos/nullability/defaults o backfills dentro de una migración.
   - Si un cambio puede afectar datos existentes, **no lo hagas por migración**: entrega el SQL seguro (backup + backfill por lotes + verificación + rollback) y pide autorización explícita. Ver `harness/migrations/README.md`.
   - No ejecutes migraciones contra producción sin autorización explícita en esa sesión.
5. **Nada de valores hardcodeados.** Hosts, credenciales, URLs y correos salen de `.env` vía `config()` / `env()`. Si falta un valor, detente y pregunta.

---

## 2. Arquitectura en 60 segundos

- Laravel 12, PHP ^8.2, `nwidart/laravel-modules` ^12, `spatie/laravel-model-states` ^2.11.
- La app está en `Obi-Modules/`; cada módulo vive en `Obi-Modules/Modules/<Modulo>/`.
- **Una base de datos por módulo.** Cada modelo declara `protected $connection`; cada migración declara `protected $connection`. No hay FKs entre bases: se usan IDs y relaciones Eloquent entre conexiones. Evita `JOIN` cross-database.
- **API modular:** cada `Module/Providers/RouteServiceProvider` registra sus rutas con el prefijo `config('api.gateway_prefix')` (`obi/api` en producción) + módulo + versión (`config/api.php`).
  - Ejemplo: `GET https://obi.trarocrm.cl/obi/api/cases/v1/cases`.
- **Auth interna:** `App\Http\Middleware\VerifyExternalAuth` se agrega al grupo `api`. Solo exige el header `X-Internal-Key` igual a `TRUSTED_INTERNAL_API_KEY`. `X-User-ID` / `X-User-Role` son legados y hoy no se validan.
- **Respuestas:** `Modules\Core\app\Support\Traits\ApiResponse`:
  - Éxito: `{ "success": true, "message": "...", "code": 200, "data": ... }`
  - Error: `{ "success": false, "message": "...", "code": ..., "data": ... }`
  - Paginado: agrega `meta` (`current_page`, `last_page`, `per_page`, `total`).
- **Controladores:** extienden `Modules\Core\app\Http\BaseApiController`; CRUD estándar `index/show/store/update/patch/destroy`; `paginate(15)`; route model binding.
- **Errores globales:** `bootstrap/app.php` captura validación, auth, 404, 429, HTTP, SQL y errores inesperados, y reaplica CORS.
- **Integridad al borrar:** trait `Modules\Core\app\Support\Traits\DeletionStrategies` con `restrictOn()`, `setNullOn()`, `cascadeOn()`.
- **Servicios externos:** `ServiceHandlerException` + `ServiceResponseDTO`; `MindicadorService`, `BancoCentralService`, `UfService`, `UfHistoryService`.
- **Scaffolding:** `module:scaffold`, `make:module-rest`, `state:scaffold` (ver §9).
- **CORS:** `config/cors.php` limita a `obi/api/*` y a los orígenes del CRM/local.

### Conexiones y bases

| Conexión | Base producción | Módulo(s) |
|---|---|---|
| `users_db` | `grupoint_obi_users` | Users |
| `geography_db` | `grupoint_obi_geography` | Geography |
| `customers_db` | `grupoint_obi_customers` | Customers |
| `cases_db` | `grupoint_obi_cases` | Cases |
| `banks_db` | `grupoint_obi_banks` | Banks |
| `reports_db` | `grupoint_obi_reports` | Reports |
| `schedules_db` | `grupoint_obi_scheduling` | Schedules |
| `mailing_db` | `grupoint_obi_mailing` | Mailing |
| `configurations_db` | `grupoint_obi_configurations` | Configurations |
| `traro_db` | `grupoint_traro` | CRM (solo lectura desde la API salvo diseño explícito) |

Las variables de entorno son `<CONEXION>_DB_HOST`, `_PORT`, `_DATABASE`, `_USERNAME`, `_PASSWORD`.

---

## 3. Mapa de módulos

| Módulo | Entidades / tablas principales | Notas |
|---|---|---|
| **Core** | `softdeletes`, vistas, UF | `BaseApiController`, `ApiResponse`, `DeletionStrategies`, DTO, servicios UF/Banco Central, `UfController`, `SoftdeleteController`, helpers RUT/ColumnMap, comando `uf:sync`. |
| **Users** | `users`, `roles`, `user_statuses`, `events`, `user_logs`, `model_logs` | Auditoría de login/acciones; `LOG_MODEL_AUTH_ID`, `LOG_EVENT_*`. |
| **Geography** | `countries`, `regions`, `provinces`, `communes`, `version_p_a`, `commune_distances` | Comando `CalculateCommuneDistances`. |
| **Customers** | `customers`, `customer_statuses`, `tags`, `dedup_execution_log` | Vistas `v_customers_details`. |
| **Cases** | `cases`, `case_statuses`, `accident_types`, `priorities`, `agreements`, `comments`, `case_step_logs`, `stats` | Máquina de estados Spatie + sub-estados + trazabilidad. Núcleo del negocio. |
| **Banks** | `banks`, `insurers`, `loss_adjusters` | Catálogos. |
| **Reports** | `reports` | Reportes. |
| **Schedules** | `schedules`, `schedule_statuses`, `dispatches`, `dispatch_detail`, `movement_types` | Agendas/despachos. |
| **Mailing** | `departments`, `email_templates`, `customers_sets`, `email_schedules`, `customer_detail`, `sends` | Vistas de mailing. |
| **Configurations** | `types`, `configurations` | Filtros, columnas por rol, gráficos, países, responsabilidades. |
| **Clients / Appointments** | — | Aparecen en `modules_statuses.json` pero no existen carpetas; legado. No crear features ahí sin confirmar. |

### Estructura típica de un módulo

```
Modules/<Modulo>/
├── app/Http/Controllers/        # controladores API (extienden BaseApiController)
├── app/Http/Requests/           # Store/Update (los generados suelen estar vacíos)
├── app/Transformers/            # Resources (los generados suelen ser pass-through)
├── app/Services/                # lógica de negocio (cuando existe)
├── Models/                      # Eloquent; $connection + $table
├── Config/                      # config del módulo/estados (¡case-sensitive en Linux!)
├── config/                      # config nWidart
├── database/migrations/         # $connection obligatorio
├── database/seeders/
├── database/factories/
├── Providers/                   # ServiceProvider + RouteServiceProvider
├── routes/api.php               # rutas REST del módulo
└── tests/
```

---

## 4. Contrato de API (lo que ya existe)

- **Header obligatorio:** `X-Internal-Key: <TRUSTED_INTERNAL_API_KEY>`.
- **Content-Type:** `application/json`; `Accept: application/json`.
- **Rutas:** `/<gateway>/<modulo>/<version>/<recurso>`; gateway `obi/api`, versión `v1` por defecto.
- **CRUD:** `GET` lista (paginada), `GET /{id}`, `POST`, `PUT /{id}`, `PATCH /{id}`, `DELETE /{id}`.
- **Éxitos:** `201` al crear, `200` al actualizar/consultar, `204` al borrar (Laravel devuelve body JSON igual; respétalo).
- **Errores:** `401` key inválida, `404` modelo/ruta, `422` validación (incluye `data` con errores), `429`, `500`.
- **Paginación:** `per_page` fijo en 15 en los CRUD generados; si la feature necesita otro tamaño/filtros, agrégalo explícitamente y documenta el query string.
- **CORS:** solo los orígenes listados en `config/cors.php`.

---

## 5. Máquina de estados de Cases (lo más delicado)

- `Modules\Cases\Models\CaseEntity` usa `Spatie\ModelStates\HasStates` y castea `state` a `CaseEntityState`.
- Estados globales en `Modules/Cases/States/Traro/`: `Ingreso`, `Denuncio`, `Programacion`, `Visita`, `Presupuesto`, `Liquidacion`, `Recaudacion`, `Cancelado`, `Desistido`, `DesistidoSinVisita`.
- Estados base en `Modules/Cases/States/Core/` (`CaseEntityState`; `Draft`/`Closed` solo si se generan).
- Config de transiciones: `Modules/Cases/Config/CaseEntity_states.php` y copia en `config/modules/Cases/CaseEntity_states.php`. La fuente que usa el modelo es la de `Modules/Cases/Config/` (fallback explícito).
- La columna `cases.state` guarda el **FQCN** (ej. `Modules\Cases\States\Traro\Recaudacion`), no el nombre corto. No cambies valores existentes sin plan SQL.
- Sub-estados: columnas `signature_status`, `denounce_status`, `scheduling_status`, `visit_status`, `budget_status`, `decision_status`, `payment_status`, `overall_status`; se gestionan con `transitionSubstate()` y se auditan en `case_step_logs`.
- Helpers: `transitionTo()`, `transitionToWithComments()`, `transitionSubstate()`. Revisa `CaseEntityObserver` y `CaseEntityStepLog` antes de tocar transiciones.
- **Regla:** cualquier cambio de estados debe incluir migración de datos segura (mapeo de valores viejos → nuevos) y pruebas con datos reales de producción en solo lectura. No renombres clases de estado sin plan de migración.

---

## 6. Flujo obligatorio por característica

1. **Contexto:** lee este archivo, `harness/README.md` y los archivos del módulo. Si aplica, consulta el esquema real por MCP (solo lectura).
2. **Rama:** `git checkout TraroCRM && git pull && git checkout -b feature/<slug>`.
3. **Plan:** crea `harness/features/<slug>.md` desde `_template.md` con objetivo, contrato API, cambios de BD y plan de deploy.
4. **Implementación:** sigue los patrones del módulo; no inventes estructura nueva si ya existe.
5. **Validación:**
   - `php artisan test` (solo con un `.env.testing` aislado: SQLite/mocks; nunca con el `.env` de producción). No hay entorno QA.
   - `php -l` sobre los archivos modificados.
   - Consultas de verificación por MCP (solo lectura).
   - Si no hay PHP/Composer en la máquina, dilo explícitamente y deja los comandos exactos para ejecutar donde sí lo haya.
6. **Commit + push:**
   ```bash
   git add <archivos>
   git commit -m "feat(<modulo>): <descripcion>"
   git push -u origin feature/<slug>
   ```
7. **Integración a producción (rama):**
   ```bash
   git checkout TraroCRM
   git merge --no-ff feature/<slug>
   git push origin TraroCRM
   ```
8. **Deploy FTP:**
   ```bash
   python harness/deploy/ftp_deploy.py --from-git HEAD~1 --clear-cache --smoke
   ```
   (o lista explícita de archivos; ver §7).
9. **Cierre:** actualiza `harness/features/<slug>.md` con commit, deploy, smoke y rollback. Si algo falló, no marques la feature como terminada.

> Si el push o el deploy fallan, **detente y avisa**. No simules éxito ni dejes la feature "a medias" sin decirlo.

---

## 7. Despliegue FTP a producción

- Script: `harness/deploy/ftp_deploy.py`.
- Credenciales y destino: `FTP_HOST`, `FTP_USER`, `FTP_PASSWORD`, `FTP_REMOTE_ROOT`, `DEPLOY_URL` desde `Obi-Modules/.env.harness` (archivo ignorado por git).
- `Obi-Modules/.env` es la copia exacta del `.env` de producción; `.env.harness` solo agrega claves de herramienta (`MCP_DB_HOST`, `FTP_*`, `DEPLOY_URL`). Nunca se sube ninguno de los dos.
- El destino se valida contra `config/api.php` + `Modules/Core/module.json`; si no coincide, el script aborta sin escribir.
- El script:
  1. Verifica que el destino remoto tenga `config/api.php` y `Modules/Core/module.json` (si no, aborta).
  2. Respalda cada archivo remoto en `%TEMP%/obi-deploy-backup-*`.
  3. Sube por FTPS y verifica SHA256 + tamaño.
  4. Opcional `--clear-cache`: sube un runner PHP temporal, ejecuta `optimize:clear`, lo borra.
  5. Opcional `--migrate`: solo migraciones aditivas, con `--confirm-production --allow-migrations --migrate-path <path> --migrate-database <conn>`; escanea todas las migraciones de ese path y aborta si ve `drop`, `truncate`, `rename`, `dropColumn`, etc.
  6. Opcional `--smoke`: ejecuta `harness/checks/api_smoke.py`.
- **Nunca** subas `.env`, `vendor/`, `node_modules/`, `storage/`, tests ni dumps.
- Si cambia `composer.json`/`composer.lock`, el deploy se detiene: no se puede ejecutar `composer install` por FTP. Coordina con quien tenga acceso a consola.
- Si cambia `bootstrap/app.php`, `config/*`, `routes/*` o providers, usa `--clear-cache`.
- Si el deploy toca PHP con opcache, el runner de caché también fuerza la relectura de archivos en el siguiente request.

---

## 8. Base de datos remota vía MCP (MariaDB)

Servidores MCP configurados en `opencode.json` (workspace) y lanzados por `harness/mcp/mysql_env_mcp.cjs`:

| MCP | Perfil | Base por defecto | Uso |
|---|---|---|---|
| `mysql_obi` | `obi` | `grupoint_obi_cases` | Producción OBI, **solo lectura** |
| `mysql_traro` | `traro` | `grupoint_traro` | CRM, **solo lectura** |

- El servidor MariaDB es remoto (`tusitioexpress.cl:3306`); el usuario `grupoint_obi` puede consultar **todas** las bases `grupoint_obi_*` de producción calificando el nombre: `SELECT ... FROM grupoint_obi_users.users ...`.
- Bases de producción: `grupoint_obi_users`, `grupoint_obi_geography`, `grupoint_obi_customers`, `grupoint_obi_cases`, `grupoint_obi_banks`, `grupoint_obi_reports`, `grupoint_obi_scheduling`, `grupoint_obi_mailing`, `grupoint_obi_configurations`, `grupoint_obi_sql_generator`, `grupoint_traro`, `grupoint_trarocrm`.
- Las credenciales se leen de `Obi-Modules/.env` (copia de producción) y `MCP_DB_HOST` de `Obi-Modules/.env.harness`; **nunca** se imprimen ni se pegan en prompts.
- No hay entorno QA. Todo apunta a producción y es solo lectura.
- Para diagnosticar: `SHOW TABLES`, `SHOW COLUMNS`, `SELECT ... LIMIT`, `EXPLAIN`. Para cambios de datos: prepara SQL, revisa, respalda y pide autorización; no lo ejecutes por MCP.

### Consultas seguras típicas

```sql
-- esquema
SHOW COLUMNS FROM grupoint_obi_cases.cases;
SHOW INDEX FROM grupoint_obi_cases.cases;

-- conteos y estados
SELECT state, COUNT(*) FROM grupoint_obi_cases.cases GROUP BY state;
SELECT COUNT(*) FROM grupoint_obi_cases.cases WHERE softdeleted = 0;

-- relaciones por ID (sin JOIN cross-db)
SELECT id, name FROM grupoint_obi_users.users WHERE id IN (...);
```

---

## 9. Migraciones y cambios de datos

Lee `harness/migrations/README.md`. Resumen:

- **Sí:** `Schema::create` de tablas nuevas en la conexión del módulo; columnas nuevas nullable con `Schema::hasColumn`; índices no únicos; vistas.
- **No:** modificar tablas/columnas existentes, backfills, `drop`, `truncate`, `rename`, cambios de tipo, `migrate:fresh/refresh/reset`, seeders en producción.
- **Riesgo:** si el cambio exige backfill o restricciones, entrega SQL con:
  1. backup (`CREATE TABLE ..._backup_YYYYMMDD AS SELECT * FROM ...`),
  2. verificación de conteos,
  3. cambio aditivo,
  4. backfill por lotes,
  5. verificación de nulos/duplicados,
  6. índice/constraint al final,
  7. rollback.
- **Nunca** ejecutes SQL de riesgo sin autorización explícita y sin backup verificado.
- `ProjectReset` (`project:reset`) y `db:wipe-all` son **solo desarrollo local**. No los ejecutes contra producción.

---

## 10. Trampas conocidas

- **Casing:** hay referencias a `Modules\Core\App\...` y a `Routes/api.php` con mayúsculas. En Windows funciona; en Linux puede fallar. Al tocar un archivo, corrige a `Modules\Core\app\...` y `routes/api.php`.
- **Requests/Resources generados:** `Store*/Update*Request` suelen tener `rules(): []` y los `*Resource` hacen `parent::toArray()`. Si la feature necesita validación/serialización, impleméntalas; no asumas que el scaffold ya lo hizo.
- **Seeders:** usan `DB::table(...)` sin `connection`; pueden escribir en la conexión por defecto. Si tocas seeders, usa el modelo o `DB::connection('<modulo>_db')`.
- **`modules_statuses.json`:** incluye `Clients` y `Appointments` sin carpeta. No los uses como referencia.
- **`StateScaffold`:** hardcodea `CaseEntityState` como cast y `Draft` como default; revisa el resultado antes de confiar en él.
- **`phpunit.xml`:** solo fuerza `DB_CONNECTION=sqlite`; las conexiones `*_db` siguen apuntando a `.env`. **Nunca corras tests con el `.env` de producción**: usa un `.env.testing` aislado (SQLite/mocks) y transacciones. No hay QA.
- **`.env-local`** contenía credenciales históricas + la key interna y estuvo trackeado. Ya está ignorado y fuera del índice, pero sigue en el historial de git: **rota esas credenciales**. No agregues secretos ahí.
- **Sin PHP/Composer en esta máquina Windows:** `php artisan test` no corre aquí. Si necesitas ejecutarlo, hazlo en un entorno con PHP 8.2+ y Composer, o pide autorización para instalar.
- **Cross-DB:** no hay FKs entre bases; las relaciones Eloquent entre conexiones funcionan, los `JOIN` no. No agregues constraints cross-database.

---

## 11. Checklist de cierre

- [ ] Rama `feature/<slug>` creada desde `TraroCRM`.
- [ ] Código y tests revisados; sin secretos ni `.env` en el diff.
- [ ] `php -l` / tests ejecutados (o limitación declarada).
- [ ] Consultas de verificación MCP hechas (si aplica).
- [ ] Migración: nueva tabla/aditiva, con `$connection`, o SQL seguro documentado.
- [ ] Commit atómico + push de la rama.
- [ ] Merge a `TraroCRM` + push.
- [ ] Deploy FTP de los archivos cambiados + `--clear-cache`.
- [ ] Smoke test `harness/checks/api_smoke.py` OK.
- [ ] `harness/features/<slug>.md` actualizado con commit, deploy y rollback.
