"""Traducción de ``PostgreSQLConnectionConfig.to_driver_kwargs()`` a parámetros de conexión de libpq (psycopg).

La config conserva nombres que consumen también el pool (URI) y asyncpg (``database``). Para libpq:

- ``database`` → ``dbname``;
- booleanos → ``0``/``1`` (libpq rechaza ``keepalives="True"`` en el servidor).
"""

from __future__ import annotations

from typing import Any


def to_libpq_params(params: dict[str, Any]) -> dict[str, Any]:
    """Devuelve ``params`` con nombres y valores de opción de conexión de libpq."""
    result: dict[str, Any] = {}
    for key, value in params.items():
        if key == "database":
            continue
        result[key] = int(value) if isinstance(value, bool) else value
    host: Any = params.get("host")
    if isinstance(host, str) and "[" in host:  # los corchetes de IPv6 son de la URI, no de libpq
        result["host"] = ",".join(name.strip().removeprefix("[").removesuffix("]") for name in host.split(","))
    database: Any = params.get("database")
    if database is not None:
        result["dbname"] = database
    return result


__all__: list[str] = ["to_libpq_params"]
