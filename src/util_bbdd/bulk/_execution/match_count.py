"""Recuento de filas del destino por clave primaria con una consulta por bloque según el motor (U-13.1, 7.2.0).

Cuerpo de :func:`util_bbdd.bulk.preview.count_matches` (util_bbdd_web G73). Hasta 7.1.0 era un ``IN`` de 1000 claves
(PK simple) o un ``OR`` de ``AND`` de 200 (PK compuesta) en todos los motores; la vista previa de la web pasaba ahí del
83 al 97 % de su tiempo y, con PK compuesta, de 7 a 11 veces más por clave. Ahora:

- **PostgreSQL**: un parámetro array por columna (``= ANY(CAST(:k0 AS tipo[]))``; con PK compuesta, ``JOIN`` con
  ``unnest``), como el DELETE de P-10. Bloques de 20 000 claves.
- **SQL Server**: las claves en **un** parámetro JSON (``OPENJSON``), como el DELETE de B-02, si caben exactamente en el
  tipo de la PK y el nivel de compatibilidad es ≥ 130. Bloques de 20 000 claves.
- **PK compuesta en MySQL, MariaDB y SQLite**: constructor de filas ``(a, b) IN ((…), …)`` (de 5 a 10 veces más
  rápido que el ``OR`` de ``AND``).
- **PK simple en Oracle** (8.1.0, B2 del plan 2026-12-15 de util_bbdd_web): las claves en **una** colección
  ``SYS.ODCINUMBERLIST`` u ``ODCIVARCHAR2LIST`` (``IN (SELECT column_value FROM TABLE(:keys))``), si la columna es
  numérica entera o decimal o de texto no Unicode y los valores caben (texto de hasta 4000 bytes). Bloques de 20 000
  claves. 200 000 claves sobre 200 000 filas con 2 índices: 3,72 → 0,10 s en Oracle 23 y 4,60 → 0,28 s en Oracle 11
  (modo thick); ``NUMBER(38)`` llega exacto en los dos.
- El resto (PK simple en MySQL, MariaDB, SQLite y HSQLDB; compuesta en Oracle y HSQLDB…): como en 7.1.0. En Oracle 23
  el ``IN`` de filas es unas 46 veces **más lento** que el ``OR`` de ``AND`` (10 000 claves sobre 200 000 filas:
  17,8 s frente a 0,38 s), así que queda fuera.

Un bloque cuyos valores no admite la vía rápida (tipos mezclados, ``float`` en una PK entera, valores que no caben en
OPENJSON…) va por la vía de 7.1.0. La semántica no cambia: claves deduplicadas, filas **distintas** del destino; una
clave con algún nulo no cuenta (``IN (NULL)`` nunca casaba).
"""

from __future__ import annotations

import datetime
import decimal
import logging
import sqlite3
import uuid

from collections.abc import Callable, Sequence
from typing import Any, Final

from sqlalchemy import Column, ColumnElement, Connection, Engine, Table, and_, func, literal, or_, select, tuple_
from sqlalchemy.sql import operators
from sqlalchemy.types import CHAR, Float, Integer, Numeric, String, Unicode

from .._support.dialect import MYSQL_FAMILY
from .._support.key_values import is_not_a_number, is_text_key, matching_values, pg_key_type
from .._support.sql_helpers import case_repeated_params
from .._support.sql_quoting import text_with_params
from .delete_strategies import MSSQLOpenJsonDeleteStrategy, _openjson_payload, _sql_type

#: Claves por consulta en la vía de 7.1.0 (``IN`` con PK simple; ``OR`` de ``AND`` con PK compuesta).
LEGACY_PK_BATCH: Final = 1000
LEGACY_COMPOSITE_BATCH: Final = 200
#: Claves por consulta con un parámetro por columna (PostgreSQL) o un único parámetro JSON (SQL Server).
ARRAY_BATCH: Final = 20_000
#: Claves por consulta con una colección ``SYS.ODCI*LIST`` de Oracle (son ``VARRAY(32767)``).
ORACLE_COLLECTION_BATCH: Final = 20_000
#: Bytes máximos de un elemento de ``SYS.ODCIVARCHAR2LIST`` (``VARCHAR2(4000)``).
ORACLE_VARCHAR2_MAX_BYTES: Final = 4000
#: Bytes máximos de un ``CHAR`` de Oracle.
ORACLE_CHAR_MAX_BYTES: Final = 2000
#: Filas por ``(a, b) IN ((…), …)``.
ROW_IN_BATCH: Final = 1000
#: Dialectos con constructor de filas en ``IN`` para la PK compuesta.
ROW_IN_DIALECTS: Final = frozenset({"mysql", "mariadb", "sqlite"})

logger: logging.Logger = logging.getLogger(__name__)

Key = tuple[Any, ...]
Counter = Callable[[Connection, Table, list[Column[Any]], list[Key]], int | None]


def count_pk_matches(engine: Engine, table: Table, keys: Sequence[Key], pk: Sequence[str]) -> int:
    """Filas distintas de ``table`` cuya clave primaria está en ``keys`` (ver el docstring del módulo)."""
    # Como en 7.1.0: solo deduplicar (un escalar de numpy y su int de Python tienen el mismo hash y son iguales). La
    # normalización (numpy → Python, sin claves con None) se hace por bloque y solo en las vías rápidas: aplicada a todas
    # las claves costaba ~0,5 s por millón en los motores que siguen por la vía de 7.1.0 (A/B de U-13.1).
    unique = list(dict.fromkeys(keys))
    if not unique:
        return 0
    columns = [table.c[name] for name in pk]
    dialect: str = engine.dialect.name
    unique = _matching(unique, columns, dialect, engine.dialect.driver)
    if not unique:
        return 0
    fast, batch = _fast_counter(dialect, len(columns))
    total = 0
    with engine.connect() as connection:
        for start in range(0, len(unique), batch):
            part = unique[start : start + batch]
            if fast is None:
                # Escalares de numpy (pysqlite no los casa: contaban 0 en 7.1.0): normalizar el bloque. Basta la
                # primera clave porque cada columna de un DataFrame tiene un único tipo.
                total += _legacy_count(connection, table, columns, _normalized(part) if _has_numpy(part[0]) else part)
                continue
            plain = _normalized(part)
            if not plain:
                continue
            counted = fast(connection, table, columns, plain)
            total += counted if counted is not None else _legacy_count(connection, table, columns, plain)
    return total


def _matching(keys: list[Key], columns: list[Column[Any]], dialect: str, driver: str = "") -> list[Key]:
    """Las claves como las comparan el UPDATE y el DELETE (:mod:`.._support.key_values`, 10.1.0).

    util_bbdd_web llama a ``count_matches`` con las claves del fichero, sin pasar por ``TableCoercer``.
    """
    changed: dict[int, list[Any]] = {}
    for i, column in enumerate(columns):
        values = [key[i] for key in keys]
        kinds = set(map(type, values))
        if kinds <= ({str} if is_text_key(column.type) else {int}):
            continue
        matching = matching_values(values, column.type, dialect, driver)
        if str in kinds and dialect in MYSQL_FAMILY:
            matching = [None if is_not_a_number(v, column.type, dialect) else v for v in matching or values]
        if matching is not None:
            changed[i] = matching
    if not changed:
        return keys
    by_column = [changed.get(i) or [key[i] for key in keys] for i in range(len(columns))]
    return [key for key in dict.fromkeys(zip(*by_column, strict=True)) if None not in key]


def _has_numpy(key: Key) -> bool:
    return any(type(value).__module__ == "numpy" for value in key)


def _normalized(keys: list[Key]) -> list[Key]:
    """Claves de un bloque con escalares de Python, sin las que tienen ``None`` (no casan con una PK) ni repetidas."""
    return [key for key in dict.fromkeys(tuple(map(_plain, key)) for key in keys) if None not in key]


def _plain(value: Any) -> Any:
    """Escalar de numpy → escalar de Python (``item()``); el resto, tal cual."""
    item = getattr(value, "item", None)
    return item() if callable(item) and type(value).__module__ == "numpy" else value


def _fast_counter(dialect: str, pk_size: int) -> tuple[Counter | None, int]:
    """Vía rápida del motor y claves por bloque; ``(None, lote de 7.1.0)`` si no la hay."""
    if dialect == "postgresql":
        return _count_postgresql, ARRAY_BATCH
    if dialect == "mssql":
        return _count_mssql, ARRAY_BATCH
    if dialect == "oracle" and pk_size == 1:
        return _count_oracle, ORACLE_COLLECTION_BATCH
    if pk_size > 1 and dialect in ROW_IN_DIALECTS:
        return _count_row_in, _row_in_batch(dialect, pk_size)
    return None, LEGACY_PK_BATCH if pk_size == 1 else LEGACY_COMPOSITE_BATCH


def _row_in_batch(dialect: str, pk_size: int) -> int:
    """Filas por ``IN`` de filas: en SQLite, dentro del límite de parámetros (999 antes de 3.32, 32 766 después)."""
    if dialect != "sqlite":
        return ROW_IN_BATCH
    limit = 32_766 if sqlite3.sqlite_version_info >= (3, 32, 0) else 999
    return max(1, min(ROW_IN_BATCH, limit // pk_size))


def _legacy_count(connection: Connection, table: Table, columns: list[Column[Any]], keys: list[Key]) -> int:
    """La consulta de 7.1.0, en trozos de su tamaño de lote."""
    batch = LEGACY_PK_BATCH if len(columns) == 1 else LEGACY_COMPOSITE_BATCH
    repeated = case_repeated_params([c.name for c in columns], connection.dialect.name)

    def value(column: Column[Any], raw: Any) -> Any:
        """``raw``; en Oracle, con un nombre de parámetro que no sale de la columna si ``Id_1`` e ``id_1`` serían el mismo."""
        return literal(raw, column.type.coerce_compared_value(operators.eq, raw)) if column.name in repeated else raw

    total = 0
    for start in range(0, len(keys), batch):
        part = keys[start : start + batch]
        if len(columns) == 1:
            condition: ColumnElement[bool] = columns[0].in_([key[0] for key in part])
        else:
            condition = or_(*(and_(*(c == value(c, v) for c, v in zip(columns, key, strict=True))) for key in part))
        total += int(connection.execute(select(func.count()).select_from(table).where(condition)).scalar_one())
    return total


def _count_row_in(connection: Connection, table: Table, columns: list[Column[Any]], keys: list[Key]) -> int:
    """``SELECT count(*) … WHERE (a, b) IN ((…), …)`` (MySQL, MariaDB y SQLite con PK compuesta)."""
    condition = tuple_(*columns).in_(keys)
    return int(connection.execute(select(func.count()).select_from(table).where(condition)).scalar_one())


#: Tipos de Python que la vía de arrays de PostgreSQL acepta por familia de tipo de columna (un solo tipo por columna).
_PG_ACCEPTED: Final[tuple[tuple[type, frozenset[type]], ...]] = (
    (Float, frozenset({float, int})),
    (Integer, frozenset({int, str})),
    (Numeric, frozenset({int, decimal.Decimal, str})),
    (String, frozenset({str})),
)
_PG_OTHER: Final = frozenset({str, uuid.UUID, datetime.date, datetime.datetime, datetime.time})


def _pg_column_ok(values: list[Any], column_type: Any) -> bool:
    """``True`` si los valores son de un solo tipo de Python compatible con la columna (sin ``float`` en un entero)."""
    kinds = set(map(type, values))
    if len(kinds) != 1:
        return False
    kind = kinds.pop()
    for family, accepted in _PG_ACCEPTED:
        if isinstance(column_type, family):
            return kind in accepted
    return kind in _PG_OTHER


def _count_postgresql(connection: Connection, table: Table, columns: list[Column[Any]], keys: list[Key]) -> int | None:
    """``= ANY(CAST(:k0 AS tipo[]))`` (PK simple) o ``JOIN unnest(…)`` (compuesta); ``None`` si los tipos no encajan."""
    arrays = [[key[i] for key in keys] for i in range(len(columns))]
    if not all(_pg_column_ok(values, column.type) for values, column in zip(arrays, columns, strict=True)):
        return None
    dialect = connection.dialect
    preparer = dialect.identifier_preparer
    quoted = [preparer.quote(column.name) for column in columns]
    casts = [
        f"CAST(:k{i} AS {pg_key_type(column.type).compile(dialect=dialect)}[])" for i, column in enumerate(columns)
    ]
    if len(columns) == 1:
        sql = f"SELECT count(*) FROM {preparer.format_table(table)} WHERE {quoted[0]} = ANY({casts[0]})"
    else:
        condition = " AND ".join(f"_bulk_cnt_t.{q} = _bulk_cnt_k.{q}" for q in quoted)
        sql = (
            f"SELECT count(*) FROM unnest({', '.join(casts)}) AS _bulk_cnt_k({', '.join(quoted)}) "
            f"JOIN {preparer.format_table(table)} AS _bulk_cnt_t ON {condition}"
        )
    params = {f"k{i}": values for i, values in enumerate(arrays)}
    return int(connection.execute(text_with_params(sql), params).scalar_one())


def _count_mssql(connection: Connection, table: Table, columns: list[Column[Any]], keys: list[Key]) -> int | None:
    """OPENJSON con las claves en un parámetro; ``None`` si no caben exactamente o el nivel es < 130."""
    payload = _openjson_payload([[key[i] for key in keys] for i in range(len(columns))], [c.type for c in columns])
    # Mismo criterio y la misma caché por engine que el DELETE de B-02.
    if payload is None or not MSSQLOpenJsonDeleteStrategy._openjson_available(connection):  # noqa: SLF001
        return None
    dialect = connection.dialect
    preparer = dialect.identifier_preparer
    quoted = [preparer.quote(column.name) for column in columns]
    if len(columns) == 1:
        sql = (
            f"SELECT count(*) FROM {preparer.format_table(table)} WHERE {quoted[0]} IN "
            f"(SELECT CAST([value] AS {_sql_type(columns[0], dialect)}) FROM OPENJSON(:keys_json))"
        )
    else:
        with_clause = ", ".join(
            f"{q} {_sql_type(column, dialect)} '$[{i}]'"
            for i, (q, column) in enumerate(zip(quoted, columns, strict=True))
        )
        condition = " AND ".join(f"_bulk_cnt_t.{q} = _bulk_cnt_k.{q}" for q in quoted)
        sql = (
            f"SELECT count(*) FROM {preparer.format_table(table)} AS _bulk_cnt_t "
            f"JOIN OPENJSON(:keys_json) WITH ({with_clause}) AS _bulk_cnt_k ON {condition}"
        )
    return int(connection.execute(text_with_params(sql), {"keys_json": payload}).scalar_one())


def _oracle_collection_type(column: Column[Any], values: list[Any]) -> str | None:
    """Colección ``SYS`` para los valores de una PK de Oracle, o ``None`` si no encajan exactamente (vía de 7.1.0).

    Un solo tipo de Python: enteros o ``Decimal`` en una columna numérica que no sea de coma flotante
    (``ODCINUMBERLIST``), o texto en una columna de texto no Unicode, cada uno de hasta 4000 bytes, 2000 si es ``CHAR``
    (``ODCIVARCHAR2LIST``, que convierte al juego de caracteres de la base). Texto en una PK numérica (claves leídas de
    un CSV), ``float``, fechas o ``NVARCHAR2`` siguen por la vía de 7.1.0, que los compara igual que hasta ahora.
    """
    kinds = set(map(type, values))
    if len(kinds) != 1:
        return None
    kind = kinds.pop()
    column_type = column.type
    if isinstance(column_type, Float):
        return None
    if isinstance(column_type, (Integer, Numeric)):
        return "SYS.ODCINUMBERLIST" if kind in (int, decimal.Decimal) else None
    if isinstance(column_type, String) and not isinstance(column_type, Unicode) and kind is str:
        limit = ORACLE_CHAR_MAX_BYTES if isinstance(column_type, CHAR) else ORACLE_VARCHAR2_MAX_BYTES
        fits = all(len(value.encode("utf-8")) <= limit for value in values)
        return "SYS.ODCIVARCHAR2LIST" if fits else None
    return None


def _count_oracle(connection: Connection, table: Table, columns: list[Column[Any]], keys: list[Key]) -> int | None:
    """``IN (SELECT column_value FROM TABLE(:keys))`` con una colección ``SYS.ODCI*LIST`` (PK simple de Oracle).

    ``None`` (vía de 7.1.0) si los valores no encajan en la colección o el driver no la crea.

    Con una PK ``CHAR``, los elementos se comparan como ``CHAR``: contra un ``VARCHAR2``, Oracle cuenta los espacios de
    relleno y un texto más corto que la columna no coincidía, aunque el UPDATE y el DELETE sí encuentran la fila.
    """
    values = [key[0] for key in keys]
    type_name = _oracle_collection_type(columns[0], values)
    if type_name is None:
        return None
    try:
        collection = connection.connection.driver_connection.gettype(type_name).newobject(values)  # type: ignore[union-attr]
    except Exception:  # sin acceso al tipo o driver sin colecciones: la vía de 7.1.0 da el mismo número
        logger.debug(f"Recuento de Oracle sin colección {type_name}: vía de 7.1.0", exc_info=True)
        return None
    element = "column_value"
    if isinstance(columns[0].type, CHAR):
        # El ancho es el de la clave más larga: el ``CAST`` no recorta ninguna.
        element = f"CAST(column_value AS CHAR({max(1, *map(len, values))} CHAR))"
    preparer = connection.dialect.identifier_preparer
    sql = (
        f"SELECT count(*) FROM {preparer.format_table(table)} WHERE {preparer.quote(columns[0].name)} IN "
        f"(SELECT {element} FROM TABLE(:keys))"
    )
    return int(connection.execute(text_with_params(sql), {"keys": collection}).scalar_one())


__all__: list[str] = ["count_pk_matches"]
