"""INSERT masivo de SQL Server con el lote en un parámetro JSON (L1.1 de la ola 15, P-02).

``INSERT INTO t (cols) SELECT cols FROM OPENJSON(:j) WITH (…)``: una sentencia y un parámetro por lote, en lugar de un
viaje por fila del ``executemany`` de pymssql o de mssql-python (9.3.0). Reutiliza la conversión exacta del UPDATE por OPENJSON
(:mod:`~util_bbdd.bulk._execution.mssql_update`): un lote cuyos valores OPENJSON no convertiría igual que el driver
(binarios, zonas horarias, tipos mezclados…) o una base de datos con nivel de compatibilidad < 130 van por el
``executemany`` de siempre.
"""

from __future__ import annotations

import json
import logging
import threading

from collections.abc import Mapping, Sequence
from typing import Any, ClassVar

from sqlalchemy import Table
from sqlalchemy.sql.dml import Insert

from .._support.sql_quoting import text_with_params
from .delete_strategies import MSSQLOpenJsonDeleteStrategy
from .mssql_update import _json_column, _with_type, legacy_datetimes_as_driver

_log = logging.getLogger("util_bbdd.bulk._execution.batch")


class MSSQLOpenJsonInsertStrategy:
    """INSERT de SQL Server por conjuntos con ``OPENJSON`` (``ExecutionOptions(insert_via_openjson=True)``).

    Misma semántica que el ``executemany`` de ``stmt`` (un ``Insert`` de SQLAlchemy): las mismas columnas (las claves del
    primer registro), los mismos valores y, si el lote trae la columna IDENTITY, ``SET IDENTITY_INSERT`` ``ON``/``OFF``
    en la misma sentencia (SQLAlchemy lo hace por su cuenta en el ``executemany``).

    Un lote va por OPENJSON solo si cada columna tiene un único tipo de Python y su conversión es exacta
    (:func:`~util_bbdd.bulk._execution.mssql_update._json_column`); si no, o si ``stmt`` no es un ``Insert``, o los
    registros no tienen todos las mismas claves, o la base de datos no tiene ``OPENJSON``, ese lote va por
    ``executemany``. Las estrategias del resolver se comparten entre hilos: solo se guarda en caché el texto de la
    sentencia por tabla y columnas.

    H-1 (ola 15): pymssql escribe los binarios como literales hexadecimales en el texto de la sentencia y SQLAlchemy
    junta las filas del ``executemany`` en un ``INSERT … VALUES`` de varias filas. Un lote de 400 filas con 130 MB de
    ``VARBINARY(MAX)`` era una sentencia de más de 260 MB y el servidor cortaba la conexión. Por eso un lote que va por
    ``executemany`` se envía en trozos de :attr:`max_executemany_bytes` de ``bytes`` y ``str`` como mucho (una fila
    mayor va sola), dentro de la misma transacción.
    """

    #: Bytes de valores ``bytes``/``str`` por llamada a ``executemany`` (H-1).
    max_executemany_bytes: ClassVar[int] = 16 * 1024 * 1024

    def __init__(self) -> None:
        self._sql: dict[tuple[str, tuple[str, ...]], str] = {}
        self._lock = threading.Lock()

    def execute(self, *, connection: Any, stmt: Any, records: Sequence[Mapping[str, Any]]) -> None:
        if not records:
            return
        payload = self._payload(stmt, records)
        if payload is None or not MSSQLOpenJsonDeleteStrategy._openjson_available(connection):  # noqa: SLF001
            # D-3 (9.3.0): DATETIME como lo envían pymssql y pyodbc, también con mssql-python.
            table = stmt.table if isinstance(stmt, Insert) else None
            if isinstance(table, Table):
                records = legacy_datetimes_as_driver(table, records, connection.dialect)
            for part in self._byte_bounded(records):
                connection.execute(stmt, part)
            return
        table, cols, data = payload
        connection.execute(text_with_params(self._statement(table, cols, connection.dialect)), {"j": data})

    @classmethod
    def _byte_bounded(cls, records: Sequence[Mapping[str, Any]]) -> list[list[Mapping[str, Any]]]:
        """``records`` en trozos consecutivos de :attr:`max_executemany_bytes` como mucho (H-1)."""
        limit = cls.max_executemany_bytes
        parts: list[list[Mapping[str, Any]]] = []
        current: list[Mapping[str, Any]] = []
        size = 0
        for record in records:
            row = sum(len(value) for value in record.values() if isinstance(value, (bytes, str)))
            if current and size + row > limit:
                parts.append(current)
                current, size = [], 0
            current.append(record)
            size += row
        parts.append(current)
        return parts

    @staticmethod
    def _payload(stmt: Any, records: Sequence[Mapping[str, Any]]) -> tuple[Table, tuple[str, ...], str] | None:
        """``(tabla, columnas, JSON del lote)``; ``None`` si el lote debe ir por ``executemany``."""
        table = stmt.table if isinstance(stmt, Insert) else None
        if not isinstance(table, Table):
            return None
        cols = tuple(records[0].keys())
        if any(name not in table.c for name in cols) or any(tuple(r.keys()) != cols for r in records):
            return None
        converted: list[list[Any]] = []
        for name in cols:
            values = [record[name] for record in records]
            json_values = _json_column(values, table.c[name].type, legacy_datetime=True)
            if json_values is None:
                _log.debug("INSERT SQL Server: la columna %s no va exacta por OPENJSON; lote por executemany", name)
                return None
            converted.append(json_values)
        return table, cols, json.dumps([list(row) for row in zip(*converted, strict=True)], ensure_ascii=False)

    def _statement(self, table: Table, cols: tuple[str, ...], dialect: Any) -> str:
        preparer = dialect.identifier_preparer
        target = preparer.format_table(table)
        key = (target, cols)
        sql = self._sql.get(key)
        if sql is not None:
            return sql
        quoted = [preparer.quote(c) for c in cols]
        with_clause = ", ".join(
            f"{q} {_with_type(table.c[c], dialect)} '$[{i}]'" for i, (c, q) in enumerate(zip(cols, quoted, strict=True))
        )
        sql = f"INSERT INTO {target} ({', '.join(quoted)}) SELECT {', '.join(quoted)} FROM OPENJSON(:j) WITH ({with_clause})"
        if any(getattr(table.c[c], "identity", None) is not None for c in cols):
            # Si el INSERT falla, IDENTITY_INSERT no puede quedar activo en la sesión (solo una tabla a la vez lo admite):
            # el CATCH lo desactiva y relanza el error, que el driver devuelve como el del executemany.
            sql = (
                f"SET IDENTITY_INSERT {target} ON; BEGIN TRY {sql}; END TRY "
                f"BEGIN CATCH SET IDENTITY_INSERT {target} OFF; THROW; END CATCH; SET IDENTITY_INSERT {target} OFF"
            )
        with self._lock:
            self._sql[key] = sql
        return sql


__all__: list[str] = ["MSSQLOpenJsonInsertStrategy"]
