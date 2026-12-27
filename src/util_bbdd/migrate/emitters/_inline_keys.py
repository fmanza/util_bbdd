"""Claves que van dentro del ``CREATE TABLE`` y orden de las columnas de una FK (sesión 2026-12-25).

Los índices se crean después de todas las tablas, pero una FK exige que la clave a la que apunta ya exista: si es una
clave ``UNIQUE`` y no la primaria, el destino rechazaba la tabla. Esa clave se escribe como ``CONSTRAINT ... UNIQUE``
dentro de su tabla (Oracle no acepta un índice único en su lugar, ORA-02270) y ya no se repite como índice.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Iterator, Sequence
from dataclasses import dataclass, replace

from .._compat.identifier_rules import truncate_identifier
from ..ir.models import CanonicalFK, CanonicalIndex, CanonicalTable
from ._index_names import claim_index_name


@dataclass(frozen=True, slots=True)
class InlineKeys:
    """Definiciones que se añaden al ``CREATE TABLE`` de una tabla y nombres de los índices que ya no hay que crear."""

    definitions: tuple[str, ...] = ()
    indexes: frozenset[str] = frozenset()


NO_KEYS = InlineKeys()


def _folded(columns: Iterable[str]) -> frozenset[str]:
    return frozenset(column.upper() for column in columns)


def _internal_fks(tables: Sequence[CanonicalTable]) -> Iterator[tuple[CanonicalFK, CanonicalTable]]:
    """Cada FK hacia una tabla del plan, con esa tabla: la del nombre exacto si hay otra que solo difiere en mayúsculas."""
    exact = {table.name: table for table in tables}
    by_name = {table.name.upper(): table for table in tables}
    for table in tables:
        for fk in table.foreign_keys:
            target = None if fk.is_external else exact.get(fk.ref_table) or by_name.get(fk.ref_table.upper())
            if target is not None:
                yield fk, target


def _usable_indexes(table: CanonicalTable) -> list[CanonicalIndex]:
    """Índices que se crean y abarcan todas las filas."""
    omitted = _folded(column.name for column in table.columns if column.omit)
    return [
        index
        for index in table.indexes
        if not index.skipped and not index.predicate and not _folded(index.columns) & omitted
    ]


def _referenced_index(fk: CanonicalFK, target: CanonicalTable, *, unique: bool = True) -> CanonicalIndex | None:
    """Índice de ``target`` sobre las columnas a las que apunta ``fk``, mejor si están en el mismo orden.

    Con ``unique=False``, el no único que empieza por ellas (MariaDB y MySQL 8.0 lo admiten).
    """
    wanted = [column.upper() for column in fk.ref_columns]
    found = [
        index
        for index in _usable_indexes(target)
        if (index.unique and _folded(index.columns) == set(wanted) and len(index.columns) == len(wanted))
        or (not unique and [column.upper() for column in index.columns[: len(wanted)]] == wanted)
    ]
    return min(found, key=lambda index: [column.upper() for column in index.columns] != wanted, default=None)


def _points_to_primary_key(fk: CanonicalFK, target: CanonicalTable) -> bool:
    return bool(target.primary_key) and _folded(fk.ref_columns) == _folded(target.primary_key)


def referenced_unique_indexes(tables: Sequence[CanonicalTable]) -> dict[str, list[CanonicalIndex]]:
    """Por tabla, los índices únicos a los que apunta alguna FK del plan."""
    found: dict[str, list[CanonicalIndex]] = {}
    for fk, target in _internal_fks(tables):
        index = None if _points_to_primary_key(fk, target) else _referenced_index(fk, target)
        if index is not None and index not in found.setdefault(target.name, []):
            found[target.name].append(index)
    return found


def fk_target_is_unique(fk: CanonicalFK, target: CanonicalTable) -> bool:
    """La FK apunta a la clave primaria o a una clave única de ``target``."""
    return _points_to_primary_key(fk, target) or _referenced_index(fk, target) is not None


def fks_in_key_order(tables: list[CanonicalTable]) -> list[CanonicalTable]:
    """Las FK compuestas con sus pares de columnas en el orden de la clave a la que apuntan.

    PostgreSQL y Oracle admiten cualquier orden; MySQL, MariaDB y SQL Server rechazan la tabla. No modifica ``tables``.
    """
    ordered: dict[int, CanonicalFK] = {}
    for fk, target in _internal_fks(tables):
        if len(fk.ref_columns) < 2 or len(fk.columns) != len(fk.ref_columns):
            continue
        index = _referenced_index(fk, target)
        key = target.primary_key if _points_to_primary_key(fk, target) else index.columns if index else fk.ref_columns
        position = {column.upper(): number for number, column in enumerate(key)}
        pairs = list(zip(fk.columns, fk.ref_columns, strict=True))
        in_order = sorted(pairs, key=lambda pair: position[pair[1].upper()])
        if in_order != pairs:
            ordered[id(fk)] = replace(
                fk, columns=[own for own, _ in in_order], ref_columns=[ref for _, ref in in_order]
            )
    if not ordered:
        return tables
    return [
        replace(table, foreign_keys=[ordered.get(id(fk), fk) for fk in table.foreign_keys])
        if any(id(fk) in ordered for fk in table.foreign_keys)
        else table
        for table in tables
    ]


def _unique_definition(name: str, columns: Iterable[str], quote: Callable[[str], str]) -> str:
    return f"CONSTRAINT {quote(name)} UNIQUE ({', '.join(quote(column) for column in columns)})"


def unique_constraints(
    tables: Sequence[CanonicalTable],
    taken: set[str],
    quote: Callable[[str], str],
    *,
    max_length: int,
    fold: Callable[[str], str],
    target_label: str,
    include: bool = False,
) -> dict[str, InlineKeys]:
    """Claves únicas en línea de cada tabla en PostgreSQL, Oracle y SQL Server.

    El nombre de una restricción es único en el schema: se reserva en ``taken`` y no repite el de una FK o un ``CHECK``.

    Args:
        tables: Tablas del plan.
        taken: Nombres ya usados, plegados con ``fold``; se le añaden los de estas claves.
        quote: Entrecomillado del destino.
        max_length: Longitud máxima de un nombre.
        fold: Cómo compara nombres el destino.
        target_label: Nombre del motor, para el aviso de renombrado.
        include: La restricción admite ``INCLUDE`` (PostgreSQL). Si no, con columnas ``INCLUDE`` el índice se mantiene
            y la restricción se añade con otro nombre.
    """
    constraints = {fold(fk.name) for table in tables for fk in table.foreign_keys}
    constraints |= {fold(check.target_name) for table in tables for check in table.checks if check.target_name}
    by_name = {table.name: table for table in tables}
    result: dict[str, InlineKeys] = {}
    for table_name, indexes in referenced_unique_indexes(tables).items():
        definitions: list[str] = []
        replaced: set[str] = set()
        for index in indexes:
            keep_index = bool(index.include) and not include
            key = replace(index, name=truncate_identifier(f"UQ_{index.name}", max_length)[0]) if keep_index else index
            scope = taken | constraints
            name = claim_index_name(
                by_name[table_name], key, scope, max_length=max_length, fold=fold, target_label=target_label
            )
            taken.add(fold(name))
            definition = _unique_definition(name, index.columns, quote)
            if index.include and include:
                definition += f" INCLUDE ({', '.join(quote(column) for column in index.include)})"
            definitions.append(definition)
            if not keep_index:
                replaced.add(index.name)
        result[table_name] = InlineKeys(tuple(definitions), frozenset(replaced))
    return result


# ─── MySQL y MariaDB ──────────────────────────────────────────────────────────────


def mysql_inline_keys(
    tables: Sequence[CanonicalTable], quote: Callable[[str], str], *, max_length: int
) -> dict[str, InlineKeys]:
    """Claves en línea de cada tabla en MySQL y MariaDB: las que usa una FK y la que exige ``AUTO_INCREMENT``.

    Una FK de MySQL o MariaDB puede apuntar a un índice no único: también va en línea. Una columna ``AUTO_INCREMENT``
    tiene que ser la primera de alguna clave (error 1075); si ningún índice empieza por ella, se añade uno.
    """
    inline = referenced_unique_indexes(tables)
    for fk, target in _internal_fks(tables):
        if not fk_target_is_unique(fk, target) and not _starts_with(target.primary_key, fk.ref_columns):
            index = _referenced_index(fk, target, unique=False)
            if index is not None and index not in inline.setdefault(target.name, []):
                inline[target.name].append(index)
    result: dict[str, InlineKeys] = {}
    for table in tables:
        indexes = list(inline.get(table.name, []))
        definitions = [_mysql_definition(index, quote) for index in indexes]
        auto = next((column.name for column in table.columns if column.auto_increment and not column.omit), None)
        if auto is not None and not any(
            _starts_with(key, [auto]) for key in (table.primary_key, *(index.columns for index in indexes))
        ):
            own = next((index for index in _usable_indexes(table) if _starts_with(index.columns, [auto])), None)
            if own is None:
                name = _free_name(
                    f"ix_{table.name}_{auto}", {index.name.upper() for index in table.indexes}, max_length
                )
                own = CanonicalIndex(name=name, original_name=name, columns=[auto], unique=False)
            indexes.append(own)
            definitions.append(_mysql_definition(own, quote))
        if definitions:
            result[table.name] = InlineKeys(tuple(definitions), frozenset(index.name for index in indexes))
    return result


def _starts_with(key: Sequence[str], columns: Sequence[str]) -> bool:
    return bool(key) and [c.upper() for c in key[: len(columns)]] == [c.upper() for c in columns]


def _mysql_definition(index: CanonicalIndex, quote: Callable[[str], str]) -> str:
    if index.unique:
        return _unique_definition(index.name, index.columns, quote)
    descending = index.descending or [False] * len(index.columns)
    columns = ", ".join(
        f"{quote(column)} DESC" if down else quote(column)
        for column, down in zip(index.columns, descending, strict=True)
    )
    return f"KEY {quote(index.name)} ({columns})"


def _free_name(base: str, taken: set[str], max_length: int) -> str:
    name, suffix = truncate_identifier(base, max_length)[0], 2
    while name.upper() in taken:
        name = truncate_identifier(f"{base}_{suffix}", max_length)[0]
        suffix += 1
    return name


__all__: list[str] = [
    "NO_KEYS",
    "InlineKeys",
    "fk_target_is_unique",
    "fks_in_key_order",
    "mysql_inline_keys",
    "referenced_unique_indexes",
    "unique_constraints",
]
