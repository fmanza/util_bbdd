# Notas de IMPLEMENT · Correcciones de tipos de v1 (2026-12-21)

Aprobado: «Sí, apruebo con tus recomendaciones e implementa el fix» (D-1 a D-5, todas la opción a).

## Commits

| ID | Commit | Qué cambia en las fixtures |
|---|---|---|
| F-1 | `69cd1120` | `probes.json`: solo Oracle → MariaDB/MySQL (`CHARACTER SET utf8mb4` sale del tipo en 9 casos por par y lo conserva el caso con `charset=latin1`); `ir_plans.json` y `oracle_migrate_ir.json`: 2 y 8 líneas (`NV`, `NC`, `CL`, `NCL`) |
| F-2 | `a2e937f0` | `probes.json`: `TINYBLOB` de MariaDB y MySQL → Oracle (10 casos cada uno); `migrate_type_maps.json`: 1 línea |
| F-3 | `d0b98a5d` | Ninguna de la puerta (ninguna sonda tiene `REAL`, porque el catálogo no lo da); `migrate_type_maps.json`: 6 líneas |
| F-4 | `47fb3572` | Ninguna: ninguna sonda tiene un `BIT VARYING` de más de 524 256 bits |

## Desviaciones del plan

- **F-3 quita 6 reglas de `_BY_NAME`, no 5**: `REAL` de Oracle y de MariaDB hacia PostgreSQL y hacia SQL Server
  (4), de Oracle hacia MariaDB (1) y de MariaDB hacia Oracle (1).
- **F-1 quita también la regla `LONG` de `_BY_NAME`** del escritor hacia MariaDB: `CLOB` y `LONG` dan ya el mismo tipo
  por su `CanonicalType`.
- **F-2** no toca el transformer de v1: el mapa devuelve `RAW(255)` como tipo fijo.
- **F-4** reutiliza `binary_type` de `_mariadb_limits.py` en v1. El aviso es el del binario que no cabe
  («`VARBINARY(65533)` supera el máximo de MariaDB/MySQL; mapeado a `LONGBLOB`»): nombra los bytes, no los bits.
- **Herramientas de la sesión** (en el scratchpad, no en el repositorio):
  - `regen_maps.py`: regenera `migrate_type_maps.json` con `indent=1` y `sort_keys`, para que el diff sea solo la
    entrada cambiada;
  - `gatediff.py`: compara `probes.json` por caso (`cases` → `ref` → `results`). El diff de git no sirve para
    revisarlo: un `ref` nuevo reordena bloques enteros.

## Verificación

- **F-1**:
  - integración de la collation real (`test_oracle_text_keeps_the_planner_collation`, 4 casos): pasa con la
    corrección;
  - con el transformer anterior falla en los 4 casos (`uca1400`/`0900`/`swedish` en lugar de `spanish`).
- **F-2**: fidelidad de volcado MariaDB `TINYBLOB` → Oracle `RAW(255)` valor a valor.
- **F-4**: integración PostgreSQL `BIT VARYING(600000)` → MariaDB y → MySQL. Con el transformer anterior, el error
  1074 («Column length too big»); con la corrección, la tabla se crea.
- **Por commit**:
  - ruff y mypy;
  - `tests/unit` completo (8575 a 8585 passed);
  - puerta en v1 y v2;
  - integración de tipos contra el banco con v1 y con v2 (79 → 80 → 82 passed);
  - `zensical build --strict`.
- **Suite completa al cierre**: ver `TRACEABILITY.md`.
