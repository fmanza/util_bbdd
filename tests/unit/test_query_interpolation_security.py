"""U-T7 (G18 de util_bbdd_web): todo parámetro interpolado con ``{nombre}`` se valida, no solo tabla/schema."""

from __future__ import annotations

import json
import sqlite3

from contextlib import closing
from decimal import Decimal
from pathlib import Path

import pytest

from util_bbdd.exceptions import QueryValidationError
from util_bbdd.query import QueryRegistry, QueryResolver
from util_bbdd.validators.base_validator import check_interpolated_params

pytestmark = pytest.mark.unit

TEMPLATE = "SELECT * FROM {tabla} WHERE estado = {estado} AND creado > :desde LIMIT {limite}"


@pytest.fixture
def resolver(tmp_path: Path) -> QueryResolver:
    queries = {engine: {"filtrar": TEMPLATE} for engine in ("postgresql", "sqlserver", "oracle", "sqlite")}
    path = tmp_path / "queries.json"
    path.write_text(json.dumps(queries), encoding="utf-8")
    return QueryResolver(QueryRegistry(path), db_type="postgresql")


@pytest.mark.parametrize(
    "estado",
    ["1; DROP TABLE x", "'a' OR 1=1", "a b", "x--", "x/*", 'a"b', True, float("nan"), ["a"]],
)
def test_unsafe_interpolated_values_are_rejected(resolver: QueryResolver, estado: object) -> None:
    with pytest.raises(QueryValidationError, match="'estado' is interpolated"):
        resolver.resolve("filtrar", {"tabla": "pedidos", "estado": estado, "limite": 10, "desde": "2024-01-01"})


@pytest.mark.parametrize("estado", ["", None])
def test_empty_values_are_rejected_as_required(resolver: QueryResolver, estado: object) -> None:
    with pytest.raises(QueryValidationError):  # lo rechaza antes el validador del motor (parámetro requerido)
        resolver.resolve("filtrar", {"tabla": "pedidos", "estado": estado, "limite": 10, "desde": "2024-01-01"})


@pytest.mark.parametrize("estado", ["ACTIVO", "dbo@x", "a$b#c", 7, -3, 2.5, Decimal("10.5")])
def test_identifiers_and_numbers_are_interpolated(resolver: QueryResolver, estado: object) -> None:
    resolved = resolver.resolve("filtrar", {"tabla": "pedidos", "estado": estado, "limite": 10, "desde": "x y'z"})
    assert f"estado = {estado} AND" in resolved.final_sql
    assert ":desde" in resolved.final_sql  # el valor de texto va por bind, sin validar ni interpolar


def test_only_fields_of_the_template_are_checked() -> None:
    assert check_interpolated_params("SELECT {a} FROM t WHERE b = :b", {"a": "col", "b": "'; DROP", "c": "x y"}) == []
    assert check_interpolated_params("SELECT {obj.attr}, {arr[0]}", {"obj": "a b", "arr": "ok"})[0].startswith(
        "Parameter 'obj'"
    )
    assert check_interpolated_params("SELECT {a:{b}}", {"a": 1, "b": "a b"})[0].startswith("Parameter 'b'")


def _resolver(tmp_path: Path, db_type: str, template: str) -> QueryResolver:
    path = tmp_path / "queries.json"
    path.write_text(json.dumps({db_type: {"q": template}}), encoding="utf-8")
    return QueryResolver(QueryRegistry(path), db_type=db_type)


@pytest.mark.parametrize(
    ("db_type", "name"),
    [
        ("mariadb", "database"),
        ("mysql", "tabla"),
        ("postgresql", "schema"),
        ("oracle", "esquema"),
        ("sqlserver", "schema"),
        ("hsqldb", "tabla"),
        ("sqlite", "table"),
    ],
)
def test_a_reserved_name_used_as_bind_is_a_value(tmp_path: Path, db_type: str, name: str) -> None:
    """``:tabla`` no entra en el texto del SQL: se rechazaba por no ser un identificador."""
    template = f"SELECT * FROM log WHERE objeto = :{name}"
    assert _resolver(tmp_path, db_type, template).resolve("q", {name: "mis datos; --"}).final_sql == template


@pytest.mark.parametrize(
    "template",
    [
        "SELECT * FROM {tabla} WHERE objeto = :tabla",
        "SELECT * FROM {tabla!s} WHERE objeto = %(tabla)s",
        "SELECT * FROM {tabla.x} WHERE objeto = :tabla",
        "SELECT {n:{tabla}} WHERE objeto = :tabla",
    ],
)
@pytest.mark.parametrize("db_type", ["mariadb", "mysql", "postgresql", "oracle", "sqlserver", "hsqldb", "sqlite"])
def test_a_name_that_is_also_interpolated_is_still_checked(tmp_path: Path, db_type: str, template: str) -> None:
    with pytest.raises(QueryValidationError):
        _resolver(tmp_path, db_type, template).resolve("q", {"n": 1, "tabla": "x; DROP TABLE y"})


def test_the_error_says_why(tmp_path: Path) -> None:
    with pytest.raises(QueryValidationError, match="Missing required parameter 'tabla'"):
        _resolver(tmp_path, "sqlite", "SELECT * FROM {tabla}").resolve("q", {})


def test_missing_parameter_keeps_its_error(resolver: QueryResolver) -> None:
    from util_bbdd.exceptions import QueryParameterError

    with pytest.raises((QueryParameterError, QueryValidationError)):
        resolver.resolve("filtrar", {"tabla": "pedidos", "limite": 1})


@pytest.mark.parametrize("value", [-5, -5.5, Decimal("-5")])
def test_a_negative_number_after_a_minus_is_not_a_comment(tmp_path: Path, value: object) -> None:
    """10.2.0 (COR-12): ``10--5`` comentaba el resto de la línea, ``WHERE`` incluido."""
    path = tmp_path / "queries.json"
    template = "SELECT x-{n} FROM (SELECT 1 AS i, 10 AS x UNION ALL SELECT 2, 20) AS t WHERE i-{n} > 1 AND i = {i}"
    path.write_text(json.dumps({"sqlite": {"resta": template}}), encoding="utf-8")
    sql = QueryResolver(QueryRegistry(path), db_type="sqlite").resolve("resta", {"n": value, "i": 1}).final_sql
    with closing(sqlite3.connect(":memory:")) as connection:
        assert connection.execute(sql).fetchall() == [(10 - float(str(value)),)]


@pytest.mark.parametrize(("value", "expected"), [(5, "10-5"), (-5, "10- -5"), ("col", "10-col")])
def test_only_the_negative_number_is_separated(resolver: QueryResolver, value: object, expected: str) -> None:
    assert resolver._interpolate_sql("10-{n}", {"n": value}) == expected
    assert resolver._interpolate_sql("a-{{n}} - {n}", {"n": value}) == f"a-{{n}} - {value}"


@pytest.mark.parametrize(
    "template",
    ["SELECT 'REF-{n}' AS v", "SELECT 'it''s-{n}'", 'SELECT 1 AS "c-{n}"', "SELECT `c-{n}`", "SELECT 1 /* a-{n} */"],
)
def test_quoted_text_and_comments_are_left_as_they_are(resolver: QueryResolver, template: str) -> None:
    """Dentro de comillas ``--`` no abre un comentario: el espacio cambiaba el valor."""
    assert resolver._interpolate_sql(template, {"n": -5}) == template.replace("{n}", "-5")
    assert resolver._interpolate_sql(f"{template}, x-{{n}}", {"n": -5}).endswith(", x- -5")


@pytest.mark.parametrize(
    "template",
    [
        "SELECT [cliente's], x-{n} FROM t WHERE c='a'",
        r"SELECT E'it\'s', x-{n} FROM t WHERE c='a'",
        "SELECT $$it's$$, x-{n} FROM t WHERE c='a'",
        "SELECT $a$it's$a$, x-{n} FROM t WHERE c='a'",
        "SELECT q'[it's]', x-{n} FROM t WHERE c='a'",
        "SELECT /* a /* b */ it's */ x-{n} FROM t WHERE c='a'",
        "SELECT a[1-{n}], x-{n} FROM t",
        "SELECT 1 -- it's\n, x-{n} FROM t WHERE c='a'",
        "SELECT x-{n}, 'sin cerrar",
    ],
)
def test_the_minus_is_separated_when_in_doubt(resolver: QueryResolver, template: str) -> None:
    """Un apóstrofo que solo entiende el motor no puede esconder el ``--`` que comentaría el resto de la línea."""
    assert "x- -5" in resolver._interpolate_sql(template, {"n": -5})
