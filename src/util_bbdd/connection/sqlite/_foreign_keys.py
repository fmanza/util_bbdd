"""Claves foráneas de una conexión de SQLite: su estado es de la conexión, no de la base (11.0.0).

Reciben la conexión del driver (o el proxy del pool de SQLAlchemy). ``PRAGMA foreign_keys`` no tiene efecto dentro de una
transacción.
"""

from __future__ import annotations

from typing import Any


def _run(dbapi_conn: Any, sql: str) -> Any:
    cursor = dbapi_conn.cursor()
    try:
        cursor.execute(sql)
        return cursor.fetchone()
    finally:
        cursor.close()


def set_foreign_keys(dbapi_conn: Any, enabled: bool) -> None:
    """Activa o desactiva la comprobación de las claves foráneas."""
    _run(dbapi_conn, f"PRAGMA foreign_keys = {'ON' if enabled else 'OFF'}")


def foreign_keys_enforced(dbapi_conn: Any) -> bool:
    """Si la conexión comprueba las claves foráneas."""
    return bool(_run(dbapi_conn, "PRAGMA foreign_keys")[0])


def defer_foreign_keys(dbapi_conn: Any) -> None:
    """Aplaza la comprobación al ``COMMIT`` de la transacción abierta (salvo ``ON DELETE RESTRICT``)."""
    _run(dbapi_conn, "PRAGMA defer_foreign_keys = ON")


__all__: list[str] = ["defer_foreign_keys", "foreign_keys_enforced", "set_foreign_keys"]
