"""``validate_read_only`` (7.1.0, util_bbdd_web G65): mismos casos que el guardián de la web."""

from __future__ import annotations

import pytest

pytest.importorskip("sqlglot")

from util_bbdd.exceptions import InvalidArgumentError  # noqa: E402
from util_bbdd.validators import validate_read_only  # noqa: E402

ENGINES = ["postgresql", "mysql", "mariadb", "oracle", "sqlserver", "sqlite"]

ALLOWED = [
    "SELECT 1",
    "select * from t where a = 'DROP TABLE x'",
    "SELECT a FROM t UNION SELECT b FROM u",
    "WITH c AS (SELECT 1 AS x) SELECT x FROM c",
    "SELECT * FROM t /* ; DELETE FROM t */",
    "SELECT count(*) FROM t GROUP BY a HAVING count(*) > 1 ORDER BY 1",
    "(SELECT 1)",
]

REJECTED = [
    "INSERT INTO t VALUES (1)",
    "UPDATE t SET a = 1",
    "DELETE FROM t",
    "DROP TABLE t",
    "CREATE TABLE x (a INT)",
    "ALTER TABLE t ADD c INT",
    "TRUNCATE TABLE t",
    "SELECT 1; DROP TABLE t",
    "SELECT 1; SELECT 2",
    "GRANT SELECT ON t TO u",
    "",
    "   ",
]


@pytest.mark.parametrize("engine", ENGINES)
@pytest.mark.parametrize("sql", ALLOWED)
def test_read_queries_are_allowed(engine: str, sql: str) -> None:
    validate_read_only(sql, engine)


@pytest.mark.parametrize("engine", ENGINES)
@pytest.mark.parametrize("sql", REJECTED)
def test_writes_and_multiple_statements_are_rejected(engine: str, sql: str) -> None:
    with pytest.raises(InvalidArgumentError) as raised:
        validate_read_only(sql, engine)
    assert raised.value.code.startswith("SQL_READ_ONLY_")
    assert isinstance(raised.value, ValueError)


@pytest.mark.parametrize(
    ("engine", "sql"),
    [
        ("postgresql", "WITH a AS (DELETE FROM t RETURNING *) SELECT * FROM a"),
        ("postgresql", "SELECT * FROM t FOR UPDATE"),
        ("postgresql", "COPY t TO STDOUT"),
        ("postgresql", "SET search_path TO x"),
        ("postgresql", "SELECT * INTO nueva FROM t"),
        ("sqlserver", "SELECT * INTO nueva FROM t"),
        ("sqlserver", "EXEC sp_who"),
        ("mysql", "SELECT * FROM t LOCK IN SHARE MODE"),
        ("mysql", "LOAD DATA INFILE 'x' INTO TABLE t"),
        ("oracle", "MERGE INTO t USING s ON (t.id = s.id) WHEN MATCHED THEN UPDATE SET t.a = s.a"),
        ("sqlite", "PRAGMA writable_schema = 1"),
        ("sqlite", "ATTACH DATABASE '/data/config.db' AS c"),
        ("postgresql", "BEGIN"),
        ("postgresql", "COMMIT"),
    ],
)
def test_evasions_are_rejected(engine: str, sql: str) -> None:
    with pytest.raises(InvalidArgumentError):
        validate_read_only(sql, engine)


@pytest.mark.parametrize("engine", ["mysql", "mariadb"])
@pytest.mark.parametrize(
    "sql",
    [
        "SELECT 1 /*!50000 INTO OUTFILE '/tmp/x'*/",
        "SELECT * FROM t /*!FOR UPDATE*/",
        "SELECT 1 /*M! INTO OUTFILE '/tmp/x'*/",
        "SELECT 1 /*M!100100 FOR UPDATE*/",
        "/*!50000 SELECT*/ 1",
        "SELECT 1 --1 /*!50000 INTO OUTFILE '/tmp/x'*/",
    ],
)
def test_executable_comments_are_rejected(engine: str, sql: str) -> None:
    """COR-04: sqlglot los descarta como comentarios y el servidor los ejecuta."""
    with pytest.raises(InvalidArgumentError) as raised:
        validate_read_only(sql, engine)
    assert raised.value.params == {"node": "ExecutableComment"}


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT 1 DELETE FROM t",
        "SELECT 'a' delete FROM t",
        "SELECT * FROM t SHUTDOWN",
        "SELECT * FROM t WHERE a = 1 COMMIT",
        "SELECT * FROM t x COMMIT",
        "SELECT * FROM (SELECT 1 a) CHECKPOINT",
        "SELECT CASE WHEN 1 = 1 THEN 1 END ROLLBACK",
        "SELECT 1 EXEC sp_who",
        "SELECT 1 DELETE t",
    ],
)
def test_second_sqlserver_statement_without_semicolon_is_rejected(sql: str) -> None:
    """COR-04: T-SQL no exige ``;`` y sqlglot leía la segunda sentencia como un alias."""
    with pytest.raises(InvalidArgumentError) as raised:
        validate_read_only(sql, "sqlserver")
    assert raised.value.code in {"SQL_READ_ONLY_FORBIDDEN_NODE", "SQL_READ_ONLY_PARSE_ERROR"}


@pytest.mark.parametrize(
    ("engine", "sql"),
    [
        ("sqlserver", 'SELECT 1 AS [DELETE], 2 AS "COMMIT" FROM [OPEN]'),
        ("sqlserver", "SELECT total importe FROM ventas v"),
        ("sqlserver", "SELECT 'DELETE' AS accion, abierto AS cierre FROM t -- COMMIT"),
        ("mysql", "SELECT '/*!50000 x*/' AS a"),
        ("mysql", "SELECT /*+ MAX_EXECUTION_TIME(1000) */ 1 /* nota */ -- !aviso"),
        ("oracle", "SELECT /*! no es ejecutable */ 1 FROM dual"),
        ("postgresql", "SELECT 1 AS delete"),
        ("PostgreSQL", "SELECT 1"),
        (" SQLServer ", "SELECT 1"),
    ],
)
def test_valid_queries_that_look_like_evasions(engine: str, sql: str) -> None:
    validate_read_only(sql, engine)


@pytest.mark.parametrize("sql", ["SELECT 'abc", 'SELECT "abc', "SELECT 1 /* sin cerrar"])
def test_unterminated_text_is_a_parse_error(sql: str) -> None:
    """Antes salía el ``TokenError`` de sqlglot."""
    with pytest.raises(InvalidArgumentError) as raised:
        validate_read_only(sql, "postgresql")
    assert raised.value.code == "SQL_READ_ONLY_PARSE_ERROR"


def test_codes_and_params() -> None:
    with pytest.raises(InvalidArgumentError) as raised:
        validate_read_only("SELECT 1", "hsqldb")
    assert raised.value.code == "SQL_READ_ONLY_ENGINE_UNSUPPORTED"
    assert raised.value.params == {"engine": "hsqldb"}

    with pytest.raises(InvalidArgumentError) as raised:
        validate_read_only("SELECT 1; SELECT 2", "sqlite")
    assert raised.value.code == "SQL_READ_ONLY_SINGLE_STATEMENT"
    assert raised.value.params == {"count": 2}

    with pytest.raises(InvalidArgumentError) as raised:
        validate_read_only("SELECT * FROM t FOR UPDATE", "postgresql")
    assert raised.value.code == "SQL_READ_ONLY_FORBIDDEN_NODE"
