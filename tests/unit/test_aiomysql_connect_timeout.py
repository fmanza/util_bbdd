"""``connect_timeout`` cubre toda la conexión con aiomysql, no solo la apertura del socket.

El servidor de estas pruebas acepta la conexión y no contesta, como un proxy sin servidor detrás.
"""

from __future__ import annotations

import asyncio
import time

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

import pytest

from util_bbdd import AsyncDatabaseManager
from util_bbdd.connection._aiomysql import open_within_connect_timeout
from util_bbdd.exceptions import ConnectionError

pytest.importorskip("aiomysql")


class _MuteServer:
    def __init__(self) -> None:
        self.port = 0
        self.accepted = 0
        self.closed = asyncio.Event()

    async def handle(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        self.accepted += 1
        try:
            await reader.read()  # termina cuando el cliente cierra
        except OSError:
            pass
        finally:
            writer.close()
            self.closed.set()


@asynccontextmanager
async def _mute_server() -> AsyncIterator[_MuteServer]:
    mute = _MuteServer()
    server = await asyncio.start_server(mute.handle, "127.0.0.1", 0)
    mute.port = server.sockets[0].getsockname()[1]
    try:
        yield mute
    finally:
        server.close()


@pytest.mark.filterwarnings("ignore::ResourceWarning", "ignore::pytest.PytestUnraisableExceptionWarning")
@pytest.mark.parametrize("use_pool", [True, False])
@pytest.mark.parametrize("db_type", ["mysql", "mariadb"])
def test_a_server_that_does_not_answer_fails_and_the_next_call_retries(db_type: str, use_pool: bool) -> None:
    async def _scenario() -> None:
        async with _mute_server() as server:
            params: dict[str, Any] = {
                "host": "127.0.0.1",
                "port": server.port,
                "user": "u",
                "password": "p",
                "database": "d",
                "connect_timeout": 1,
                "pool_size": 1,
            }
            manager = AsyncDatabaseManager(db_type, params, use_pool=use_pool)
            started = time.monotonic()
            results = await asyncio.wait_for(
                asyncio.gather(*(manager.execute_custom_many("SELECT 1") for _ in range(3)), return_exceptions=True), 8
            )
            assert time.monotonic() - started < 5
            assert [type(result) for result in results] == [ConnectionError] * 3
            assert "connect_timeout" in str(results[0])
            assert server.accepted == 1
            await asyncio.wait_for(server.closed.wait(), 5)  # el socket no se queda abierto

            with pytest.raises(ConnectionError, match="connect_timeout"):
                await manager.execute_custom_many("SELECT 1")
            assert server.accepted == 2

    asyncio.run(_scenario())


def test_a_port_that_does_not_answer_keeps_the_driver_error(monkeypatch: pytest.MonkeyPatch) -> None:
    """Si ni siquiera se abre el socket, el error es el 2003 de siempre, que se puede consultar por su código."""
    from aiomysql import connection as driver

    async def _never(*_args: Any, **_kwargs: Any) -> Any:
        await asyncio.sleep(30)

    monkeypatch.setattr(driver, "_open_connection", _never)
    params = {"host": "127.0.0.1", "user": "u", "password": "p", "database": "d", "connect_timeout": 1}
    manager = AsyncDatabaseManager("mysql", params, use_pool=False)

    with pytest.raises(ConnectionError) as caught:
        asyncio.run(asyncio.wait_for(manager.execute_custom_many("SELECT 1"), 8))
    assert caught.value.__cause__ is not None
    assert caught.value.__cause__.args[0] == 2003


def test_the_limit_grows_with_the_pool_and_is_optional(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("util_bbdd.connection._aiomysql._DRIVER_TIMEOUT_MARGIN_SECONDS", 0.0)

    async def _open(seconds: float) -> str:
        await asyncio.sleep(seconds)
        return "abierta"

    async def _scenario() -> None:
        with pytest.raises(TimeoutError, match="connect_timeout"):
            await open_within_connect_timeout(_open(5), {"connect_timeout": 0.05})
        # Un pool abre sus conexiones una detrás de otra: un servidor lento pero sano no se rechaza
        assert await open_within_connect_timeout(_open(0.1), {"connect_timeout": 0.05}, connections=20) == "abierta"
        assert await open_within_connect_timeout(_open(0.01), {}) == "abierta"

    asyncio.run(_scenario())


def test_a_timeout_of_the_driver_is_not_replaced() -> None:
    async def _open() -> None:
        raise TimeoutError("del driver")

    with pytest.raises(TimeoutError, match="del driver"):
        asyncio.run(open_within_connect_timeout(_open(), {"connect_timeout": 5}))
