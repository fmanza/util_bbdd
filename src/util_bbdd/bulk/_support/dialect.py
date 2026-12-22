"""Constantes y DDL de dialecto compartidos por ``bulk`` y ``dump``."""

from __future__ import annotations

import logging

from typing import Any

from sqlalchemy import Table
from sqlalchemy.engine import Dialect

from ...metadata import facts

_LOGGER = logging.getLogger(__name__)

# Dialectos de SQLAlchemy de la familia MySQL: comparten SQL de sesión (FOREIGN_KEY_CHECKS), casing de identificadores
# y estrategias de carga.
MYSQL_FAMILY: frozenset[str] = frozenset({"mysql", "mariadb"})

# Desactivar / reactivar la integridad de una tabla a nivel de catálogo (R12). SQL Server: comprobación de FK y CHECK;
# PostgreSQL: triggers, incluidos los internos de las FK. MySQL/MariaDB lo hace por sesión (FOREIGN_KEY_CHECKS) y cada
# consumidor mantiene su sentencia. Las políticas (transacción, orden, validación posterior) son de cada consumidor:
# ``BulkCrud.maintenance_scope``, ``ParallelBulkLoader`` y ``dump.ConstraintManager``.
_TABLE_INTEGRITY_SQL: dict[str, tuple[str, str]] = {
    "mssql": ("NOCHECK CONSTRAINT ALL", "WITH CHECK CHECK CONSTRAINT ALL"),
    "postgresql": ("DISABLE TRIGGER ALL", "ENABLE TRIGGER ALL"),
}


def disable_table_integrity_sql(dialect: str, quoted_table: str) -> str:
    """``ALTER TABLE`` que desactiva la integridad de ``quoted_table`` (ya citada) en SQL Server o PostgreSQL."""
    return f"ALTER TABLE {quoted_table} {_TABLE_INTEGRITY_SQL[dialect][0]}"


def enable_table_integrity_sql(dialect: str, quoted_table: str) -> str:
    """``ALTER TABLE`` que reactiva la integridad de ``quoted_table`` (ya citada) en SQL Server o PostgreSQL."""
    return f"ALTER TABLE {quoted_table} {_TABLE_INTEGRITY_SQL[dialect][1]}"


#: PostgreSQL: cláusula de ``ALTER TABLE`` que deja un trigger en cada estado de ``pg_trigger.tgenabled``.
_PG_TRIGGER_CLAUSES: dict[str, str] = {"D": "DISABLE", "R": "ENABLE REPLICA", "A": "ENABLE ALWAYS"}


def integrity_restore_sql(conn: Any, dialect: Dialect, table: Table) -> list[str]:
    """Sentencias que devuelven la integridad de ``table`` a como está **ahora**: hay que pedirlas antes de desactivar.

    B-10 (9.5.0): ``ENABLE TRIGGER ALL`` y ``CHECK CONSTRAINT ALL`` activaban también lo que ya estaba desactivado antes
    de la carga (un trigger de réplica, una FK que el DBA tenía en ``NOCHECK``). Lo desactivado de antes sigue así y se
    avisa: puede ser a propósito o el resto de una carga interrumpida.

    - PostgreSQL: ``ENABLE TRIGGER ALL`` y, después, los que no estaban en su estado normal.
    - SQL Server: ``WITH CHECK CHECK CONSTRAINT`` de las que estaban activas; ``ALL`` si lo estaban todas.
    """
    prep = dialect.identifier_preparer
    quoted: str = prep.format_table(table)
    if dialect.name == "postgresql":
        states = facts.non_default_triggers(conn, table.schema, table.name)
        _warn_already_disabled(table, [name for name, state in states if state == "D"])
        return [
            enable_table_integrity_sql(dialect.name, quoted),
            *(
                f"ALTER TABLE {quoted} {_PG_TRIGGER_CLAUSES[state]} TRIGGER {prep.quote_identifier(name)}"
                for name, state in states
            ),
        ]
    constraints = facts.constraint_states(conn, quoted)
    disabled = [name for name, is_disabled in constraints if is_disabled]
    if not disabled:
        return [enable_table_integrity_sql(dialect.name, quoted)]
    _warn_already_disabled(table, disabled)
    active = ", ".join(prep.quote_identifier(name) for name, is_disabled in constraints if not is_disabled)
    return [f"ALTER TABLE {quoted} WITH CHECK CHECK CONSTRAINT {active}"] if active else []


def without_already_disabled(conn: Any, dialect: Dialect, table: Table, names: list[str]) -> list[str]:
    """Oracle: ``names`` sin las constraints que ya estaban desactivadas, que la carga no debe activar (B-10)."""
    disabled = facts.disabled_constraints(
        conn,
        str(dialect.denormalize_name(table.schema)) if table.schema else None,
        str(dialect.denormalize_name(table.name)),
    )
    already = [name for name in names if name in disabled]
    _warn_already_disabled(table, already)
    return [name for name in names if name not in disabled]


def _warn_already_disabled(table: Table, names: list[str]) -> None:
    if names:
        _LOGGER.warning(
            "%s: ya estaban desactivados antes de la carga y seguirán así: %s. Si son el resto de una carga "
            "interrumpida, actívalos a mano.",
            table.fullname,
            ", ".join(names),
        )


def can_disable_pg_triggers(conn: Any, table: Table) -> bool:
    """PostgreSQL: ``True`` si el usuario actual puede desactivar los triggers de ``table`` (superusuario o propietario)."""
    return facts.can_disable_triggers(conn, table.schema, table.name)


__all__: list[str] = [
    "MYSQL_FAMILY",
    "can_disable_pg_triggers",
    "disable_table_integrity_sql",
    "enable_table_integrity_sql",
    "integrity_restore_sql",
    "without_already_disabled",
]
