"""Cómo resuelve un servidor los nombres sin calificar y con qué intercalación los compara (10.0.0).

Lo usa ``migrate`` para saber si existe la tabla que referencia una clave foránea antes de crearla. Todas las funciones
reciben una :class:`~util_bbdd.metadata.CatalogSource`; con una fuente sin ``executor`` devuelven «no se sabe».
"""

from __future__ import annotations

import re

from collections.abc import Collection
from typing import Any

#: Nombre de charset o de collation: se escribe sin comillas en el SQL de varios motores.
_SIMPLE_NAME: re.Pattern[str] = re.compile(r"[A-Za-z]\w*", re.ASCII)


def _fetch(source: Any, sql: str, params: dict[str, Any] | None = None) -> list[tuple[Any, ...]]:
    executor = getattr(source, "executor", None)
    return [] if executor is None else executor.fetch_all(sql, params or {})


def _server_version(source: Any) -> tuple[int, ...] | None:
    read = getattr(source, "server_version_info", None)
    return None if read is None or getattr(source, "executor", None) is None else read()


def other_visible_schemas(source: Any, engine: str, schema: str) -> list[str]:
    """Schemas, aparte de ``schema``, donde el servidor busca una tabla escrita sin calificar.

    PostgreSQL: el resto del ``search_path``. SQL Server: ``dbo``, después del schema por defecto del usuario. En los
    demás motores, ninguno.

    Args:
        source: Fuente de metadatos de la conexión.
        engine: Motor (``postgresql``, ``sqlserver``…).
        schema: Schema ya comprobado.
    """
    if engine == "sqlserver":
        return [] if schema.casefold() == "dbo" else ["dbo"]
    if engine != "postgresql":
        return []
    rows = _fetch(source, "SELECT unnest(current_schemas(false))")
    return [str(name) for (name,) in rows if str(name) != schema]


def synonym_targets(source: Any, names: Collection[str]) -> dict[str, tuple[str, str]]:
    """Oracle: ``{sinónimo: (propietario, tabla)}`` de los de ``names`` que ve el usuario, propios antes que públicos.

    No incluye los que apuntan a otra base de datos (``DB_LINK``): una clave foránea no los admite.

    Args:
        source: Fuente de metadatos de una conexión de Oracle.
        names: Nombres de sinónimo como están en el catálogo.
    """
    if not names:
        return {}
    rows = _fetch(
        source,
        "SELECT synonym_name, table_owner, table_name FROM all_synonyms WHERE synonym_name IN (:names) "
        "AND owner IN (USER, 'PUBLIC') AND db_link IS NULL ORDER BY DECODE(owner, 'PUBLIC', 1, 0)",
        {"names": sorted(names)},
    )
    found: dict[str, tuple[str, str]] = {}
    for name, owner, table in rows:
        found.setdefault(str(name), (str(owner), str(table)))
    return found


def table_names_case_sensitive(source: Any, engine: str, collation: str | None = None) -> bool | None:
    """Si el servidor distingue mayúsculas en los nombres de tabla escritos entre comillas; ``None`` si no se sabe.

    Args:
        source: Fuente de metadatos de la conexión.
        engine: Motor.
        collation: Intercalación de la base de datos (solo SQL Server, donde decide ella).
    """
    if engine in ("postgresql", "oracle"):
        return True
    if engine == "sqlserver":
        return None if collation is None else "_CI_" not in f"{collation.upper()}_"
    rows = _fetch(source, "SELECT @@lower_case_table_names")
    return None if not rows else int(rows[0][0]) == 0


def default_collation(source: Any, charset: str) -> str | None:
    """MariaDB y MySQL: intercalación que toma una tabla creada solo con ``charset``; ``None`` si no se sabe.

    La da el propio servidor: MariaDB permite cambiarla con ``character_set_collations``.

    Args:
        source: Fuente de metadatos de la conexión.
        charset: Nombre del charset; si no es un identificador simple, no se consulta.
    """
    if not _SIMPLE_NAME.fullmatch(charset):
        return None
    rows = _fetch(source, f"SELECT COLLATION(CONVERT('a' USING {charset}))")
    return str(rows[0][0]) if rows and rows[0][0] is not None else None


def current_database(source: Any, engine: str) -> str | None:
    """Base de datos de la conexión; ``None`` si no se sabe.

    Oracle: el contenedor. Antes de la 12c no hay: pedir ``CON_NAME`` da ``ORA-02003``, y se devuelve ``None`` (11.2.0).
    """
    if engine == "oracle" and (version := _server_version(source)) and version < (12,):
        return None
    sql = {
        "postgresql": "SELECT current_database()",
        "sqlserver": "SELECT DB_NAME()",
        "mysql": "SELECT DATABASE()",
        "mariadb": "SELECT DATABASE()",
        "oracle": "SELECT SYS_CONTEXT('USERENV', 'CON_NAME') FROM dual",
    }.get(engine)
    rows = [] if sql is None else _fetch(source, sql)
    return str(rows[0][0]) if rows and rows[0][0] is not None else None


def collation_charsets(source: Any, engine: str, collation: str | None = None) -> dict[str, set[str]] | None:
    """Collations del servidor y los charsets con los que valen, en minúsculas; ``None`` si no se sabe.

    MariaDB y MySQL: todas, con su nombre completo y, en MariaDB, también el corto (``uca1400_ai_ci``). PostgreSQL y SQL
    Server: solo ``collation``, con mayúsculas y minúsculas como está en el catálogo; el charset es ``*`` si vale para
    cualquiera.

    Args:
        source: Fuente de metadatos de la conexión.
        engine: Motor.
        collation: Collation que se busca (PostgreSQL y SQL Server).
    """
    if getattr(source, "executor", None) is None:
        return None
    found: dict[str, set[str]] = {}
    if engine in ("mariadb", "mysql"):
        rows = _fetch(source, "SELECT * FROM information_schema.COLLATION_CHARACTER_SET_APPLICABILITY")
        for short, charset, *extra in rows:
            if charset is not None:
                for name in (short, *extra[:1]):  # MariaDB ≥ 10.10 añade el nombre completo
                    found.setdefault(str(name).lower(), set()).add(str(charset).lower())
        return found
    if collation is None:
        return found
    sql = {
        "postgresql": "SELECT collname, CASE WHEN collencoding < 0 THEN '*' ELSE pg_encoding_to_char(collencoding) END "
        "FROM pg_collation WHERE collname = :name AND pg_collation_is_visible(oid)",
        "sqlserver": "SELECT name, '*' FROM sys.fn_helpcollations() WHERE name = :name",
    }.get(engine)
    if sql is None:
        return None
    for name, charset in _fetch(source, sql, {"name": collation}):
        found.setdefault(str(name), set()).add(str(charset))
    return found


__all__: list[str] = [
    "collation_charsets",
    "current_database",
    "default_collation",
    "other_visible_schemas",
    "synonym_targets",
    "table_names_case_sensitive",
]
