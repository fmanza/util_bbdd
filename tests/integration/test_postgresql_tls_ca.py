"""CON-15 (10.2.0): ``tls_mode="require"`` con ``tls_ca`` valida la CA también en async, como libpq.

Requiere ``UTIL_BBDD_TEST_POSTGRESQL_URL`` de un PostgreSQL con TLS (``ssl=on``); se salta si no lo tiene. La CA que se
usa es ajena al servidor: la conexión tiene que fallar.
"""

from __future__ import annotations

import asyncio
import os

from typing import Any

import pytest

from sqlalchemy.engine import make_url

from util_bbdd import AsyncDatabaseManager, SyncDatabaseManager
from util_bbdd.exceptions import DatabaseException

URL_ENV = "UTIL_BBDD_TEST_POSTGRESQL_URL"
QUERY = "SELECT ssl FROM pg_stat_ssl WHERE pid = pg_backend_pid()"

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(not os.environ.get(URL_ENV), reason=f"{URL_ENV} no definida"),
]


def _params(**extra: Any) -> dict[str, Any]:
    url = make_url(os.environ[URL_ENV])
    return {
        "host": url.host,
        "port": url.port or 5432,
        "user": url.username,
        "password": url.password,
        "database": url.database,
        **extra,
    }


async def _async_tls(use_pool: bool, **extra: Any) -> bool:
    async with AsyncDatabaseManager("postgresql", _params(**extra), use_pool=use_pool) as manager:
        row = await manager.execute_custom_one(QUERY)
        assert row is not None
        return bool(row[0])


@pytest.fixture(autouse=True)
def _server_with_tls() -> None:
    try:
        asyncio.run(_async_tls(False, tls_mode="require"))
    except DatabaseException:
        pytest.skip("el servidor no tiene TLS")


@pytest.mark.parametrize("use_pool", [False, True])
def test_async_require_rejects_another_ca(use_pool: bool) -> None:
    import certifi

    with pytest.raises(DatabaseException, match="CERTIFICATE_VERIFY_FAILED"):
        asyncio.run(_async_tls(use_pool, tls_mode="require", tls_ca=certifi.where()))


def test_sync_require_rejects_another_ca() -> None:
    import certifi

    with pytest.raises(DatabaseException, match="certificate verify failed"):
        SyncDatabaseManager("postgresql", _params(tls_mode="require", tls_ca=certifi.where()), use_pool=False)


def test_async_require_without_ca_only_encrypts() -> None:
    assert asyncio.run(_async_tls(True, tls_mode="require"))
