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
        # Varias encajan: solo cuenta una, y decide el servidor
        (["GRANT SELECT, EXECUTE ON `a%`.* TO `u`@`%`", "GRANT SELECT ON `app`.* TO `u`@`%`"], True, False),
        # Dos concesiones para la misma base se suman (usuario y rol activo)
        (["GRANT SELECT ON `app`.* TO `u`@`%`", "GRANT EXECUTE ON `app`.* TO `r`@`%`"], True, True),
        # Revocado en parte (MySQL, partial_revokes)
        (["GRANT SELECT, EXECUTE ON *.* TO `u`@`%`", "REVOKE SELECT ON `app`.* FROM `u`@`%`"], False, False),
        (["GRANT SELECT, EXECUTE ON *.* TO `u`@`%`", "REVOKE SELECT ON `other`.* FROM `u`@`%`"], True, True),
        # Formato que no se reconoce: ante la duda, incompleto
        (["ALGO NUEVO"], False, False),
    ],
)
def test_mysql_grants(grants: list[str], tables: bool, routines: bool) -> None:
    assert mysql_visibility(grants, "app") == SchemaVisibility(tables, routines)


def test_mysql_wildcards_are_literal_with_partial_revokes() -> None:
    grants = ["GRANT ALL PRIVILEGES ON `a%`.* TO `u`@`%`"]
    assert mysql_visibility(grants, "app") == COMPLETE
    assert mysql_visibility(grants, "app", wildcards=False) == UNKNOWN
    assert mysql_visibility(grants, "a%", wildcards=False) == COMPLETE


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


def test_sqlserver(monkeypatch: pytest.MonkeyPatch) -> None:
    answers = {"HAS_PERMS_BY_NAME": [(1, 0)], "sys.foreign_keys": [("t2", "fk1")]}
    inspector = _inspector(monkeypatch, "sqlserver", answers)
    assert schema_visibility(inspector, "dbo") == SchemaVisibility(True, False, (("t2", "fk1"),))
    del answers["sys.foreign_keys"]  # sin FKs no se consultan
    assert schema_visibility(inspector, None, foreign_keys=False) == SchemaVisibility(True, False)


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
    ("partial", "expected"), [([], COMPLETE), ([("x", "OFF")], COMPLETE), ([("x", "ON")], UNKNOWN)]
)
def test_mysql(monkeypatch: pytest.MonkeyPatch, partial: list[tuple[str, str]], expected: SchemaVisibility) -> None:
    answers = {"partial_revokes": partial, "SHOW GRANTS": [("GRANT ALL PRIVILEGES ON `AP_`.* TO `u`@`%`",)]}
    assert schema_visibility(_inspector(monkeypatch, "mysql", answers), None) == expected


def test_failure_is_not_taken_as_complete(monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture) -> None:
    answers = {"SHOW": OperationalError("sql", {}, Exception("secreto"))}
    assert schema_visibility(_inspector(monkeypatch, "mariadb", answers), "app") == UNKNOWN
    assert "OperationalError" in caplog.text
    assert "secreto" not in caplog.text


def test_engines_that_show_everything(monkeypatch: pytest.MonkeyPatch) -> None:
    assert schema_visibility(inspect(create_engine("sqlite://")), None) == COMPLETE
    assert schema_visibility(MagicMock(), "app") == COMPLETE  # Inspector simulado
    assert schema_visibility(_inspector(monkeypatch, "postgresql", {}), "app") == COMPLETE
