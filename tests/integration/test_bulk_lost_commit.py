"""Conexión perdida durante el COMMIT de un INSERT: el servidor lo guarda y el cliente no se entera (11.0.2).

Un proxy TCP reenvía el tráfico y corta la conexión cuando el servidor ya ha respondido al primer COMMIT de la carga.
"""

from __future__ import annotations

import contextlib
import os
import socket
import threading

from collections.abc import Iterator

import pandas as pd
import pytest

from sqlalchemy import Engine, create_engine, make_url, text

from util_bbdd.bulk import ParallelBulkLoader
from util_bbdd.bulk.options import BatchOptions, ParallelOptions, RetryOptions

pytestmark = pytest.mark.integration

_TABLE = "zz_lost_commit"


class _Proxy:
    """Reenvía a ``host:port``; con ``armed``, descarta la respuesta al siguiente COMMIT y corta esa conexión."""

    def __init__(self, host: str, port: int) -> None:
        self._server = (host, port)
        self._listener = socket.create_server(("127.0.0.1", 0))
        self.port: int = self._listener.getsockname()[1]
        self.armed = False
        self.cuts = 0
        threading.Thread(target=self._accept, daemon=True).start()

    def close(self) -> None:
        self._listener.close()

    def _accept(self) -> None:
        with contextlib.suppress(OSError):
            while True:
                client, _ = self._listener.accept()
                server = socket.create_connection(self._server)
                cut = threading.Event()
                threading.Thread(target=self._to_server, args=(client, server, cut), daemon=True).start()
                threading.Thread(target=self._to_client, args=(server, client, cut), daemon=True).start()

    def _to_server(self, client: socket.socket, server: socket.socket, cut: threading.Event) -> None:
        with contextlib.suppress(OSError):
            while data := client.recv(65536):
                if self.armed and b"COMMIT" in data:
                    self.armed = False
                    cut.set()
                server.sendall(data)
        with contextlib.suppress(OSError):
            server.close()

    def _to_client(self, server: socket.socket, client: socket.socket, cut: threading.Event) -> None:
        with contextlib.suppress(OSError):
            while data := server.recv(65536):
                if cut.is_set():
                    self.cuts += 1
                    break
                client.sendall(data)
        for side in (client, server):
            with contextlib.suppress(OSError):
                side.shutdown(socket.SHUT_RDWR)
            side.close()


@pytest.fixture(params=["POSTGRESQL", "MARIADB", "MYSQL"])
def engines(request: pytest.FixtureRequest) -> Iterator[tuple[Engine, Engine, _Proxy]]:
    env = f"UTIL_BBDD_TEST_{request.param}_URL"
    raw = os.environ.get(env)
    if not raw:
        pytest.skip(f"sin {env}")
    url = make_url(raw)
    default_port = 5432 if request.param == "POSTGRESQL" else 3306
    proxy = _Proxy(url.host or "127.0.0.1", url.port or default_port)
    direct = create_engine(url)
    # Sin TLS: el proxy tiene que ver el COMMIT
    no_tls: dict[str, object] = {"sslmode": "disable"} if request.param == "POSTGRESQL" else {"ssl_disabled": True}
    if url.get_driver_name() == "mariadbconnector":
        no_tls = {"ssl": False}
    proxied = create_engine(url.set(host="127.0.0.1", port=proxy.port), connect_args=no_tls)
    with direct.begin() as conn:
        conn.execute(text(f"DROP TABLE IF EXISTS {_TABLE}"))
        conn.execute(text(f"CREATE TABLE {_TABLE} (id INT, name VARCHAR(20))"))  # sin PK ni clave única
    yield direct, proxied, proxy
    proxied.dispose()
    proxy.close()
    with direct.begin() as conn:
        conn.execute(text(f"DROP TABLE {_TABLE}"))
    direct.dispose()


@pytest.mark.parametrize("every", [None, 1], ids=["atomica", "commits periodicos"])
def test_the_rows_are_not_duplicated(engines: tuple[Engine, Engine, _Proxy], every: int | None) -> None:
    direct, proxied, proxy = engines
    arm = iter([True])
    loader = ParallelBulkLoader(
        proxied,
        batch=BatchOptions(chunk_size=10, commit_every_n_chunks=every),
        parallel=ParallelOptions(max_workers=1, retry=RetryOptions(max_retries=2, backoff=(0, 0))),
    )

    def reader() -> Iterator[pd.DataFrame]:
        proxy.armed = next(arm, False)  # solo en el primer intento
        yield pd.DataFrame({"id": [1, 2, 3], "name": ["a", "b", "c"]})

    result = loader.load(_TABLE, [reader])

    assert proxy.cuts == 1  # la prueba ha cortado la conexión donde debía
    with direct.connect() as conn:
        assert conn.execute(text(f"SELECT COUNT(*) FROM {_TABLE}")).scalar_one() == 3
    assert result.partition_results[0].retries == 0
    assert "resultado del COMMIT es incierto" in result.partition_errors[0]
