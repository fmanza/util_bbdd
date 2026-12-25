"""Helpers internos de validación y preparación para bulk_crud."""

from __future__ import annotations

import logging

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pandas as pd

from sqlalchemy import Column, Engine, Table
from sqlalchemy.dialects.mssql import TIMESTAMP as MSSQL_TIMESTAMP

from util_bbdd._core.exceptions import InvalidArgumentError

from ..._core.validation import StrPath, validate_path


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


def align_dataframe_columns(df: pd.DataFrame, table: Table) -> None:
    """Renombra a su nombre reflejado las columnas del DataFrame que solo coinciden con la tabla sin distinguir mayúsculas.

    PD-01 (performance-audit de dump 2026-09-25): ``normalize_dataframe_columns`` fuerza un case por dialecto (mayúsculas
    en SQL Server) y la validación compara con los nombres reflejados distinguiendo mayúsculas; con columnas creadas en
    minúsculas o mixtas no coincidía ninguna. Solo se renombra si no hay coincidencia exacta y la coincidencia sin
    mayúsculas es única; en otro caso la columna queda como estaba.
    """
    table_columns: list[str] = [column.name for column in table.columns]
    exact: set[str] = set(table_columns)
    by_lower: dict[str, list[str]] = {}
    for name in table_columns:
        by_lower.setdefault(name.lower(), []).append(name)
    renames: dict[str, str] = {}
    for column in df.columns:
        if not isinstance(column, str) or column in exact:
            continue
        candidates = by_lower.get(column.lower(), [])
        if len(candidates) == 1:
            renames[column] = candidates[0]
    if renames:
        # Sin ``rename(inplace=True)``: pandas 3.1 lo da por obsoleto (PDEP-8); mismo efecto sobre ``df``
        df.columns = [renames.get(column, column) for column in df.columns]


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
    "UpdatePlan",
    "align_dataframe_columns",
    "build_update_plan",
    "detect_always_identity_columns",
    "generated_column_names",
    "get_insert_columns",
    "get_pk_columns",
    "is_generated_column",
    "is_identity_pk",
    "normalize_dataframe_columns",
    "normalize_identifier",
    "resolve_sql_output_path",
    "validate_engine",
]
