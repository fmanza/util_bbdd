"""``metadata.visibility`` (10.5.0): si las listas del catálogo están completas para el usuario que las lee.

Los permisos reales de cada motor: ``tests/integration/test_comparar_hidden_objects.py``.
"""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any
from unittest.mock import MagicMock

import pytest

from sqlalchemy import create_engine, inspect
from sqlalchemy.engine import Engine
from sqlalchemy.exc import OperationalError

from util_bbdd.metadata import visibility
from util_bbdd.metadata.visibility import (
    COMPLETE,
    UNKNOWN,
    SchemaVisibility,
    mysql_visibility,
    schema_visibility,
)

pytestmark = pytest.mark.unit


@pytest.mark.parametrize(
    ("grants", "tables", "routines"),
    [
        (["GRANT USAGE ON *.* TO `u`@`%`"], False, False),
        (["GRANT SELECT ON `app`.* TO `u`@`%`"], True, False),
        (["GRANT SELECT, EXECUTE ON `app`.* TO `u`@`%`"], True, True),
        (["GRANT ALL PRIVILEGES ON `app`.* TO `u`@`%` WITH GRANT OPTION"], True, True),
        (["GRANT SELECT ON *.* TO `u`@`%`"], True, True),
        (["GRANT EXECUTE ON `other`.* TO `u`@`%`"], False, False),
        # Objetos sueltos: el catálogo solo enseña esos
        (["GRANT SELECT ON `app`.`t` TO `u`@`%`", "GRANT EXECUTE ON PROCEDURE `app`.`p` TO `u`@`%`"], False, False),
        (["GRANT `r`@`%` TO `u`@`%`", "GRANT PROXY ON ''@'%' TO 'root'@'localhost'"], False, False),
        # Comodines en el nombre de la base
        (["GRANT SELECT ON `a%`.* TO `u`@`%`"], True, False),
        (["GRANT SELECT ON `ap_`.* TO `u`@`%`"], True, False),
        (["GRANT SELECT ON `ap\\_`.* TO `u`@`%`"], False, False),
        # Varias encajan: solo cuenta la que no lleva comodines; entre dos con comodines, no se sabe
        (["GRANT SELECT, EXECUTE ON `a%`.* TO `u`@`%`", "GRANT SELECT ON `app`.* TO `u`@`%`"], True, False),
        (["GRANT EXECUTE ON `a%`.* TO `u`@`%`", "GRANT ALL PRIVILEGES ON `app`.* TO `u`@`%`"], True, True),
        (["GRANT EXECUTE ON `a%`.* TO `u`@`%`", "GRANT SELECT ON `ap%`.* TO `u`@`%`"], False, False),
        # Dos concesiones para la misma base se suman (usuario y rol activo)
        (["GRANT SELECT ON `app`.* TO `u`@`%`", "GRANT EXECUTE ON `app`.* TO `r`@`%`"], True, True),
        # Revocado en parte (MySQL, partial_revokes)
        (["GRANT SELECT, EXECUTE ON *.* TO `u`@`%`", "REVOKE SELECT ON `app`.* FROM `u`@`%`"], False, True),
        (["GRANT SELECT ON *.* TO `u`@`%`", "REVOKE SELECT ON `app`.* FROM `u`@`%`"], False, False),
        (["GRANT SELECT, EXECUTE ON *.* TO `u`@`%`", "REVOKE ALL PRIVILEGES ON `app`.* FROM `u`@`%`"], False, False),
        (["GRANT ALL PRIVILEGES ON *.* TO `u`@`%`", "REVOKE DROP ON `app`.* FROM `u`@`%`"], False, False),
        (["GRANT SELECT, EXECUTE ON *.* TO `u`@`%`", "REVOKE SELECT ON `other`.* FROM `u`@`%`"], True, True),
        # Formato que no se reconoce: ante la duda, incompleto
        (["ALGO NUEVO"], False, False),
    ],
)
def test_mysql_grants(grants: list[str], tables: bool, routines: bool) -> None:
    sees = mysql_visibility(grants, "app")
    assert (sees.tables, sees.routines) == (tables, routines)


@pytest.mark.parametrize(
    ("grant", "columns", "full_tables"),
    [
        ("SELECT ON `app`.*", True, set()),
        ("SELECT ON *.*", True, set()),
        ("DELETE ON `app`.*", False, set()),  # enseña la tabla, sin sus columnas
        ("SELECT, DELETE ON `app`.`t`", False, {"t"}),
        ("DELETE ON `app`.`t`", False, set()),
        ("SELECT (`a`, `b`) ON `app`.`t`", False, set()),
        ("SELECT (`a`, `x)y`), INSERT ON `app`.`t`", False, {"t"}),
        ("SELECT ON `other`.`t`", False, set()),
    ],
)
def test_mysql_columns(grant: str, columns: bool, full_tables: set[str]) -> None:
    sees = mysql_visibility([f"GRANT {grant} TO `u`@`%`"], "app")
    assert (sees.columns, sees.full_tables) == (columns, full_tables)


def test_mysql_ignores_case_only_if_the_server_does() -> None:
    grants = ["GRANT ALL PRIVILEGES ON `appdb`.* TO `u`@`%`"]
    assert mysql_visibility(grants, "AppDb", ignore_case=True) == COMPLETE
    assert not mysql_visibility(grants, "AppDb").tables
    table = ["GRANT SELECT ON `app`.`myt` TO `u`@`%`"]
    assert mysql_visibility(table, "app", ignore_case=True).sees_columns("MyT")
    assert not mysql_visibility(table, "app").sees_columns("MyT")


def test_mysql_wildcards_are_literal_with_partial_revokes() -> None:
    grants = ["GRANT ALL PRIVILEGES ON `a%`.* TO `u`@`%`"]
    assert mysql_visibility(grants, "app") == COMPLETE
    assert not mysql_visibility(grants, "app", wildcards=False).tables
    assert mysql_visibility(grants, "a%", wildcards=False) == COMPLETE
    escaped = ["GRANT ALL PRIVILEGES ON `app\\_x`.* TO `u`@`%`"]
    assert mysql_visibility(escaped, "app_x", wildcards=False) == COMPLETE


def test_mysql_quoted_names() -> None:
    assert mysql_visibility(["GRANT ALL PRIVILEGES ON `a``b`.* TO `u`@`%`"], "a`b") == COMPLETE
    assert mysql_visibility(['GRANT ALL PRIVILEGES ON "app".* TO "u"@"%"'], "app") == COMPLETE  # ANSI_QUOTES


def _inspector(
    monkeypatch: pytest.MonkeyPatch, engine: str, answers: dict[str, Any], version: tuple[int, ...] = (19,)
) -> Any:
    """``Inspector`` cuyo catálogo responde ``answers``: ``{trozo del SQL: filas o excepción}``."""

    def fetch_all(sql: str, _params: Any) -> list[tuple[Any, ...]]:
        rows = next(rows for part, rows in answers.items() if part in sql)
        if isinstance(rows, Exception):
            raise rows
        return list(rows)

    source = SimpleNamespace(
        dialect=SimpleNamespace(name=engine, normalize_name=lambda name: name),
        executor=SimpleNamespace(fetch_all=fetch_all),
        current_schema=lambda: "APP",
    )
    monkeypatch.setattr(visibility, "catalog_source", lambda _inspector: source)
    return SimpleNamespace(bind=MagicMock(spec=Engine), dialect=SimpleNamespace(server_version_info=version))


def _sqlserver(
    monkeypatch: pytest.MonkeyPatch, granted: set[str], denies: tuple[Any, ...] = (None, None, 1)
) -> tuple[bool, bool]:
    answers = {
        "HAS_PERMS_BY_NAME": [tuple(int(p in granted) for p in visibility._MSSQL_ASKED)],
        "sys.database_permissions": [denies],
    }
    sees = schema_visibility(_inspector(monkeypatch, "sqlserver", answers), "dbo", foreign_keys=False)
    return sees.tables, sees.routines


def test_sqlserver_permissions(monkeypatch: pytest.MonkeyPatch) -> None:
    assert _sqlserver(monkeypatch, set()) == (False, False)
    assert _sqlserver(monkeypatch, {"SELECT"}) == (True, False)
    assert _sqlserver(monkeypatch, {"EXECUTE"}) == (False, False)  # sin las funciones que devuelven tablas
    assert _sqlserver(monkeypatch, {"SELECT", "EXECUTE"}) == (True, True)
    assert _sqlserver(monkeypatch, {"VIEW DEFINITION"}) == (True, True)


def test_sqlserver_denies(monkeypatch: pytest.MonkeyPatch) -> None:
    reader, admin = {"SELECT", "EXECUTE"}, {"VIEW DEFINITION"}
    assert _sqlserver(monkeypatch, admin, (1, 0, 1)) == (False, False)  # un objeto oculto
    assert _sqlserver(monkeypatch, reader, (0, 1, 1)) == (False, False)
    assert _sqlserver(monkeypatch, reader, (0, 0, 0)) == (False, False)  # DENY en la base o el servidor
    # El administrador ve los DENY de otros usuarios: no le afectan
    assert _sqlserver(monkeypatch, admin, (0, 1, 1)) == (True, True)


def test_sqlserver_hidden_foreign_keys(monkeypatch: pytest.MonkeyPatch) -> None:
    answers = {
        "HAS_PERMS_BY_NAME": [(1,) * 8],
        "sys.database_permissions": [(0, 0, 1)],
        "sys.foreign_keys": [("t2", "fk1")],
    }
    sees = schema_visibility(_inspector(monkeypatch, "sqlserver", answers), None)
    assert sees.hidden_fks == (("t2", "fk1"),)


@pytest.mark.parametrize(
    ("user", "privileges", "by_schema", "version", "expected", "hidden"),
    [
        ("APP", [], [], (19,), (True, True), False),
        ("U", ["CREATE SESSION"], [], (19,), (False, False), True),
        ("U", ["SELECT ANY TABLE"], [], (19,), (True, False), False),
        ("U", ["READ ANY TABLE", "EXECUTE ANY PROCEDURE"], [], (19,), (True, True), False),
        # Solo en este schema: una FK puede apuntar a otro
        ("U", [], ["SELECT ANY TABLE", "EXECUTE ANY PROCEDURE"], (23,), (True, True), True),
        # Antes de la 23 no existe la vista: no se consulta
        ("U", [], ["SELECT ANY TABLE"], (19,), (False, False), True),
    ],
)
def test_oracle(
    monkeypatch: pytest.MonkeyPatch,
    user: str,
    privileges: list[str],
    by_schema: list[str],
    version: tuple[int, ...],
    expected: tuple[bool, bool],
    hidden: bool,
) -> None:
    answers = {
        "SESSION_USER": [(user,)],
        "FROM session_privs": [(p,) for p in privileges],
        "all_constraints": [("T2", "FK1")],
        "session_schema_privs": [(p,) for p in by_schema],
    }
    if version < (23,):
        del answers["session_schema_privs"]
    sees = schema_visibility(_inspector(monkeypatch, "oracle", answers, version), "APP")
    assert sees == SchemaVisibility(*expected, (("T2", "FK1"),) if hidden else ())


@pytest.mark.parametrize(
    ("settings", "expected"),
    [
        ([], False),
        ([("partial_revokes", "OFF"), ("lower_case_table_names", "0")], False),
        ([("partial_revokes", "OFF"), ("lower_case_table_names", "1")], True),
        ([("partial_revokes", "ON"), ("lower_case_table_names", "1")], False),
    ],
)
def test_mysql_settings(monkeypatch: pytest.MonkeyPatch, settings: list[tuple[str, str]], expected: bool) -> None:
    answers = {"SHOW VARIABLES": settings, "SHOW GRANTS": [("GRANT ALL PRIVILEGES ON `ap_`.* TO `u`@`%`",)]}
    assert schema_visibility(_inspector(monkeypatch, "mysql", answers), None).tables is expected


@pytest.mark.parametrize(("engine", "is_mariadb"), [("mariadb", False), ("mysql", True)])
@pytest.mark.parametrize(
    ("grant", "hidden"),
    [
        ("SELECT ON `app`.*", ()),  # se leen de SHOW CREATE TABLE (10.8.0)
        ("SELECT ON `app`.`t`", ()),
        ("SELECT (`id`) ON `app`.`t`", (("t", "fk2"),)),
    ],
)
def test_mariadb_foreign_keys_without_actions(
    monkeypatch: pytest.MonkeyPatch, engine: str, is_mariadb: bool, grant: str, hidden: tuple[tuple[str, str], ...]
) -> None:
    """También con una URL ``mysql+pymysql://`` hacia un MariaDB."""
    answers = {
        "SHOW VARIABLES": [],
        "SHOW GRANTS": [(f"GRANT {grant} TO `u`@`%`",)],
        "KEY_COLUMN_USAGE": [("t", "fk1"), ("t", "fk2")],
        "REFERENTIAL_CONSTRAINTS": [("t", "fk1")],
    }
    inspector = _inspector(monkeypatch, engine, answers)
    inspector.dialect.is_mariadb = is_mariadb
    assert schema_visibility(inspector, "app").hidden_fks == hidden


def test_failure_is_not_taken_as_complete(monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture) -> None:
    answers = {"SHOW": OperationalError("sql", {}, Exception("secreto"))}
    assert schema_visibility(_inspector(monkeypatch, "mariadb", answers), "app") == UNKNOWN
    assert "OperationalError" in caplog.text
    assert "secreto" not in caplog.text


def test_engines_that_show_everything(monkeypatch: pytest.MonkeyPatch) -> None:
    assert schema_visibility(inspect(create_engine("sqlite://")), None) == COMPLETE
    assert schema_visibility(MagicMock(), "app") == COMPLETE  # Inspector simulado
    assert schema_visibility(_inspector(monkeypatch, "postgresql", {}), "app") == COMPLETE
