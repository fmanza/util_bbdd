"""TCPS de Oracle con una CA propia contra el Oracle 23 del banco (``tls_mode`` y ``tls_ca``, 8.1.0).

Requiere el banco con ``docker-compose.bench-oracle-tls.yml`` (wallet de ``scripts/bench_oracle_wallet.py``, firmado
con la CA de ``scripts/bench_tls_certs.py``; certificado con ``CN=localhost``, ``DNS:localhost`` e ``IP:127.0.0.1``).
Se salta sin URL, sin puerto TCPS o sin la CA::

    python scripts/bench_tls_certs.py
    python scripts/bench_oracle_wallet.py
    docker compose -f docker-compose.bench.yml -f docker-compose.bench-oracle-tls.yml up -d --wait --force-recreate oracle
    UTIL_BBDD_TEST_ORACLE_URL=... UTIL_BBDD_TEST_ORACLE_TCPS_PORT=52484 \\
        python -m pytest tests/integration/test_oracle_tls_own_ca.py

Hecho comprobado con python-oracledb 26.2 (thin) y Oracle 23 Free: la comprobación del nombre
(``ssl_server_dn_match``) es de python-oracledb y compara el host con el CN y los SAN de tipo DNS, no con los de IP.
"""

from __future__ import annotations

import asyncio
import os

from pathlib import Path
from typing import Any

import pytest

from sqlalchemy import text
from sqlalchemy.engine import make_url

from util_bbdd import AsyncDatabaseManager, SyncDatabaseManager
from util_bbdd._core.exceptions import DatabaseException, InvalidArgumentError
from util_bbdd.factory.sqlalchemy_engine_factory import SQLAlchemyEngineFactory

URL_ENV = "UTIL_BBDD_TEST_ORACLE_URL"
PORT_ENV = "UTIL_BBDD_TEST_ORACLE_TCPS_PORT"
CA = Path(__file__).resolve().parents[2] / "build" / "bench_tls" / "ca.pem"
QUERY = "SELECT sys_context('userenv', 'network_protocol') FROM dual"

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(not os.environ.get(URL_ENV), reason=f"{URL_ENV} no definida"),
    pytest.mark.skipif(not os.environ.get(PORT_ENV), reason=f"{PORT_ENV} no definida"),
    pytest.mark.skipif(not CA.exists(), reason="sin CA del banco (scripts/bench_tls_certs.py)"),
]


def _params(**extra: Any) -> dict[str, Any]:
    url = make_url(os.environ[URL_ENV])
    return {
        "host": "localhost",
        "port": int(os.environ[PORT_ENV]),
        "user": url.username,
        "password": url.password,
        "service_name": url.query.get("service_name") or url.database or "FREEPDB1",
        "connect_timeout": 10,
        **extra,
    }


def _sync_protocol(params: dict[str, Any], use_pool: bool) -> str:
    manager = SyncDatabaseManager("oracle", params, use_pool=use_pool)
    try:
        connection = manager.get_connection()
        cursor = connection.cursor()
        cursor.execute(QUERY)
        protocol = str(cursor.fetchone()[0])
        cursor.close()
        if use_pool:
            manager.release_connection(connection)
        return protocol
    finally:
        manager.close()


async def _async_protocol(params: dict[str, Any], use_pool: bool) -> str:
    manager = AsyncDatabaseManager("oracle", params, use_pool=use_pool)
    await manager.init()
    try:
        connection = await manager.get_connection()
        with connection.cursor() as cursor:
            await cursor.execute(QUERY)
            protocol = str((await cursor.fetchone())[0])
        await manager.release_connection(connection)
        return protocol
    finally:
        await manager.close()


@pytest.mark.parametrize("use_pool", [False, True])
def test_sync_verify_full_with_own_ca(use_pool: bool) -> None:
    assert _sync_protocol(_params(tls_mode="verify-full", tls_ca=str(CA)), use_pool) == "tcps"


@pytest.mark.parametrize("use_pool", [False, True])
def test_async_verify_full_with_own_ca(use_pool: bool) -> None:
    assert asyncio.run(_async_protocol(_params(tls_mode="verify-full", tls_ca=str(CA)), use_pool)) == "tcps"


def test_engine_verify_full_with_own_ca() -> None:
    """El ``Engine`` de carga y volcado conecta con el ``creator`` nativo: también recibe la CA."""
    engine = SQLAlchemyEngineFactory.create_engine("oracle", _params(tls_mode="verify-full", tls_ca=str(CA)), "")
    try:
        with engine.connect() as connection:
            assert connection.execute(text(QUERY)).scalar_one() == "tcps"
    finally:
        engine.dispose()


def _with_dsn(template: str, **extra: Any) -> dict[str, Any]:
    params = _params(**extra)
    host, port, service = params.pop("host"), params.pop("port"), params.pop("service_name")
    return {**params, "dsn": template.format(host=host, port=port, service=service)}


def test_dsn_with_tcps_and_verify_full() -> None:
    """CON-2 (10.2.0): un ``dsn`` que pide TCPS sigue valiendo."""
    params = _with_dsn("tcps://{host}:{port}/{service}", tls_mode="verify-full", tls_ca=str(CA))
    assert _sync_protocol(params, use_pool=True) == "tcps"


@pytest.mark.parametrize("dsn", ["{host}:{port}/{service}", "tcps://{host}:{port}/{service}?ssl_server_dn_match=false"])
def test_dsn_weaker_than_verify_full_is_rejected(dsn: str) -> None:
    with pytest.raises(InvalidArgumentError, match="tls_mode=verify-full"):
        _sync_protocol(_with_dsn(dsn, tls_mode="verify-full", tls_ca=str(CA)), use_pool=True)


def test_verify_ca_skips_the_name_check() -> None:
    """``127.0.0.1`` solo está como SAN de IP, que python-oracledb no compara: ``verify-ca`` conecta."""
    assert _sync_protocol(_params(host="127.0.0.1", tls_mode="verify-ca", tls_ca=str(CA)), use_pool=False) == "tcps"


def test_verify_full_rejects_a_name_not_in_the_certificate() -> None:
    with pytest.raises(DatabaseException):
        _sync_protocol(_params(host="127.0.0.1", tls_mode="verify-full", tls_ca=str(CA)), use_pool=False)


def test_without_own_ca_the_system_store_rejects_the_server() -> None:
    with pytest.raises(DatabaseException):
        _sync_protocol(_params(tls_mode="verify-full"), use_pool=False)


def test_foreign_ca_is_rejected() -> None:
    certifi = pytest.importorskip("certifi")
    with pytest.raises(DatabaseException):
        _sync_protocol(_params(tls_mode="verify-ca", tls_ca=certifi.where()), use_pool=False)
