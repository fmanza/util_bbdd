"""Traducción de expresiones sencillas del catálogo entre motores (9.7.0; M-3 y M-D4).

La usan el ``WHERE`` de los índices parciales, las restricciones ``CHECK`` y las columnas calculadas. No es un traductor
general: solo admite una lista cerrada de construcciones y **reconstruye** el SQL desde el árbol de sqlglot; el texto del
origen nunca llega al DDL. Con cualquier otra cosa, o sin sqlglot, devuelve ``None`` y quien llama decide.

Admite columnas, literales numéricos, booleanos y de texto, comparaciones, ``IS [NOT] NULL``, ``IN`` y ``AND``; en un
``CHECK``, además, ``OR``, ``NOT``, ``BETWEEN`` y ``+ - *``; y en una columna calculada, solo ``+ - *``. Quedan fuera las
divisiones, las funciones, las fechas y las concatenaciones: su resultado cambia de un motor a otro.
"""

from __future__ import annotations

import re

from collections.abc import Mapping
from typing import Any, Literal

from .ir.models import CanonicalColumn

ExpressionUse = Literal["index", "check", "generated"]

_NUMBER = re.compile(r"\d+(\.\d+)?")
_TEXT_TYPE = re.compile(r"(N?VARCHAR2?|N?CHAR|CHARACTER|TEXT)\b", re.IGNORECASE)
_NUMERIC_TYPE = re.compile(
    r"(TINYINT|SMALLINT|MEDIUMINT|INT|INTEGER|BIGINT|NUMERIC|DECIMAL|NUMBER|MONEY|SMALLMONEY|BIT|REAL|FLOAT|DOUBLE|"
    r"BINARY_FLOAT|BINARY_DOUBLE)\b",
    re.IGNORECASE,
)
_INTEGER_TYPE = re.compile(r"(TINYINT|SMALLINT|INT|INTEGER|BIGINT)\b", re.IGNORECASE)
_PRECISION = re.compile(r"\(\s*(\d+)")
_BOOLEAN_TYPES = frozenset({"BOOLEAN", "BOOL"})
_TEXT_CASTS = frozenset({"TEXT", "VARCHAR", "CHAR", "BPCHAR", "NVARCHAR", "NCHAR"})
_NUMERIC_CASTS = frozenset({"INT", "BIGINT", "SMALLINT", "TINYINT", "DECIMAL", "DOUBLE", "FLOAT"})
#: Motores que por defecto distinguen mayúsculas al comparar textos.
_CASE_SENSITIVE = frozenset({"postgresql", "oracle"})
_MYSQL_FAMILY = frozenset({"mysql", "mariadb"})
#: MySQL guarda los literales de un ``CHECK`` como ``_utf8mb4\'x\'``.
_MYSQL_LITERAL = re.compile(r"_utf8mb[34]\\'([^'\\]*)\\'")
#: El juego de caracteres de un literal ya sin escapar (``_utf8mb4'x'``), como lo da ``metadata/`` desde la 10.7.0.
#: Los literales también se reconocen, para no tocar su contenido.
_MYSQL_INTRODUCER = re.compile(r"('(?:[^'\\]|\\.|'')*')|_utf8mb[34](?=')", re.DOTALL)
#: PostgreSQL da la definición entera. Con ``NOT VALID`` hay filas que quizá no la cumplen: no se traduce.
_POSTGRESQL_CHECK = re.compile(r"CHECK \((.*)\)", re.DOTALL)
_SQLSERVER_MAX_PRECISION = 38


class _Unsupported(Exception):
    """La expresión tiene algo fuera de la lista cerrada."""


class _Renderer:
    def __init__(
        self, source_engine: str, target_engine: str, columns: Mapping[str, CanonicalColumn], use: ExpressionUse
    ) -> None:
        self._source = source_engine
        self._target = target_engine
        self._columns = columns
        self._use = use

    # ── columnas y literales ─────────────────────────────────────────────────
    def _quote(self, column: CanonicalColumn) -> str:
        if self._target == "sqlserver":
            return "[" + column.name.replace("]", "]]") + "]"
        if self._target in _MYSQL_FAMILY:
            return "`" + column.name.replace("`", "``") + "`"
        if self._target == "oracle":  # el emitter de Oracle escribe todos los nombres en mayúsculas
            return '"' + column.name.upper().replace('"', '""') + '"'
        return '"' + column.name.replace('"', '""') + '"'

    def _column(self, node: Any) -> CanonicalColumn:
        """Columna del plan a la que se refiere ``node`` (con paréntesis o un cast a texto que no cambia nada)."""
        from sqlglot import exp

        node = node.unnest()
        cast = isinstance(node, exp.Cast)
        if cast:
            if node.to.this.name not in _TEXT_CASTS or node.to.expressions:
                raise _Unsupported
            node = node.this.unnest()
        if not isinstance(node, exp.Column) or node.table:
            raise _Unsupported
        column = self._columns.get(node.name)
        if column is None and self._source == "oracle":  # el catálogo guarda la condición como se escribió
            column = self._columns.get(node.name.upper())
        if column is None or column.omit or "(MAX)" in column.target_type.upper():
            raise _Unsupported
        if cast and not _TEXT_TYPE.match(column.target_type):
            raise _Unsupported
        return column

    def _literal(self, node: Any, column: CanonicalColumn, operator: str) -> str:
        """Literal del destino para compararlo con ``column``, que debe ser de su misma clase."""
        from sqlglot import exp

        node, numeric = _uncast(node.unnest())
        if isinstance(node, exp.Boolean):
            return self._boolean(bool(node.this), column)
        text = _number(node, from_text=numeric)
        if text is not None:
            if _is_boolean(column):
                if text not in ("0", "1") or operator not in ("=", "<>"):
                    raise _Unsupported
                return self._boolean(text == "1", column)
            if not _NUMERIC_TYPE.match(column.target_type):
                raise _Unsupported
            return text
        if isinstance(node, exp.National) or (isinstance(node, exp.Literal) and node.is_string):
            return self._text(str(node.this), column, operator)
        raise _Unsupported

    def _text(self, text: str, column: CanonicalColumn, operator: str) -> str:
        """Literal de texto, si la comparación admite en el destino al menos lo mismo que en el origen."""
        if not _TEXT_TYPE.match(column.target_type) or operator not in ("=", "<>"):
            raise _Unsupported
        if "oracle" in (self._source, self._target) and not text:  # Oracle: '' es NULL
            raise _Unsupported
        if self._use == "check" and not self._text_rule_is_safe(operator):
            raise _Unsupported
        prefix = "N" if self._target == "sqlserver" and column.target_type.upper().startswith("N") else ""
        if self._target in _MYSQL_FAMILY:
            text = text.replace("\\", "\\\\")
        return f"{prefix}'" + text.replace("'", "''") + "'"

    def _text_rule_is_safe(self, operator: str) -> bool:
        """Un ``CHECK`` de texto no debe rechazar en el destino filas válidas en el origen por mayúsculas o acentos."""
        if {self._source, self._target} <= _CASE_SENSITIVE or {self._source, self._target} <= _MYSQL_FAMILY:
            return True
        return operator == "=" and self._source in _CASE_SENSITIVE

    def _boolean(self, value: bool, column: CanonicalColumn) -> str:
        if _is_boolean(column):
            return "TRUE" if value else "FALSE"
        if not _NUMERIC_TYPE.match(column.target_type):
            raise _Unsupported
        return "1" if value else "0"

    # ── aritmética ───────────────────────────────────────────────────────────
    def number(self, node: Any) -> str:
        """Expresión numérica con ``+ - *`` sobre columnas numéricas y números."""
        from sqlglot import exp

        node, from_text = _uncast(node.unnest())
        if (text := _number(node, from_text=from_text)) is not None:
            return text
        operators = {exp.Add: "+", exp.Sub: "-", exp.Mul: "*"}
        if type(node) in operators:
            if isinstance(node, exp.Mul):
                self._check_product(node)
            return f"({self.number(node.this)} {operators[type(node)]} {self.number(node.expression)})"
        column = self._column(node)
        if not _NUMERIC_TYPE.match(column.target_type):
            raise _Unsupported
        return self._wide(column)

    def _wide(self, column: CanonicalColumn) -> str:
        """Columna como operando: PostgreSQL y SQL Server desbordan al operar con ``INT``; el origen puede que no."""
        name = self._quote(column)
        if not _INTEGER_TYPE.match(column.target_type):
            return name
        wide = {"postgresql": "NUMERIC", "sqlserver": "DECIMAL(19,0)"}.get(self._target)
        return f"CAST({name} AS {wide})" if wide else name

    def _check_product(self, node: Any) -> None:
        """SQL Server recorta decimales si la precisión del producto pasa de 38: solo dos factores que quepan."""
        from sqlglot import exp

        if self._target != "sqlserver":
            return
        digits = 1
        for factor in (node.this, node.expression):
            inner = _uncast(factor.unnest())[0]
            if isinstance(inner, exp.Literal):
                digits += len(str(inner.this))
                continue
            column = self._column(inner)
            match = _PRECISION.search(column.target_type)
            digits += int(match.group(1)) if match else 18
        if digits > _SQLSERVER_MAX_PRECISION:
            raise _Unsupported

    # ── condiciones ──────────────────────────────────────────────────────────
    def _comparison(self, node: Any, operator: str) -> str:
        right = node.expression.unnest()
        values = _any_array(right)
        if values is not None:  # col = ANY (ARRAY['a', 'b']): cómo guarda PostgreSQL un IN
            if operator != "=":
                raise _Unsupported
            return self._in(self._column(node.this), values)
        if self._use == "check" and (_is_operation(node.this) or _is_operation(right) or _is_column(right)):
            return f"{self.number(node.this)} {operator} {self.number(right)}"
        column = self._column(node.this)
        return f"{self._quote(column)} {operator} {self._literal(right, column, operator)}"

    def _in(self, column: CanonicalColumn, values: list[Any]) -> str:
        if not values:
            raise _Unsupported
        return f"{self._quote(column)} IN ({', '.join(self._literal(v, column, '=') for v in values)})"

    def condition(self, node: Any) -> str:
        from sqlglot import exp

        node = node.unnest()
        operators = {exp.EQ: "=", exp.NEQ: "<>", exp.GT: ">", exp.GTE: ">=", exp.LT: "<", exp.LTE: "<="}
        if isinstance(node, exp.And):
            return f"{self.condition(node.this)} AND {self.condition(node.expression)}"
        if type(node) in operators:
            return self._comparison(node, operators[type(node)])
        if _is_null_test(node):  # PostgreSQL: IS NOT NULL es el mismo nodo con ``negate``
            return f"{self._quote(self._column(node.this))} IS {'NOT ' if node.args.get('negate') else ''}NULL"
        if isinstance(node, exp.In):
            return self._in(self._column(node.this), list(node.expressions))
        if (
            isinstance(node, exp.Not)
            and _is_null_test(node.this.unnest())
            and not node.this.unnest().args.get("negate")
        ):
            return f"{self._quote(self._column(node.this.unnest().this))} IS NOT NULL"
        if _is_column(node):  # WHERE activo
            return self._truth(node, True)
        if isinstance(node, exp.Not) and _is_column(node.this):  # WHERE NOT borrado
            return self._truth(node.this, False)
        if self._use == "check":
            return self._check_only(node)
        raise _Unsupported

    def _truth(self, node: Any, value: bool) -> str:
        column = self._column(node)
        return f"{self._quote(column)} = {self._boolean(value, column)}"

    def _check_only(self, node: Any) -> str:
        """Lo que solo se traduce en un ``CHECK``: los índices de SQL Server no admiten ``OR`` ni ``BETWEEN``."""
        from sqlglot import exp

        if isinstance(node, exp.Or):
            return f"({self.condition(node.this)} OR {self.condition(node.expression)})"
        if isinstance(node, exp.Between):
            low, high = self.number(node.args["low"]), self.number(node.args["high"])
            return f"{self.number(node.this)} BETWEEN {low} AND {high}"
        if isinstance(node, exp.Not) and isinstance(node.this.unnest(), exp.Between):
            return f"NOT ({self.condition(node.this)})"
        raise _Unsupported


#: Atributos que el traductor tiene en cuenta en cada nodo. Uno que no esté aquí cambia el significado de la expresión
#: (``negate``, ``symmetric``, ``(+)`` de Oracle…), así que no se traduce.
_KNOWN_ARGS: dict[str, frozenset[str]] = {
    "Is": frozenset({"this", "expression", "negate"}),
    "In": frozenset({"this", "expressions"}),
    "Between": frozenset({"this", "low", "high"}),
    "Column": frozenset({"this"}),
    "Identifier": frozenset({"this", "quoted"}),
    "Literal": frozenset({"this", "is_string"}),
    "Cast": frozenset({"this", "to"}),
    "DataType": frozenset({"this", "expressions", "nested"}),
    "Array": frozenset({"expressions"}),
}
_DEFAULT_ARGS = frozenset({"this", "expression"})


def _reject_unknown_args(tree: Any) -> None:
    for node in tree.walk():
        known = _KNOWN_ARGS.get(type(node).__name__, _DEFAULT_ARGS)
        if any(value and name not in known for name, value in node.args.items()):
            raise _Unsupported


def is_numeric(target_type: str) -> bool:
    """Tipo destino numérico, en el que se puede guardar el resultado de una operación."""
    return _NUMERIC_TYPE.match(target_type.strip()) is not None


def _is_boolean(column: CanonicalColumn) -> bool:
    return column.target_type.strip().upper() in _BOOLEAN_TYPES


def _is_column(node: Any) -> bool:
    from sqlglot import exp

    return isinstance(node.unnest(), exp.Column)


def _is_operation(node: Any) -> bool:
    from sqlglot import exp

    return isinstance(_uncast(node.unnest())[0], (exp.Add, exp.Sub, exp.Mul))


def _is_null_test(node: Any) -> bool:
    from sqlglot import exp

    return isinstance(node, exp.Is) and isinstance(node.expression, exp.Null)


def _uncast(node: Any) -> tuple[Any, bool]:
    """Un literal sin su cast a número o a texto, y si el cast era a número (``'5'::numeric``)."""
    from sqlglot import exp

    if not isinstance(node, exp.Cast):
        return node, False
    inner, kind = node.this.unnest(), node.to.this.name
    literal = inner.this.unnest() if isinstance(inner, exp.Neg) else inner
    if not isinstance(literal, exp.Literal) or kind not in _TEXT_CASTS | _NUMERIC_CASTS:
        return node, False
    if node.to.expressions:  # numeric(5,2) redondea
        raise _Unsupported
    return inner, kind in _NUMERIC_CASTS


def _number(node: Any, *, from_text: bool = False) -> str | None:
    """Número literal, con su signo; ``None`` si no lo es."""
    from sqlglot import exp

    sign = ""
    if isinstance(node, exp.Neg):
        node, sign = node.this.unnest(), "-"
    if not isinstance(node, exp.Literal) or (node.is_string and not from_text):
        return None
    text = str(node.this)
    if from_text and text.startswith("-") and not sign:
        text, sign = text[1:], "-"
    if not _NUMBER.fullmatch(text):
        raise _Unsupported
    return sign + text


def _any_array(node: Any) -> list[Any] | None:
    """Elementos de ``ANY (ARRAY[...])``, con o sin cast del array; ``None`` si no lo es."""
    from sqlglot import exp

    if not isinstance(node, exp.Any):
        return None
    inner = node.this.unnest()
    if isinstance(inner, exp.Cast):
        inner = inner.this.unnest()
    return list(inner.expressions) if isinstance(inner, exp.Array) else []


def translate_expression(
    expression: str,
    source_engine: str,
    target_engine: str,
    columns: Mapping[str, CanonicalColumn],
    use: ExpressionUse,
) -> str | None:
    """``expression`` en el dialecto de ``target_engine``; ``None`` si no es de las sencillas.

    Args:
        expression: Expresión tal como la da el catálogo del origen (``([a]>(5))``, ``((estado)::text = 'x'::text)``).
        source_engine: Motor origen.
        target_engine: Motor destino.
        columns: Nombre de la columna en el origen → columna ya transformada (nombre y tipo del destino).
        use: ``"index"`` (condición de un índice parcial), ``"check"`` o ``"generated"`` (columna calculada).
    """
    try:
        import sqlglot
    except ImportError:
        return None
    from .views._dialects import SQLGLOT_DIALECT

    if source_engine in _MYSQL_FAMILY:
        expression = _MYSQL_INTRODUCER.sub(lambda m: m[1] or "", _MYSQL_LITERAL.sub(r"'\1'", expression))
    if source_engine == "postgresql" and (definition := _POSTGRESQL_CHECK.fullmatch(expression)):
        expression = definition.group(1)
    try:
        tree = sqlglot.parse_one(expression, read=SQLGLOT_DIALECT[source_engine])
        _reject_unknown_args(tree)
        renderer = _Renderer(source_engine, target_engine, columns, use)
        return renderer.number(tree) if use == "generated" else renderer.condition(tree)
    except Exception:  # noqa: BLE001 - fuera de la lista o no analizable: no se traduce
        return None


__all__: list[str] = ["ExpressionUse", "is_numeric", "translate_expression"]
