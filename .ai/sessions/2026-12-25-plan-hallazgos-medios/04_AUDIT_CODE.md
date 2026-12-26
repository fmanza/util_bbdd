# AUDIT_CODE

Revisión independiente, de solo lectura, sobre los cambios de la entrega.

**Resultado: APROBADO.** La revisión dio APROBADO CON CONDICIONES, sin fallos críticos; las cinco condiciones están corregidas. No ha
habido una segunda pasada.

## Hallazgos

| Id | Gravedad | Hallazgo | Resuelto en |
|---|---|---|---|
| H1 | Media | Un `DOMAIN` sobre un tipo que SQLAlchemy no reconoce se omitía con `unsupported_columns="skip"` sin aviso en `plan()` | `606d6746` |
| H2 | Baja-media | `preview` rechazaba un DELETE que la carga acepta, por una columna que no se envía | `4eac55cf` |
| H3 | Baja | La documentación prometía más de lo que hace la carga por bloques | `b635f6c9` |
| H4 | Baja | Más coste al convertir claves de texto y al emparejar columnas en tablas muy anchas | `c1968067`, `4eac55cf` |
| H5 | Baja | INSERT rechazado por una columna calculada repetida, que no se envía | `4eac55cf` |
| — | Baja | DELETE con `bytes` hacia una clave de texto: 0 filas sin error. Ya pasaba antes | `c1968067` |

Conversión de 300.000 claves, antes y después: texto, 0,058 y 0,041 s; `UUID` en texto hacia `BINARY(16)`, 0,055 y 0,514 s, porque antes no
se convertía.

## Comprobaciones

| Qué | Resultado |
|---|---|
| Suite sin motores, sobre la 10.5.0 | 11.037 pasan, 0 fallan y 5 se omiten |
| `mypy` (478 ficheros), `ruff check`, `ruff format --check`, `zensical build --strict` | Sin errores |
| PostgreSQL 17, `bulk` y `dump` | 239 pasan |
| MySQL 8.4, `bulk` y `dump` | 184 pasan |
| MariaDB 11.4, `bulk` y `dump` | 256 pasan |

Los motores reales se probaron con las correcciones de la revisión, antes de poner la rama sobre la 10.5.0.

Al cerrar la 10.6.0, junto con managers y pool (PR #76), se ha repetido todo: 11.100 pruebas de la suite pasan, 0 fallan y 5 se omiten;
en los motores reales, con las pruebas de `read_only`, pasan 242 en PostgreSQL 17, 187 en MySQL 8.4 y 258 en MariaDB 11.4.

No comprobado: Oracle, SQL Server y HSQLDB reales, y el tiempo de la consulta de filas huérfanas en tablas grandes.
