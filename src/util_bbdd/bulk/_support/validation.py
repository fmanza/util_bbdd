"""Helpers internos de validación y preparación para bulk_crud."""

from __future__ import annotations

import logging

from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pandas as pd

from sqlalchemy import Column, Engine, Table
from sqlalchemy.dialects.mssql import TIMESTAMP as MSSQL_TIMESTAMP

from util_bbdd._core.exceptions import InvalidArgumentError

from ..._core.validation import StrPath, validate_path
from .dialect import MYSQL_FAMILY


@dataclass(frozen=True)
class UpdatePlan:
    """Estructura con las columnas válidas para un UPDATE en lote."""

    pk_cols: list[str]
    update_cols: list[str]
    pk_param_map: dict[str, str]


def validate_engine(engine: Engine | None) -> Engine:
    """Valida que exista un engine SQLAlchemy inicializado."""
    if engine is None:
        raise InvalidArgumentError("❌ 'engine' no puede ser None", code="BULK_ENGINE_REQUIRED", params={})
    return engine


def resolve_sql_output_path(
    path_sql: StrPath | None,
    *,
    table_name: str,
    operation: str,
    generate_name: Callable[[str, str], Path],
) -> Path:
    """Valida el directorio de salida y le añade el nombre SQL generado."""
    if path_sql is None:
        raise InvalidArgumentError(
            "❌ path_sql es obligatorio cuando generar_sql=True", code="BULK_PATH_SQL_REQUIRED", params={}
        )
    # v1.1.0: acepta str además de Path; otro tipo sigue siendo ValueError.
    return validate_path(path_sql, "path_sql") / generate_name(table_name, operation)


def normalize_identifier(name: str, dialect_name: str) -> str:
    """Normaliza el casing de un identificador según el dialecto."""
    if dialect_name in ("oracle", "postgresql", "sqlite"):
        return name.lower()
    if dialect_name in ("mysql", "mariadb", "mssql", "hsqldb"):
        return name.upper()
    return name


def normalize_dataframe_columns(df: pd.DataFrame, dialect_name: str, logger: logging.Logger) -> None:
    """Normaliza el casing de columnas de entrada según el dialecto."""
    if dialect_name in ("oracle", "postgresql", "sqlite"):
        df.columns = df.columns.str.lower()
    elif dialect_name in ("mysql", "mariadb", "mssql", "hsqldb"):
        df.columns = df.columns.str.upper()
    else:
        logger.warning(f"⚠️ Dialecto no reconocido: {dialect_name}")


class ColumnMatcher:
    """A qué columna de la tabla va cada una del DataFrame: la misma regla para la carga, ``preview`` y los hilos.

    Primero, la que se llama igual; después, la del nombre con el case del motor; si no, la única que coincide sin
    distinguir mayúsculas. Antes, con ``Foo`` y ``foo`` en la tabla, los valores de ``Foo`` iban a ``foo`` (BK-11, 10.6.0).
    """

    def __init__(self, table_columns: Iterable[str], dialect_name: str) -> None:
        self._dialect = dialect_name
        self._names: set[str] = set(table_columns)
        self._by_lower: dict[str, list[str]] = {}
        for name in sorted(self._names):
            self._by_lower.setdefault(name.lower(), []).append(name)

    def match(self, name: object) -> str | None:
        """Columna de la tabla para ``name``; ``None`` si no hay ninguna o no se sabe cuál."""
        if not isinstance(name, str):
            return None
        if name in self._names:
            return name
        normalized = name if self._dialect in MYSQL_FAMILY else normalize_identifier(name, self._dialect)
        if normalized in self._names:
            return normalized
        candidates = self._by_lower.get(name.lower(), [])
        return candidates[0] if len(candidates) == 1 else None

    def ambiguous(self, name: object) -> list[str]:
        """Columnas que solo difieren de ``name`` en mayúsculas si no se sabe a cuál va; vacío si no hay duda."""
        candidates = self._by_lower.get(name.lower(), []) if isinstance(name, str) else []
        return candidates if len(candidates) > 1 and self.match(name) is None else []


def sendable_columns(table: Table, operation: str, *, exclude_autoincrement_pk: bool = False) -> set[str]:
    """Columnas de la tabla que puede enviar la operación: la PK en el DELETE; en el INSERT, sin las que calcula el motor."""
    if operation == "delete":
        return {column.name for column in table.primary_key.columns}
    names = {column.name for column in table.columns}
    if operation == "insert":
        names -= set(generated_column_names(table))
        if exclude_autoincrement_pk:
            names -= {column.name for column in table.primary_key.columns if is_identity_pk(column)}
    return names


def reject_repeated_columns(columns: Sequence[object], table: Table, dialect_name: str, sent: set[str]) -> None:
    """Falla si varias columnas del DataFrame van a la misma de ``sent`` o no se sabe a cuál va una (BK-11, 10.6.0).

    Antes se guardaba solo la última, o el valor iba a una de las candidatas, sin avisar.

    Args:
        columns: Columnas del DataFrame, con sus nombres originales.
        table: Tabla destino reflejada.
        dialect_name: Motor del destino.
        sent: Columnas de la tabla que se envían en la operación.

    Raises:
        InvalidArgumentError: ``BULK_REPEATED_TARGET`` o ``BULK_AMBIGUOUS_COLUMN``, con las columnas de la tabla.
    """
    matcher = ColumnMatcher((column.name for column in table.columns), dialect_name)
    sources: dict[str, list[str]] = {}
    for column in columns:
        target = matcher.match(column)
        candidates = matcher.ambiguous(column)
        if not set(candidates).isdisjoint(sent):
            raise InvalidArgumentError(
                f"❌ No se sabe a qué columna de '{table.name}' va '{column}': {', '.join(candidates)} solo difieren en "
                "mayúsculas. Ponle el nombre exacto.",
                code="BULK_AMBIGUOUS_COLUMN",
                params={"table": table.name, "column": str(column), "candidates": candidates},
            )
        if target is not None and target in sent:
            sources.setdefault(target, []).append(str(column))
    repeated = {target: found for target, found in sources.items() if len(found) > 1}
    if repeated:
        detail = "; ".join(f"{', '.join(found)} → {target}" for target, found in repeated.items())
        raise InvalidArgumentError(
            f"❌ Varias columnas del DataFrame van a la misma columna de '{table.name}': {detail}. Deja solo una.",
            code="BULK_REPEATED_TARGET",
            params={"table": table.name, "columns": list(repeated)},
        )


def is_identity_pk(column: Column[Any]) -> bool:
    """``True`` si la columna PK tiene semántica autoincremental o identity (criterio común de INSERT y sync de PK)."""
    return column.autoincrement is True or getattr(column, "identity", None) is not None


def is_generated_column(column: Column[Any] | Mapping[str, Any]) -> bool:
    """``True`` si el motor calcula la columna y no admite un valor en el INSERT (TY-08, 9.1.0).

    Columnas calculadas (``GENERATED ALWAYS AS``, ``AS (…)`` de SQL Server, virtuales de Oracle) y el ``rowversion``
    (``timestamp``) de SQL Server. Acepta una ``Column`` reflejada o el diccionario de ``Inspector.get_columns``.
    """
    if isinstance(column, Mapping):
        computed: Any = column.get("computed")
        col_type: Any = column.get("type")
    else:
        computed = column.computed
        col_type = column.type
    return bool(computed) or isinstance(col_type, MSSQL_TIMESTAMP)


def generated_column_names(table: Table) -> list[str]:
    """Nombres de las columnas de ``table`` que calcula el motor (:func:`is_generated_column`), en su orden."""
    return [column.name for column in table.columns if is_generated_column(column)]


def get_insert_columns(df_columns: Sequence[str], table: Table, *, exclude_autoincrement_pk: bool = False) -> list[str]:
    """Obtiene columnas del DataFrame que existen en la tabla destino.

    Desde 9.1.0 (TY-08) excluye las columnas que calcula el motor (:func:`is_generated_column`): un INSERT con valor
    en ellas falla en todos los motores.
    """
    generated: set[str] = set(generated_column_names(table))
    table_columns: set[str] = {column.name for column in table.columns} - generated
    columns = [column for column in df_columns if column in table_columns]
    if exclude_autoincrement_pk:
        ai_pk_names: set[str] = {col.name for col in table.primary_key.columns if is_identity_pk(col)}
        columns = [col for col in columns if col not in ai_pk_names]
    if not columns:
        raise InvalidArgumentError(
            f"❌ No hay columnas válidas para INSERT en la tabla '{table.name}'. "
            "Verifica que el DataFrame tenga columnas que coincidan con la tabla.",
            code="BULK_NO_INSERT_COLUMNS",
            params={"table": table.name},
        )
    return columns


def detect_always_identity_columns(columns: Sequence[str], table: Table) -> list[str]:
    """Devuelve las columnas de `columns` que son GENERATED ALWAYS AS IDENTITY en la tabla."""
    col_set: set[str] = set(columns)
    return [
        col.name
        for col in table.columns
        if col.name in col_set and getattr(getattr(col, "identity", None), "always", False)
    ]


def get_pk_columns(table: Table, df_columns: Sequence[str]) -> list[str]:
    """Devuelve las columnas de la clave primaria; falla si el DataFrame no las trae todas."""
    pk_cols: list[str] = [column.name for column in table.primary_key.columns if column.name in df_columns]
    if not pk_cols:
        raise InvalidArgumentError(
            "❌ La tabla no tiene claves primarias presentes en el DataFrame.",
            code="BULK_NO_PRIMARY_KEY_COLUMNS",
            params={"table": ""},
        )
    _require_whole_pk(table, pk_cols, table.name)
    return pk_cols


def _require_whole_pk(table: Table, pk_cols: Sequence[str], table_name: str) -> None:
    """Con media clave, el UPDATE y el DELETE afectaban a todas las filas del grupo (BK-02, 10.1.0)."""
    missing: list[str] = [column.name for column in table.primary_key.columns if column.name not in pk_cols]
    if missing:
        raise InvalidArgumentError(
            f"❌ Faltan columnas de la clave primaria de '{table_name}' en el DataFrame: {', '.join(missing)}.",
            code="BULK_INCOMPLETE_PRIMARY_KEY",
            params={"table": table_name, "columns": missing},
        )


def build_update_plan(table: Table, df_columns: Sequence[str], table_name: str) -> UpdatePlan:
    """Valida y prepara las columnas necesarias para un UPDATE en lote."""
    table_columns: set[str] = {column.name for column in table.columns}
    pk_cols: list[str] = [column.name for column in table.primary_key.columns if column.name in df_columns]
    if not pk_cols:
        raise InvalidArgumentError(
            f"❌ La tabla '{table_name}' no tiene claves primarias presentes en el DataFrame.",
            code="BULK_NO_PRIMARY_KEY_COLUMNS",
            params={"table": table_name},
        )
    _require_whole_pk(table, pk_cols, table_name)

    update_cols: list[str] = [column for column in df_columns if column in table_columns and column not in pk_cols]
    if not update_cols:
        raise InvalidArgumentError(
            "❌ No hay columnas actualizables válidas.", code="BULK_NO_UPDATE_COLUMNS", params={}
        )

    return UpdatePlan(
        pk_cols=pk_cols,
        update_cols=update_cols,
        pk_param_map=_pk_param_aliases(pk_cols, table_columns),
    )


def _pk_param_aliases(pk_cols: Sequence[str], table_columns: set[str]) -> dict[str, str]:
    """Alias del parámetro de cada PK en el WHERE: ``pk_<col>``, con sufijo si coincide con una columna (P-25).

    El alias comparte registro con las columnas a actualizar; si una columna real se llamara igual, recibiría el
    valor de la PK. El sufijo es numérico para que el nombre siga empezando por letra (Oracle).
    """
    reserved: set[str] = set(table_columns)
    aliases: dict[str, str] = {}
    for column in pk_cols:
        alias: str = f"pk_{column}"
        suffix: int = 1
        while alias in reserved:
            alias = f"pk_{column}_{suffix}"
            suffix += 1
        reserved.add(alias)
        aliases[column] = alias
    return aliases


__all__: list[str] = [
    "ColumnMatcher",
    "UpdatePlan",
    "build_update_plan",
    "detect_always_identity_columns",
    "generated_column_names",
    "get_insert_columns",
    "get_pk_columns",
    "is_generated_column",
    "is_identity_pk",
    "normalize_dataframe_columns",
    "normalize_identifier",
    "reject_repeated_columns",
    "resolve_sql_output_path",
    "sendable_columns",
    "validate_engine",
]
