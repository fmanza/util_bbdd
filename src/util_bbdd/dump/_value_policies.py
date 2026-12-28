"""Proyección en el origen, políticas de valores y avisos de tipos del volcado (L3.1 y L3.2 de la ola 15).

Tres piezas, todas por columna y decididas una vez por tabla:

- :func:`projection`: expresión SQL con la que se lee una columna cuyo valor el driver no entrega en un formato que el
  destino acepte (``money`` de PostgreSQL, ``BIT(n)`` de MariaDB/MySQL, ``INTERVAL YEAR TO MONTH`` de Oracle,
  ``sql_variant`` de SQL Server), que Python alteraría al leerlo (``json``/``jsonb`` e ``interval`` de PostgreSQL,
  9.6.0) o cuya zona horaria se perdería (``TIMESTAMP WITH TIME ZONE`` de Oracle).
- :class:`ChunkPolicy`: transformación de cada lote leído según ``timezone_policy``, ``empty_string_policy``,
  ``nan_policy`` y ``zero_date_policy`` de :class:`~util_bbdd.dump.DumpConfig`, y la cadena de bits (``'0101…'``) de
  PostgreSQL y MariaDB/MySQL adaptada a un destino booleano o numérico (D-5, 9.3.0).
- :func:`type_warnings`: avisos de :meth:`DumpOrchestrator.plan` por pareja de columnas (``TYPE_NARROWING``,
  ``TYPE_LOB_TO_VARCHAR``, ``TYPE_TZ_LOSS``, ``TYPE_UNSUPPORTED_SOURCE``, ``ORACLE_EMPTY_STRING``).

Los valores por defecto de ``DumpConfig`` dejan el volcado como antes: solo se proyectan los tipos que antes fallaban.
"""

from __future__ import annotations

import datetime as dt
import logging
import math
import re

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any

import pandas as pd

from sqlalchemy.sql import sqltypes

from .._core.exceptions import DumpError
from ..bulk._support.key_values import base_type
from ..bulk.normalize import VALUE_ADAPTERS
from ._models import DumpWarningCode

_log = logging.getLogger("util_bbdd.dump")

_UTC = dt.UTC
_MYSQL_FAMILY = frozenset({"mysql", "mariadb"})
#: Destinos cuyos números no admiten infinitos, y orígenes que pueden tenerlos (D-19, 9.6.0).
_NO_INFINITY_TARGETS = _MYSQL_FAMILY | {"mssql"}
_INFINITY_SOURCES = frozenset({"postgresql", "oracle", "sqlite"})
_DAY = dt.timedelta(days=1)
#: Motores cuyo ``BIT`` es una cadena de bits que el volcado lee como texto ``'0101…'`` (PostgreSQL ``BIT`` y
#: ``BIT VARYING``; MariaDB/MySQL ``BIT``, por :func:`projection`). El ``BIT`` de SQL Server es booleano.
_BIT_STRING_SOURCES = frozenset({"postgresql", "mysql", "mariadb"})
_BIT_STRING = re.compile(r"[01]+")
_ORACLE_TS_TEXT = "'YYYY-MM-DD\"T\"HH24:MI:SS.FF6TZH:TZM'"


def _type(column: Mapping[str, Any]) -> Any:
    """Tipo de la columna; el de un ``DOMAIN`` de PostgreSQL es su tipo base (DP-10, 10.6.0).

    Sin esto, un ``DOMAIN`` sobre JSON, ``interval`` o ``money`` se leía sin su proyección y el valor cambiaba.
    """
    return base_type(column.get("type"))


def _type_name(column: Mapping[str, Any]) -> str:
    return type(_type(column)).__name__.upper()


def _has_timezone(column: Mapping[str, Any]) -> bool:
    column_type = _type(column)
    return bool(getattr(column_type, "timezone", False)) or _type_name(column) == "DATETIMEOFFSET"


def effective_timezone_policy(policy: str, source: Mapping[str, Any], target: Mapping[str, Any] | None) -> str:
    """``timezone_policy`` de una pareja de columnas: hacia texto, ``"naive"`` conserva el desplazamiento (D-17, 9.6.0)."""
    if policy == "naive" and _has_timezone(source) and target and isinstance(_type(target), sqltypes.String):
        return "offset_text"
    return policy


def _reads_interval_as_text(target: Mapping[str, Any] | None, target_dialect: str) -> bool:
    if target is None:
        return False
    if isinstance(_type(target), sqltypes.String):
        return True
    return target_dialect == "postgresql" and _type_name(target) == "INTERVAL"


def _interval_parts(quoted: str) -> str:
    """``interval`` como ``meses días microsegundos`` (D-16, 9.6.0): ``timedelta`` no tiene meses y '1 mon' era '30 days'.

    Por partes y no con ``::text``, que depende del ``IntervalStyle`` del servidor; lo recompone :func:`_interval_step`.
    Un intervalo infinito (PostgreSQL 17) va como lo escribe el servidor.
    """

    def part(name: str) -> str:
        return f"EXTRACT({name} FROM {quoted})"

    months = f"({part('YEAR')} * 12 + {part('MONTH')})::int"
    micros = f"({part('HOUR')} * 3600000000 + {part('MINUTE')} * 60000000 + {part('MICROSECONDS')})::bigint"
    return (
        f"CASE WHEN isfinite({quoted}) THEN concat_ws(' ', {months}, {part('DAY')}::int, {micros}) "
        f"ELSE {quoted}::text END"
    )


def _interval_step(values: list[Any]) -> list[Any]:
    """:func:`_interval_parts` → duración ISO 8601: sin meses, la de siempre; con meses, cada parte con su signo."""

    def convert(value: Any) -> Any:
        if not isinstance(value, str) or value.count(" ") != 2:
            return value
        months, days, micros = map(int, value.split())
        if not months:
            return VALUE_ADAPTERS["timedelta_to_text"](dt.timedelta(days=days, microseconds=micros))
        sign, rest = ("-" if micros < 0 else ""), abs(micros)
        seconds = f"{Decimal(rest % 60_000_000) / 1_000_000:f}"
        return f"P{months}M{days}DT{sign}{rest // 3_600_000_000}H{sign}{rest // 60_000_000 % 60}M{sign}{seconds}S"

    return [convert(v) for v in values]


def _sql_variant_text(quoted: str) -> str:
    """``sql_variant`` como texto sin perder precisión, según el tipo base de cada valor (D-6, 9.6.0).

    ``CAST(… AS NVARCHAR)`` dejaba un ``datetime`` sin segundos, un ``float`` con 6 dígitos y un ``money`` con 2 decimales.
    """
    styles = (
        (("float",), "FLOAT(53)", 3),
        (("real",), "REAL", 3),
        (("money", "smallmoney"), "MONEY", 2),
        (("datetime", "smalldatetime"), "DATETIME", 121),
        (("datetime2",), "DATETIME2(7)", 121),
        (("date",), "DATE", 23),
        (("time",), "TIME(7)", 121),
        (("datetimeoffset",), "DATETIMEOFFSET(7)", 121),
        (("binary", "varbinary"), "VARBINARY(8000)", 1),
    )
    cases = " ".join(
        f"WHEN '{base}' THEN CONVERT(NVARCHAR(MAX), CAST({quoted} AS {sql_type}), {style})"
        for bases, sql_type, style in styles
        for base in bases
    )
    base_type = f"CAST(SQL_VARIANT_PROPERTY({quoted}, 'BaseType') AS NVARCHAR(128))"
    return f"CASE {base_type} {cases} ELSE CONVERT(NVARCHAR(MAX), CAST({quoted} AS NVARCHAR(4000))) END"


def projection(
    dialect: str,
    quoted: str,
    column: Mapping[str, Any],
    raw_type: str | None,
    timezone_policy: str,
    *,
    target: Mapping[str, Any] | None = None,
    target_dialect: str = "",
) -> str | None:
    """Expresión SQL para leer la columna ``quoted`` del origen, o ``None`` si se lee tal cual.

    ``raw_type`` es el tipo del catálogo cuando SQLAlchemy no lo reconoce (``NullType``), p. ej.
    ``INTERVAL YEAR(2) TO MONTH`` en Oracle. ``target`` (9.6.0) es la columna destino: ``interval`` de PostgreSQL solo se
    lee como texto si el destino lo admite así.
    """
    name = _type_name(column)
    timezone_policy = effective_timezone_policy(timezone_policy, column, target)
    raw = (raw_type or "").upper()
    if dialect == "postgresql" and name == "MONEY":
        return f"{quoted}::numeric"
    if dialect == "postgresql" and name in ("JSON", "JSONB"):
        # D-15 (9.6.0): psycopg lo entrega ya convertido y los números pasaban por float (perdían dígitos).
        return f"{quoted}::text"
    if dialect == "postgresql" and name == "INTERVAL" and _reads_interval_as_text(target, target_dialect):
        return _interval_parts(quoted)
    if dialect in ("mysql", "mariadb") and name == "BIT":
        # La cadena de bits como texto, también BIT(1) (D-5, 9.3.0: antes llegaba como bytes b'\x01', que ningún
        # destino distinto de BIT aceptaba). El paso de bits de ChunkPolicy la adapta a un destino booleano o numérico.
        length = getattr(_type(column), "length", None) or 1
        return f"LPAD(BIN({quoted}), {int(length)}, '0')"
    if dialect == "oracle" and raw.startswith("INTERVAL YEAR"):
        return (
            f"CASE WHEN {quoted} IS NULL THEN NULL ELSE EXTRACT(YEAR FROM {quoted}) || ' years ' || "
            f"EXTRACT(MONTH FROM {quoted}) || ' months' END"
        )
    if dialect == "oracle" and getattr(_type(column), "timezone", False):
        if timezone_policy == "utc":
            return f"SYS_EXTRACT_UTC({quoted})"
        if timezone_policy == "offset_text":
            return f"TO_CHAR({quoted}, {_ORACLE_TS_TEXT})"
    if dialect == "oracle" and raw.startswith("XMLTYPE"):
        return f"XMLSERIALIZE(CONTENT {quoted} AS CLOB)"  # TY-10: el XML como texto, también en modo thick
    if dialect == "mssql" and name == "SQL_VARIANT":
        return _sql_variant_text(quoted)
    return None


def blocks_server_copy(expression: str | None, source: Mapping[str, Any], target: Mapping[str, Any]) -> bool:
    """La proyección de la columna impide copiarla dentro del servidor (9.6.0).

    Con el mismo tipo en los dos lados, la proyección solo evita que Python altere el valor: dentro del servidor ya es
    exacto. No así las fechas con zona, que se proyectan por ``timezone_policy``.
    """
    return expression is not None and (_type_name(source) != _type_name(target) or _has_timezone(source))


def only_for_python(source: Mapping[str, Any], target: Mapping[str, Any]) -> bool:
    """La transformación de la columna solo recompone lo que leyó la proyección: no impide copiar en el servidor."""
    return _type_name(source) == _type_name(target) == "INTERVAL"


def is_unsupported(dialect: str, column: Mapping[str, Any], raw_type: str | None) -> bool:
    """La columna es de un tipo que SQLAlchemy no reconoce y que :func:`projection` no sabe leer."""
    if not isinstance(_type(column), sqltypes.NullType):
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
    isolate: bool = False,
) -> ChunkPolicy:
    """Política de ``table`` a partir de las parejas ``(columna origen, columna destino)`` de la metadata.

    ``isolate`` (``on_error="isolate"``): una hora fuera de rango se deja como está para que se aparte solo su fila.
    """
    policy = ChunkPolicy(table)
    for src, dst in pairs:
        name = src["name"]
        steps: list[Callable[[list[Any]], list[Any]]] = []
        if source_dialect in _BIT_STRING_SOURCES and _type_name(src) == "BIT" and (bits := _bits_step(dst)):
            steps.append(bits)
        if source_dialect == "postgresql" and isinstance(_type(dst), sqltypes.String):
            if _type_name(src) in ("INET", "CIDR"):
                steps.append(_ip_step)
        if source_dialect == "postgresql" and _type_name(src) == "INTERVAL":
            if _reads_interval_as_text(dst, target_dialect):
                steps.append(_interval_step)
        if source_dialect in _MYSQL_FAMILY and target_dialect not in _MYSQL_FAMILY:
            if isinstance(_type(src), sqltypes.Time) and isinstance(_type(dst), sqltypes.Time):
                steps.append(_time_step(table, name, isolate))
            elif isinstance(_type(src), sqltypes.Time) and isinstance(_type(dst), sqltypes.String):
                steps.append(_time_text_step)
        zone = effective_timezone_policy(timezone_policy, src, dst)
        if zone != "naive" and _has_timezone(src):
            steps.append(_timezone_step(zone, source_dialect, src, dst))
        if target_dialect == "oracle" and empty_string_policy != "null" and isinstance(_type(dst), sqltypes.String):
            steps.append(_empty_string_step(empty_string_policy, table, name))
        if nan_policy == "error" and isinstance(_type(src), (sqltypes.Float, sqltypes.Numeric)):
            steps.append(_nan_error_step(table, name))
        if nan_policy != "keep" and _may_need_finite(source_dialect, target_dialect, src, dst):
            steps.append(_infinity_step(nan_policy, table, name))
        if (
            source_dialect in ("mysql", "mariadb")
            and zero_date_policy == "null"
            and isinstance(_type(src), (sqltypes.Date, sqltypes.DateTime))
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
    oracle_tz = source_dialect == "oracle" and bool(getattr(_type(src), "timezone", False))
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
        if any(isinstance(v, (float, Decimal)) and math.isnan(v) for v in values):
            raise DumpError(
                f"{table}.{column}: valor NaN (se escribiría como NULL; nan_policy='error')",
                code="DUMP_NAN_VALUE",
                params={"table": table, "column": column},
            )
        return values

    return check


def _may_need_finite(source_dialect: str, target_dialect: str, src: Mapping[str, Any], dst: Mapping[str, Any]) -> bool:
    numeric = (sqltypes.Float, sqltypes.Numeric)
    return (
        source_dialect in _INFINITY_SOURCES
        and target_dialect in _NO_INFINITY_TARGETS
        and isinstance(_type(src), numeric)
        and isinstance(_type(dst), numeric)
    )


def _infinity_step(policy: str, table: str, column: str) -> Callable[[list[Any]], list[Any]]:
    """Infinitos hacia un motor que no los admite: NULL con aviso, o error con ``nan_policy="error"`` (D-19, 9.6.0)."""

    def is_infinite(value: Any) -> bool:
        return isinstance(value, (float, Decimal)) and math.isinf(value)

    def run(values: list[Any]) -> list[Any]:
        try:
            if all(map(math.isfinite, filter(None, values))):  # el caso normal, sin recorrerlo en Python
                return values
        except TypeError, ValueError, OverflowError:
            pass  # valores que no son números (SQLite): se miran uno a uno
        found = sum(map(is_infinite, values))
        if not found:
            return values
        if policy == "error":
            raise DumpError(
                f"{table}.{column}: valor infinito, que el destino no admite (nan_policy='error')",
                code="DUMP_INFINITY_VALUE",
                params={"table": table, "column": column},
            )
        _log.warning(
            "%s.%s: %d valores infinitos se guardan como NULL (el destino no los admite; nan_policy='error' los rechaza)",
            table,
            column,
            found,
        )
        return [None if is_infinite(v) else v for v in values]

    return run


def _ip_step(values: list[Any]) -> list[Any]:
    """``inet``/``cidr`` como texto: psycopg los entrega como objetos ``ipaddress`` (D-19, 9.6.0)."""
    return [v if v is None or isinstance(v, str) else str(v) for v in values]


def _time_step(table: str, column: str, isolate: bool) -> Callable[[list[Any]], list[Any]]:
    """``TIME`` de MySQL/MariaDB (``timedelta``) como hora del día (D-18, 9.6.0).

    MySQL admite de −838 a 838 horas; el ``TIME`` de los demás motores, de 0 a 24. Fuera de ahí, error con la columna: ni
    recortar ni guardar NULL sería el mismo dato.
    """

    def run(values: list[Any]) -> list[Any]:
        out: list[Any] = []
        for value in values:
            if isinstance(value, dt.timedelta):
                if dt.timedelta(0) <= value < _DAY:
                    value = (dt.datetime.min + value).time()
                elif not isolate:
                    raise DumpError(
                        f"{table}.{column}: la hora {_hours(value)} no cabe en el tipo hora del destino (de 00:00:00 a "
                        "23:59:59). Cámbiala en el origen o usa una columna de texto en el destino.",
                        code="DUMP_TIME_OUT_OF_RANGE",
                        params={"table": table, "column": column},
                    )
            out.append(value)
        return out

    return run


def _hours(value: dt.timedelta) -> str:
    """``timedelta`` como la escribe MySQL: ``-01:30:00``, ``36:00:00``."""
    seconds = int(abs(value).total_seconds())
    return f"{'-' if value < dt.timedelta(0) else ''}{seconds // 3600:02d}:{seconds // 60 % 60:02d}:{seconds % 60:02d}"


def _time_text_step(values: list[Any]) -> list[Any]:
    """``TIME`` de MySQL/MariaDB hacia texto, como la escribe el servidor: ``01:30:00.5`` va con seis decimales (11.2.0)."""

    def convert(value: Any) -> Any:
        if not isinstance(value, dt.timedelta):
            return value
        micros = abs(value).microseconds
        return _hours(value) + (f".{micros:06d}" if micros else "")

    return [convert(v) for v in values]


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
    target = _type(dst)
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
) -> list[tuple[DumpWarningCode, str, dict[str, object]]]:
    """``[(código, clave del texto, datos)]`` de la pareja de columnas (L3.1). No consulta datos.

    La clave es la de ``DumpPlanWarning.from_catalog``.

    ``TYPE_TZ_LOSS`` también sale con una fecha con zona de Oracle hacia una columna con zona si ``timezone_policy`` es
    ``"naive"``: Oracle la entrega sin zona (hotfix 9.2.1, desde que ``migrate`` crea ``TIMESTAMPTZ``/``DATETIMEOFFSET``
    para ``TIMESTAMP WITH TIME ZONE``).
    """
    found: list[tuple[DumpWarningCode, str, dict[str, object]]] = []
    st, tt = _type(src), _type(dst)
    name = src["name"]
    src_len, dst_len = getattr(st, "length", None), getattr(tt, "length", None)
    if isinstance(st, sqltypes.String) and isinstance(tt, sqltypes.String) and src_len and dst_len:
        if src_len > dst_len:
            found.append(("TYPE_NARROWING", "narrowing_text", {"column": name, "source": src_len, "target": dst_len}))
    if isinstance(st, sqltypes.Numeric) and isinstance(tt, sqltypes.Numeric):
        sp, tp = getattr(st, "precision", None), getattr(tt, "precision", None)
        ss, ts = getattr(st, "scale", None) or 0, getattr(tt, "scale", None) or 0
        if sp and tp and not isinstance(st, sqltypes.Float) and (sp - ss > tp - ts or ss > ts):
            numeric = {"column": name, "source": f"NUMERIC({sp},{ss})", "target": f"NUMERIC({tp},{ts})"}
            found.append(("TYPE_NARROWING", "narrowing_numeric", numeric))
    if isinstance(st, (sqltypes.Text, sqltypes.LargeBinary)) and dst_len and not isinstance(tt, sqltypes.Text):
        found.append(("TYPE_LOB_TO_VARCHAR", "lob_to_varchar", {"column": name, "target": dst_len}))
    if _has_timezone(src) and isinstance(tt, sqltypes.DateTime) and not _has_timezone(dst):
        found.append(("TYPE_TZ_LOSS", "tz_loss", {"column": name}))
    elif source_dialect == "oracle" and timezone_policy == "naive" and _has_timezone(src) and _has_timezone(dst):
        found.append(("TYPE_TZ_LOSS", "tz_loss_oracle", {"column": name}))
    if (
        target_dialect == "oracle"
        and empty_string_policy == "null"
        and isinstance(st, sqltypes.String)
        and not dst.get("nullable", True)
    ):
        found.append(("ORACLE_EMPTY_STRING", "oracle_empty_string", {"column": name}))
    return found


__all__: list[str] = [
    "ChunkPolicy",
    "as_text",
    "blocks_server_copy",
    "build_chunk_policy",
    "is_bfile",
    "is_unsupported",
    "only_for_python",
    "projection",
    "type_warnings",
]
