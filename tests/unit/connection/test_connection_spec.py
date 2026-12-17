"""U-14.1 (G78 de util_bbdd_web): catálogo tipado de parámetros de conexión (``get_connection_spec``, 8.0.0)."""

from __future__ import annotations

import json

from typing import Any, get_args

import pytest

from util_bbdd import SyncDatabaseManager
from util_bbdd._core.i18n import CATALOG_ROOT
from util_bbdd.connection import (
    ConnectionParamsManager,
    ParamKind,
    build_conn_params,
    get_connection_spec,
)
from util_bbdd.connection.spec import GroupCode, ParamType, supported_db_types
from util_bbdd.exceptions import InvalidDatabaseType

pytestmark = pytest.mark.unit

ENGINES = SyncDatabaseManager.get_supported_db_types()

BASE: dict[str, dict[str, Any]] = {
    "mariadb": {"host": "h", "user": "u", "password": "p", "database": "d"},
    "mysql": {"host": "h", "user": "u", "password": "p", "database": "d"},
    "postgresql": {"host": "h", "user": "u", "password": "p", "database": "d"},
    "oracle": {"user": "u", "password": "p", "service_name": "ORCL"},
    "sqlserver": {"host": "h", "user": "u", "password": "p", "database": "d"},
    "sqlite": {"database": ":memory:"},
    "hsqldb": {"user": "SA", "jdbc_url": "jdbc:hsqldb:mem:t", "jdbc_jar": "hsqldb.jar"},
}


def test_every_engine_has_a_spec() -> None:
    assert set(supported_db_types()) == set(ENGINES) == set(BASE)


@pytest.mark.parametrize("db_type", ENGINES)
@pytest.mark.parametrize("locale", ["es", "en"])
def test_every_param_is_complete(db_type: str, locale: str) -> None:
    spec = get_connection_spec(db_type, locale=locale)  # type: ignore[arg-type]

    assert spec.params, db_type
    assert spec.names == ConnectionParamsManager.allowed_keys(db_type)
    for param in spec.params:
        assert param.group in get_args(GroupCode)
        assert param.type in get_args(ParamType)
        assert param.kind in get_args(ParamKind), param.name
        assert param.label and param.help, (db_type, param.name)
        assert (param.type == "enum") == bool(param.options), param.name
        if param.required:
            assert param.default is None and param.level == "basic"
    assert [g.code for g in spec.groups] == [c for c in get_args(GroupCode) if c in {p.group for p in spec.params}]


def test_texts_have_the_same_keys_in_both_languages() -> None:
    es = json.loads((CATALOG_ROOT / "es" / "connection.json").read_text(encoding="utf-8"))
    en = json.loads((CATALOG_ROOT / "en" / "connection.json").read_text(encoding="utf-8"))
    assert set(es) == set(en)


def test_labels_follow_the_locale() -> None:
    assert get_connection_spec("postgresql", locale="en").param("password").label == "Password"
    assert get_connection_spec("postgresql", locale="es").param("password").label == "Contraseña"
    assert get_connection_spec("postgresql", locale="en").groups[0].label == "Target"


def test_spec_is_cached_and_immutable() -> None:
    spec = get_connection_spec("mysql")
    assert spec is get_connection_spec(" MySQL ", locale="es")
    with pytest.raises(AttributeError):
        spec.db_type = "x"  # type: ignore[misc]


def test_unknown_engine_and_locale() -> None:
    with pytest.raises(InvalidDatabaseType):
        get_connection_spec("db2")
    with pytest.raises(ValueError, match="fr"):
        get_connection_spec("mysql", locale="fr")  # type: ignore[arg-type]


@pytest.mark.parametrize("db_type", ENGINES)
def test_base_params_are_valid(db_type: str) -> None:
    assert get_connection_spec(db_type).validate(BASE[db_type]) == ()


def test_defaults_come_from_the_configs() -> None:
    spec = get_connection_spec("postgresql")
    assert (spec.param("port").default, spec.param("pool_size").default) == (5432, 5)
    assert spec.param("close_timeout").default == 10.0


def test_odbc_driver_sin_default_porque_se_resuelve_al_conectar() -> None:
    """G83 (util_bbdd_web): sin ``odbc_driver`` se usa el driver ODBC más reciente instalado (``resolve_odbc_driver``);
    ``FALLBACK_ODBC_DRIVER`` de la config es solo el respaldo y el catálogo no debe publicarlo como valor por defecto."""
    spec = get_connection_spec("sqlserver")
    assert spec.param("odbc_driver").default is None
    assert spec.effective({}, "odbc_driver") is None


@pytest.mark.parametrize(
    ("params", "code"),
    [
        ({"user": "u"}, "CONNECTION_PARAM_MISSING"),
        ({**BASE["postgresql"], "port": "x"}, "CONNECTION_PARAM_NOT_INTEGER"),
        ({**BASE["postgresql"], "port": 0}, "CONNECTION_PARAM_BELOW_MINIMUM"),
        ({**BASE["postgresql"], "port": 70000}, "CONNECTION_PARAM_ABOVE_MAXIMUM"),
        ({**BASE["postgresql"], "keepalives": "quizá"}, "CONNECTION_PARAM_NOT_BOOLEAN"),
        ({**BASE["postgresql"], "tls_mode": "always"}, "CONNECTION_PARAM_INVALID"),
        ({**BASE["postgresql"], "sslmode": "require"}, "CONNECTION_PARAM_RENAMED"),
        ({**BASE["postgresql"], "options": "-c x=1"}, "CONNECTION_PARAM_REMOVED"),
        ({**BASE["postgresql"], "no_existe": 1}, "CONNECTION_PARAM_UNKNOWN"),
    ],
)
def test_validate_codes(params: dict[str, Any], code: str) -> None:
    assert code in [issue.code for issue in get_connection_spec("postgresql").validate(params)]


def test_none_and_empty_count_as_missing() -> None:
    issues = get_connection_spec("postgresql").validate({**BASE["postgresql"], "host": " ", "tls_mode": None})
    assert [(i.code, i.params["param"]) for i in issues] == [("CONNECTION_PARAM_MISSING", "host")]


def test_oracle_one_of_and_requires() -> None:
    spec = get_connection_spec("oracle")
    none = spec.validate({"user": "u", "password": "p"})
    assert [i.code for i in none] == ["CONNECTION_PARAMS_ONE_OF"]
    two = spec.validate({"user": "u", "password": "p", "sid": "X", "service_name": "S"})
    assert two[0].params["present"] == ["service_name", "sid"]
    thick = spec.validate({**BASE["oracle"], "oracle_client_mode": "thick"})
    assert [(i.code, i.params["params"]) for i in thick] == [("CONNECTION_PARAM_REQUIRES", ["oracle_client_path"])]
    verify_ca_thick = spec.validate(
        {**BASE["oracle"], "oracle_client_mode": "thick", "oracle_client_path": "/ic", "tls_mode": "verify-ca"}
    )
    assert [(i.code, i.params["param"]) for i in verify_ca_thick] == [("CONNECTION_PARAM_NOT_APPLICABLE", "tls_mode")]
    assert spec.validate({**BASE["oracle"], "tls_mode": "verify-ca"}) == ()  # thin por defecto


def test_oracle_tls_ca_only_applies_in_thin_mode() -> None:
    """``tls_ca`` (8.1.0) es un ``ssl_context`` del modo thin: el spec lo dice como lo dice la configuración."""
    spec = get_connection_spec("oracle")
    ca = {**BASE["oracle"], "tls_mode": "verify-full", "tls_ca": "ca.pem"}
    thick = spec.validate({**ca, "oracle_client_mode": "thick", "oracle_client_path": "/ic"})
    assert [(i.code, i.params["param"]) for i in thick] == [("CONNECTION_PARAM_NOT_APPLICABLE", "tls_ca")]
    assert spec.validate(ca) == ()  # thin por defecto
    assert spec.validate({**ca, "oracle_client_mode": "thin"}) == ()


def test_sqlserver_verify_full_and_odbc_driver_are_valid_for_any_driver() -> None:
    """El camino async siempre usa aioodbc: la restricción de pymssql se comprueba al conectar."""
    spec = get_connection_spec("sqlserver")
    assert spec.validate({**BASE["sqlserver"], "tls_mode": "verify-full", "odbc_driver": "X"}) == ()


def test_mysql_verify_full_requires_the_ca() -> None:
    issues = get_connection_spec("mysql").validate({**BASE["mysql"], "tls_mode": "verify-full"})
    assert [(i.code, i.params["params"]) for i in issues] == [("CONNECTION_PARAM_REQUIRES", ["tls_ca"])]


def test_check_raises_the_grouped_codes() -> None:
    with pytest.raises(ValueError) as missing:
        get_connection_spec("mysql").check({"host": "h"})
    assert missing.value.code == "CONNECTION_PARAMS_MISSING"  # type: ignore[attr-defined]
    assert missing.value.params["missing"] == ["user", "password", "database"]  # type: ignore[attr-defined]

    with pytest.raises(ValueError) as unknown:
        get_connection_spec("mysql").check({**BASE["mysql"], "a": 1, "b": 2})
    assert unknown.value.params["params"] == ["a", "b"]  # type: ignore[attr-defined]
    assert "tls_ca" in unknown.value.params["valid"]  # type: ignore[attr-defined]


def test_secret_values_never_reach_the_issues() -> None:
    issues = get_connection_spec("mysql").validate({**BASE["mysql"], "password": "s3cr3t", "port": "s3cr3t"})
    assert "s3cr3t" not in repr(issues)


def test_builder_and_manager_share_the_validation() -> None:
    params = {**BASE["postgresql"], "port": 0}
    with pytest.raises(ValueError) as built:
        build_conn_params("postgresql", **params)
    with pytest.raises(ValueError) as prepared:
        ConnectionParamsManager.prepare_and_validate("postgresql", params)
    assert built.value.code == prepared.value.code == "CONNECTION_PARAM_BELOW_MINIMUM"  # type: ignore[attr-defined]


def test_engine_info_has_no_connection_params() -> None:
    assert "connection_params" not in SyncDatabaseManager.get_db_type_info_static("postgresql")
