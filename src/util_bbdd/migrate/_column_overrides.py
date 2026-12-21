"""Tipo destino elegido por columna: ``MigrationPlanner(column_overrides=...)`` (9.1.0, L3.6, TY-13 B5).

Las claves son ``"TABLA.COLUMNA"`` o ``"ESQUEMA.TABLA.COLUMNA"`` con los nombres del origen. :func:`parse_column_overrides`
comprueba la forma al crear el planner. :func:`resolve_column_overrides` comprueba cada clave contra las tablas extraídas
al planificar, con el mismo catálogo que ``type_overrides`` (:mod:`._compat.type_choices`).
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from util_bbdd._core.exceptions import InvalidArgumentError, InvalidArgumentTypeError

from ._compat.type_choices import (
    TypeChoice,
    choice_for,
    column_key,
    normalize_type,
    raise_unavailable,
)
from .ir.models import CanonicalColumn, CanonicalTable


@dataclass(frozen=True, slots=True)
class ColumnOverride:
    """Una entrada de ``column_overrides`` ya comprobada en su forma.

    Attributes:
        key: Clave tal como llegó (para los mensajes y para guardarla en el plan).
        schema: Esquema de la clave, o ``None`` con ``"TABLA.COLUMNA"``.
        table: Tabla origen.
        column: Columna origen.
        target_type: Tipo destino elegido.
    """

    key: str
    schema: str | None
    table: str
    column: str
    target_type: str


@dataclass(frozen=True, slots=True)
class ResolvedColumnOverride:
    """Una entrada de ``column_overrides`` asociada a su columna y a la elección del catálogo."""

    override: ColumnOverride
    choice: TypeChoice


def parse_column_overrides(overrides: Mapping[str, str] | None) -> tuple[ColumnOverride, ...]:
    """Comprueba la forma de ``column_overrides`` (claves de 2 o 3 partes, textos) sin mirar el esquema.

    Raises:
        InvalidArgumentTypeError: Una clave o un tipo que no es texto (``MIGRATE_COLUMN_OVERRIDE_NOT_TEXT``).
        InvalidArgumentError: Una clave que no es ``TABLA.COLUMNA`` ni ``ESQUEMA.TABLA.COLUMNA``
            (``MIGRATE_COLUMN_OVERRIDE_KEY_INVALID``).
    """
    if not overrides:
        return ()
    result: list[ColumnOverride] = []
    for key, target in overrides.items():
        if not isinstance(key, str) or not isinstance(target, str):
            raise InvalidArgumentTypeError(
                f"column_overrides: se esperan textos, no {key!r}: {target!r}",
                code="MIGRATE_COLUMN_OVERRIDE_NOT_TEXT",
                params={"key": repr(key), "target_type": repr(target)},
            )
        parts = [part.strip() for part in key.split(".")]
        if len(parts) not in (2, 3) or not all(parts) or not target.strip():
            raise InvalidArgumentError(
                f"column_overrides: la clave {key!r} debe ser 'TABLA.COLUMNA' o 'ESQUEMA.TABLA.COLUMNA', con un tipo "
                "destino",
                code="MIGRATE_COLUMN_OVERRIDE_KEY_INVALID",
                params={"key": key, "target_type": target},
            )
        schema = parts[0] if len(parts) == 3 else None
        result.append(ColumnOverride(key=key, schema=schema, table=parts[-2], column=parts[-1], target_type=target))
    return tuple(result)


def resolve_column_overrides(
    overrides: Sequence[ColumnOverride],
    raw_tables: Sequence[CanonicalTable],
    *,
    schema: str,
    source_engine: str,
    target_engine: str,
    available: Mapping[str, TypeChoice],
    target_version: str | None = None,
    oracle_max_string_size: int | None = None,
) -> dict[tuple[int, int], ResolvedColumnOverride]:
    """Asocia cada entrada a su columna (``(índice de tabla, índice de columna)`` en ``raw_tables``) y la valida.

    Los nombres se comparan primero tal cual y, si no hay coincidencia exacta, sin distinguir mayúsculas.

    Args:
        overrides: Entradas de :func:`parse_column_overrides`.
        raw_tables: Tablas extraídas del origen (todas, también las que ``table_filter`` deja fuera).
        schema: Esquema que se planifica (el de las claves de 3 partes debe coincidir).
        source_engine: Motor origen.
        target_engine: Motor destino.
        available: Elecciones del par para el motor destino y su versión, por tipo origen (``type_choices``).
        target_version: Versión del motor destino, para el mensaje de una alternativa que no tiene.
        oracle_max_string_size: ``MAX_STRING_SIZE`` de Oracle del planificador, para las claves por desbordamiento
            (``NVARCHAR(>2000)``, 9.2.0).

    Raises:
        InvalidArgumentError: Con ``MIGRATE_COLUMN_OVERRIDE_UNKNOWN_COLUMN`` (la columna no existe, o la clave es
            ambigua), ``MIGRATE_COLUMN_OVERRIDE_FK_COLUMN`` (la columna es FK hacia otra tabla del esquema: su tipo lo
            da la referenciada), ``MIGRATE_COLUMN_OVERRIDE_NO_CHOICES`` (su tipo origen no tiene alternativas),
            ``MIGRATE_COLUMN_OVERRIDE_INVALID`` (el tipo no es una alternativa, o fija una longitud que no es la de la
            columna) o ``MIGRATE_COLUMN_OVERRIDE_UNAVAILABLE``
            (el motor destino o su versión no tiene la alternativa).
    """
    table_names = {table.name.casefold() for table in raw_tables}
    resolved: dict[tuple[int, int], ResolvedColumnOverride] = {}
    for override in overrides:
        position = _locate(override, raw_tables, schema)
        table = raw_tables[position[0]]
        column = table.columns[position[1]]
        if _is_internal_fk(table, column, table_names):
            raise InvalidArgumentError(
                f"column_overrides: {override.key!r} es una FK hacia otra tabla del esquema y toma el tipo de la "
                "columna referenciada; elige el tipo en esa columna",
                code="MIGRATE_COLUMN_OVERRIDE_FK_COLUMN",
                params={"key": override.key, "table": table.name, "column": column.name},
            )
        full = choice_for(
            source_engine,
            target_engine,
            column.source_type,
            specific=column_key(
                column.source_type,
                char_length=column.char_length,
                display_width=column.display_width,
                precision=column.precision,
            ),
            char_length=column.char_length,
            oracle_max_string_size=oracle_max_string_size,
        )
        if full is None:
            raise InvalidArgumentError(
                f"column_overrides: {override.key!r} es {column.source_type}, sin alternativas de {source_engine} a "
                f"{target_engine}",
                code="MIGRATE_COLUMN_OVERRIDE_NO_CHOICES",
                params={"key": override.key, "source_type": column.source_type},
            )
        if not full.accepts(override.target_type):
            raise InvalidArgumentError(
                f"column_overrides: {override.target_type!r} no es un tipo destino válido para {override.key!r} "
                f"({full.source_type}). Válidos: {', '.join((full.default, *full.alternatives))}",
                code="MIGRATE_COLUMN_OVERRIDE_INVALID",
                params={
                    "key": override.key,
                    "source_type": full.source_type,
                    "target_type": override.target_type,
                    "valid": [full.default, *full.alternatives],
                },
            )
        length = full.requested_length(override.target_type)
        if length is not None and length != column.char_length:
            raise InvalidArgumentError(
                f"column_overrides: {override.target_type!r} no tiene la longitud de {override.key!r} "
                f"({column.char_length}); escribe {', '.join(full.alternatives)} o esa longitud",
                code="MIGRATE_COLUMN_OVERRIDE_INVALID",
                params={
                    "key": override.key,
                    "source_type": full.source_type,
                    "target_type": override.target_type,
                    "valid": [full.default, *full.alternatives],
                },
            )
        choice = available.get(full.source_type)
        is_default = normalize_type(override.target_type) == normalize_type(full.default)
        if not is_default and (choice is None or not choice.accepts(override.target_type)):
            raise_unavailable(
                full,
                override.target_type,
                target_engine,
                target_version,
                option=f"column_overrides[{override.key!r}]",
                code="MIGRATE_COLUMN_OVERRIDE_UNAVAILABLE",
            )
        resolved[position] = ResolvedColumnOverride(override=override, choice=choice or full)
    return resolved


def internal_fk_columns(table: CanonicalTable, table_names: set[str]) -> set[str]:
    """Columnas (en minúsculas) de ``table`` que son FK hacia otra tabla de ``table_names`` (que alinea su tipo)."""
    return {
        own.casefold()
        for fk in table.foreign_keys
        if not fk.is_external and fk.ref_table.casefold() in table_names
        for own in fk.columns
    }


def _is_internal_fk(table: CanonicalTable, column: CanonicalColumn, table_names: set[str]) -> bool:
    return column.name.casefold() in internal_fk_columns(table, table_names)


def _locate(override: ColumnOverride, raw_tables: Sequence[CanonicalTable], schema: str) -> tuple[int, int]:
    """Posición de la columna de ``override``; exacta antes que sin mayúsculas."""
    if override.schema is None or override.schema.casefold() == schema.casefold():
        for exact in (True, False):
            matches = [
                (t, c)
                for t, table in enumerate(raw_tables)
                if _same(table.name, override.table, exact=exact)
                for c, column in enumerate(table.columns)
                if _same(column.name, override.column, exact=exact)
            ]
            if len(matches) == 1:
                return matches[0]
            if len(matches) > 1:
                raise InvalidArgumentError(
                    f"column_overrides: {override.key!r} es ambigua ({len(matches)} columnas que solo difieren en "
                    "mayúsculas); escríbela con las mayúsculas exactas",
                    code="MIGRATE_COLUMN_OVERRIDE_UNKNOWN_COLUMN",
                    params={"key": override.key, "schema": schema},
                )
    raise InvalidArgumentError(
        f"column_overrides: la columna {override.key!r} no existe en el esquema {schema!r}",
        code="MIGRATE_COLUMN_OVERRIDE_UNKNOWN_COLUMN",
        params={"key": override.key, "schema": schema},
    )


def _same(name: str, wanted: str, *, exact: bool) -> bool:
    return name == wanted if exact else name.casefold() == wanted.casefold()


__all__: list[str] = [
    "ColumnOverride",
    "ResolvedColumnOverride",
    "internal_fk_columns",
    "parse_column_overrides",
    "resolve_column_overrides",
]
