# PLAN: objetos que el usuario no puede ver

Solicitud: [00_REQUEST.md](00_REQUEST.md). Revisión y decisiones: [02_AUDIT_PLAN.md](02_AUDIT_PLAN.md).

**Documento privado**: describe fallos sin corregir. Base: rama local `claude/resultados-falsos-3543c6` en `7d0b91cd` (futura 10.4.0).

## 1. Qué pasa

Cuando falta un permiso, el catálogo no da error: da menos filas. `comparar` toma lo que no ve por inexistente.

Prueba: el **mismo schema** leído por su dueño y por otro usuario. Cualquier diferencia es falsa.

| Motor | Usuario | Qué desaparece | Script con el usuario limitado como origen |
|---|---|---|---|
| SQL Server 2022 | `db_datareader` | Procedimientos y funciones escalares | `DROP FUNCTION`, `DROP PROCEDURE` |
| SQL Server 2022 | `SELECT` en una sola tabla | Las demás tablas, las vistas, las rutinas y la FK hacia una tabla no visible | `DROP TABLE`, `DROP VIEW`, `DROP CONSTRAINT` y los de rutinas |
| MariaDB 11.4, MySQL 8.4 | `SELECT` en la base | Todas las rutinas | `DROP FUNCTION`, `DROP PROCEDURE` |
| MariaDB 11.4 | `SELECT` en una sola tabla | Las demás tablas, las vistas y las rutinas | `DROP TABLE`, `DROP VIEW` y los de rutinas |
| Oracle 23 | `SELECT` en todas las tablas y vistas | Todas las rutinas | `DROP FUNCTION`, `DROP PROCEDURE` |
| Oracle 23 | `SELECT` en una sola tabla | Las demás tablas, las vistas, las rutinas y la FK hacia una tabla no visible | `DROP TABLE`, `DROP VIEW`, `DROP CONSTRAINT` y los de rutinas |
| PostgreSQL 17 | Sin ningún permiso | Nada: el catálogo es público | — |

- Al revés, con el usuario limitado como destino, salen como añadidas y el script intenta crear lo que ya existe.
- En ningún caso `not_compared` dice nada de lo que falta.

### Respuestas a lo que se pedía mirar

| Pregunta | Respuesta |
|---|---|
| ¿Triggers en SQL Server? | **No pasa.** Se ven siempre que se vea su tabla. Lo que desaparece con `db_datareader` son las **secuencias** y los **tipos de usuario** |
| ¿Rutinas en MariaDB? | **Sí**, y en MySQL. También triggers y eventos: 0 sin aviso. `comparar` no los compara, pero `doc` dirá que no hay (META-8) |
| ¿FK hacia tablas no visibles en Oracle? | **Sí**, y en SQL Server. En la auditoría es META-13, no META-8. Oracle también oculta rutinas, tablas y vistas |
| ¿`reflect_table` sin `VIEW DEFINITION`? | **Confirmado** con un usuario que lee y escribe (`db_datareader` y `db_datawriter`), con `pymssql` y `pyodbc` |

### `bulk` en SQL Server sin `VIEW DEFINITION`

| Caso | Hoy | Con el prototipo |
|---|---|---|
| `preview` sin las columnas con DEFAULT o calculadas `NOT NULL` | `BULK_PREVIEW_MISSING_REQUIRED` para `n` y `e`, aunque el INSERT funciona | Sin problemas |
| INSERT con una columna calculada en el `DataFrame` | Error 271 de SQL Server; con permiso, la columna se descarta y carga | Se descarta y carga |

## 2. Arreglo propuesto

Regla: **lo que solo está en un lado es una diferencia si el otro usuario puede verlo todo. Si no, va a `not_compared`.**

### Commit 1. `feat(metadata): saber qué objetos de un schema ve el usuario`

Módulo nuevo `metadata/visibility.py`. `schema_visibility(inspector, schema)` dice si las listas de tablas y de rutinas están completas y qué FK
apuntan a una tabla no visible.

| Motor | Cómo se sabe |
|---|---|
| SQL Server | `HAS_PERMS_BY_NAME` sobre el schema. Rutinas: `VIEW DEFINITION`, `EXECUTE`, `ALTER` o `REFERENCES`. Tablas: además, `SELECT` o escritura. Un `DENY` sobre un objeto que no se ve lo deja incompleto |
| MySQL y MariaDB | `SHOW GRANTS`, que incluye los roles activos (`information_schema` no los incluye) |
| Oracle | Schema propio, o privilegios `… ANY TABLE` y `… ANY PROCEDURE` de `session_privs`. Desde la 23, también los concedidos por schema |
| PostgreSQL, SQLite | Siempre completo |
| HSQLDB | No se comprueba: se queda como hoy |

- Si la consulta falla, nada se da por completo.
- Coste medido por lado: 12 ms en SQL Server y 3 ms en MySQL y MariaDB, en local. En Oracle no lo he medido.

### Commit 2. `fix(comparar): no dar por eliminado lo que el usuario no puede ver`

- Tablas, vistas y rutinas dudosas: aviso nuevo `OBJECTS_NOT_VISIBLE`, uno por tipo, con los nombres.
- FK hacia una tabla no visible: `DEFINITION_UNAVAILABLE`, que ya existe, porque la FK está en los dos lados.
- El aviso sale aunque no haya nombres que listar: podría faltar algo que ninguno de los dos lados enseña. En ese caso lleva un texto sin lista
  (el prototipo deja el hueco vacío).
- Ficheros: `comparator.py`, `_sides.py`, `models.py` y los textos en español e inglés.
- Los informes y el script no cambian: ya muestran `not_compared`.

### Commit 3. `fix(bulk): reconocer DEFAULT y columnas calculadas sin VIEW DEFINITION`

- `reflect_table` pregunta qué columnas tienen un texto ilegible y las marca con `<expresión>`, como hace el catálogo desde la 10.4.0.
- Es una consulta más por tabla, solo en SQL Server. `BulkCrud` guarda el resultado.
- Ficheros: `metadata/reflection.py` y `metadata/sqlserver/_definitions.py`.
- `dump` ya lo hace bien al comparar columnas en la 10.4.0. Lo que carga con `bulk` también mejora.

### Commit 4. `docs: objetos no visibles` y cierre de versión

## 3. Pruebas

| Commit | Unitarias | Integración |
|---|---|---|
| 1 | `SHOW GRANTS`: global, por base, comodines, rol, `ALL PRIVILEGES`, `REVOKE` parcial, texto no reconocido. Fallo de la consulta: nada completo | Los 15 usuarios de SQL Server, 12 de MySQL y MariaDB y 8 de Oracle de `scripts/` |
| 2 | Cada tipo de objeto, con el lado limitado como origen y como destino, y los dos limitados. El script no lleva `DROP`. Con permiso, las diferencias siguen saliendo. FK por nombre y con nombre generado. Ida y vuelta de `to_dict()` | Mismo schema con dos usuarios: 0 diferencias en SQL Server, MariaDB, MySQL y Oracle |
| 3 | La consulta solo se hace en SQL Server | `preview` e INSERT con y sin permiso, con los dos drivers |

## 4. Documentación

- `docs/guides/comparator.md`: `OBJECTS_NOT_VISIBLE` y qué permiso dar en cada motor.
- `docs/api/schema_comparator.md` y `docs/functional/schema_comparison.md`: la regla nueva.
- `docs/api/bulk_crud.md`: SQL Server sin `VIEW DEFINITION`.
- `docs/guides/troubleshooting.md`: «`comparar` dice que faltan rutinas que existen».
- `CHANGELOG.md`: «Corregido» y «Cambios de comportamiento».

## 5. Fuera de alcance

| Qué | Dónde |
|---|---|
| `doc` da por inexistentes triggers y eventos (MySQL, MariaDB) y secuencias y tipos (SQL Server) que no se ven | Bloque 6, entrega 6E (META-8). Ver D-3 |
| La FK hacia una tabla no visible también se pierde en `doc` y `migrate`: Oracle (META-13) y SQL Server (nuevo) | 6E. Ver D-3 |
| `BulkPreview.sent_columns` incluye las columnas calculadas, que luego no se envían, también con todos los permisos | Sin asignar. Solo afecta a la vista previa |

## 6. `util_bbdd_web`

Leído en la 3.18.8. No necesita cambios para actualizarse: un código que no conoce sale con un texto genérico. Conviene añadir
`OBJECTS_NOT_VISIBLE` a la lista de `DiffViewer.tsx` y a sus textos.
