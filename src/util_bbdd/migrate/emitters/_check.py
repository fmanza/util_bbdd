"""``CHECK (columna IN (...))`` de columna, compartido por los emitters de PostgreSQL, SQL Server y Oracle (9.2.0).

Lo pide ``CanonicalColumn.check_values``: la alternativa ``... CHECK`` de un ``ENUM`` de MariaDB/MySQL (TY-13 B6).
"""

from __future__ import annotations

from collections.abc import Sequence


def check_in(quoted_column: str, values: Sequence[str] | None, *, national: bool = False) -> str | None:
    """``CHECK (col IN ('a', 'b'))`` con las comillas simples duplicadas; ``None`` sin valores.

    Args:
        quoted_column: Nombre de la columna ya entrecomillado en el dialecto.
        values: Valores admitidos (``CanonicalColumn.check_values``).
        national: Literales ``N'...'`` (SQL Server, para tipos ``NVARCHAR``).
    """
    if not values:
        return None
    prefix = "N" if national else ""
    literals = ", ".join(f"{prefix}'{value.replace("'", "''")}'" for value in values)
    return f"CHECK ({quoted_column} IN ({literals}))"


__all__: list[str] = ["check_in"]
