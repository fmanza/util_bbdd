"""Bases de datos del servidor en los motores reales, con el usuario del banco y con uno limitado (10.0.0, L1 y L8).

Usa las variables de ``test_migrate_target_failures_e2e.py``. Todo lo que crea se llama ``zz_util_bbdd_migd*`` y se
borra al terminar.
"""

from __future__ import annotations

import os
import secrets

from collections.abc import Iterator

import pytest

from sqlalchemy import create_engine, make_url
from sqlalchemy.engine import Engine

from util_bbdd.exceptions import DatabaseOperationError, InvalidArgumentError
from util_bbdd.metadata import CatalogSource, ServerDatabase
from util_bbdd.migrate import create_database, database_creation_options

pytestmark = pytest.mark.integration

ENGINES = ("mysql", "mariadb", "postgresql", "sqlserver")
NEW, LIMITED = "zz_util_bbdd_migd_new", "zz_util_bbdd_migd_u"
QUOTES = {"mysql": "``", "mariadb": "``", "postgresql": '""', "sqlserver": "[]"}


def _url(engine: str) -> str:
    name = {"sqlserver": "MSSQL"}.get(engine, engine.upper())
    url = os.environ.get(f"UTIL_BBDD_TEST_{name}_URL")
    if not url:
        pytest.skip(f"UTIL_BBDD_TEST_{name}_URL no definida")
    return url


def _run(engine: Engine, *statements: str) -> None:
    with engine.connect().execution_options(isolation_level="AUTOCOMMIT") as connection:
        for statement in statements:
            connection.exec_driver_sql(statement)


@pytest.fixture(params=ENGINES)
def server(request: pytest.FixtureRequest) -> Iterator[tuple[str, Engine]]:
    name = str(request.param)
    engine = create_engine(_url(name))
    opening, closing = QUOTES[name]
    drop = f"DROP DATABASE IF EXISTS {opening}{NEW}{closing}"
    _run(engine, drop)
    yield name, engine
    engine.dispose()
    _run(engine, drop)
    engine.dispose()


def _databases(engine: Engine) -> dict[str, ServerDatabase]:
    return {db.name: db for db in CatalogSource.from_engine(engine).databases()}


def test_list_of_databases(server: tuple[str, Engine]) -> None:
    name, engine = server
    found = _databases(engine)
    assert [db.name for db in found.values() if db.current] == [engine.url.database]
    assert found[str(engine.url.database)].can_create is True
    assert not found[str(engine.url.database)].system or name == "sqlserver"
    assert NEW not in found
    create_database(engine, NEW)
    assert _databases(engine)[NEW] == ServerDatabase(NEW, False, False, True)


@pytest.mark.parametrize("chosen", ["nothing", "charset", "collation", "both"])
def test_the_new_database_has_what_was_chosen(server: tuple[str, Engine], chosen: str) -> None:
    name, engine = server
    options = database_creation_options(engine)
    charset, collation = {
        "postgresql": ("LATIN1", "C"),
        "sqlserver": (None, "Modern_Spanish_CI_AS"),
    }.get(name, ("latin1", "latin1_spanish_ci"))
    arguments: dict[str, str | None] = {}
    if chosen in ("charset", "both"):
        arguments["charset"] = "UTF8" if name == "postgresql" and chosen == "charset" else charset
    if chosen in ("collation", "both"):
        arguments["collation"] = collation

    created = create_database(engine, NEW, **arguments)

    expected_collation = arguments.get("collation")
    if expected_collation is None:
        given = arguments.get("charset")
        defaults = {c.charset: c.name for c in options.collations if c.default}
        expected_collation = defaults[given] if given and name in ("mysql", "mariadb") else options.default_collation
    assert created.collation == expected_collation
    if name == "sqlserver":
        assert created.charset is None
    elif arguments.get("charset"):
        assert created.charset == arguments["charset"]
    elif chosen == "nothing" or name == "postgresql":
        assert created.charset == options.default_charset
    else:
        assert created.charset == charset


def test_an_existing_database_is_not_touched(server: tuple[str, Engine]) -> None:
    name, engine = server
    collation = {"postgresql": "C", "sqlserver": "Modern_Spanish_CI_AS"}.get(name, "latin1_bin")
    first = create_database(engine, NEW, collation=collation)
    with pytest.raises(DatabaseOperationError) as raised:
        create_database(engine, NEW)
    assert raised.value.code == "MIGRATE_DATABASE_EXISTS"
    assert CatalogSource.from_engine(engine.execution_options()).databases()
    if name in ("mysql", "mariadb"):
        with engine.connect() as connection:
            row = connection.exec_driver_sql(f"SHOW CREATE DATABASE `{NEW}`").one()
        assert str(first.collation) in str(row[1])


def test_an_impossible_combination_creates_nothing(server: tuple[str, Engine]) -> None:
    name, engine = server
    charset, collation = {"postgresql": ("LATIN1", "en_US.utf8"), "sqlserver": ("utf8", "Modern_Spanish_CI_AS")}.get(
        name, ("latin1", "utf8mb4_bin")
    )
    with pytest.raises(InvalidArgumentError):
        create_database(engine, NEW, charset=charset, collation=collation)
    assert NEW not in _databases(engine)


@pytest.mark.parametrize("engine_name", ["postgresql", "sqlserver"])
def test_a_limited_user(engine_name: str) -> None:
    """PostgreSQL y SQL Server: usuario sin permiso para crear bases ni tablas y, después, con el de crear tablas."""
    admin = create_engine(_url(engine_name))
    password = "Zz9_" + secrets.token_hex(12)
    postgres = engine_name == "postgresql"
    drop_user = f"DROP {'ROLE' if postgres else 'LOGIN'} {LIMITED}"
    limited = create_engine(make_url(_url(engine_name)).set(username=LIMITED, password=password, database=NEW))
    _run(admin, f"DROP DATABASE IF EXISTS {NEW}")
    create_database(admin, NEW)
    try:
        if postgres:
            _run(admin, f"CREATE ROLE {LIMITED} LOGIN PASSWORD '{password}'")
        else:
            _run(admin, f"CREATE LOGIN {LIMITED} WITH PASSWORD = '{password}'")
            _run(admin, f"USE {NEW}; CREATE USER {LIMITED} FOR LOGIN {LIMITED}; USE master")
        assert _databases(limited)[NEW].can_create is False
        assert database_creation_options(limited).can_create is False
        with pytest.raises(DatabaseOperationError) as raised:
            create_database(limited, f"{NEW}2")
        assert raised.value.code == "MIGRATE_DATABASE_NOT_ALLOWED"
        assert f"{NEW}2" not in _databases(admin)
        limited.dispose()

        if postgres:
            _run(admin, f"GRANT CREATE ON DATABASE {NEW} TO {LIMITED}")
        else:
            _run(admin, f"USE {NEW}; ALTER ROLE db_ddladmin ADD MEMBER {LIMITED}; USE master")
        assert _databases(limited)[NEW].can_create is True
    finally:
        limited.dispose()
        admin.dispose()
        _run(admin, f"DROP DATABASE IF EXISTS {NEW}", drop_user)
        admin.dispose()


@pytest.fixture(params=["mysql", "mariadb"])
def some_names_user(request: pytest.FixtureRequest) -> Iterator[Engine]:
    """Usuario con ``CREATE`` solo en ``bench`` y ``zz_util_bbdd_%``.

    En el banco local ya lo es el de la URL, que no puede crear usuarios. En el CI la URL es de ``root``: se crea uno.
    """
    given = create_engine(_url(str(request.param)))
    if database_creation_options(given).can_create is not True:
        yield given
        given.dispose()
        return
    password = "Zz9_" + secrets.token_hex(12)
    limited = create_engine(make_url(_url(str(request.param))).set(username=LIMITED, password=password))
    _run(given, f"DROP USER IF EXISTS '{LIMITED}'@'%%'")
    try:
        _run(
            given,
            f"CREATE USER '{LIMITED}'@'%%' IDENTIFIED BY '{password}'",
            f"GRANT ALL PRIVILEGES ON `{given.url.database}`.* TO '{LIMITED}'@'%%'",
            f"GRANT ALL PRIVILEGES ON `zz\\_util\\_bbdd\\_%%`.* TO '{LIMITED}'@'%%'",
        )
        yield limited
    finally:
        limited.dispose()
        _run(given, f"DROP USER IF EXISTS '{LIMITED}'@'%%'")
        given.dispose()


def test_a_user_that_can_only_create_some_names(some_names_user: Engine) -> None:
    assert database_creation_options(some_names_user).can_create is None
    for name in ("migd_sin_permiso", "migd-1007"):  # 1007: el código de «ya existe», aquí en el nombre
        with pytest.raises(DatabaseOperationError) as raised:
            create_database(some_names_user, name)
        assert raised.value.code == "MIGRATE_DATABASE_NOT_ALLOWED"
