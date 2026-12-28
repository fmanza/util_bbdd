"""``validate_read_only`` (7.1.0, util_bbdd_web G65): mismos casos que el guardián de la web."""

from __future__ import annotations

import time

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


@pytest.mark.parametrize(
    ("sql", "node"),
    [
        ("SELECT * FROM OPENROWSET('SQLNCLI', 's', 'SELECT 1')", "OPENROWSET"),
        ("SELECT * FROM openquery(s, 'SELECT 1')", "OPENQUERY"),
        ("SELECT * FROM OPENDATASOURCE('SQLNCLI', 's').d.dbo.t", "OPENDATASOURCE"),
        ("WITH c AS (SELECT * FROM OPENQUERY(s, 'SELECT 1')) SELECT * FROM c", "OPENQUERY"),
    ],
)
def test_sqlserver_external_sources_are_rejected(sql: str, node: str) -> None:
    """util_bbdd_web G106: leen de otro servidor o de un fichero, y pueden ejecutar escrituras allí."""
    with pytest.raises(InvalidArgumentError) as raised:
        validate_read_only(sql, "sqlserver")
    assert raised.value.params == {"node": node}


@pytest.mark.parametrize("number", ["1", "0x1", "0xFF", "1.5", ".5", "1e1", "$1", "€1", "€", "£2.5"])
def test_sqlserver_statement_glued_to_a_number_is_rejected(number: str) -> None:
    """SQL Server lee ``0x1SELECT 2`` como dos sentencias; sqlglot, como un nombre."""
    with pytest.raises(InvalidArgumentError):
        validate_read_only(f"SELECT {number}SHUTDOWN", "sqlserver")
    validate_read_only(f"SELECT {number} AS a", "sqlserver")


@pytest.mark.parametrize(
    "call",
    [
        "dblink('c', 'SELECT 1')",
        "public.dblink_exec('c', 'x')",
        "\"dblink\"('c', 'x')",
        "U&\"dblin\\006b\"('c', 'x')",
        "PG_READ_FILE('PG_VERSION')",
        "pg_ls_waldir()",
        "pg_catalog.pg_terminate_backend(1)",
        "set_config('statement_timeout', '0', false)",
        "pg_try_advisory_xact_lock(1)",
        "pg_stat_reset()",
        "pg_backup_start('x')",
        "pg_logical_slot_get_changes('s', NULL, NULL)",
        "query_to_xml('SELECT 1', true, true, '')",
        "lo_export(1, '/tmp/x')",
    ],
)
@pytest.mark.parametrize("sql", ["SELECT {}", "SELECT 1 FROM t WHERE EXISTS (SELECT {})", "SELECT * FROM {} AS f"])
def test_postgresql_functions_outside_the_transaction_are_rejected(sql: str, call: str) -> None:
    """util_bbdd_web G107: una transacción de solo lectura no las frena."""
    with pytest.raises(InvalidArgumentError) as raised:
        validate_read_only(sql.format(call), "postgresql")
    assert raised.value.code == "SQL_READ_ONLY_FORBIDDEN_NODE"


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT * FROM crosstab('SELECT a, b, c FROM t') AS x(a text, b text)",
        "SELECT * FROM connectby('t', 'id', 'padre', '1', 0) AS x(id text, padre text, nivel int)",
    ],
)
def test_postgresql_functions_that_run_sql_from_a_text_are_rejected(sql: str) -> None:
    with pytest.raises(InvalidArgumentError):
        validate_read_only(sql, "postgresql")


@pytest.mark.parametrize(
    ("engine", "sql"),
    [
        ("postgresql", "SELECT dblink, set_config FROM pg_read_file"),
        ("postgresql", "SELECT 'pg_read_file(1)' AS a -- dblink('x')"),
        ("postgresql", "SELECT pg_size_pretty(pg_database_size('d')), pg_stat_get_db_temp_files(1), pg_backend_pid()"),
        ("postgresql", "SELECT * FROM pg_get_replication_slots()"),
        ("postgresql", "SELECT mi_dblink(1)"),
        ("mysql", "SELECT set_config(1)"),
        ("sqlserver", "SELECT [OPENQUERY] FROM [OPENROWSET]"),
        ("sqlserver", "SELECT 'OPENQUERY(s, 1)' AS a FROM t WITH (NOLOCK)"),
        ("sqlserver", "SELECT TOP 5 0xFF, 1e3, $1, .5, N'ñ' FROM #tmp t WHERE x IN (1.5, 2)"),
        ("sqlserver", "SELECT @@VERSION, @x, dbo.f(1), t1.c1 FROM a INNER MERGE JOIN t1 ON 1 = 1"),
        ("sqlserver", "SELECT 1 AS dump, 2 AS load"),
        ("sqlserver", "SELECT N'ñ😀' AS [0x1PRINT], \"1a\" AS [], [a]]b] FROM [$1c]"),
        ("sqlserver", "SELECT $IDENTITY, $ROWGUID, 0x, $1.5 FROM t"),
    ],
)
def test_names_that_look_like_forbidden_functions_are_allowed(engine: str, sql: str) -> None:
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


def _node(sql: str, engine: str) -> object:
    with pytest.raises(InvalidArgumentError) as raised:
        validate_read_only(sql, engine)
    return raised.value.params.get("node", raised.value.code)


@pytest.mark.parametrize("engine", ["mysql", "mariadb"])
@pytest.mark.parametrize(
    "sql",
    [
        "SELECT 'a\\' INTO OUTFILE '/tmp/x' -- '",
        'SELECT 1 AS "a\\" INTO OUTFILE \'/tmp/x\' -- "',
        "SELECT 'a\\' /*! INTO OUTFILE '/tmp/x' */ -- '",
        "SELECT 'a\\', 1.INTO OUTFILE '/tmp/x' -- '",
        "SELECT 'a\\', 1e5INTO OUTFILE '/tmp/x' -- '",
        "SELECT 'a\\' FROM t FOR UPDATE -- '",
        "SELECT 'a\\' FROM t FOR SHARE -- '",
        "SELECT 'a\\'; DROP TABLE t -- '",
        "SELECT 'a\\'; DROP TABLE t; SELECT 'b'",
        "SELECT 'a\\', LOAD_FILE('/x') -- '",
    ],
)
def test_mysql_operations_with_another_sql_mode_are_rejected(engine: str, sql: str) -> None:
    """Con ``NO_BACKSLASH_ESCAPES`` o ``ANSI_QUOTES`` el texto acaba antes de lo que lee sqlglot."""
    _node(sql, engine)


@pytest.mark.parametrize("engine", ["mysql", "mariadb"])
@pytest.mark.parametrize(
    "call", ["LOAD_FILE('/x')", "load_file /**/ ('/x')", "`load_file`('/x')", "\"load_file\"('/x')"]
)
def test_mysql_server_files_are_rejected(engine: str, call: str) -> None:
    _node(f"SELECT {call}", engine)
    assert str(_node("SELECT LOAD_FILE('/x') FROM t", engine)).lower() == "load_file"


@pytest.mark.parametrize("engine", ["mysql", "mariadb"])
@pytest.mark.parametrize(
    "sql",
    [
        "SELECT 'it\\'s; into the update', a FROM t",
        "SELECT 'it\\'s', 'it''s', 'C:\\\\' FROM t",
        "SELECT 'SELECT 1 INTO OUTFILE', \"for update; x\" FROM t -- into\nWHERE a = 1 # into",
        "SELECT `into`, t.into, into_date, load_file FROM t /* into outfile */",
        "SELECT a--1, 5 - -1, 1e3, 0xFF, .5 FROM t",
        "SELECT '/*! texto */', a -- it's\nFROM t",
    ],
)
def test_mysql_texts_that_look_like_operations_are_allowed(engine: str, sql: str) -> None:
    validate_read_only(sql, engine)


@pytest.mark.parametrize(
    ("sql", "node"),
    [
        ("SELECT 'a\\'', pg_read_file(chr(80)) -- '", "pg_read_file"),
        ("SELECT 'a\\'', \"dblink\"(chr(99)) -- '", "dblink"),
        ("SELECT 'a\\''; DROP TABLE t; -- '", ";"),
        ("SELECT 'a\\'' INTO nueva FROM t -- '", "INTO"),
        ("SELECT 'a\\'' FROM t FOR UPDATE -- '", "UPDATE"),
        ("SELECT 'a\\'' FROM t FOR NO KEY UPDATE -- '", "UPDATE"),
        ("SELECT 'a\\'' FROM t FOR KEY SHARE -- '", "FOR KEY"),
        ("SELECT 'a\\'' /* a /* b */ */ -- '", "NestedComment"),
    ],
)
def test_postgresql_operations_without_standard_strings_are_rejected(sql: str, node: str) -> None:
    """Con ``standard_conforming_strings = off`` la barra invertida escapa la comilla."""
    assert _node(sql, "postgresql") == node


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT 'C:\\' AS ruta, a FROM t",
        "SELECT E'it\\'s into; update', 1 AS into FROM t",
        "SELECT $$it's into$$, $a$ ' $a$, a$b FROM t /* a /* into */ */",
        "SELECT * FROM t WHERE a LIKE '%\\%' AND b = 'pg_read_file(1)'",
    ],
)
def test_postgresql_texts_with_backslashes_are_allowed(sql: str) -> None:
    validate_read_only(sql, "postgresql")


@pytest.mark.parametrize(
    ("sql", "node"),
    [
        ("SELECT * FROM sys.dm_os_file_exists('C:\\x')", "dm_os_file_exists"),
        ("SELECT * FROM sys.[dm_os_enumerate_filesystem]('C:\\', '*')", "dm_os_enumerate_filesystem"),
        ("SELECT * FROM SYS.FN_TRACE_GETTABLE ('C:\\x.trc', 1)", "fn_trace_gettable"),
        ("SELECT * FROM t CROSS APPLY sys.fn_get_audit_file('x', default, default)", "fn_get_audit_file"),
        ("SELECT * FROM sys.\uff46n_trace_gettable('x', 1)", "fn_trace_gettable"),
        ("SELECT NEXT VALUE FOR dbo.s", "NEXT VALUE FOR"),
        ("SELECT NEXT/**/VALUE\nFOR s AS n", "NEXT VALUE FOR"),
        ("SELECT * FROM srv.db.dbo.t", "LinkedServer"),
        ("SELECT a.id FROM t JOIN [srv].[db].dbo.t AS a ON a.id = t.id", "LinkedServer"),
        ("SELECT (SELECT COUNT(*) FROM srv...t) AS n", "LinkedServer"),
        ("SELECT * FROM t OPTION (USE HINT('X')) DELETE FROM t", "DELETE"),
        ("SELECT 1 USE master", "USE"),
    ],
)
def test_sqlserver_files_sequences_and_linked_servers_are_rejected(sql: str, node: str) -> None:
    assert _node(sql, "sqlserver") in {node, "SQL_READ_ONLY_PARSE_ERROR"}


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT * FROM t OPTION (USE HINT('FORCE_LEGACY_CARDINALITY_ESTIMATION'))",
        "SELECT * FROM t OPTION (MAXDOP 1, use hint (N'A', 'B'), RECOMPILE)",
        "SELECT 'OPTION (USE HINT(1))' AS hint, [USE] FROM t",
        "SELECT db.dbo.t.id FROM db.dbo.t",
        "SELECT * FROM db..t CROSS APPLY t.x.nodes('/a') AS n(v)",
        "SELECT 'srv.db.dbo.t', fn_trace_gettable, value FROM t",
        "SELECT name, current_value FROM sys.sequences",
    ],
)
def test_sqlserver_hints_and_local_names_are_allowed(sql: str) -> None:
    validate_read_only(sql, "sqlserver")


@pytest.mark.parametrize(
    "sql",
    ["SELECT s.NEXTVAL FROM dual", 'SELECT a.s."NEXTVAL" FROM dual', "SELECT s.nextval@l FROM dual"],
)
def test_oracle_sequences_do_not_advance(sql: str) -> None:
    """Avanzan aunque la transacción sea de solo lectura."""
    assert _node(sql, "oracle") == "NEXTVAL"
    validate_read_only("SELECT 's.NEXTVAL', nextval, s.CURRVAL FROM t", "oracle")


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT * FROM t@l",
        "SELECT * FROM t @ l",
        "SELECT * FROM a.t@l.dominio.es x",
        'SELECT * FROM a."T"@l',
        'SELECT * FROM t/**/@"L"',
        "SELECT p.f@l(1) FROM dual",
        "SELECT s.currval@l FROM dual",
        "SELECT (SELECT COUNT(*) FROM t@l) AS n FROM dual",
        "WITH c AS (SELECT * FROM t@l) SELECT * FROM c",
        "SELECT q'[a']', a /*']'*/ FROM t@l",
    ],
)
def test_oracle_database_links_are_rejected(sql: str) -> None:
    """Leen de otra base con las credenciales del enlace, como un servidor vinculado de SQL Server."""
    assert _node(sql, "oracle") == "DatabaseLink"


@pytest.mark.parametrize("link", ["l x", "l.dominio.es"])
def test_oracle_link_after_a_quoted_name_is_rejected(link: str) -> None:
    """Con un alias o un dominio, sqlglot no lo analiza y se rechaza antes."""
    _node(f'SELECT * FROM a."T"@{link}', "oracle")


@pytest.mark.parametrize(
    ("engine", "sql"),
    [
        ("oracle", "SELECT 1 -- \r , '\n, s.nextval, 2 -- '\n FROM dual"),
        ("oracle", "SELECT a -- \r , '\n, (SELECT a FROM t@l) -- '\n FROM t"),
        ("oracle", "SELECT a -- \r , '\n FROM t FOR UPDATE -- '\n"),
        ("mysql", "SELECT a -- \r , '\n FROM t FOR UPDATE -- '\n"),
        ("mariadb", "SELECT a # \r , '\n FROM t FOR UPDATE -- '\n"),
        ("sqlite", "SELECT 1 -- \r , '\n; DROP TABLE t -- '\n"),
    ],
)
def test_a_lone_carriage_return_does_not_end_a_comment(engine: str, sql: str) -> None:
    """En estos motores solo lo acaba un salto de línea."""
    _node(sql, engine)


@pytest.mark.parametrize("engine", ENGINES)
def test_carriage_returns_in_valid_queries_are_allowed(engine: str) -> None:
    validate_read_only("SELECT a, 'x\ry' AS b -- nota\r\nFROM t\r\nWHERE a = 1\r", engine)


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT 'a@b', q'[it's @x]', nq'{a@b}' FROM t -- x@y",
        'SELECT "c@d" FROM "t@l" /* t@l */',
        "SELECT /*+ FULL(t@sel$1) INDEX(@qb t) */ a FROM t",
    ],
)
def test_oracle_at_signs_that_are_not_links_are_allowed(sql: str) -> None:
    validate_read_only(sql, "oracle")


@pytest.mark.parametrize("filler", ["'", '"', "`", "\\", "'\\", "/*", "a ", "1e", "$a$", "$"])
@pytest.mark.parametrize("dialect", ["mysql", "postgres"])
def test_reading_the_text_is_linear(dialect: str, filler: str) -> None:
    import re

    from util_bbdd.validators._sql_readings import hidden_operation

    start = time.perf_counter()
    hidden_operation("SELECT 1 " + filler * 50_000, dialect, re.compile("x"))
    assert time.perf_counter() - start < 5
