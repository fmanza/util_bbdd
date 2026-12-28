"""Validación de SQL de solo lectura con sqlglot (7.1.0, util_bbdd_web G65).

Comprueba, antes de ejecutar SQL escrito por una persona, que es **una única sentencia de lectura**: la raíz es una
consulta (``SELECT``, ``UNION``/``INTERSECT``/``EXCEPT`` o una subconsulta) y ningún nodo del árbol escribe, bloquea,
cambia la sesión o ejecuta código (CTE con DML, ``SELECT … INTO``, ``FOR UPDATE``, ``COPY``, ``EXEC``, ``PRAGMA``…).

Es una defensa en la aplicación, no un sustituto de los permisos: ejecuta además en una transacción de solo lectura
cuando el motor la tenga y con un usuario sin permisos de escritura. Rechaza las funciones conocidas de PostgreSQL que
actúan fuera de esa transacción (``dblink``, ``pg_read_file``, ``pg_terminate_backend``…), los orígenes externos de SQL
Server (``OPENROWSET``, servidores vinculados…), los enlaces de Oracle a otra base, las funciones que leen ficheros del servidor y las secuencias que avanzan
aunque la transacción sea de solo lectura o se deshaga, pero **la lista no es completa**: faltan las propias de cada base,
las de otras extensiones y las que ya frena la transacción (en PostgreSQL y MariaDB, ``nextval`` y ``setval``). Esas solo las
impiden los permisos.

Donde el final de un texto depende de la configuración del servidor (``sql_mode``, ``standard_conforming_strings``), lo
comprueba con todas (``_sql_readings``).

Necesita sqlglot (extra ``util_bbdd[migrate]``).
"""

from __future__ import annotations

import re
import unicodedata

from typing import Any, Final

from .._core.exceptions import DriverNotFoundError, InvalidArgumentError
from ._sql_readings import hidden_operation

#: Dialecto de sqlglot por motor. HSQLDB no tiene: no se valida y se rechaza.
READ_ONLY_DIALECTS: Final[dict[str, str]] = {
    "postgresql": "postgres",
    "mysql": "mysql",
    "mariadb": "mysql",
    "oracle": "oracle",
    "sqlserver": "tsql",
    "sqlite": "sqlite",
}

#: Dialectos en los que solo ``\n`` acaba un comentario ``--``. sqlglot lo acaba también en un ``\r`` suelto; como fuera de
#: textos y comentarios es un espacio, se cambia por uno antes de analizar.
_LINE_FEED_COMMENTS: Final[frozenset[str]] = frozenset({"mysql", "oracle", "sqlite"})
#: Nodos de sqlglot que no pueden aparecer en ningún punto del árbol (los que no existan en la versión instalada se
#: ignoran). ``Command`` cubre lo que sqlglot no analiza (``ATTACH``, ``EXEC``…) y ``Lock``, ``FOR UPDATE``.
_FORBIDDEN_NODES: Final[tuple[str, ...]] = (
    "Insert", "Update", "Delete", "Merge", "Create", "Drop", "Alter", "Command", "Into", "Lock", "Copy", "Execute",
    "Pragma", "Set", "Transaction", "Commit", "Rollback", "Grant", "Revoke", "TruncateTable", "Use", "LoadData",
    "Refresh", "Cache", "Uncache", "Analyze", "Kill", "Attach", "Detach",
)  # fmt: skip
#: Palabras reservadas de T-SQL que empiezan una sentencia. T-SQL no exige ``;`` entre sentencias, y sqlglot toma por
#: alias la que sigue a la consulta (``SELECT 1 DELETE FROM t``). Sin comillas no pueden ser un nombre, así que
#: rechazarlas no afecta a ninguna consulta válida.
_TSQL_STATEMENT_WORDS: Final[frozenset[str]] = frozenset(
    "ALTER BACKUP BEGIN BULK CHECKPOINT CLOSE COMMIT CREATE DBCC DEALLOCATE DECLARE DELETE DENY DROP EXEC EXECUTE GOTO "
    "GRANT IF INSERT KILL MERGE OPEN PRINT RAISERROR READTEXT RECONFIGURE RESTORE RETURN REVERT REVOKE ROLLBACK SAVE "
    "SET SHUTDOWN TRUNCATE UPDATE UPDATETEXT USE WAITFOR WHILE WRITETEXT".split()
)
#: Orígenes de datos externos de T-SQL: otro servidor o un fichero. También son palabras reservadas.
_TSQL_EXTERNAL_SOURCES: Final[frozenset[str]] = frozenset({"OPENDATASOURCE", "OPENQUERY", "OPENROWSET"})
#: Número hexadecimal o importe de T-SQL con algo pegado. Un importe es un símbolo de moneda y, si acaso, cifras; con
#: ``$`` y letras es una pseudocolumna (``$IDENTITY``).
_TSQL_GLUED_NUMBER: Final[re.Pattern[str]] = re.compile(r"0x.|\$\d+\D|[^\w@#$]\d*\D", re.IGNORECASE | re.DOTALL)
#: Funciones de PostgreSQL que una transacción de solo lectura no frena (comprobado en PostgreSQL 17): otras conexiones,
#: ficheros del servidor, sesiones y bloqueos ajenos, configuración, replicación y estadísticas; y las que ejecutan SQL
#: escrito en un texto, donde se escondería cualquiera de las anteriores.
_POSTGRESQL_FUNCTIONS: Final[re.Pattern[str]] = re.compile(
    r"""
    dblink\w* | postgres_fdw_disconnect\w*
    | lo_(?:import|export) | pg_read_(?:binary_)?file\w* | pg_ls_\w*dir | pg_stat_file | pg_file_\w+
    | pg_(?:terminate|cancel)_backend | pg_(?:try_)?advisory_\w*(?:un)?lock\w* | pg_log_\w+ | set_config
    | pg_(?:reload_conf|rotate_logfile\w*|promote|switch_(?:wal|xlog)|create_restore_point|import_system_collations)
    | pg_(?:start_backup|stop_backup|backup_start|backup_stop) | pg_(?:wal|xlog)_replay_(?:pause|resume)
    | pg_(?:create|copy|drop)_\w*replication_slot | pg_replication_slot_advance | pg_sync_replication_slots
    | pg_replication_origin_(?:advance|create|drop|session_reset|session_setup|xact_reset|xact_setup)
    | pg_logical_(?:emit_message|slot_get_(?:binary_)?changes)
    | pg_stat_(?:reset\w*|statements_reset) | pg_buffercache_evict\w* | pg_truncate_visibility_map
    | (?:query|cursor)_to_xml\w* | xpath_table | ts_stat | ts_rewrite | crosstab\w* | connectby
    """,
    re.IGNORECASE | re.VERBOSE,
)
#: Función de MySQL y MariaDB que lee un fichero del servidor.
_MYSQL_FUNCTIONS: Final[re.Pattern[str]] = re.compile("load_file", re.IGNORECASE)
#: Funciones de SQL Server que leen ficheros del servidor o dicen cuáles hay.
_TSQL_FUNCTIONS: Final[re.Pattern[str]] = re.compile(
    r"dm_os_(?:file_exists|enumerate_filesystem) | dm_xcs_enumerate_blobdirectory | fn_xcs_get_file_rowcount"
    r"| fn_xe_file_target_read_file | fn_trace_gettable | fn_get_audit_file\w* | fn_dump_dblog\w*",
    re.IGNORECASE | re.VERBOSE,
)
_ALLOWED_ROOTS: Final[tuple[str, ...]] = ("Select", "Union", "Intersect", "Except", "Subquery")


def _sqlglot() -> tuple[Any, Any, type[Exception]]:
    try:
        import sqlglot

        from sqlglot import expressions
        from sqlglot.errors import SqlglotError
    except ImportError as error:  # pragma: no cover - depende del entorno
        raise DriverNotFoundError(
            "validate_read_only necesita sqlglot: instale util_bbdd[migrate]",
            code="SQL_READ_ONLY_SQLGLOT_MISSING",
        ) from error
    return sqlglot, expressions, SqlglotError  # ParseError y TokenError (un literal o comentario sin cerrar)


def _forbidden(node: str) -> InvalidArgumentError:
    return InvalidArgumentError(
        f"La consulta contiene una operación no permitida en solo lectura: {node}",
        code="SQL_READ_ONLY_FORBIDDEN_NODE",
        params={"node": node},
    )


def _has_executable_comment(sqlglot: Any, sql: str) -> bool:
    """``True`` si hay un comentario ``/*!…*/`` o ``/*M!…*/``, que MySQL y MariaDB ejecutan y sqlglot descarta.

    Se mira en los comentarios que da el tokenizador, no en el texto: ``SELECT '/*!'`` es un literal.
    """
    if "/*!" not in sql and "/*M!" not in sql:
        return False
    return any(
        comment.startswith(("!", "M!")) for token in sqlglot.tokenize(sql, read="mysql") for comment in token.comments
    )


def _check_tsql_name(node: Any, exp: Any) -> None:
    """Rechaza en T-SQL un nombre sin comillas que en realidad empieza otra sentencia, o un origen de datos externo."""
    if node.args.get("quoted") or (isinstance(node.this, exp.Identifier) and node.this.args.get("quoted")):
        return
    word = str(node.name).upper()
    if word in _TSQL_STATEMENT_WORDS or word in _TSQL_EXTERNAL_SOURCES:
        raise _forbidden(word)


def _has_glued_number(sqlglot: Any, sql: str) -> bool:
    """``True`` si hay un número de T-SQL con una palabra pegada (``SELECT 0x1DELETE FROM t``).

    El servidor lee el número y otra sentencia; sqlglot, un solo nombre. Un nombre entre corchetes o comillas no cuenta: en
    el texto ocupa más que su contenido.
    """
    return any(
        token.token_type.name in ("IDENTIFIER", "VAR")
        and token.end - token.start + 1 == len(token.text)
        and _TSQL_GLUED_NUMBER.match(token.text)
        for token in sqlglot.tokenize(sql, read="tsql")
    )


def _without_use_hint(sqlglot: Any, sql: str) -> str:
    """``sql`` con cada ``USE HINT ('…')`` de ``OPTION`` cambiado por otro hint: sqlglot no lo analiza.

    Solo tras ``(`` o ``,`` y con textos como argumentos; en cualquier otro sitio el servidor tampoco lo admite.
    """
    if not re.search("hint", sql, re.IGNORECASE):
        return sql
    tokens = sqlglot.tokenize(sql, read="tsql")
    pieces: list[str] = []
    end = 0
    for index, token in enumerate(tokens[:-3]):
        words = [t.text.upper() for t in tokens[index : index + 3]]
        if words != ["USE", "HINT", "("] or index == 0 or tokens[index - 1].text not in ("(", ","):
            continue
        close = index + 3
        while close < len(tokens) and (tokens[close].token_type.name.endswith("STRING") or tokens[close].text == ","):
            close += 1
        if close == index + 3 or close == len(tokens) or tokens[close].text != ")":
            continue
        pieces += [sql[end : token.start], "RECOMPILE"]
        end = tokens[close].end + 1
    return "".join([*pieces, sql[end:]])


def _has_database_link(sqlglot: Any, sql: str) -> bool:
    """``True`` si hay un enlace de Oracle a otra base (``tabla@enlace``, ``funcion@enlace(…)``).

    En Oracle, ``@`` no tiene otro uso fuera de textos, nombres entre comillas y hints (``/*+ FULL(t@bloque) */``).
    """
    return "@" in sql and any(
        "@" in token.text
        and token.token_type.name not in ("IDENTIFIER", "HINT")
        and not token.token_type.name.endswith("STRING")
        for token in sqlglot.tokenize(sql, read="oracle")
    )


def _check_tsql(root: Any, exp: Any) -> None:
    """Palabras reservadas, ficheros, secuencias y servidores vinculados. SQL Server no tiene transacción de solo lectura."""
    for node in root.find_all(exp.Identifier, exp.Anonymous):
        _check_tsql_name(node, exp)
    for function in root.find_all(exp.Anonymous):
        # Según la intercalación, el servidor no distingue el ancho de los caracteres ni los acentos.
        name = re.sub(r"[^a-z0-9_]", "", unicodedata.normalize("NFKD", function.name).lower())
        if _TSQL_FUNCTIONS.fullmatch(name):
            raise _forbidden(name)
    if root.find(exp.NextValueFor) is not None:
        raise _forbidden("NEXT VALUE FOR")
    for table in root.find_all(exp.Table):
        # ``servidor.base.esquema.tabla``. Con una función al final es un método de XML (``esquema.t.columna.nodes(…)``).
        if table.args.get("catalog") is not None and isinstance(table.this, exp.Dot):
            if not isinstance(table.this.expression, exp.Func):
                raise _forbidden("LinkedServer")


def _check_names(root: Any, exp: Any, dialect: str) -> None:
    """Nombres y funciones que no puede haber en solo lectura y que para sqlglot son como cualquier otro."""
    if dialect == "tsql":
        _check_tsql(root, exp)
    elif dialect == "postgres":
        for function in root.find_all(exp.Anonymous):
            if _POSTGRESQL_FUNCTIONS.fullmatch(function.name):
                raise _forbidden(function.name)
    elif dialect == "oracle":
        for column in root.find_all(exp.Column):  # ``s.NEXTVAL@enlace`` es un solo nombre para sqlglot
            if column.table and column.name.upper().partition("@")[0] == "NEXTVAL":
                raise _forbidden("NEXTVAL")


def validate_read_only(sql: str, db_type: str) -> None:
    """Lanza ``InvalidArgumentError`` si ``sql`` no es una única sentencia de lectura para ``db_type``.

    Args:
        sql: Texto SQL tal como lo escribió el usuario.
        db_type: Motor (``postgresql``, ``mysql``, ``mariadb``, ``oracle``, ``sqlserver``, ``sqlite``), sin distinguir
            mayúsculas.

    Raises:
        InvalidArgumentError: Con ``code``: ``SQL_READ_ONLY_ENGINE_UNSUPPORTED`` (``engine``),
            ``SQL_READ_ONLY_PARSE_ERROR``, ``SQL_READ_ONLY_SINGLE_STATEMENT`` (``count``),
            ``SQL_READ_ONLY_NOT_A_QUERY`` (``node``) o ``SQL_READ_ONLY_FORBIDDEN_NODE`` (``node``: el nodo de sqlglot,
            ``ExecutableComment`` en MySQL y MariaDB, la palabra reservada en SQL Server (10.2.0), la función (10.3.0) o,
            desde 11.2.1, ``LinkedServer``, ``DatabaseLink``, ``NEXT VALUE FOR``, ``NEXTVAL`` y lo que se ejecutaría con otra configuración
            del servidor: ``INTO``, ``UPDATE``, ``;``…).
        DriverNotFoundError: sqlglot no está instalado (``SQL_READ_ONLY_SQLGLOT_MISSING``).

    Example:
        >>> validate_read_only("WITH c AS (SELECT 1 AS x) SELECT x FROM c", "postgresql")
        >>> validate_read_only("SELECT * FROM t FOR UPDATE", "postgresql")  # doctest: +SKIP
        Traceback (most recent call last):
        InvalidArgumentError: ... SQL_READ_ONLY_FORBIDDEN_NODE
    """
    dialect = READ_ONLY_DIALECTS.get(str(db_type or "").strip().lower())
    if dialect is None:
        raise InvalidArgumentError(
            f"No se puede validar SQL de solo lectura para el motor {db_type}",
            code="SQL_READ_ONLY_ENGINE_UNSUPPORTED",
            params={"engine": db_type},
        )
    sqlglot, exp, parse_error = _sqlglot()
    try:
        if dialect == "mysql" and _has_executable_comment(sqlglot, sql):
            raise _forbidden("ExecutableComment")
        if dialect in _LINE_FEED_COMMENTS:
            sql = sql.replace("\r", " ")
        if dialect == "tsql" and _has_glued_number(sqlglot, sql):
            raise InvalidArgumentError("El SQL no se puede analizar", code="SQL_READ_ONLY_PARSE_ERROR")
        readable = _without_use_hint(sqlglot, sql) if dialect == "tsql" else sql
        statements = [s for s in sqlglot.parse(readable, read=dialect) if s is not None]
    except parse_error:
        raise InvalidArgumentError("El SQL no se puede analizar", code="SQL_READ_ONLY_PARSE_ERROR") from None
    if len(statements) != 1:
        raise InvalidArgumentError(
            f"Se esperaba una única sentencia y hay {len(statements)}",
            code="SQL_READ_ONLY_SINGLE_STATEMENT",
            params={"count": len(statements)},
        )
    root: Any = statements[0]
    if not isinstance(root, tuple(getattr(exp, name) for name in _ALLOWED_ROOTS)):
        raise InvalidArgumentError(
            f"Solo se admiten consultas de lectura, no {type(root).__name__}",
            code="SQL_READ_ONLY_NOT_A_QUERY",
            params={"node": type(root).__name__},
        )
    forbidden = tuple(getattr(exp, name) for name in _FORBIDDEN_NODES if hasattr(exp, name))
    for node in statements[0].walk():  # no root: isinstance lo estrecha a object
        if isinstance(node, forbidden):
            raise _forbidden(type(node).__name__)
    _check_names(statements[0], exp, dialect)
    if dialect == "oracle" and _has_database_link(sqlglot, sql):
        raise _forbidden("DatabaseLink")
    functions = _MYSQL_FUNCTIONS if dialect == "mysql" else _POSTGRESQL_FUNCTIONS
    if (operation := hidden_operation(sql, dialect, functions)) is not None:
        raise _forbidden(operation)


__all__: list[str] = ["READ_ONLY_DIALECTS", "validate_read_only"]
