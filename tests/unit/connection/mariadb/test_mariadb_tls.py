"""TLS en MariaDB: ``tls_mode`` (8.0.0) traducido a Connector/Python (sync) y a ``SSLContext`` (aiomysql).

Comportamiento de Connector/Python 1.1.14 (Connector/C 3.4.7) comprobado contra MariaDB 11.4: ``ssl_verify_cert``
solo no activa TLS (hace falta ``ssl=True``), ``ssl_ca`` sin ``ssl_verify_cert=True`` no exige la CA y no comprueba el
nombre del host (``verify-full`` solo en async).
"""

from __future__ import annotations

import logging
import ssl

from typing import Any

import pytest

from util_bbdd.connection._aiomysql import build_aiomysql_connect_kwargs
from util_bbdd.connection.config import MariaDBConnectionConfig, MariaDBPoolConfig
from util_bbdd.connection.mariadb.connection_mariadb import MariaDBConnection
from util_bbdd.connection.params import ConnectionParamsManager
from util_bbdd.exceptions import InvalidArgumentError

NET = {"host": "h", "user": "u", "password": "p", "database": "d"}
TLS_KEYS = {"ssl", "ssl_ca", "ssl_cert", "ssl_key", "ssl_verify_cert", "ssl_verify_identity"}


def _kwargs(**extra: Any) -> dict[str, Any]:
    return MariaDBConnectionConfig.from_params({**NET, **extra}).to_driver_kwargs()


def test_without_tls_options_driver_kwargs_are_unchanged() -> None:
    assert TLS_KEYS.isdisjoint(_kwargs())
    assert TLS_KEYS.isdisjoint(_kwargs(tls_mode="disable", tls_ca="ca.pem"))


def test_require_encrypts_without_verification() -> None:
    kwargs = _kwargs(tls_mode="require", tls_ca="ca.pem")
    assert (kwargs["ssl"], kwargs["ssl_verify_cert"], kwargs["ssl_ca"]) == (True, False, "ca.pem")
    assert "ssl_verify_identity" not in kwargs


def test_verify_ca_requires_the_ca() -> None:
    kwargs = _kwargs(tls_mode="verify-ca", tls_ca="ca.pem")
    assert (kwargs["ssl"], kwargs["ssl_verify_cert"]) == (True, True)  # sin esto el conector acepta una CA ajena


def test_verify_full_adds_the_host_check() -> None:
    assert _kwargs(tls_mode="verify-full", tls_ca="ca.pem")["ssl_verify_identity"] is True


def test_client_certificate() -> None:
    kwargs = _kwargs(tls_mode="require", tls_cert="c.pem", tls_key="k.pem")
    assert (kwargs["ssl"], kwargs["ssl_cert"], kwargs["ssl_key"]) == (True, "c.pem", "k.pem")


def test_prefer_is_not_a_mariadb_mode() -> None:
    with pytest.raises(InvalidArgumentError) as info:
        _kwargs(tls_mode="prefer")
    assert info.value.code == "CONNECTION_PARAM_INVALID"


def test_sync_connector_rejects_verify_full() -> None:
    with pytest.raises(InvalidArgumentError) as info:
        MariaDBConnection.connect({**NET, "tls_mode": "verify-full"})
    assert info.value.code == "CONNECTION_TLS_MODE_UNSUPPORTED"
    assert info.value.params["supported"] == ["disable", "require", "verify-ca"]


def test_pool_config_carries_tls() -> None:
    kwargs = MariaDBPoolConfig.from_params({**NET, "tls_mode": "require"}).to_driver_kwargs()
    assert kwargs["ssl"] is True


def test_tls_keys_are_accepted_by_whitelist() -> None:
    assert {"tls_mode", "tls_ca", "tls_cert", "tls_key"} <= ConnectionParamsManager.allowed_keys("mariadb")


# --- async (aiomysql) -------------------------------------------------------------------------------------------


async def _connect(host: str, ssl: Any = None, db: str | None = None, charset: str = "") -> None:  # firma mínima
    return None


def test_async_require_encrypts_without_verification(caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level(logging.WARNING):
        kwargs = build_aiomysql_connect_kwargs(_kwargs(tls_mode="require"), _connect)
    ctx = kwargs["ssl"]
    assert isinstance(ctx, ssl.SSLContext)
    assert ctx.verify_mode == ssl.CERT_NONE
    assert "sin verificar" in caplog.text


def test_async_verify_ca_with_ca_also_checks_the_host_as_in_7x() -> None:
    import certifi

    ctx = build_aiomysql_connect_kwargs(_kwargs(tls_mode="verify-ca", tls_ca=certifi.where()), _connect)["ssl"]
    assert (ctx.verify_mode, ctx.check_hostname) == (ssl.CERT_REQUIRED, True)


def test_async_verify_full_checks_the_host() -> None:
    import certifi

    ctx = build_aiomysql_connect_kwargs(_kwargs(tls_mode="verify-full", tls_ca=certifi.where()), _connect)["ssl"]
    assert (ctx.verify_mode, ctx.check_hostname) == (ssl.CERT_REQUIRED, True)


def test_async_verify_full_without_ca_checks_the_host_name() -> None:
    """CON-3: valida con las CA del sistema, y antes no comprobaba el nombre."""
    ctx = build_aiomysql_connect_kwargs(_kwargs(tls_mode="verify-full"), _connect)["ssl"]
    assert (ctx.verify_mode, ctx.check_hostname) == (ssl.CERT_REQUIRED, True)


def test_async_verify_ca_without_ca_only_checks_the_certificate() -> None:
    ctx = build_aiomysql_connect_kwargs(_kwargs(tls_mode="verify-ca"), _connect)["ssl"]
    assert (ctx.verify_mode, ctx.check_hostname) == (ssl.CERT_REQUIRED, False)


def test_async_without_tls_has_no_ssl() -> None:
    assert "ssl" not in build_aiomysql_connect_kwargs(_kwargs(), _connect)
