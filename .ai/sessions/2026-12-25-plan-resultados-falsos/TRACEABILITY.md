# TRAZABILIDAD

- id: 2026-12-25-plan-resultados-falsos
- rama: `fix/resultados-falsos-10-4-0`, desde `d2352987` (10.3.0; PR #71)
- skill: hotfix
- fase: VERSION (10.4.0)

## Resumen de lo ejecutado

- Siete hallazgos reproducidos en motores reales y corregidos: COR-01, COR-02, COR-06, DC-1, DC-2, META-1 y META-10.
- Dos correcciones del bloque 2 traídas a esta rama, por decisión del usuario.
- Revisión independiente en dos pasadas; hallazgos corregidos.
- Pruebas en contenedores desechables, ya eliminados: SQL Server 2022, Oracle 23, MySQL 8.4, MariaDB 11.4 y PostgreSQL 17.

## Artefactos

| Artefacto | Estado |
|---|---|
| [01_PLAN.md](01_PLAN.md) | Aprobado con las opciones recomendadas; COR-06, aprobado aparte |
| [02_AUDIT_PLAN.md](02_AUDIT_PLAN.md) | GO_CONDICIONAL |
| [03_IMPLEMENT.md](03_IMPLEMENT.md) | Hecho |
| [04_AUDIT_CODE.md](04_AUDIT_CODE.md) | APROBADO |
| [scripts/](scripts/) | Reproducciones. Leen las contraseñas de variables de entorno |

## Directrices para Futuras IAs

- **[metadata]**: `metadata/sqlserver/_definitions.py` es el punto canónico de lo que SQL Server oculta sin `VIEW DEFINITION`. Una
  consulta nueva que lea `definition` tiene que usarlo (`test_no_query_reads_a_definition_that_may_be_null`).
- **[metadata]**: la reflexión tabla a tabla de SQLAlchemy no distingue un `DEFAULT` ilegible de uno que no existe: en SQL Server
  hay que leer con `prefetch_table_metadata`.
- **[SQL Server]**: un `DEFAULT` enlazado con `sp_bindefault` no está en `sys.default_constraints`: sale como `<expresión>` con
  cualquier usuario.
- **[comparar]**: `_columns.is_unread` decide si un texto lleva la marca. `SqlSyntax.mark_unread` guarda lo que queda comentado, y lo
  que dependa de ello pasa por `comment_dependent`.
- **[executors]**: el driver `mariadb` no formatea el SQL; PyMySQL y aiomysql solo lo hacen si reciben parámetros. Los parámetros van
  por nombre, así que `%s` nunca es un marcador.
- **[doc]**: el registro de una rutina en `catalog.json` se busca por el nombre que se muestra, con su firma si está sobrecargada.
- **[oracledb]**: un pool con conexiones prestadas no se cierra sin `force` (`DPY-1005`) y sigue abierto; cerrarlo dos veces da
  `DPY-1002`.
- **[tests]**: `characterization` usa un fichero fijo en la carpeta temporal: con `TMP`, `TEMP` y `TMPDIR` propios se puede lanzar en
  paralelo con otras sesiones.

## Veredicto

GO. Los hallazgos que siguen abiertos se llevan fuera del repositorio.
