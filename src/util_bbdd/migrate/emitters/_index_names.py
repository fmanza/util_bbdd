"""Nombres de índice y de FK únicos por schema para los destinos que lo exigen (A3, hotfix 2026-09-29).

MySQL, MariaDB y SQL Server admiten el mismo nombre de índice en tablas distintas (MySQL y MariaDB llaman a un índice
sin nombre como su primera columna); PostgreSQL y Oracle no: el nombre es único en el schema. Al emitir hacia estos, el
primer índice conserva su nombre y los siguientes que chocan pasan a ``<tabla>_<índice>`` (truncado al límite del
motor; ``_2``, ``_3``... si aún chocara), con un aviso en la tabla.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence

from .._compat.identifier_rules import truncate_identifier
from ..ir.models import CanonicalIndex, CanonicalTable, MigrationWarning


def _free_name(base: str, taken: set[str], max_length: int, fold: Callable[[str], str]) -> str:
    """``base``, o con ``_2``, ``_3``… si ya está en ``taken``, donde queda reservado."""
    candidate = truncate_identifier(base, max_length)[0]
    suffix = 2
    while fold(candidate) in taken:
        candidate = truncate_identifier(f"{base}_{suffix}", max_length)[0]
        suffix += 1
    taken.add(fold(candidate))
    return candidate


def unique_foreign_key_names(tables: Sequence[CanonicalTable], target_engine: str, max_length: int) -> None:
    """Cambia el nombre de las FK que ya usa otra restricción del destino, con un aviso (10.8.0).

    PostgreSQL y MariaDB 12 admiten el mismo nombre en dos tablas; los demás destinos, no. Va al planificar, antes de poner
    nombre a los ``CHECK`` y los índices: el plan, el DDL y ``undo`` llevan el nombre definitivo.
    """
    if target_engine == "postgresql":
        return
    taken: set[str] = set()
    if target_engine in ("oracle", "sqlserver"):
        taken = {
            truncate_identifier(f"pk_{table.name}", max_length)[0].casefold() for table in tables if table.primary_key
        }
    if target_engine == "sqlserver":  # las restricciones comparten nombres con las tablas
        taken |= {table.name.casefold() for table in tables}
    reserved = taken | {fk.name.casefold() for table in tables for fk in table.foreign_keys}
    for table in tables:
        for fk in table.foreign_keys:
            if not fk.name:
                continue
            if fk.name.casefold() not in taken:
                taken.add(fk.name.casefold())
                continue
            previous = fk.name
            fk.name = _free_name(f"{table.name}_{previous}", reserved, max_length, str.casefold)
            taken.add(fk.name.casefold())
            table.warnings.append(
                MigrationWarning(
                    table=table.name,
                    column=None,
                    category="FOREIGN_KEY",
                    target_type=fk.name,
                    code="FK_RENAMED",
                    message=(
                        f"FK '{previous}' de la tabla '{table.name}' renombrada a '{fk.name}': en el destino el nombre es "
                        "único en el schema y ya lo usa otro objeto"
                    ),
                    severity="WARNING",
                )
            )


def claim_index_name(
    table: CanonicalTable,
    index: CanonicalIndex,
    taken: set[str],
    *,
    max_length: int,
    fold: Callable[[str], str],
    target_label: str,
) -> str:
    """Devuelve el nombre con el que emitir ``index`` y lo reserva en ``taken`` (claves ya plegadas con ``fold``)."""
    name = index.name
    if fold(name) not in taken:
        taken.add(fold(name))
        return name
    candidate = _free_name(f"{table.name}_{index.name}", taken, max_length, fold)
    warning = MigrationWarning(
        table=table.name,
        column=None,
        category="INDEX",
        target_type=candidate,
        message=(
            f"Índice '{name}' de la tabla '{table.name}' renombrado a '{candidate}': en {target_label} el nombre de "
            "índice es único en el schema y ya lo usa otro objeto"
        ),
        severity="WARNING",
    )
    if warning not in table.warnings:
        table.warnings.append(warning)
    return candidate


__all__: list[str] = ["claim_index_name", "unique_foreign_key_names"]
