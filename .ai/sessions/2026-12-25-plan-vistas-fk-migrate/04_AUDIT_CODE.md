# AUDIT_CODE

Ocho pasadas de una revisión independiente. Lo dudoso se midió en servidores reales.

**Resultado: APROBADO.** La octava pasada dio APROBADO CON CONDICIONES, con una sola condición. Está corregida y probada con los casos del
propio revisor, pero no ha tenido una novena pasada.

## Hallazgos

| Pasada | Veredicto | Lo principal | Estado |
|---|---|---|---|
| 1.ª | RECHAZADO | La fecha de hoy con hora, operandos de tipo desconocido, conversiones implícitas a texto | Corregido |
| 2.ª | Con condiciones | Tipos en CTE recursivas y `HAVING`; decimales a texto | Corregido |
| 3.ª | Con condiciones | Tipo de las funciones numéricas, `BIT`, decimales de los segundos | Corregido |
| 4.ª | Con condiciones | Conversiones dentro de un `CASE` a `BIT`; CTE con el nombre de su tabla | Corregido |
| 5.ª | Con condiciones | `BIT` a texto en PostgreSQL; `NULL` como fecha hacia Oracle | Corregido |
| 6.ª | Con condiciones | CTE con el nombre de una tabla de otro schema; `AT TIME ZONE` con SQL Server | Corregido |
| 7.ª | Con condiciones | `AT TIME ZONE` con la fecha actual dentro de otra expresión, y con columnas con zona | Corregido |
| 8.ª | Con condiciones | `AT TIME ZONE` dentro de `MAX`, `COALESCE` o `CASE` | Corregido |

El banco añadió uno: Oracle también toma por recursiva una CTE que lee la tabla de su mismo nombre (ORA-32039). Corregido.

## Comprobaciones

| Qué | Resultado |
|---|---|
| Suite sin motores, sobre `develop` con la PR 79 | 11.670 pasan, 0 fallan y 1.890 se omiten, casi todas por necesitar un motor real |
| `mypy` (483 ficheros), `ruff check`, `ruff format --check`, `zensical build --strict` | Sin errores |
| Banco: 1.364 vistas de fechas, límites, conversiones y CTE entre los cinco motores, comparando las filas | Ninguna vista reescrita del banco da otros datos: 1.146 dan lo mismo y 214 quedan sin reescribir. 4 no se crean: usan `REGEXP_COUNT` o `LPAD`, que no existen en el destino |
| Vistas sin reescribir que el destino acepta con otro resultado | 4 (`fin - ini` y la semana del año, de PostgreSQL a MySQL y MariaDB), con su aviso |
| `test_migrate_views_e2e.py` en los 20 pares | Pasa |
| Resto de la integración de `migrate`, cada motor con Oracle | Sin fallos atribuibles a esta rama |

Motores: MySQL 8.4, MariaDB 11.4, PostgreSQL 17, SQL Server 2022 y Oracle 23, en contenedores propios ya borrados. El banco se ejecutó antes de
las últimas correcciones. Con el código final se generó otra vez el SQL: solo cambian tres vistas hacia Oracle, que fallaban al crearse
(ORA-32039) y ahora quedan sin reescribir. Después, `LEFT` de PostgreSQL con longitud negativa y `LEFT` de una fecha dejaron de reescribirse
hacia Oracle.

No comprobado: Oracle 11g, otras versiones de los motores, vistas de esquemas reales y la web con esta versión.
