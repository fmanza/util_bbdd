# IMPLEMENT

Rama `fix/objetos-no-visibles-10-5-0` sobre `develop` 7243cee2 (10.4.0). El usuario aprobó el plan con las cuatro decisiones recomendadas.

| Parte | Contenido |
|---|---|
| `metadata/visibility.py` | `schema_visibility`: si el usuario ve todas las tablas, rutinas y columnas de un schema, y qué claves foráneas no puede leer enteras |
| `comparar` | Lo que solo está en un lado va a `not_compared` (`OBJECTS_NOT_VISIBLE`) si el usuario del otro no lo ve todo |
| `metadata/reflection.py::reflect_table` | En SQL Server, marca `<expresión>` en los `DEFAULT` y las columnas calculadas que no se pueden leer. Lo usa `bulk` |

## Cambios respecto al plan

La revisión y las medidas en servidores reales añadieron casos que el plan no tenía:

- **MySQL y MariaDB**: ocultan las columnas sin permiso. Una tabla así no se compara.
- **MariaDB con solo `SELECT`**: no enseña las acciones de las claves foráneas, y salían como modificadas.
- **SQL Server**: `EXECUTE` no enseña las funciones que devuelven tablas, y un `DENY VIEW DEFINITION` en el schema, la base o el servidor lo
  oculta todo aunque haya `SELECT`.
- **Oracle**: `DROP ANY PROCEDURE` no enseña las rutinas.
