# Feature: <nombre>

- **Slug:** `<slug>`
- **Rama:** `feature/<slug>`
- **Módulo(s):** `<Modulo>`
- **Fecha:** `YYYY-MM-DD`
- **Estado:** planificado / en curso / desplegado / revertido

## Objetivo

<Qué problema resuelve y para quién.>

## Criterios de aceptación

- [ ] ...
- [ ] ...

## Contrato API

- Endpoints nuevos/cambiados:
  - `METHOD /obi/api/<modulo>/<version>/<ruta>`
- Request/response:
- Códigos de error:
- Cambios de CORS/auth:

## Cambios de base de datos

- [ ] Ninguno
- [ ] Tabla nueva (`<tabla>`, conexión `<conn>`)
- [ ] Columna nullable nueva (`<tabla>.<columna>`)
- [ ] Vista nueva/actualizada
- [ ] Cambio riesgoso → SQL seguro en `harness/migrations/` + autorización

Detalle:

```sql
-- SQL/migración propuesta
```

## Archivos tocados

- `Obi-Modules/Modules/<Modulo>/...`
- ...

## Pruebas

- [ ] `php -l` de los PHP modificados
- [ ] `php artisan test` (entorno con PHP + `.env.testing` aislado, SQLite/mocks)
- [ ] Consulta MCP de verificación (solo lectura)
- [ ] Smoke test post-deploy

Resultado:

## Deploy

- Archivos subidos:
- `--clear-cache`: sí/no
- `--migrate`: sí/no (solo aditivas)
- Smoke: OK/FALLO
- Fecha/hora:
- Commit/branch:

## Rollback

- Revertir commit:
- Restaurar archivos desde backup remoto (`%TEMP%/obi-deploy-backup-*`):
- SQL de rollback (si aplica):

## Notas / riesgos

- ...
