"""Traducción de expresiones sencillas entre motores (9.7.0): qué se admite y qué se rechaza."""

from __future__ import annotations

import pytest

from util_bbdd.migrate._predicates import ExpressionUse, translate_expression
from util_bbdd.migrate.ir.models import CanonicalColumn

pytest.importorskip("sqlglot")
pytestmark = pytest.mark.unit


def _column(name: str, target_type: str) -> CanonicalColumn:
    return CanonicalColumn(
        name=name,
        original_name=name,
        source_type="",
        target_type=target_type,
        nullable=True,
        default=None,
        is_primary_key=False,
        auto_increment=False,
        ordinal=1,
        comment="",
        warnings=[],
    )


def _translate(expression: str, source: str, target: str, use: ExpressionUse, **types: str) -> str | None:
    return translate_expression(expression, source, target, {n: _column(n, t) for n, t in types.items()}, use)


@pytest.mark.parametrize(
    ("expression", "source", "target", "expected"),
    [
        ("(n > 5)", "postgresql", "sqlserver", "[n] > 5"),
        ("((n > 0) AND (e IS NOT NULL))", "postgresql", "sqlserver", "[n] > 0 AND [e] IS NOT NULL"),
        ("(e IS NULL)", "postgresql", "sqlserver", "[e] IS NULL"),
        ("((e)::text = 'x'::text)", "postgresql", "sqlserver", "[e] = N'x'"),
        (
            "((e)::text = ANY ((ARRAY['a'::character varying, 'b'::character varying])::text[]))",
            "postgresql",
            "sqlserver",
            "[e] IN (N'a', N'b')",
        ),
        ("b", "postgresql", "sqlserver", "[b] = 1"),
        ("(NOT b)", "postgresql", "sqlserver", "[b] = 0"),
        ("(n = '-5'::integer)", "postgresql", "sqlserver", "[n] = -5"),
        ("([n]>=(1) AND [n]<(9))", "sqlserver", "postgresql", '"n" >= 1 AND "n" < 9'),
        ("([e]=N'it''s')", "sqlserver", "postgresql", "\"e\" = 'it''s'"),
        ("([e] IS NOT NULL)", "sqlserver", "postgresql", '"e" IS NOT NULL'),
        ("(NOT (e IS NULL))", "postgresql", "sqlserver", "[e] IS NOT NULL"),
        ("(NOT (e IS NOT NULL))", "postgresql", "sqlserver", None),
        # Fuera de la lista: nunca se copia el texto del origen
        ("(lower((e)::text) = 'x'::text)", "postgresql", "sqlserver", None),
        ("((n > 0) OR (n < -5))", "postgresql", "sqlserver", None),
        ("(e > 'x')", "postgresql", "sqlserver", None),
        ("(d > '2020-01-01'::date)", "postgresql", "sqlserver", None),
        ("(otra > 0)", "postgresql", "sqlserver", None),
        ("(e = 5)", "postgresql", "sqlserver", None),
        ("n > 0; DROP TABLE t", "postgresql", "sqlserver", None),
        ("(n > (SELECT 1))", "postgresql", "sqlserver", None),
        ("esto no es sql ((", "postgresql", "sqlserver", None),
    ],
)
def test_index_conditions(expression: str, source: str, target: str, expected: str | None) -> None:
    types = {"n": "INT", "e": "NVARCHAR(10)", "b": "BIT", "d": "DATE"}
    if target == "postgresql":
        types |= {"e": "VARCHAR(10)", "b": "BOOLEAN"}
    assert _translate(expression, source, target, "index", **types) == expected


def test_index_condition_on_a_boolean_or_long_column() -> None:
    assert _translate("([b]=(1))", "sqlserver", "postgresql", "index", b="BOOLEAN") == '"b" = TRUE'
    assert _translate("(e = 'x'::text)", "postgresql", "sqlserver", "index", e="NVARCHAR(MAX)") is None


@pytest.mark.parametrize(
    ("expression", "source", "target", "expected"),
    [
        ("CHECK (((n > 0) OR (n IS NULL)))", "postgresql", "mariadb", "(`n` > 0 OR `n` IS NULL)"),
        ("CHECK ((n > 0)) NOT VALID", "postgresql", "mariadb", None),
        ("(`n` between 1 and 5)", "mysql", "postgresql", 'CAST("n" AS NUMERIC) BETWEEN 1 AND 5'),
        ("(n BETWEEN SYMMETRIC 5 AND 1)", "postgresql", "mariadb", None),
        ("(`n` not between 1 and 5)", "mysql", "mariadb", "NOT (`n` BETWEEN 1 AND 5)"),
        ("n >= m", "oracle", "mysql", "`n` >= `m`"),
        ("n + m <= 100", "oracle", "sqlserver", "(CAST([n] AS DECIMAL(19,0)) + CAST([m] AS DECIMAL(19,0))) <= 100"),
        ("CHECK (((e)::text = 'x'::text))", "postgresql", "mysql", "`e` = 'x'"),
        ("(`e` = _utf8mb4\\'x\\')", "mysql", "mariadb", "`e` = 'x'"),
        # Sin escapar, como lo lee metadata/ desde la 10.7.0
        ("(`e` = _utf8mb4'x')", "mysql", "mariadb", "`e` = 'x'"),
        ("(`e` = _utf8mb4'it\\'s')", "mysql", "mariadb", "`e` = 'it''s'"),
        ("(`e` = _utf8mb4'')", "mysql", "mariadb", "`e` = ''"),
        ("(`e` in (_utf8mb4'x_utf8mb4',_utf8mb4'b'))", "mysql", "mariadb", "`e` IN ('x_utf8mb4', 'b')"),
        # Más estricto en el destino por mayúsculas: rechazaría filas válidas en el origen
        ("(`e` = _utf8mb4\\'x\\')", "mysql", "postgresql", None),
        ("([e]='x')", "sqlserver", "oracle", None),
        ("CHECK (((e)::text <> 'x'::text))", "postgresql", "mysql", None),
        # Oracle guarda '' como NULL
        ("CHECK (((e)::text <> ''::text))", "postgresql", "oracle", None),
        ("CHECK ((n / m) > 1)", "postgresql", "oracle", None),
    ],
)
def test_check_conditions(expression: str, source: str, target: str, expected: str | None) -> None:
    assert _translate(expression, source, target, "check", n="INT", m="INT", e="VARCHAR(10)") == expected


def test_oracle_names_go_in_upper_case_like_the_emitter() -> None:
    assert _translate("CHECK ((n > 0))", "postgresql", "oracle", "check", n="NUMBER(10,0)") == '"N" > 0'
    assert _translate("n > 0", "oracle", "postgresql", "check", N="INTEGER") == '"N" > 0'


@pytest.mark.parametrize(
    ("expression", "target", "expected"),
    [
        ("(a * b)", "mariadb", "(`a` * `b`)"),
        ("((a + 1) - b)", "mariadb", "((`a` + 1) - `b`)"),
        ("(a * b)", "sqlserver", "([a] * [b])"),
        ("(a * c)", "sqlserver", None),  # 18 + 25 dígitos: SQL Server recortaría decimales
        ("(a / b)", "mariadb", None),
        ("round(a, 2)", "mariadb", None),
        ("(a > b)", "mariadb", None),
        ("(a || t)", "mariadb", None),
    ],
)
def test_generated_columns(expression: str, target: str, expected: str | None) -> None:
    types = {"a": "DECIMAL(18,2)", "b": "DECIMAL(10,2)", "c": "DECIMAL(25,2)", "t": "VARCHAR(5)"}
    assert _translate(expression, "postgresql", target, "generated", **types) == expected
