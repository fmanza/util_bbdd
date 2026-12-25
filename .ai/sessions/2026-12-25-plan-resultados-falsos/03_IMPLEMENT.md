# IMPLEMENT

Rama `claude/resultados-falsos-3543c6` sobre `develop` d2352987 (10.3.0).

## Commits

| Commit | Hallazgos | Contenido |
|---|---|---|
| `a01f686a` | COR-01 | LOB de Oracle del catálogo en async |
| `27f920fd` | DC-1 | Nombre de salida con puntos |
| `0891c08e` | DC-2 | Rutinas sobrecargadas en `catalog.json` y aviso con catálogos anteriores |
| `c2fc4183` | META-1 (`metadata`), META-10 | Marca `<expresión>` en SQL Server; `base_type` de los tipos CLR |
| `c80d77fd` | — | Documentación de lo anterior |
| `4286b2f4`, `6b51570e` | Bloque 2 | Tiempos de espera a `0` en MySQL y MariaDB; repetir el cierre del pool de Oracle |
| `0491bb63`, `dd505fde` | COR-02 | `%` literales en MariaDB, y `%s` en MySQL y MariaDB |
| `216627ae` | COR-06 | Error si no se puede leer un LOB |
| `d3ea1c89` | META-1 (`comparar`) | Lo que no se puede leer va a `not_compared` y sale comentado en el script |
| `697120fe` | META-1 (`doc`) | `changes.md` no da por cambiado un `DEFAULT` sin leer |
| `6f8b5ccc` | — | `CHANGELOG.md` y documentación |
| `e9f0a4a7` a `3eea9381`, `1716c868` | Revisión | Correcciones de [04_AUDIT_CODE.md](04_AUDIT_CODE.md) |

Los dos commits del bloque 2 se traen con `git cherry-pick -x` por decisión del usuario.

## Los hallazgos seguían abiertos en la 10.3.0

Las pruebas nuevas se han ejecutado con el código de la 10.3.0: fallan 36, de todos los hallazgos. `test_unread_definitions.py`
no se puede importar con ese código, porque prueba funciones nuevas.

## Para las notas de la versión

- `geography`/`geometry` de SQL Server migran a `GEOMETRY` (antes, texto): en PostgreSQL hace falta PostGIS.
- Un `fichero_salida` con punto da otra carpeta que antes.
- Una consulta con un LOB que no se puede leer da error.
