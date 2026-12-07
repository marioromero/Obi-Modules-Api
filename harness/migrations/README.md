# Migraciones y cambios de datos — reglas de seguridad

> **Regla base:** producción tiene datos reales (~15.000 casos). Una migración
> mal hecha no se arregla con otro deploy. Si hay duda, no se ejecuta.

## Permitido (inofensivo)

- Crear una **tabla nueva** en la conexión del módulo:
  ```php
  protected $connection = 'cases_db';

  public function up(): void
  {
      Schema::create('nueva_tabla', function (Blueprint $table) {
          $table->id();
          // ...
      });
  }
  ```
- Agregar una **columna nueva nullable** con guarda:
  ```php
  if (!Schema::hasColumn('cases', 'nueva_columna')) {
      Schema::table('cases', function (Blueprint $table) {
          $table->string('nueva_columna', 50)->nullable();
      });
  }
  ```
- Crear un **índice no único** (verificando antes que no exista).
- Crear/reemplazar **vistas** (`CREATE OR REPLACE VIEW`) que no toquen datos.
- Crear tablas de backup/log propias de la feature.

Toda migración debe declarar `protected $connection` con la conexión del módulo.
Sin eso, Laravel usa la conexión por defecto y puede escribir en otra base.

## Prohibido en producción

- `migrate:fresh`, `migrate:refresh`, `migrate:reset`, `db:wipe`, `db:wipe-all`,
  `project:reset`.
- `drop`, `dropColumn`, `dropIfExists`, `truncate`, `renameColumn`,
  `rename`, `->change(...)`.
- Cambiar tipo, nullability o default de una columna existente.
- Backfills dentro de una migración.
- Seeders/factories contra producción.
- Modificar datos de `grupoint_traro` desde la API sin diseño explícito.

## Cambio riesgoso: procedimiento SQL

Si la feature necesita modificar una tabla existente (nueva columna no nullable,
cambio de tipo, constraint, backfill), **no lo hagas por migración**. Entrega un
plan SQL con este orden y pide autorización explícita:

### 1. Inventario y backup

```sql
-- tamaño y filas
SELECT COUNT(*) FROM cases;

-- backup completo (misma estructura + datos)
CREATE TABLE cases_backup_20261207 LIKE cases;
INSERT INTO cases_backup_20261207 SELECT * FROM cases;

-- verificación
SELECT COUNT(*) FROM cases_backup_20261207;
```

Si la tabla es muy grande, usa una tabla de backup por rango o un dump externo
(coordinado con quien tenga consola). Nunca confíes solo en el backup lógico.

### 2. Cambio aditivo

```sql
-- columna nueva nullable (no rompe filas existentes)
ALTER TABLE cases ADD COLUMN nueva_columna VARCHAR(50) NULL;

-- verificar que existe
SHOW COLUMNS FROM cases LIKE 'nueva_columna';
```

### 3. Backfill por lotes

```sql
-- repetir hasta que affected_rows = 0
UPDATE cases
SET nueva_columna = 'valor'
WHERE nueva_columna IS NULL
LIMIT 1000;

-- verificar
SELECT COUNT(*) FROM cases WHERE nueva_columna IS NULL;
```

No hagas un `UPDATE` masivo sin `LIMIT` ni ventana de mantenimiento.

### 4. Restricciones al final

```sql
-- solo si no hay duplicados/nulos
SELECT nueva_columna, COUNT(*) FROM cases
GROUP BY nueva_columna HAVING COUNT(*) > 1;

CREATE INDEX idx_cases_nueva_columna ON cases (nueva_columna);
```

### 5. Rollback

```sql
-- si algo falla, restaurar desde el backup
-- (evaluar downtime y consistencia antes)
DELETE FROM cases WHERE id NOT IN (SELECT id FROM cases_backup_20261207);
UPDATE cases c JOIN cases_backup_20261207 b ON b.id = c.id
SET c.nueva_columna = b.nueva_columna;
```

## Ejecución

- Las consultas de diagnóstico se hacen por MCP (`mysql_obi`) en **solo lectura**.
- Las escrituras no se hacen por MCP. Se ejecutan con autorización explícita,
  idealmente en una ventana de mantenimiento y con backup verificado.
- Antes de ejecutar: `php artisan migrate --pretend` si es migración aditiva.
- Después de ejecutar: verificar conteos, `SHOW COLUMNS`, smoke test y logs.
- Si algo sale mal: detenerse, no seguir con el deploy, restaurar y avisar.

## Estados de Cases

- La columna `cases.state` guarda el FQCN
  (`Modules\Cases\States\Traro\Recaudacion`).
- No renombres clases de estado sin un mapeo SQL:
  ```sql
  UPDATE cases
  SET state = 'Modules\\Cases\\States\\Traro\\Nuevo'
  WHERE state = 'Modules\\Cases\\States\\Traro\\Viejo';
  ```
  (Con backup previo y verificación de conteos.)
- Los sub-estados usan columnas `*_status`; cualquier cambio de vocabulario debe
  mapear valores viejos → nuevos y actualizar `CaseEntity_states.php`.
