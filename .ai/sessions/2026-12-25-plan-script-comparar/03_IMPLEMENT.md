# IMPLEMENT: script SQL y comparación (10.7.0)

Rama `claude/script-comparar-bff26a`, desde `develop` (`c30835eb`, 10.5.0). Decisiones D-1 a D-8 aprobadas con la opción
recomendada; D-5 (incluir META-6), confirmada aparte por el usuario.

| Commit | Hallazgos | Punto central |
|---|---|---|
| `fix(comparar): no tocar los textos al quitar el schema` | CMP-01, CMP-06, CMP-11 | `comparar/_ddl.py` (`opaque`, `map_code`) |
| `fix(metadata): leer sin escapar las expresiones de MySQL` | META-6 | `metadata/mariadb/_show_create.py` (`unescape_expression`) |
| `fix(comparar): conservar las vistas con comentarios en la cabecera` | CMP-02 | `comparar/_ddl.py` (`split_view`, `terminated`) |
| `fix(comparar): escribir el schema destino en el script de SQL Server` | CMP-03 | `comparar/_sides.py` (`Side.written`, `Side.bare`) |
| `fix(comparar): comparar NUMBER de Oracle con su escala` | CMP-04 | `comparar/_columns.py` |
| `fix(comparar): tener en cuenta el schema de la tabla referenciada` | CMP-05 | `comparar/_sides.py` (`with_schema`), `_matching.py` |
| `fix(comparar): ordenar las funciones nuevas por sus llamadas` | segunda pasada de la revisión | `reporters/_sql_definitions.py` (`new_functions_used`) |
| `fix(comparar): conservar el tipo de las columnas calculadas en Oracle` | nuevo, encontrado al probar en Oracle 23 | `reporters/_sql_columns.py` (`_new_type`) |
| `fix(comparar): ordenar las sobrecargas y cambiar el tipo de las calculadas en Oracle` | cuarta pasada de la revisión | `reporters/_sql_definitions.py`, `reporters/_sql_columns.py` (`_oracle_virtual_type`) |
| `fix(comparar): reconocer las llamadas dentro de ARRAY y no ocultar cambios de tipo` | quinta pasada de la revisión | los mismos |
| `fix(comparar): reconocer las llamadas entre corchetes sin saber el motor` | quinta pasada de la revisión | `reporters/_sql_definitions.py` |
| `docs: script y comparación corregidos en la 10.7.0` | — | `CHANGELOG.md`, `docs/`, i18n |
| `fix(comparar): reconocer los nombres entre corchetes con un apóstrofo` | nuevo | `comparar/_ddl.py` (`_OPAQUE_BY_ENGINE`) |
| `fix(comparar): corregir lo encontrado en la revisión del script` | ver [04_AUDIT_CODE.md](04_AUDIT_CODE.md) | `comparar/_ddl.py`, `reporters/sql_reporter.py` |

## Cambios respecto al plan

- **Vista que termina en un comentario `--`**: el `;` iba detrás y quedaba comentado. Va en otra línea (`terminated`).
- **Nombres entre corchetes con un apóstrofo** (`[it's]`): abrían un literal. No estaba en el plan.
- **PostgreSQL**: las claves foráneas se leen también del catálogo, porque su `Inspector` no da el schema de una tabla que está en el
  `search_path`. Solo en ese motor.
- **Una prueba cambia de contrato**: la vista modificada de SQL Server se esperaba con `DROP` y `CREATE`; ahora, con `CREATE OR ALTER`.
- **Función nueva**: va antes de la tabla o la vista que la usa. En el plan, las rutinas seguían al final.
