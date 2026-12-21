"""Proyección en el origen, políticas de valores y avisos de tipos del volcado (L3.1 y L3.2 de la ola 15).

Tres piezas, todas por columna y decididas una vez por tabla:

- :func:`projection`: expresión SQL con la que se lee una columna cuyo valor el driver no entrega en un formato que el
  destino acepte (``money`` de PostgreSQL, ``BIT(n)`` de MariaDB/MySQL, ``INTERVAL YEAR TO MONTH`` de Oracle,
  ``sql_variant`` de SQL Server) o cuya zona horaria se perdería (``TIMESTAMP WITH TIME ZONE`` de Oracle).
- :class:`ChunkPolicy`: transformación de cada lote leído según ``timezone_policy``, ``empty_string_policy``,
  ``nan_policy`` y ``zero_date_policy`` de :class:`~util_bbdd.dump.DumpConfig`, y la cadena de bits (``'0101…'``) de
  PostgreSQL y MariaDB/MySQL adaptada a un destino booleano o numérico (D-5, 9.3.0).
- :func:`type_warnings`: avisos de :meth:`DumpOrchestrator.plan` por pareja de columnas (``TYPE_NARROWING``,
  ``TYPE_LOB_TO_VARCHAR``, ``TYPE_TZ_LOSS``, ``TYPE_UNSUPPORTED_SOURCE``, ``ORACLE_EMPTY_STRING``).

Los valores por defecto de ``DumpConfig`` dejan el volcado como antes: solo se proyectan los tipos que antes fallaban.
"""

from __future__ import annotations

import datetime as dt
import math
import re

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

import pandas as pd

from sqlalchemy.sql import sqltypes

from .._core.exceptions import DumpError

_UTC = dt.UTC
#: Motores cuyo ``BIT`` es una cadena de bits que el volcado lee como texto ``'0101…'`` (PostgreSQL ``BIT`` y
#: ``BIT VARYING``; MariaDB/MySQL ``BIT``, por :func:`projection`). El ``BIT`` de SQL Server es booleano.
_BIT_STRING_SOURCES = frozenset({"postgresql", "mysql", "mariadb"})
_BIT_STRING = re.compile(r"[01]+")
_ORACLE_TS_TEXT = "'YYYY-MM-DD\"T\"HH24:MI:SS.FF6TZH:TZM'"


def _type_name(column: Mapping[str, Any]) -> str:
    return type(column.get("type")).__name__.upper()


def _has_timezone(column: Mapping[str, Any]) -> bool:
    column_type = column.get("type")
    return bool(getattr(column_type, "timezone", False)) or _type_name(column) == "DATETIMEOFFSET"


def projection(
    dialect: str, quoted: str, column: Mapping[str, Any], raw_type: str | None, timezone_policy: str
) -> str | None:
    """Expresión SQL para leer la columna ``quoted`` del origen, o ``None`` si se lee tal cual.

    ``raw_type`` es el tipo del catálogo cuando SQLAlchemy no lo reconoce (``NullType``), p. ej.
    ``INTERVAL YEAR(2) TO MONTH`` en Oracle.
    """
    name = _type_name(column)
    raw = (raw_type or "").upper()
    if dialect == "postgresql" and name == "MONEY":
        return f"{quoted}::numeric"
    if dialect in ("mysql", "mariadb") and name == "BIT":
        # La cadena de bits como texto, también BIT(1) (D-5, 9.3.0: antes llegaba como bytes b'\x01', que ningún
        # destino distinto de BIT aceptaba). El paso de bits de ChunkPolicy la adapta a un destino booleano o numérico.
        length = getattr(column.get("type"), "length", None) or 1
        return f"LPAD(BIN({quoted}), {int(length)}, '0')"
    if dialect == "oracle" and raw.startswith("INTERVAL YEAR"):
        return (
            f"CASE WHEN {quoted} IS NULL THEN NULL ELSE EXTRACT(YEAR FROM {quoted}) || ' years ' || "
            f"EXTRACT(MONTH FROM {quoted}) || ' months' END"
        )
    if dialect == "oracle" and getattr(column.get("type"), "timezone", False):
        if timezone_policy == "utc":
            return f"SYS_EXTRACT_UTC({quoted})"
        if timezone_policy == "offset_text":
            return f"TO_CHAR({quoted}, {_ORACLE_TS_TEXT})"
    if dialect == "oracle" and raw.startswith("XMLTYPE"):
        return f"XMLSERIALIZE(CONTENT {quoted} AS CLOB)"  # TY-10: el XML como texto, también en modo thick
    if dialect == "mssql" and name == "SQL_VARIANT":
        return f"CAST({quoted} AS NVARCHAR(4000))"
    return None


def is_unsupported(dialect: str, column: Mapping[str, Any], raw_type: str | None) -> bool:
    """La columna es de un tipo que SQLAlchemy no reconoce y que :func:`projection` no sabe leer."""
    if not isinstance(column.get("type"), sqltypes.NullType):
        return False
    return projection(dialect, "c", column, raw_type, "naive") is None


def as_text(dialect: str, quoted: str) -> str:
    """Expresión que lee la columna como texto (``unsupported_columns="as_text"``)."""
    if dialect == "oracle":
        return f"TO_CHAR({quoted})"
    if dialect == "mssql":
        return f"CAST({quoted} AS NVARCHAR(MAX))"
    if dialect in ("mysql", "mariadb"):
        return f"CAST({quoted} AS CHAR)"
    return f"CAST({quoted} AS TEXT)"


@dataclass
class ChunkPolicy:
    """Transformaciones por columna de cada lote leído (L3.2). Vacía = el lote no cambia."""

    table: str
    #: ``{columna: función sobre la lista de valores}`` (nombres del origen, como en el lote).
    transforms: dict[str, Callable[[list[Any]], list[Any]]] = field(default_factory=dict)

    def apply(self, chunk: pd.DataFrame) -> pd.DataFrame:
        if not self.transforms:
            return chunk
        chunk = chunk.copy()
        for name, transform in self.transforms.items():
            if name in chunk.columns:
                chunk[name] = pd.Series(transform(list(chunk[name])), index=chunk.index, dtype=object)
        return chunk


def build_chunk_policy(
    table: str,
    source_dialect: str,
    target_dialect: str,
    pairs: Sequence[tuple[Mapping[str, Any], Mapping[str, Any]]],
    *,
    timezone_policy: str,
    empty_string_policy: str,
    nan_policy: str,
    zero_date_policy: str,
    bfile_mode: str = "path",
) -> ChunkPolicy:
    """Política de ``table`` a partir de las parejas ``(columna origen, columna destino)`` de la metadata."""
    policy = ChunkPolicy(table)
    for src, dst in pairs:
        name = src["name"]
        steps: list[Callable[[list[Any]], list[Any]]] = []
        if source_dialect in _BIT_STRING_SOURCES and _type_name(src) == "BIT" and (bits := _bits_step(dst)):
            steps.append(bits)
        if timezone_policy != "naive" and _has_timezone(src):
            steps.append(_timezone_step(timezone_policy, source_dialect, src, dst))
        if (
            target_dialect == "oracle"
            and empty_string_policy != "null"
            and isinstance(dst.get("type"), sqltypes.String)
        ):
            steps.append(_empty_string_step(empty_string_policy, table, name))
        if nan_policy == "error" and isinstance(src.get("type"), (sqltypes.Float, sqltypes.Numeric)):
            steps.append(_nan_error_step(table, name))
        if (
            source_dialect in ("mysql", "mariadb")
            and zero_date_policy == "null"
            and isinstance(src.get("type"), (sqltypes.Date, sqltypes.DateTime))
        ):
            steps.append(_zero_date_step)
        if source_dialect == "oracle" and _type_name(src) == "BFILE" and bfile_mode != "skip":
            steps.append(_bfile_step(bfile_mode, table, name))
        if steps:
            policy.transforms[name] = _chain(steps)
    return policy


def _chain(steps: list[Callable[[list[Any]], list[Any]]]) -> Callable[[list[Any]], list[Any]]:
    def run(values: list[Any]) -> list[Any]:
        for step in steps:
            values = step(values)
        return values

    return run


def _timezone_step(
    policy: str, source_dialect: str, src: Mapping[str, Any], dst: Mapping[str, Any]
) -> Callable[[list[Any]], list[Any]]:
    oracle_tz = source_dialect == "oracle" and bool(getattr(src.get("type"), "timezone", False))
    target_keeps_zone = _has_timezone(dst)

    def utc(values: list[Any]) -> list[Any]:
        out: list[Any] = []
        for value in values:
            if isinstance(value, dt.datetime):
                if oracle_tz and value.tzinfo is None:  # SYS_EXTRACT_UTC: hora UTC sin zona
                    value = value.replace(tzinfo=_UTC)
                elif value.tzinfo is not None:
                    value = value.astimezone(_UTC)
                if value.tzinfo is not None and not target_keeps_zone:
                    value = value.replace(tzinfo=None)  # destino sin zona: la hora UTC
            out.append(value)
        return out

    def offset_text(values: list[Any]) -> list[Any]:
        return [v.isoformat() if isinstance(v, dt.datetime) and v.tzinfo is not None else v for v in values]

    return utc if policy == "utc" else offset_text


def _empty_string_step(policy: str, table: str, column: str) -> Callable[[list[Any]], list[Any]]:
    def space(values: list[Any]) -> list[Any]:
        return [" " if v == "" else v for v in values]

    def error(values: list[Any]) -> list[Any]:
        if any(v == "" for v in values):
            raise DumpError(
                f"{table}.{column}: cadena vacía hacia Oracle (la guardaría como NULL; empty_string_policy='error')",
                code="DUMP_EMPTY_STRING_TO_ORACLE",
                params={"table": table, "column": column},
            )
        return values

    return space if policy == "space" else error


def _nan_error_step(table: str, column: str) -> Callable[[list[Any]], list[Any]]:
    def check(values: list[Any]) -> list[Any]:
        if any(isinstance(v, float) and math.isnan(v) for v in values):
            raise DumpError(
                f"{table}.{column}: valor NaN (se escribiría como NULL; nan_policy='error')",
                code="DUMP_NAN_VALUE",
                params={"table": table, "column": column},
            )
        return values

    return check


def is_bfile(dialect: str, column: Mapping[str, Any]) -> bool:
    """Columna ``BFILE`` de Oracle (``bfile_mode``, TY-07)."""
    return dialect == "oracle" and _type_name(column) == "BFILE"


def _bfile_step(mode: str, table: str, column: str) -> Callable[[list[Any]], list[Any]]:
    """``BFILE`` (``oracledb.LOB``) → ``DIRECTORIO/fichero`` (``path``) o los bytes del fichero (``content``)."""

    def path(values: list[Any]) -> list[Any]:
        out: list[Any] = []
        for value in values:
            if value is not None and hasattr(value, "getfilename"):
                directory, file_name = value.getfilename()
                value = f"{directory}/{file_name}"
            out.append(value)
        return out

    def content(values: list[Any]) -> list[Any]:
        out: list[Any] = []
        for value in values:
            if value is not None and hasattr(value, "read"):
                try:
                    value = value.read()
                except Exception as exc:  # oracledb: el fichero o el directorio no existen o no se pueden leer
                    raise DumpError(
                        f"{table}.{column}: no se puede leer el BFILE ({exc}); bfile_mode='path' copia la ruta",
                        code="DUMP_BFILE_READ_FAILED",
                        params={"table": table, "column": column},
                    ) from exc
            out.append(value)
        return out

    return path if mode == "path" else content


def _bits_step(dst: Mapping[str, Any]) -> Callable[[list[Any]], list[Any]] | None:
    """Cadena de bits del origen adaptada a la columna destino (D-5, 9.3.0), o ``None`` si va tal cual.

    - Booleano (``BIT`` de SQL Server, ``BOOLEAN``): ``'0'``/``'1'`` → ``False``/``True``.
    - Entero o numérico (``NUMBER(1,0)`` de Oracle, ``TINYINT``…): la cadena de bits → su entero.
    - Texto, ``BIT(n)`` de PostgreSQL o de MariaDB/MySQL (``BulkCrud`` lo convierte): tal cual.

    Un valor que no se puede convertir sin perder bits (``'0101'`` hacia un booleano) se deja como está: el driver lo
    rechaza y el informe del volcado lo muestra, en lugar de perder bits sin avisar.
    """
    target = dst.get("type")
    if isinstance(target, sqltypes.Boolean):
        return _bits_to_bool
    if isinstance(target, (sqltypes.Integer, sqltypes.Numeric)):
        return _bits_to_int
    return None


def _bits_to_bool(values: list[Any]) -> list[Any]:
    return [(v == "1") if v in ("0", "1") else v for v in values]


def _bits_to_int(values: list[Any]) -> list[Any]:
    return [int(v, 2) if isinstance(v, str) and _BIT_STRING.fullmatch(v) else v for v in values]


def _zero_date_step(values: list[Any]) -> list[Any]:
    return [None if isinstance(v, str) and v.startswith("0000-00-00") else v for v in values]


def type_warnings(
    src: Mapping[str, Any],
    dst: Mapping[str, Any],
    target_dialect: str,
    *,
    empty_string_policy: str,
    source_dialect: str = "",
    timezone_policy: str = "naive",
) -> list[tuple[str, str]]:
    """``[(código, mensaje)]`` de la pareja de columnas (L3.1). No consulta datos.

    ``TYPE_TZ_LOSS`` también sale con una fecha con zona de Oracle hacia una columna con zona si ``timezone_policy`` es
    ``"naive"``: Oracle la entrega sin zona (hotfix 9.2.1, desde que ``migrate`` crea ``TIMESTAMPTZ``/``DATETIMEOFFSET``
    para ``TIMESTAMP WITH TIME ZONE``).
    """
    found: list[tuple[str, str]] = []
    st, tt = src.get("type"), dst.get("type")
    name = src["name"]
    src_len, dst_len = getattr(st, "length", None), getattr(tt, "length", None)
    if isinstance(st, sqltypes.String) and isinstance(tt, sqltypes.String) and src_len and dst_len:
        if src_len > dst_len:
            found.append(("TYPE_NARROWING", f"{name}: texto de {src_len} a {dst_len} caracteres"))
    if isinstance(st, sqltypes.Numeric) and isinstance(tt, sqltypes.Numeric):
        sp, tp = getattr(st, "precision", None), getattr(tt, "precision", None)
        ss, ts = getattr(st, "scale", None) or 0, getattr(tt, "scale", None) or 0
        if sp and tp and not isinstance(st, sqltypes.Float) and (sp - ss > tp - ts or ss > ts):
            found.append(("TYPE_NARROWING", f"{name}: NUMERIC({sp},{ss}) a NUMERIC({tp},{ts})"))
    if isinstance(st, (sqltypes.Text, sqltypes.LargeBinary)) and dst_len and not isinstance(tt, sqltypes.Text):
        found.append(("TYPE_LOB_TO_VARCHAR", f"{name}: LOB a una columna de {dst_len}"))
    if _has_timezone(src) and isinstance(tt, sqltypes.DateTime) and not _has_timezone(dst):
        found.append(("TYPE_TZ_LOSS", f"{name}: fecha con zona a una columna sin zona"))
    elif source_dialect == "oracle" and timezone_policy == "naive" and _has_timezone(src) and _has_timezone(dst):
        found.append(
            (
                "TYPE_TZ_LOSS",
                f"{name}: Oracle entrega la fecha con zona sin ella (timezone_policy='naive'); el destino la guarda en la "
                "zona de su sesión. timezone_policy='utc' conserva el instante",
            )
        )
    if (
        target_dialect == "oracle"
        and empty_string_policy == "null"
        and isinstance(st, sqltypes.String)
        and not dst.get("nullable", True)
    ):
        found.append(("ORACLE_EMPTY_STRING", f"{name}: Oracle guarda '' como NULL y la columna es NOT NULL"))
    return found


__all__: list[str] = [
    "ChunkPolicy",
    "as_text",
    "build_chunk_policy",
    "is_bfile",
    "is_unsupported",
    "projection",
    "type_warnings",
]
