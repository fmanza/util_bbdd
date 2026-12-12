"""U-T4 (G15 de util_bbdd_web): ``build_conn_params`` conserva los parámetros del catálogo (``get_connection_spec``)."""

from __future__ import annotations

import pytest

from util_bbdd.connection import ConnectionParamsManager, build_conn_params, get_connection_spec

pytestmark = pytest.mark.unit

PG = {"host": "h", "user": "u", "password": "p", "database": "d"}


def test_postgresql_tls_mode_survives() -> None:
    params = build_conn_params("postgresql", **PG, tls_mode="require", application_name="web")
    assert (params["tls_mode"], params["application_name"]) == ("require", "web")


@pytest.mark.parametrize("old", ["sslmode", "dbname"])
def test_renamed_values_are_rejected_with_the_new_name(old: str) -> None:
    """8.0.0: un nombre de 7.x falla con ``CONNECTION_PARAM_RENAMED`` y el nombre nuevo."""
    with pytest.raises(ValueError) as excinfo:
        build_conn_params("postgresql", **PG, **{old: "x"})
    error = excinfo.value
    assert getattr(error, "code", None) == "CONNECTION_PARAM_RENAMED"
    assert getattr(error, "params", {})["replacement"] in {"tls_mode", "database"}


def test_removed_values_are_rejected() -> None:
    with pytest.raises(ValueError) as excinfo:
        build_conn_params("postgresql", **PG, target_session_attrs="any")
    assert getattr(excinfo.value, "code", None) == "CONNECTION_PARAM_REMOVED"


@pytest.mark.parametrize(
    ("db_type", "base", "extra"),
    [
        ("mysql", PG, {"tls_mode": "verify-full", "tls_ca": "/ca.pem", "read_timeout": 5}),
        ("mariadb", PG, {"tls_mode": "verify-ca", "tls_ca": "/ca.pem", "init_command": "SET x=1", "autocommit": True}),
        ("sqlserver", PG, {"tls_mode": "require", "connect_timeout": 5, "query_timeout": 30}),
        (
            "oracle",
            {"user": "u", "password": "p", "service_name": "S"},
            {"tls_mode": "verify-full", "oracle_client_mode": "thick", "oracle_client_path": "/ic"},
        ),
        ("hsqldb", {"user": "u", "jdbc_url": "jdbc:hsqldb:mem:x", "jdbc_jar": "/h.jar"}, {"connection_properties": {}}),
        ("sqlite", {"database": "x.db"}, {"close_timeout": 3}),
    ],
)
def test_declared_optionals_survive(db_type: str, base: dict, extra: dict) -> None:
    params = build_conn_params(db_type, **base, **extra)
    assert {key: params[key] for key in extra} == extra


def test_none_values_are_dropped() -> None:
    params = build_conn_params("postgresql", **PG, tls_mode=None)
    assert "tls_mode" not in params


def test_undeclared_values_are_rejected() -> None:
    """8.0.0: un parámetro que el motor no tiene ya no se descarta en silencio."""
    with pytest.raises(ValueError, match="no_existe") as excinfo:
        build_conn_params("postgresql", **PG, no_existe=1)
    assert getattr(excinfo.value, "code", None) == "CONNECTION_PARAM_UNKNOWN"


def test_oracle_dsn_still_wins_over_the_split_destination() -> None:
    params = build_conn_params("oracle", user="u", password="p", dsn="h:1521/S", host="otro", port=1)
    assert params["dsn"] == "h:1521/S"
    assert not {"host", "port", "sid", "service_name", "database"} & set(params)


def test_builder_defaults_are_not_overridden() -> None:
    params = build_conn_params("sqlserver", **PG, port=14330)
    assert params["port"] == 14330 and params["driver"] == "pymssql"


def test_prepared_params_keep_tls_mode() -> None:
    """El camino del manager ya conservaba los opcionales; sigue igual."""
    prepared = ConnectionParamsManager.prepare_and_validate("postgresql", {**PG, "tls_mode": "disable"})
    assert prepared["tls_mode"] == "disable"
    assert get_connection_spec("postgresql").names >= set(prepared)
