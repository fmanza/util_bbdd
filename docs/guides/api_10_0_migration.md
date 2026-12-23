# Migración a la API 10.0

## 1. Objetivo

Adaptar el código que usa `util_bbdd` 9.x a 10.0.0. Cambia un valor por defecto de `MigrationPlanner`: si no se indican
`charset` ni `collation`, las tablas de MariaDB y MySQL toman los de la base de datos de destino.

No hay que tocar nada si el destino es Oracle, PostgreSQL o SQL Server, o si ya se indican los dos.

## 2. Qué cambia

| Caso (destino MariaDB o MySQL) | 9.x | 10.0 |
|---|---|---|
| Sin `charset` ni `collation` | `utf8mb4` con `utf8mb4_uca1400_ai_ci` (MariaDB) o `utf8mb4_0900_ai_ci` (MySQL) | Los de la base de datos: el `CREATE TABLE` no los lleva |
| Solo `charset` | Se añadía la collation por defecto de la librería | La collation que el servidor tiene por defecto para ese charset |
| Solo `collation` | Se añadía `utf8mb4` | El charset de esa collation |
| `collation="utf8mb4_uca1400_ai_ci"` con destino MySQL | Se cambiaba por `utf8mb4_0900_ai_ci` | `ValueError`: MySQL no la tiene |

Los planes guardados con 9.9 y 9.10 llevan escritos su charset y su collation: se siguen pudiendo aplicar y dan el mismo SQL.

## 3. Conservar el SQL de 9.x

Indica los dos valores:

```python
from util_bbdd import MigrationPlanner

a_mariadb = MigrationPlanner(
    source_engine="oracle", target_engine="mariadb",
    charset="utf8mb4", collation="utf8mb4_uca1400_ai_ci",
)
a_mysql = MigrationPlanner(
    source_engine="oracle", target_engine="mysql",
    charset="utf8mb4", collation="utf8mb4_0900_ai_ci",
)
```

## 4. Si la base no es Unicode

Con una base en `latin1`, las tablas también serán `latin1`, incluidas las columnas `NVARCHAR2`, `NCHAR` y `NCLOB` de Oracle.
Los caracteres que no existan en ese charset no se podrán guardar. Compruébalo antes de aplicar:

```python
check = plan.check_target(destino, validate_objects=True)
check.text.charset, check.text.collation, check.text.unicode
```

Si `check.text.unicode` es `False`, indica `charset="utf8mb4"` o cambia el charset de la base.

## 5. Verificación

- Genera el plan y busca `CHARSET` y `COLLATE` en `plan.emit_ddl()`: solo aparecen si los indicas.
- Más detalle: [Migración DDL entre motores](ddl_migration_guide.md).
