"""Cancelar una consulta de SQL Server en async la para en el servidor y no termina el proceso de Python.

Va en otro proceso: el fallo que se comprueba es una violación de acceso, que terminaría también el de las pruebas.
Requiere ``UTIL_BBDD_TEST_MSSQL_URL``, ``aioodbc`` y un ODBC Driver.
"""

from __future__ import annotations

import os
import subprocess
import sys

import pytest

import util_bbdd

pytestmark = [pytest.mark.integration]

_SCRIPT = """
import asyncio, os, sys, time
from sqlalchemy import text
from sqlalchemy.engine import make_url
from util_bbdd import AsyncDatabaseManager

how, action = sys.argv[1:]
url = make_url(os.environ["UTIL_BBDD_TEST_MSSQL_URL"])
params = {"host": url.host, "port": url.port, "user": url.username, "password": url.password, "database": url.database,
          "tls_mode": "require", "pool_size": 2}
SHORT, LONG = ("WAITFOR DELAY '00:00:0%s'; SELECT 1" % s for s in ("0.060", "8"))

async def main():
    async with AsyncDatabaseManager("sqlserver", params, use_pool=how != "direct") as manager:
        engine = await manager.get_sqlalchemy_engine() if how == "engine" else None

        async def query(sql, **options):
            if engine is None:
                return await manager.execute_custom_result(sql, **options)
            async with engine.connect() as connection:
                return (await connection.execute(text(sql))).all()

        async def interrupted(sql, seconds):
            if action == "timeout":
                call = query(sql, timeout=seconds) if engine is None else asyncio.wait_for(query(sql), seconds)
                try:
                    await call
                except Exception as error:
                    assert "Timeout" in type(error).__name__, repr(error)
                    return True
                return False
            task = asyncio.create_task(query(sql))
            await asyncio.sleep(seconds)
            task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                return True
            return False

        stopped = sum([await interrupted(SHORT, 0.001 * (1 + n % 70)) for n in range(70)])
        assert stopped > 40, stopped
        for _ in range(3):  # más que conexiones tiene el pool: ninguna se pierde
            start = time.monotonic()
            assert await interrupted(LONG, 0.2)
            assert time.monotonic() - start < 3
        rows = await query("SELECT 7")
        assert [tuple(row) for row in getattr(rows, "rows", rows)] == [(7,)]
    print("TERMINADO")

asyncio.run(main())
"""


@pytest.mark.parametrize("action", ["cancel", "timeout"])
@pytest.mark.parametrize("how", ["pool", "direct", "engine"])
def test_interrupting_a_query_keeps_the_process_and_the_connections(how: str, action: str) -> None:
    if not os.environ.get("UTIL_BBDD_TEST_MSSQL_URL"):
        pytest.skip("sin UTIL_BBDD_TEST_MSSQL_URL")
    pytest.importorskip("aioodbc")
    source = os.path.dirname(os.path.dirname(util_bbdd.__file__))
    done = subprocess.run(
        [sys.executable, "-c", _SCRIPT, how, action],
        capture_output=True, text=True, timeout=90, check=False, env={**os.environ, "PYTHONPATH": source},
    )  # fmt: skip
    assert (done.returncode, "TERMINADO" in done.stdout) == (0, True), done.stderr[-2000:]
