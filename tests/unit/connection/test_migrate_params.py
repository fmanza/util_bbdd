"""U-14.2 (G77/G79 de util_bbdd_web): ``migrate_conn_params`` y el rechazo de los nombres de 7.x.

El mapa es fijo y determinista: util_bbdd_web lo congela en su propia migración y lo compara con esta función.
La traducción TLS conserva el comportamiento efectivo de 7.2.1 con el driver de entonces.
"""

from __future__ import annotations

import pytest

from util_bbdd.connection import MigratedParams, build_conn_params, get_connection_spec, migrate_conn_params
from util_bbdd.connection.migrate_params import REMOVED, RENAMED
from util_bbdd.connection.spec import supported_db_types
from util_bbdd.exceptions import InvalidDatabaseType

pytestmark = pytest.mark.unit

NET = {"host": "h", "user": "u", "password": "p", "database": "d"}


def _codes(result: MigratedParams) -> list[str]:
    return [note.code for note in result.notes]


# --- el mapa -------------------------------------------------------------------------------------------------------


def test_every_engine_has_an_entry() -> None:
    assert set(RENAMED) == set(REMOVED) == set(supported_db_types())


@pytest.mark.parametrize("db_type", sorted(RENAMED))
def test_old_names_are_gone_and_new_names_exist(db_type: str) -> None:
    names = get_connection_spec(db_type).names
    assert not (set(RENAMED[db_type]) | set(REMOVED[db_type])) & names
    assert set(RENAMED[db_type].values()) <= names


@pytest.mark.parametrize("db_type", sorted(RENAMED))
def test_old_names_are_rejected_with_their_code(db_type: str) -> None:
    spec = get_connection_spec(db_type)
    for old, new in RENAMED[db_type].items():
        issue = spec.validate({old: "x"})[0]
        assert (issue.code, issue.params["param"], issue.params["replacement"]) == (
            "CONNECTION_PARAM_RENAMED",
            old,
            new,
        )
    for old in REMOVED[db_type]:
        assert spec.validate({old: "x"})[0].code == "CONNECTION_PARAM_REMOVED"


# --- renombrados y retirados ---------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("db_type", "old", "expected"),
    [
        ("postgresql", {"dbname": "x"}, {"database": "x"}),
        ("sqlserver", {"login_timeout": 5}, {"connect_timeout": 5}),
        ("sqlserver", {"timeout": 30}, {"query_timeout": 30}),
        ("sqlserver", {"sql_server_driver": "pyodbc"}, {"driver": "pyodbc"}),
        (
            "sqlserver",
            {"driver_name": "ODBC Driver 18 for SQL Server"},
            {"odbc_driver": "ODBC Driver 18 for SQL Server"},
        ),
        ("oracle", {"database": "S"}, {"service_name": "S"}),
        ("oracle", {"oracle_thick_mode": True}, {"oracle_client_mode": "thick"}),
        ("oracle", {"oracle_thick_mode": "false"}, {"oracle_client_mode": "thin"}),
        ("oracle", {"max_lifetime": 60}, {"pool_recycle": 60}),
        ("sqlite", {"timeout": 2.5}, {"lock_timeout": 2.5}),
        ("sqlite", {"filepath": "a.db"}, {"database": "a.db"}),
    ],
)
def test_renamed(db_type: str, old: dict[str, object], expected: dict[str, object]) -> None:
    result = migrate_conn_params(db_type, old)
    assert result.params == expected
    assert result.renamed == ((next(iter(old)), next(iter(expected))),)
    assert result.dropped == () and result.notes == ()


@pytest.mark.parametrize(
    ("db_type", "params"),
    [
        ("postgresql", {"options": "-c x=1", "target_session_attrs": "any", "tcp_keepalives_idle": 1}),
        ("mariadb", {"pool_name": "p"}),
        ("sqlserver", {"as_dict": True}),
        ("oracle", {"encoding": "UTF-8"}),
        ("sqlite", {"check_same_thread": False, "cached_statements": 9, "pool_size": 1}),
    ],
)
def test_removed(db_type: str, params: dict[str, object]) -> None:
    result = migrate_conn_params(db_type, params)
    assert result.params == {}
    assert result.dropped == tuple(name for name in REMOVED[db_type] if name in params)


def test_new_name_wins_over_old_with_a_note() -> None:
    result = migrate_conn_params("postgresql", {**NET, "dbname": "vieja"})
    assert result.params["database"] == "d"
    assert result.dropped == ("dbname",)
    assert _codes(result) == ["CONNECTION_PARAM_CONFLICT"]
    assert dict(result.notes[0].params) == {"db_type": "postgresql", "param": "dbname", "replacement": "database"}


def test_oracle_keeps_the_target_7x_used() -> None:
    result = migrate_conn_params("oracle", {"user": "u", "password": "p", "sid": "X", "database": "Y"})
    assert result.params == {"user": "u", "password": "p", "sid": "X"}
    assert _codes(result) == ["CONNECTION_PARAM_SUPERSEDED"]
    assert result.notes[0].params["replacement"] == "sid"


def test_current_params_pass_unchanged_and_untouched() -> None:
    params = {**NET, "tls_mode": "verify-full", "query_timeout": 5}
    result = migrate_conn_params("postgresql", params)
    assert result.params == params and result.params is not params
    assert result == MigratedParams(params=params, renamed=(), dropped=(), notes=())


def test_unknown_params_are_copied_for_validate_to_reject() -> None:
    assert migrate_conn_params("mysql", {"no_existe": 1}).params == {"no_existe": 1}


def test_unknown_engine() -> None:
    with pytest.raises(InvalidDatabaseType):
        migrate_conn_params("db2", {})


# --- TLS: comportamiento efectivo de 7.2.1 --------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("db_type", "old", "tls", "notes"),
    [
        ("postgresql", {"sslmode": "allow"}, {"tls_mode": "prefer"}, []),
        ("postgresql", {"sslmode": "verify-full"}, {"tls_mode": "verify-full"}, []),
        # 7.x: dict ``ssl`` de PyMySQL 2.x; con CA valida CA y host (comprobado contra MySQL 8.4)
        ("mysql", {"ssl_ca": "/ca"}, {"tls_ca": "/ca", "tls_mode": "verify-full"}, []),
        ("mysql", {"ssl_ca": "/ca", "ssl_verify_identity": False}, {"tls_ca": "/ca", "tls_mode": "verify-ca"}, []),
        ("mysql", {"ssl_ca": "/ca", "ssl_verify_cert": False}, {"tls_ca": "/ca", "tls_mode": "require"}, []),
        ("mysql", {"ssl_verify_cert": True}, {"tls_mode": "verify-ca"}, []),
        ("mysql", {"ssl_verify_identity": True}, {"tls_mode": "require"}, []),  # sin CA no comprobaba el host
        ("mysql", {"ssl_cert": "/c", "ssl_key": "/k"}, {"tls_cert": "/c", "tls_key": "/k", "tls_mode": "require"}, []),
        ("mysql", {"ssl_verify_cert": False}, {"tls_mode": "require"}, []),
        ("mysql", {"ssl_ca": None}, {"tls_ca": None}, []),  # sin valor: PREFERRED, el valor por defecto de 8.0.0
        ("mariadb", {"ssl": True}, {"tls_mode": "require"}, []),
        ("mariadb", {"ssl": False}, {"tls_mode": "disable"}, []),
        # 7.x: con CA, MariaDB validaba salvo ssl_verify_cert=False (y aiomysql comprueba también el host)
        ("mariadb", {"ssl_ca": "/ca"}, {"tls_ca": "/ca", "tls_mode": "verify-ca"}, []),
        ("mariadb", {"ssl_ca": "/ca", "ssl_verify_cert": False}, {"tls_ca": "/ca", "tls_mode": "require"}, []),
        ("sqlserver", {"encryption": "off"}, {"tls_mode": "disable"}, []),
        ("sqlserver", {"encryption": "optional", "trust_cert": True}, {"tls_mode": "prefer"}, []),
        ("sqlserver", {"encryption": "mandatory", "trust_cert": True}, {"tls_mode": "require"}, []),
        (
            "sqlserver",
            {"encryption": "mandatory", "sql_server_driver": "pyodbc"},
            {"tls_mode": "verify-full", "driver": "pyodbc"},
            [],
        ),
        ("sqlserver", {"encryption": "mandatory"}, {"tls_mode": "require"}, ["TLS_VALIDATION_DRIVER_DEFINED"]),
        ("oracle", {"protocol": "tcps"}, {"tls_mode": "verify-full"}, []),
        ("oracle", {"protocol": "tcp"}, {"tls_mode": "disable"}, []),
    ],
)
def test_tls(db_type: str, old: dict[str, object], tls: dict[str, object], notes: list[str]) -> None:
    result = migrate_conn_params(db_type, old)
    assert result.params == tls
    assert _codes(result) == notes


@pytest.mark.parametrize(
    ("old", "mode", "notes"),
    [
        # 7.x: con solo la ruta, OracleConnection.connect y el pool activaban el Instant Client («modo legacy»).
        ({"oracle_client_path": "/ic"}, "thick", ["ORACLE_CLIENT_MODE_EFFECTIVE"]),
        ({"oracle_client_path": "/ic", "oracle_thick_mode": False}, "thick", ["ORACLE_CLIENT_MODE_EFFECTIVE"]),
        ({"oracle_client_path": "/ic", "oracle_thick_mode": True}, "thick", []),
        ({"oracle_thick_mode": False}, "thin", []),
        ({"oracle_client_path": "", "oracle_thick_mode": False}, "thin", []),
        ({"oracle_client_path": "/ic", "oracle_client_mode": "thin"}, "thin", []),  # ya de 8.0: no se toca
    ],
)
def test_oracle_client_mode_is_the_effective_one(old: dict[str, object], mode: str, notes: list[str]) -> None:
    base = {"user": "u", "password": "p", "host": "h", "service_name": "S"}
    result = migrate_conn_params("oracle", {**base, **old})
    assert result.params.get("oracle_client_mode") == mode
    assert "oracle_thick_mode" not in result.params
    assert _codes(result) == notes
    assert migrate_conn_params("oracle", result.params).params == result.params  # idempotente
    if mode == "thick":
        assert get_connection_spec("oracle").validate(result.params) == ()


def test_notes_never_carry_values() -> None:
    result = migrate_conn_params("mysql", {"password": "s3cr3t", "ssl_ca": "/secreto/ca.pem"})
    assert "s3cr3t" not in repr(result.notes) and "/secreto" not in repr(result.notes)


# --- determinismo e idempotencia -------------------------------------------------------------------------------------

LEGACY: dict[str, dict[str, object]] = {
    "postgresql": {**NET, "dbname": "x", "sslmode": "require", "options": "-c a=1", "pool_size": 3},
    "mysql": {**NET, "ssl_ca": "/ca", "ssl_verify_cert": True, "read_timeout": 5},
    "mariadb": {**NET, "ssl": True, "ssl_ca": "/ca", "pool_name": "p"},
    "sqlserver": {**NET, "sql_server_driver": "pyodbc", "encryption": "mandatory", "timeout": 30, "as_dict": 1},
    "oracle": {"user": "u", "password": "p", "database": "S", "protocol": "tcps", "max_lifetime": 60},
    "sqlite": {"filepath": "a.db", "timeout": 3, "check_same_thread": False},
    "hsqldb": {"user": "u", "jdbc_url": "jdbc:hsqldb:mem:x", "jdbc_jar": "/h.jar"},
}


@pytest.mark.parametrize("db_type", sorted(LEGACY))
def test_migrated_params_are_valid_and_build(db_type: str) -> None:
    params = migrate_conn_params(db_type, LEGACY[db_type]).params
    assert get_connection_spec(db_type).validate(params) == ()
    build_conn_params(db_type, **params)


@pytest.mark.parametrize("db_type", sorted(LEGACY))
def test_idempotent_and_deterministic(db_type: str) -> None:
    first = migrate_conn_params(db_type, LEGACY[db_type])
    assert migrate_conn_params(db_type, LEGACY[db_type]) == first
    again = migrate_conn_params(db_type, first.params)
    assert again == MigratedParams(params=first.params, renamed=(), dropped=(), notes=())


def test_input_is_not_modified() -> None:
    params = dict(LEGACY["sqlserver"])
    migrate_conn_params("sqlserver", params)
    assert params == LEGACY["sqlserver"]
