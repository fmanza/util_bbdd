"""INSERT masivo de SQL Server con el lote en un parámetro JSON (L1.1 de la ola 15, P-02).

``INSERT INTO t (cols) SELECT cols FROM OPENJSON(:j) WITH (…)``: una sentencia y un parámetro por lote, en lugar de un
viaje por fila del ``executemany`` de pymssql. Reutiliza la conversión exacta del UPDATE por OPENJSON
(:mod:`~util_bbdd.bulk._execution.mssql_update`): un lote cuyos valores OPENJSON no convertiría igual que el driver
(binarios, zonas horarias, tipos mezclados…) o una base de datos con nivel de compatibilidad < 130 van por el
``executemany`` de siempre.
"""

from __future__ import annotations

import json
import logging
import threading

from collections.abc import Mapping, Sequence
from typing import Any

from sqlalchemy import Table, text
from sqlalchemy.sql.dml import Insert

from .delete_strategies import MSSQLOpenJsonDeleteStrategy
from .mssql_update import _json_column, _with_type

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
    """

    def __init__(self) -> None:
        self._sql: dict[tuple[str, tuple[str, ...]], str] = {}
        self._lock = threading.Lock()

    def execute(self, *, connection: Any, stmt: Any, records: Sequence[Mapping[str, Any]]) -> None:
        if not records:
            return
        payload = self._payload(stmt, records)
        if payload is None or not MSSQLOpenJsonDeleteStrategy._openjson_available(connection):  # noqa: SLF001
            connection.execute(stmt, list(records))
            return
        table, cols, data = payload
        connection.execute(text(self._statement(table, cols, connection.dialect)), {"j": data})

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
