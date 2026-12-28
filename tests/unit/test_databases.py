"""Bases de datos del servidor: lista, permisos y opciones de creación, sin servidor (10.0.0, L1 y L8)."""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock

import pytest

from util_bbdd import AsyncDatabaseManager, SyncDatabaseManager
from util_bbdd.audit import MemoryAuditSink
from util_bbdd.exceptions import DatabaseOperationError, InvalidArgumentError
from util_bbdd.metadata import CatalogSource
from util_bbdd.metadata.catalog_registry import get_catalog_dialect
from util_bbdd.metadata.databases import build_databases, creation_options_sql, databases_sql
from util_bbdd.migrate import create_database, database_creation_options

pytestmark = pytest.mark.unit

ENGINES = ("mariadb", "mysql", "postgresql", "sqlserver")


# ─── L1: lista y permiso por base ────────────────────────────────────────────


def _mysql(
    *names: str,
    everywhere: int = 0,
    patterns: Mapping[str, int] | None = None,
    role: str | None = None,
    partial: str | None = None,
) -> dict[str, bool | None]:
    rows = [
        [(name, "actual") for name in names],
        [(everywhere,)],
        list((patterns or {}).items()),
        [(role,)],
        [("partial_revokes", partial)] if partial else [],
    ]
    return {db.name: db.can_create for db in build_databases("mysql", rows)}


def test_mysql_permissions_follow_the_patterns() -> None:
    found = _mysql("zz_a", "zzxa", "otra", patterns={r"zz\_%": 1})
    assert found == {"zz_a": True, "zzxa": False, "otra": False}


def test_mysql_underscore_without_escape_is_a_wildcard() -> None:
    assert _mysql("zz_a", "zzxa", patterns={"zz_a": 1}) == {"zz_a": True, "zzxa": True}


def test_mysql_does_not_guess() -> None:
    assert _mysql("a", role="`lectura`@`%`") == {"a": None}
    assert _mysql("a", patterns={"a": 0, "%": 1}) == {"a": None}  # decide la concesión más concreta
    assert _mysql("a", everywhere=1, partial="ON") == {"a": None}
    assert _mysql("a", everywhere=1, partial="OFF", role="NONE") == {"a": True}
    assert _mysql("a", role="NONE") == {"a": False}


def test_mysql_system_databases() -> None:
    rows = [[("mysql", "x"), ("performance_schema", "x"), ("x", "x")], [(1,)], [], [(None,)], []]
    system, virtual, own = build_databases("mariadb", rows)
    assert (system.system, system.can_create) == (True, True)
    assert (virtual.system, virtual.can_create) == (True, False)
    assert (own.system, own.current) == (False, True)


@pytest.mark.parametrize(
    ("current", "create", "schema", "expected"),
    [(True, False, True, True), (True, False, False, False), (False, False, True, None), (False, True, False, True)],
)
def test_postgresql_permissions(current: bool, create: bool, schema: bool, expected: bool | None) -> None:
    (db,) = build_databases("postgresql", [[("a", current, False, create, schema)]])
    assert db.can_create is expected


@pytest.mark.parametrize(
    ("row", "expected"),
    [
        ((1, 1, 1, 0), True),
        ((1, 1, None, 0), True),
        ((1, 0, 0, 0), False),
        ((1, 0, 1, 0), True),
        ((0, 0, None, 0), False),
        ((1, 0, None, 0), None),
        ((None, None, None, 0), None),
        ((1, 1, 1, 1), False),
    ],
)
def test_sqlserver_permissions(row: tuple[Any, ...], expected: bool | None) -> None:
    current = row[2] is not None
    (db,) = build_databases("sqlserver", [[("a", int(current), 0, *row)]])
    assert db.can_create is expected


def test_engines_without_several_databases_give_an_empty_list(tmp_path: Path) -> None:
    assert [databases_sql(engine) for engine in ("oracle", "sqlite", "hsqldb")] == [(), (), ()]
    with SyncDatabaseManager("sqlite", {"database": str(tmp_path / "a.db")}) as manager:
        assert manager.get_databases() == []


@pytest.mark.asyncio
async def test_async_manager(tmp_path: Path) -> None:
    pytest.importorskip("aiosqlite")
    async with AsyncDatabaseManager("sqlite", {"database": str(tmp_path / "a.db")}) as manager:
        assert await manager.get_databases() == []


@pytest.mark.parametrize("engine", ENGINES)
def test_the_queries_have_nothing_the_drivers_would_replace(engine: str) -> None:
    for sql in (*databases_sql(engine), *creation_options_sql(engine)):
        assert "%" not in sql
        assert "::" not in sql


# ─── L8: crear la base ───────────────────────────────────────────────────────

_MYSQL_OPTIONS: dict[str, list[tuple[Any, ...]]] = {
    "USER_PRIVILEGES": [(1,)],
    "SCHEMA_PRIVILEGES": [],
    "CURRENT_ROLE": [(None,)],
    "partial_revokes": [],
    "CHARACTER_SETS": [("latin1", "latin1_swedish_ci", 1), ("utf8mb3", "utf8mb3_general_ci", 3),
                       ("utf8mb4", "utf8mb4_uca1400_ai_ci", 4)],
    "APPLICABILITY": [("latin1_swedish_ci", "latin1", "latin1_swedish_ci"), ("utf8mb3_bin", "utf8mb3", "utf8mb3_bin"),
                      ("uca1400_ai_ci", "utf8mb4", "utf8mb4_uca1400_ai_ci"), ("uca1400_ai_ci", None, None)],
    "@@character_set_server": [("utf8mb4", "utf8mb4_uca1400_ai_ci")],
}  # fmt: skip
_ANSWERS: dict[str, dict[str, list[tuple[Any, ...]]]] = {
    "mariadb": _MYSQL_OPTIONS,
    "mysql": _MYSQL_OPTIONS,
    "postgresql": {
        "pg_roles": [(True,)],
        "generate_series": [("UTF8",), ("LATIN1",), ("SQL_ASCII",), ("SJIS",), ("",)],
        "pg_collation": [("C", ""), ("en_US.utf8", "UTF8")],
        "template1": [("UTF8", "en_US.utf8", "170011")],
    },
    "sqlserver": {
        "HAS_PERMS": [(1, 1)],
        "fn_helpcollations": [("Latin1_General_CI_AS",), ("Modern_Spanish_CI_AS",)],
        "SERVERPROPERTY": [("Latin1_General_CI_AS",)],
    },
}


class Server:
    """Destino que responde a las lecturas y guarda (o rechaza) la sentencia de creación."""

    def __init__(self, engine: str, error: str | None = None, **answers: list[tuple[Any, ...]]) -> None:
        self.answers = {**_ANSWERS[engine], **answers}
        self.sent: list[str] = []
        self.error = error
        self.metadata_source = CatalogSource(get_catalog_dialect(engine), self, source_id="x")
        self.engine = MagicMock()
        connection = self.engine.connect.return_value.execution_options.return_value.__enter__.return_value
        connection.exec_driver_sql.side_effect = self.run

    def run(self, sql: str) -> None:
        self.sent.append(sql)
        if self.error:
            raise RuntimeError(self.error)

    def get_sqlalchemy_engine(self) -> Any:
        return self.engine

    def fetch_all(self, sql: str, params: Mapping[str, Any]) -> list[tuple[Any, ...]]:
        if ":name" in sql:
            return [("cs", "co")] if params["name"] else []
        return next(rows for key, rows in self.answers.items() if key in sql)


def test_options_of_mariadb_have_the_full_names() -> None:
    options = database_creation_options(Server("mariadb"))
    assert options.can_create is True
    assert options.charsets == ("latin1", "utf8mb3", "utf8mb4")
    assert [(c.name, c.charset) for c in options.collations if c.default] == [
        ("latin1_swedish_ci", "latin1"),
        ("utf8mb4_uca1400_ai_ci", "utf8mb4"),
    ]
    assert (options.default_charset, options.default_collation) == ("utf8mb4", "utf8mb4_uca1400_ai_ci")


@pytest.mark.parametrize(
    ("answers", "expected"),
    [
        ({"USER_PRIVILEGES": [(0,)]}, False),
        ({"USER_PRIVILEGES": [(0,)], "SCHEMA_PRIVILEGES": [("zz%", 1)]}, None),
        ({"USER_PRIVILEGES": [(0,)], "SCHEMA_PRIVILEGES": [("zz%", 0)]}, False),
        ({"USER_PRIVILEGES": [(0,)], "CURRENT_ROLE": [("r",)]}, None),
    ],
)
def test_permission_to_create_databases_in_mysql(answers: dict[str, Any], expected: bool | None) -> None:
    assert database_creation_options(Server("mysql", **answers)).can_create is expected


def test_postgresql_does_not_offer_client_only_encodings() -> None:
    options = database_creation_options(Server("postgresql"))
    assert options.charsets == ("LATIN1", "SQL_ASCII", "UTF8")
    assert [(c.name, c.charset) for c in options.collations] == [("C", None), ("en_US.utf8", "UTF8")]


@pytest.mark.parametrize(
    ("engine", "options", "expected"),
    [
        ("mariadb", {}, "CREATE DATABASE `b`"),
        ("mariadb", {"charset": "LATIN1"}, "CREATE DATABASE `b` CHARACTER SET latin1"),
        ("mysql", {"collation": "utf8_bin"}, "CREATE DATABASE `b` CHARACTER SET utf8mb3 COLLATE utf8mb3_bin"),
        ("mysql", {"charset": "utf8"}, "CREATE DATABASE `b` CHARACTER SET utf8mb3"),
        ("sqlserver", {}, "CREATE DATABASE [b]"),
        ("sqlserver", {"collation": "modern_spanish_ci_as"}, "CREATE DATABASE [b] COLLATE Modern_Spanish_CI_AS"),
        ("postgresql", {}, 'CREATE DATABASE "b"'),
        ("postgresql", {"charset": "utf8"}, "CREATE DATABASE \"b\" TEMPLATE template0 ENCODING 'UTF8'"),
        (
            "postgresql",
            {"charset": "LATIN1", "collation": "C"},
            "CREATE DATABASE \"b\" TEMPLATE template0 ENCODING 'LATIN1' LOCALE_PROVIDER libc LC_COLLATE 'C' LC_CTYPE 'C'",
        ),
    ],
)
def test_the_statement(engine: str, options: dict[str, str], expected: str) -> None:
    server = Server(engine)
    created = create_database(server, "b", **options)
    assert server.sent == [expected] == [created.statement]
    assert (created.charset, created.collation) == ("cs", "co")  # lo que dice el servidor


def test_locale_provider_only_since_postgresql_15() -> None:
    server = Server("postgresql", template1=[("UTF8", "C", "140001")])
    assert "LOCALE_PROVIDER" not in create_database(server, "b", collation="C").statement


@pytest.mark.parametrize(
    ("engine", "options", "code"),
    [
        ("mariadb", {"charset": "latin1", "collation": "utf8mb4_uca1400_ai_ci"}, "COMBINATION_INVALID"),
        ("postgresql", {"charset": "LATIN1", "collation": "en_US.utf8"}, "COMBINATION_INVALID"),
        ("postgresql", {"charset": "LATIN1"}, "COMBINATION_INVALID"),  # la configuración regional del servidor es UTF8
        ("sqlserver", {"charset": "utf8"}, "CHARSET_UNKNOWN"),
        ("mariadb", {"charset": "utf8mb4; DROP DATABASE x"}, "CHARSET_UNKNOWN"),
        ("mariadb", {"collation": "x' OR 1"}, "COLLATION_UNKNOWN"),
        ("postgresql", {"collation": "C' ; DROP"}, "COLLATION_UNKNOWN"),
    ],
)
def test_an_impossible_choice_sends_nothing(engine: str, options: dict[str, str], code: str) -> None:
    server = Server(engine)
    with pytest.raises(InvalidArgumentError) as raised:
        create_database(server, "b", **options)
    assert raised.value.code == f"MIGRATE_DATABASE_{code}"
    assert server.sent == []


@pytest.mark.parametrize("engine", ENGINES)
@pytest.mark.parametrize(
    "name", ["", " ", "a b", "a`b", 'a"b', "a]b", "a;b", "a'b", "a.b", "1a", "-a", "ñ", "a\n", "a" * 200, None]
)
def test_a_bad_name_sends_nothing(engine: str, name: Any) -> None:
    server = Server(engine)
    with pytest.raises(InvalidArgumentError) as raised:
        create_database(server, name)
    assert raised.value.code == "MIGRATE_DATABASE_NAME_INVALID"
    assert server.sent == []


def test_oracle_is_not_supported() -> None:
    target = MagicMock()
    target.metadata_source = CatalogSource(get_catalog_dialect("oracle"), MagicMock(), source_id="x")
    with pytest.raises(InvalidArgumentError) as raised:
        create_database(target, "b")
    assert raised.value.code == "MIGRATE_DATABASE_ENGINE_UNSUPPORTED"


@pytest.mark.parametrize(
    ("engine", "error", "code"),
    [
        ("mysql", "(1007, \"Can't create database 'b'; database exists\")", "EXISTS"),
        ("mariadb", "(1044, \"Access denied for user\")", "NOT_ALLOWED"),
        ("sqlserver", "(1801, b\"Database 'b' already exists\")", "EXISTS"),
        ("sqlserver", "(262, b'CREATE DATABASE permission denied')", "NOT_ALLOWED"),
        ("sqlserver", "(5123, b'disk')", "CREATE_FAILED"),
    ],
)  # fmt: skip
def test_the_answer_of_the_server_has_a_code(engine: str, error: str, code: str) -> None:
    sink = MemoryAuditSink()
    with pytest.raises(DatabaseOperationError) as raised:
        create_database(Server(engine, error), "b", audit_sink=sink)
    assert raised.value.code == f"MIGRATE_DATABASE_{code}"
    assert [(e.status, e.operation, e.target) for e in sink.events()] == [("failed", "CREATE_DATABASE", "b")]


class DriverError(Exception):
    """Error de un driver, con el código donde lo ponga cada uno."""

    def __init__(self, *args: Any, **fields: Any) -> None:
        super().__init__(*args)
        self.__dict__.update(fields)


@pytest.mark.parametrize(
    ("engine", "name", "error", "code"),
    [
        ("mysql", "ventas-1007", DriverError(1044, "Access denied to database 'ventas-1007'"), "NOT_ALLOWED"),
        ("mysql", "ventas-1044", DriverError("1007 (HY000): existe 'ventas-1044'", errno=1007), "EXISTS"),
        ("mariadb", "ventas-1007", DriverError("Access denied to 'ventas-1007'", errno=1044), "NOT_ALLOWED"),
        ("sqlserver", "ventas-1801", DriverError(262, b"denied in database 'ventas-1801'"), "NOT_ALLOWED"),
        ("sqlserver", "ventas-1801", DriverError("(262) denied in 'ventas-1801'"), "NOT_ALLOWED"),
        ("postgresql", "ventas-42P04", DriverError("denied to 'ventas-42P04'", sqlstate="42501"), "NOT_ALLOWED"),
        ("postgresql", "b", DriverError("existe", pgcode="42P04"), "EXISTS"),
    ],
)  # fmt: skip
def test_the_name_of_the_database_is_not_an_error_code(engine: str, name: str, error: Exception, code: str) -> None:
    server = Server(engine)
    connection = server.engine.connect.return_value.execution_options.return_value.__enter__.return_value
    connection.exec_driver_sql.side_effect = error
    with pytest.raises(DatabaseOperationError) as raised:
        create_database(server, name)
    assert raised.value.code == f"MIGRATE_DATABASE_{code}"


def test_without_permission_nothing_is_sent() -> None:
    server = Server("postgresql", pg_roles=[(False,)])
    with pytest.raises(DatabaseOperationError) as raised:
        create_database(server, "b")
    assert raised.value.code == "MIGRATE_DATABASE_NOT_ALLOWED"
    assert server.sent == []


def test_a_broken_audit_does_not_hide_the_new_database() -> None:
    sink = MagicMock()
    sink.write.side_effect = OSError("disco lleno")
    assert create_database(Server("mysql"), "b", audit_sink=sink).name == "b"
