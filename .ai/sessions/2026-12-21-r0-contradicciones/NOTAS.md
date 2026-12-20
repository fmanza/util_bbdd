# NOTAS — Contradicciones de tipos de R-0

## Ola 1 — DDL inválido o pérdida de datos

### S-0: límites medidos (`scripts/s0_limites.py`, `build/logs/r0c_s0_limites.txt`)

| Motor | Tipo | Límite | Error al pasarlo |
|---|---|---|---|
| MariaDB 11.4 / MySQL 8.4 | `CHAR`, `BINARY` | 255 | 1074 |
| MariaDB 11.4 / MySQL 8.4 | `VARCHAR` utf8mb4 / utf8mb3 / latin1 | 16383 / 21844 / 65532 = `(65535 - 3) // bytes por carácter` | 1074 |
| MariaDB 11.4 | `VARBINARY` | 65532 | 1074 |
| MariaDB 11.4 / MySQL 8.4 | Fila (suma de columnas) | 65535 bytes | 1118: hasta `VARCHAR(16383)` con una PK `INT` falla por la fila |
| SQL Server | `VARBINARY`, `CHAR` / `NCHAR`, `NVARCHAR` | 8000 / 4000 | 131 / 2717 |

El límite por fila no se comprueba (hace falta sumar la tabla entera); queda documentado en la guía.

### Implementado

- Nuevos módulos:
  - `migrate/transformers/_mariadb_limits.py`: `varchar_max(charset)`, `text_type`, `binary_type`.
  - `migrate/transformers/_sqlserver_limits.py`: `VARBINARY_MAX`, `NVARCHAR_MAX`, `too_long`.
- **MariaDB/MySQL como destino**:
  - Los tres transformers que tienen MariaDB/MySQL como destino reciben el `charset` del planificador (antes solo
    Oracle).
  - Aplican `text_type`/`binary_type` (C-9 y D-a).
  - Oracle: tipo desconocido → `LONGTEXT` (C-16).
- **SQL Server como destino**:
  - `RAW(n > 8000)` de Oracle, `VARBINARY(n > 8000)` de MariaDB y `BIT VARYING` de PostgreSQL de más de 8000 bytes
    pasan a `VARBINARY(MAX)`, con el mismo aviso (C-10).
  - `CHARACTER(n > 4000)` de PostgreSQL pasa a `NVARCHAR(MAX)` (D-b); `OID` pasa a `BIGINT` (D-c).
- **Fecha y rango**:
  - Oracle `NUMBER(1..2,0)` → SQL Server `SMALLINT` (C-5).
  - SQL Server `DATETIME` → MariaDB `DATETIME(3)` (C-6).
  - SQL Server `DATETIME2(n)` → Oracle `TIMESTAMP(n)` (C-7a).
- **D-d**: los dorados de integración `mariadb_migrate_ir.json` y `mysql_migrate_ir.json` pasan contra el banco. El
  aviso «de más» de R-0 venía de reproducirlos sin BD. Se cierra sin cambios.

### Diferencias con el plan

- **C-5 sin alternativa `TINYINT`**: hacía falta una clave nueva (`NUMBER(2,0)`), y `column_key` no genera claves para
  `NUMBER`. Queda `SMALLINT` por defecto, sin elección. No se quita nada de lo que existía.
- **C-10**: el aviso de `VARBINARY(MAX)` se añade también a MariaDB → SQL Server, que no lo tenía. Así los tres
  orígenes dicen lo mismo, y una columna `(MAX)` no se puede indexar.

### Hallazgo nuevo (fuera de la ola 1)

- `BIT(n > 64)` de PostgreSQL → MariaDB `BIT(n)`: MariaDB admite hasta 64, así que el DDL es inválido. No se ha medido
  en el banco. Hacia SQL Server pasa a `BIT` y pierde `n > 1`. Encaja en C-19 (bits), que el plan deja para R-1.

### Verificación

- Unitarios de `tests/unit/migrate`: 2125 passed, 2 skipped. Incluye `test_r0_ola1_limits.py` (nuevo, 31 tests) y 5
  ficheros con las expectativas antiguas actualizadas.
- Dorados:
  - `migrate_type_maps.json`: solo `OID`, `DATETIME` (SS → MariaDB) y el texto de `DATETIME2` (SS → Oracle).
  - `sqlserver_migrate_ir.json`: `DATETIME(3)`, `TIMESTAMP(7)` y `TIMESTAMP(3)`.
- Matriz regenerada (`matriz_sondas_ola1.csv` frente a `matriz_sondas_actual.csv`): 11 filas cambian, todas de IDs de
  la ola 1.
- Integración `tests/integration/test_migrate_types_e2e.py`: 13 passed con el arreglo. Sin él, fallan los 5 tests
  nuevos (C-5, C-6 + D-a, C-9 + D-a, C-10 + D-b + D-c, C-7a).
- ruff, mypy (406 ficheros) y `zensical build --strict`: limpios. Diagrama de capas: 405 ficheros, sin cambios de dibujo.
