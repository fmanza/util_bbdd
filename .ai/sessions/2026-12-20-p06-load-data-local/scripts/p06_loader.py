"""Spike B-5 (P-06): ``LOAD DATA LOCAL INFILE`` desde un búfer en memoria con una conexión PyMySQL dedicada.

Diseño 1 de S-3 (``SECURITY_REVIEW.md``): la conexión no abre nunca un fichero. Cuando el servidor pide uno, envía el
búfer que preparó el cliente para **su** ``LOAD DATA`` (e ignora el nombre pedido); en cualquier otra consulta envía un
fichero vacío. Sustituye ``MySQLResult._read_load_local_packet`` (API interna de PyMySQL 2.2.8).
"""

from __future__ import annotations

import csv
import io

from typing import Any

import numpy as np
import pandas as pd
import pymysql

from pymysql import err
from pymysql.connections import MySQLResult

#: Bytes por paquete del flujo LOCAL (PyMySQL usa 16 KB; el protocolo admite hasta 16 MB − 1).
CHUNK = 1024 * 1024
#: Escapes de ``LOAD DATA ... FIELDS ESCAPED BY '\\'`` (la barra primero).
_ESCAPES = (("\\", "\\\\"), ("\t", "\\t"), ("\n", "\\n"), ("\r", "\\r"), ("\0", "\\0"))


class _BufferResult(MySQLResult):
    def _read_load_local_packet(self, first_packet: Any) -> None:
        conn: BufferLoadConnection = self.connection
        payload, conn._pending = conn._pending or b"", None  # solo una vez, y nunca un fichero
        try:
            view = memoryview(payload)
            for start in range(0, len(view), CHUNK):
                conn.write_packet(bytes(view[start : start + CHUNK]))
        finally:
            conn.write_packet(b"")
            ok_packet = conn._read_packet()
        if not ok_packet.is_ok_packet():
            raise err.OperationalError(2014, "Commands Out of Sync")
        self._read_ok_packet(ok_packet)


class BufferLoadConnection(pymysql.connections.Connection):
    """Conexión dedicada a ``LOAD DATA LOCAL``: anuncia ``LOCAL_FILES`` pero solo entrega búferes propios."""

    def __init__(self, **kwargs: Any) -> None:
        self._pending: bytes | None = None
        super().__init__(local_infile=True, **kwargs)

    def _read_query_result(self, unbuffered: bool = False) -> int:
        self._result = None
        result = _BufferResult(self)
        result.read()
        self._result = result
        if result.server_status is not None:
            self.server_status = result.server_status
        return result.affected_rows

    def load(self, sql: str, payload: bytes) -> int:
        """Ejecuta ``sql`` (un ``LOAD DATA LOCAL INFILE``) enviando ``payload`` como contenido."""
        self._pending = payload
        try:
            with self.cursor() as cur:
                return cur.execute(sql)
        finally:
            self._pending = None


def serialize(df: pd.DataFrame, strip: bool = True) -> bytes:
    """DataFrame → TSV de ``LOAD DATA`` (``\\N`` = NULL; textos escapados y, como ``BulkCrud``, recortados)."""
    out = pd.DataFrame(index=df.index)
    for name, col in df.items():
        if col.dtype == object or pd.api.types.is_string_dtype(col):
            mask = col.isna()
            text = col.where(mask, col.astype(str))
            if strip:
                text = text.where(mask, text.str.strip())
            for raw, esc in _ESCAPES:
                text = text.where(mask, text.str.replace(raw, esc, regex=False))
            out[name] = text
        elif pd.api.types.is_float_dtype(col):
            out[name] = col.where(~np.isinf(col), np.nan)
        else:
            out[name] = col
    buf = io.StringIO()
    out.to_csv(buf, sep="\t", header=False, index=False, na_rep="\\N", quoting=csv.QUOTE_NONE, escapechar=None,
               lineterminator="\n", date_format="%Y-%m-%d %H:%M:%S.%f")
    return buf.getvalue().encode("utf-8")


def load_sql(table: str, columns: list[str], quote: Any) -> str:
    cols = ", ".join(quote(c) for c in columns)
    return (f"LOAD DATA LOCAL INFILE 'util_bbdd.tsv' INTO TABLE {quote(table)} CHARACTER SET utf8mb4 "
            f"FIELDS TERMINATED BY '\\t' ESCAPED BY '\\\\' LINES TERMINATED BY '\\n' ({cols})")
