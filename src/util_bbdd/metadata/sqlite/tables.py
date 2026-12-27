"""SQL de tablas y FK de SQLite para :mod:`util_bbdd.metadata.facts`."""

from __future__ import annotations


def fetch_foreign_keys_enabled_sql() -> str:
    """SQL que dice si la conexión hace cumplir las FK (1/0); SQLite las trae desactivadas."""
    return "PRAGMA foreign_keys"


def fetch_fk_delete_rules_sql(schema: str | None) -> str:
    """SQL con lo que hace cada FK de un schema cuando se borra la fila referenciada (10.1.0).

    Args:
        schema: Base adjunta; ``None``: ``main``. Una FK de SQLite no sale de su base.

    Returns:
        str: SQL para (tabla hija, tabla referenciada, regla).
    """
    name = (schema or "main").replace("'", "''")
    quoted = (schema or "main").replace('"', '""')
    return (
        f'SELECT DISTINCT m.name, f."table", f.on_delete FROM "{quoted}".sqlite_master m '
        f"JOIN pragma_foreign_key_list(m.name, '{name}') f WHERE m.type = 'table'"
    )


def fetch_foreign_key_columns_sql() -> str:
    """SQL para (id de la FK, columna, tabla referenciada) de una tabla (``:tbl``) de una base (``:schema``)."""
    return 'SELECT id, "from", "table" FROM pragma_foreign_key_list(:tbl, :schema) ORDER BY id, seq'


def fetch_foreign_key_orphans_sql() -> str:
    """SQL para (id de la FK, filas huérfanas) de una tabla (``:tbl``) de una base (``:schema``); recorre la tabla."""
    return "SELECT fkid, COUNT(*) FROM pragma_foreign_key_check(:tbl, :schema) GROUP BY fkid"


__all__: list[str] = [
    "fetch_fk_delete_rules_sql",
    "fetch_foreign_key_columns_sql",
    "fetch_foreign_key_orphans_sql",
    "fetch_foreign_keys_enabled_sql",
]
