"""Constantes y DDL de dialecto compartidos por ``bulk`` y ``dump``."""

from __future__ import annotations

import logging

from collections.abc import Sequence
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


def integrity_states(conn: Any, dialect: Dialect, table: Table) -> list[tuple[str, str]]:
    """Lo que **ahora** no está en su estado normal en ``table``: ``[(nombre, estado)]`` (9.6.0).

    Estados: ``D`` desactivado; ``R``/``A``, trigger de réplica o siempre (PostgreSQL); ``N``, constraint activa pero sin
    validar (``NOT VALID``, ``is_not_trusted``).
    """
    if dialect.name == "postgresql":
        return [
            *facts.non_default_triggers(conn, table.schema, table.name),
            *((n, "N") for n in facts.unvalidated_constraints(conn, table.schema, table.name, dialect.name)),
        ]
    quoted: str = dialect.identifier_preparer.format_table(table)
    return [
        (name, "D" if disabled else "N")
        for name, disabled, untrusted in facts.constraint_states(conn, quoted)
        if disabled or untrusted
    ]


def integrity_restore_sql(
    conn: Any, dialect: Dialect, table: Table, states: Sequence[tuple[str, str]] | None = None
) -> list[str]:
    """Sentencias que devuelven la integridad de ``table`` a como está **ahora**: hay que pedirlas antes de desactivar.

    B-10 (9.5.0): ``ENABLE TRIGGER ALL`` y ``CHECK CONSTRAINT ALL`` activaban también lo que ya estaba desactivado antes
    de la carga (un trigger de réplica, una FK que el DBA tenía en ``NOCHECK``). Lo desactivado de antes sigue así y se
    avisa: puede ser a propósito o el resto de una carga interrumpida.

    - PostgreSQL: ``ENABLE TRIGGER ALL`` y, después, los que no estaban en su estado normal.
    - SQL Server: ``WITH CHECK CHECK CONSTRAINT`` de las que estaban activas; ``ALL`` si lo estaban todas. Las que ya
      estaban sin validar se activan sin validar (9.6.0): sus filas de antes podían incumplirlas.

    ``states`` (9.6.0): los de :func:`integrity_states`, si ya se leyeron antes de desactivar.
    """
    if states is None:
        states = integrity_states(conn, dialect, table)
    prep = dialect.identifier_preparer
    quoted: str = prep.format_table(table)
    if dialect.name == "postgresql":
        _warn_already_disabled(table, [name for name, state in states if state == "D"])
        return [
            enable_table_integrity_sql(dialect.name, quoted),
            *(
                f"ALTER TABLE {quoted} {_PG_TRIGGER_CLAUSES[state]} TRIGGER {prep.quote_identifier(name)}"
                for name, state in states
                if state in _PG_TRIGGER_CLAUSES
            ),
        ]
    if not states:
        return [enable_table_integrity_sql(dialect.name, quoted)]
    before = dict(states)
    _warn_already_disabled(table, [name for name, state in states if state == "D"])
    names = [name for name, *_ in facts.constraint_states(conn, quoted)]
    trusted = ", ".join(prep.quote_identifier(name) for name in names if name not in before)
    untrusted = ", ".join(prep.quote_identifier(name) for name in names if before.get(name) == "N")
    return [
        f"ALTER TABLE {quoted} WITH {check} CHECK CONSTRAINT {group}"
        for check, group in (("CHECK", trusted), ("NOCHECK", untrusted))
        if group
    ]


def pending_constraints(
    conn: Any, dialect: Dialect, table: Table, states: Sequence[tuple[str, str]]
) -> list[tuple[str, str]]:
    """SQL Server: ``(nombre, sentencia que la activa)`` de cada constraint que sigue desactivada y no lo estaba en ``states`` (10.8.0).

    Para cuando falla la sentencia de :func:`integrity_restore_sql`, que activa varias: una sola con filas que la
    incumplen las dejaba todas desactivadas.
    """
    before = dict(states)
    prep = dialect.identifier_preparer
    quoted: str = prep.format_table(table)
    return [
        (
            name,
            f"ALTER TABLE {quoted} WITH {'NOCHECK' if before.get(name) == 'N' else 'CHECK'} "
            f"CHECK CONSTRAINT {prep.quote_identifier(name)}",
        )
        for name, disabled, _untrusted in facts.constraint_states(conn, quoted)
        if disabled and before.get(name) != "D"
    ]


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
    """PostgreSQL: ``True`` si el usuario actual puede desactivar los triggers de ``table``.

    Superusuario, o propietario de una tabla sin triggers internos (los de las claves foráneas).
    """
    return facts.can_disable_triggers(conn, table.schema, table.name)


__all__: list[str] = [
    "MYSQL_FAMILY",
    "can_disable_pg_triggers",
    "disable_table_integrity_sql",
    "enable_table_integrity_sql",
    "integrity_restore_sql",
    "integrity_states",
    "pending_constraints",
    "without_already_disabled",
]
