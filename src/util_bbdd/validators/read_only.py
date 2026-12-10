"""Validación de SQL de solo lectura con sqlglot (7.1.0, util_bbdd_web G65).

Comprueba, antes de ejecutar SQL escrito por una persona, que es **una única sentencia de lectura**: la raíz es una
consulta (``SELECT``, ``UNION``/``INTERSECT``/``EXCEPT`` o una subconsulta) y ningún nodo del árbol escribe, bloquea,
cambia la sesión o ejecuta código (CTE con DML, ``SELECT … INTO``, ``FOR UPDATE``, ``COPY``, ``EXEC``, ``PRAGMA``…).

Es una defensa en la aplicación, no un sustituto de los permisos: ejecuta además en una transacción de solo lectura
cuando el motor la tenga y con un usuario sin permisos de escritura.

Necesita sqlglot (extra ``util_bbdd[migrate]``).
"""

from __future__ import annotations

from typing import Any, Final

from .._core.exceptions import DriverNotFoundError, InvalidArgumentError

#: Dialecto de sqlglot por motor. HSQLDB no tiene: no se valida y se rechaza.
READ_ONLY_DIALECTS: Final[dict[str, str]] = {
    "postgresql": "postgres",
    "mysql": "mysql",
    "mariadb": "mysql",
    "oracle": "oracle",
    "sqlserver": "tsql",
    "sqlite": "sqlite",
}

#: Nodos de sqlglot que no pueden aparecer en ningún punto del árbol (los que no existan en la versión instalada se
#: ignoran). ``Command`` cubre lo que sqlglot no analiza (``ATTACH``, ``EXEC``…) y ``Lock``, ``FOR UPDATE``.
_FORBIDDEN_NODES: Final[tuple[str, ...]] = (
    "Insert", "Update", "Delete", "Merge", "Create", "Drop", "Alter", "Command", "Into", "Lock", "Copy", "Execute",
    "Pragma", "Set", "Transaction", "Commit", "Rollback", "Grant", "Revoke", "TruncateTable", "Use", "LoadData",
    "Refresh", "Cache", "Uncache", "Analyze", "Kill", "Attach", "Detach",
)  # fmt: skip
_ALLOWED_ROOTS: Final[tuple[str, ...]] = ("Select", "Union", "Intersect", "Except", "Subquery")


def _sqlglot() -> tuple[Any, Any, type[Exception]]:
    try:
        import sqlglot

        from sqlglot import expressions
        from sqlglot.errors import ParseError
    except ImportError as error:  # pragma: no cover - depende del entorno
        raise DriverNotFoundError(
            "validate_read_only necesita sqlglot: instale util_bbdd[migrate]",
            code="SQL_READ_ONLY_SQLGLOT_MISSING",
        ) from error
    return sqlglot, expressions, ParseError


def validate_read_only(sql: str, db_type: str) -> None:
    """Lanza ``InvalidArgumentError`` si ``sql`` no es una única sentencia de lectura para ``db_type``.

    Args:
        sql: Texto SQL tal como lo escribió el usuario.
        db_type: Motor (``postgresql``, ``mysql``, ``mariadb``, ``oracle``, ``sqlserver``, ``sqlite``).

    Raises:
        InvalidArgumentError: Con ``code``: ``SQL_READ_ONLY_ENGINE_UNSUPPORTED`` (``engine``),
            ``SQL_READ_ONLY_PARSE_ERROR``, ``SQL_READ_ONLY_SINGLE_STATEMENT`` (``count``),
            ``SQL_READ_ONLY_NOT_A_QUERY`` (``node``) o ``SQL_READ_ONLY_FORBIDDEN_NODE`` (``node``).
        DriverNotFoundError: sqlglot no está instalado (``SQL_READ_ONLY_SQLGLOT_MISSING``).

    Example:
        >>> validate_read_only("WITH c AS (SELECT 1 AS x) SELECT x FROM c", "postgresql")
        >>> validate_read_only("SELECT * FROM t FOR UPDATE", "postgresql")  # doctest: +SKIP
        Traceback (most recent call last):
        InvalidArgumentError: ... SQL_READ_ONLY_FORBIDDEN_NODE
    """
    dialect = READ_ONLY_DIALECTS.get(db_type)
    if dialect is None:
        raise InvalidArgumentError(
            f"No se puede validar SQL de solo lectura para el motor {db_type}",
            code="SQL_READ_ONLY_ENGINE_UNSUPPORTED",
            params={"engine": db_type},
        )
    sqlglot, exp, parse_error = _sqlglot()
    try:
        statements = [s for s in sqlglot.parse(sql, read=dialect) if s is not None]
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
            raise InvalidArgumentError(
                f"La consulta contiene una operación no permitida en solo lectura: {type(node).__name__}",
                code="SQL_READ_ONLY_FORBIDDEN_NODE",
                params={"node": type(node).__name__},
            )


__all__: list[str] = ["READ_ONLY_DIALECTS", "validate_read_only"]
