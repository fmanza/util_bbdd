# Migración a la API 6.0

## 1. Objetivo

Adaptar el código que usa `util_bbdd` 5.x a 6.0.0. La 6.0.0 solo tiene un cambio incompatible, anunciado desde 5.6.0:
retira `markdown.mkdocs_yml`. Además cambia el DDL que genera `MigrationPlanner` para dos tipos de fecha y hora con
fracciones de segundo, y las excepciones de validación pasan a ser subclases de las que eran (no rompe un
`except ValueError`).

Si tu código no pasa `markdown.mkdocs_yml=True` y no compara el DDL de una migración hacia Oracle con uno guardado,
puedes actualizar sin tocar nada.

## 2. Qué cambia

| Área | 5.x | 6.0 | Aviso previo |
|---|---|---|---|
| Documentación Markdown | `markdown.mkdocs_yml=True` genera `mkdocs.yml` (con aviso en el log) | `DocumentationConfigError` (`code="DOC_MKDOCS_YML_REMOVED"`); `False` se acepta sin efecto | Aviso en el log desde 5.6.0 |
| Migración a Oracle | `DATETIME(n)` de MariaDB/MySQL y `DATETIME` de SQL Server → `DATE` (pierde las fracciones de segundo) | `TIMESTAMP(n)` y `TIMESTAMP(3)`; sin fracciones (`DATETIME`), `DATE` como antes | Ninguno (corrige una pérdida de datos) |
| Excepciones | Las validaciones lanzan `ValueError`/`TypeError` | `InvalidArgumentError`/`InvalidArgumentTypeError`, que **siguen siendo** `ValueError`/`TypeError`, con `code` y `params` | — (compatible) |
| Grafos de todas las tablas | Un proceso `dot` por imagen | Por tandas en paralelo (`render_workers`); en SVG, `dot` antepone `pageN,M_` a los `id` internos | — (mismos ficheros) |
| Inventario de almacenamiento de PostgreSQL | «Tamaño total» como texto (`12 MB`) | «Tamaño total (MB)» como número | — |

## 3. `markdown.mkdocs_yml`

| Tu código en 5.x | Qué pasa en 6.0 | Qué hacer |
|---|---|---|
| Sin `mkdocs_yml` | Igual | Nada |
| `"mkdocs_yml": False` | Igual | Nada (puedes quitarlo) |
| `"mkdocs_yml": True` | `DocumentationConfigError` al construir la configuración | Quita la opción y publica con `zensical.toml` (`markdown.zensical_toml`, activo por defecto), que lee Zensical |

```python
imprimir = {"markdown": {"site_name": "Ventas"}}  # zensical.toml, sin mkdocs_yml
```

## 4. Tipos de fecha y hora hacia Oracle

`MigrationPlanner` ya no pierde las fracciones de segundo. Si necesitas el DDL anterior (por ejemplo, para que coincida
con un destino ya creado), elige el tipo con `type_overrides`:

```python
from util_bbdd.migrate import MigrationPlanner

planner = MigrationPlanner("mariadb", "oracle", type_overrides={"DATETIME": "DATE"})  # como en 5.x
```

`MigrationPlanner.type_choices(origen, destino)` lista los tipos con alternativas. Ver la guía de migración DDL,
§ 3.2 «Elegir el tipo destino».

Un plan guardado con `to_dict()` en 5.x se sigue leyendo con `from_dict()` (no sube `format_version`), pero si
contiene esas columnas su `statements_sha256` no coincide con el DDL de 6.0: vuelve a planificar.

## 5. Excepciones con código

No hace falta cambiar nada: `InvalidArgumentError` hereda de `ValueError` y `InvalidArgumentTypeError` de
`TypeError`. Lo nuevo es opcional: `exc.code` y `exc.params` permiten componer el mensaje en otro idioma (catálogo en
[Códigos de error](../api/error_codes.md)).

## 6. Verificación

```bash
python -m pytest            # tu suite con util_bbdd 6.0.0
grep -rn "mkdocs_yml" .     # no debe quedar ninguna opción a True
```
