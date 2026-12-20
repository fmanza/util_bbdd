"""B-3 (P-09): prototipo de INSERT para Oracle con tuplas posicionales (fuera de ``src/``), versión 2.

Las tuplas salen de los bloques por columnas (sin un dict por fila) y van a ``cursor.executemany`` del driver. Para
mandar lo mismo que SQLAlchemy, por columna:

- aplica el ``bind_processor`` del tipo de la columna en el dialecto (p. ej. ``NUMERIC(10,2)`` cuantiza un ``float``
  a ``Decimal``; ``Boolean``, ``Float``);
- fija en ``setinputsizes`` el tipo DBAPI que fijaría SQLAlchemy (``include_set_input_sizes`` del dialecto) y deja
  que el driver infiera el resto, como hoy.

Tablas con columnas fuera de la lista segura (LOB, ``JSON``, ``INTERVAL``, tipos desconocidos) usan la vía de hoy.
"""

from __future__ import annotations

from typing import Any, ClassVar

from sqlalchemy import types as sat
from sqlalchemy.dialects.oracle import base as ora

from util_bbdd.bulk._execution.insert_strategies import _RawInsertStrategy

_SAFE = (sat.Integer, sat.Numeric, sat.Float, sat.String, sat.DateTime, sat.Date, sat.Boolean, ora.RAW, ora.DATE)
_UNSAFE = (sat.Text, sat.LargeBinary, sat.JSON, sat.Interval, ora.INTERVAL)


def _safe(col_type: Any) -> bool:
    return isinstance(col_type, _SAFE) and not isinstance(col_type, _UNSAFE)


class OracleTuplesInsertStrategy(_RawInsertStrategy):
    supports_columns: ClassVar[bool] = True

    def execute_columns(self, *, connection: Any, stmt: Any, block: Any) -> None:
        if not len(block):
            return
        keys: list[str] = list(block.keys())
        table_cols = [stmt.table.c[k] for k in keys]
        if not all(_safe(c.type) for c in table_cols):
            records = [dict(zip(keys, row, strict=True)) for row in zip(*(block.column(k) or [] for k in keys), strict=True)]
            connection.execute(stmt, records)
            return
        dialect = connection.dialect
        dbapi = dialect.loaded_dbapi
        columns: list[list[Any]] = []
        sizes: list[Any] = []
        for key, col in zip(keys, table_cols, strict=True):
            impl = col.type.dialect_impl(dialect)
            values = block.column(key) or []
            proc = impl.bind_processor(dialect)
            columns.append([proc(v) for v in values] if proc else values)
            dbtype = impl.get_dbapi_type(dbapi)
            sizes.append(dbtype if dbtype in dialect.include_set_input_sizes else None)
        preparer = dialect.identifier_preparer
        sql = (
            f"INSERT INTO {preparer.format_table(stmt.table)} ({', '.join(preparer.quote(k) for k in keys)}) "
            f"VALUES ({', '.join(f':{i + 1}' for i in range(len(keys)))})"
        )
        self._insert_rows(connection=connection, rows=list(zip(*columns, strict=True)), quoted_table=sql, quoted_cols="", sizes=sizes)

    def _insert_rows(self, *, connection: Any, rows: list[tuple[Any, ...]], quoted_table: str, quoted_cols: str, sizes: list[Any] | None = None) -> None:
        cursor = connection.connection.driver_connection.cursor()
        try:
            if sizes and any(s is not None for s in sizes):
                cursor.setinputsizes(*sizes)
            cursor.executemany(quoted_table, rows)
        finally:
            cursor.close()
