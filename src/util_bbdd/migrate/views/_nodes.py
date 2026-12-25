"""Piezas comunes de las reescrituras de vistas: tipos de los nodos, SQL ya resuelto del destino y motivo de renuncia.

Todo se decide con los tipos anotados por sqlglot sobre el esquema del plan (:func:`annotate`). Si no bastan para saber
el resultado, la reescritura lanza :class:`NotTranslatable` y la vista se emite sin reescribir, con aviso.
"""

from __future__ import annotations

from typing import Any

from sqlglot import exp
from sqlglot.dialects.dialect import Dialect
from sqlglot.errors import ErrorLevel
from sqlglot.optimizer.annotate_types import annotate_types
from sqlglot.schema import MappingSchema

_Type = exp.DataType.Type

TEXT_TYPES: frozenset[Any] = frozenset(
    {_Type.TEXT, _Type.VARCHAR, _Type.NVARCHAR, _Type.CHAR, _Type.NCHAR, _Type.BPCHAR}
)
#: Fecha con hora y sin zona. Aquí ``DATETIME`` es también el ``DATE`` de Oracle, que guarda la hora.
_DATETIME_TYPES: frozenset[Any] = frozenset(
    {_Type.DATETIME, _Type.DATETIME2, _Type.TIMESTAMP, _Type.TIMESTAMPNTZ, _Type.SMALLDATETIME}
)
_ZONED_TYPES: frozenset[Any] = frozenset({_Type.TIMESTAMPTZ, _Type.TIMESTAMPLTZ})
_CONVERSION_WRAPPERS = (exp.TimeStrToTime, exp.TsOrDsToDate, exp.TsOrDsToTimestamp)


class NotTranslatable(Exception):
    """La vista tiene una construcción sin equivalente comprobado en el destino; el mensaje dice cuál.

    Cada mensaje es una entrada ``fragment.*`` de ``migrate_warnings.json``.
    """


#: Marca de un nodo cuyo SQL ya está decidido (``meta`` se conserva al copiar el nodo).
_TARGET_SQL = "util_bbdd_target_sql"


def target_sql(template: str, *operands: exp.Expr, like: exp.Expr | None = None) -> exp.Expr:
    """SQL del destino ya decidido: ``template`` con un hueco ``{n}`` por cada operando, que se copia.

    Los operandos siguen en el árbol hasta :func:`render_target_sql`, así que las reescrituras posteriores (nombres,
    tipos) también les llegan. Conserva el tipo de ``like``, el nodo al que sustituye.
    """
    node = exp.Anonymous(this=template, expressions=[operand.copy() for operand in operands])
    node.meta[_TARGET_SQL] = True
    if like is not None and like.type is not None:
        node.type = like.type.copy()
    return node


def render_target_sql(tree: exp.Expr, dialect: str) -> exp.Expr:
    """Sustituye cada :func:`target_sql` por su texto en ``dialect``, empezando por los más interiores."""
    for node in reversed(list(tree.find_all(exp.Anonymous))):
        if not node.meta.get(_TARGET_SQL):
            continue
        operands = [item.sql(dialect=dialect, unsupported_level=ErrorLevel.RAISE) for item in node.expressions]
        node.replace(exp.var(str(node.this).format(*operands)))
    return tree


# ─── Consultas sobre un nodo ──────────────────────────────────────────────────────


def unparen(node: exp.Expr) -> exp.Expr:
    while isinstance(node, exp.Paren):
        node = node.this
    return node


def unwrap(node: exp.Expr) -> exp.Expr:
    """Sin paréntesis ni las conversiones a fecha que sqlglot añade al analizar (no están en el SQL de la vista)."""
    while isinstance(node, (exp.Paren, *_CONVERSION_WRAPPERS)):
        node = node.this
    return node


def type_of(node: exp.Expr) -> Any:
    data_type: Any = node.type
    return data_type.this if isinstance(data_type, exp.DataType) else None


def is_text(node: exp.Expr) -> bool:
    return type_of(node) in TEXT_TYPES


def is_numeric(node: exp.Expr) -> bool:
    return type_of(node) in exp.DataType.NUMERIC_TYPES


def is_date(node: exp.Expr) -> bool:
    """Fecha sin hora."""
    return bool(type_of(node) == _Type.DATE)


def is_datetime(node: exp.Expr) -> bool:
    return isinstance(node, exp.CurrentTimestamp) or type_of(node) in _DATETIME_TYPES


def is_zoned(node: exp.Expr) -> bool:
    return not is_datetime(node) and type_of(node) in _ZONED_TYPES


def is_temporal(node: exp.Expr) -> bool:
    return is_date(node) or is_datetime(node)


def is_interval(node: exp.Expr) -> bool:
    return isinstance(node, exp.Interval) or type_of(node) == _Type.INTERVAL


def is_integer(node: exp.Expr) -> bool:
    """Número entero seguro: literal, tipo entero o decimal con precisión y sin escala."""
    node = unparen(node)
    if isinstance(node, exp.Neg):
        return is_integer(node.this)
    if isinstance(node, exp.Literal):
        return not node.is_string and node.name.isdigit()
    data_type: Any = node.type
    if not isinstance(data_type, exp.DataType):
        return False
    if data_type.this in exp.DataType.INTEGER_TYPES:
        return True
    return data_type.this == _Type.DECIMAL and _decimal_scale(data_type) == 0


def has_decimal_scale(node: exp.Expr) -> bool:
    """Decimal con precisión y escala declaradas."""
    data_type: Any = node.type
    return isinstance(data_type, exp.DataType) and data_type.this == _Type.DECIMAL and len(data_type.expressions) == 2


def _decimal_scale(data_type: exp.DataType) -> int | None:
    params = data_type.expressions
    if not params:
        return None
    return 0 if len(params) == 1 else int(params[1].name) if params[1].name.isdigit() else None


# ─── Tipos ────────────────────────────────────────────────────────────────────────


def column_type(type_name: str, dialect: str, *, integer: bool = False) -> exp.DataType:
    """Tipo de sqlglot de una columna del origen; ``UNKNOWN`` si no lo conoce.

    La columna tiene que estar en el esquema aunque no se sepa su tipo: si falta, ``SELECT *`` se expande sin ella.
    """
    try:
        data_type = exp.DataType.build(type_name, dialect=dialect)
    except Exception:  # noqa: BLE001 - tipo propio del motor que sqlglot no reconoce
        return exp.DataType.build("UNKNOWN")
    if dialect == "oracle":
        if integer and data_type.this == _Type.DECIMAL:
            return exp.DataType.build("BIGINT")
        if data_type.this == _Type.DATE:
            return exp.DataType.build("DATETIME")
    elif dialect == "mysql" and data_type.this == _Type.TIMESTAMPTZ:  # TIMESTAMP: se lee en la hora de la sesión
        return exp.DataType(this=_Type.DATETIME, expressions=[param.copy() for param in data_type.expressions])
    return data_type


def _date_arithmetic_type(node: Any, dialect: str) -> str | None:
    """Tipo de ``fecha ± x`` en el motor origen; ``None`` si no interviene ninguna fecha."""
    left, right = unwrap(node.this), unwrap(node.expression)
    if isinstance(node, exp.Add) and not (is_temporal(left) or is_zoned(left)):
        left, right = right, left
    if is_zoned(left):
        return "TIMESTAMPTZ" if is_interval(right) else "UNKNOWN"
    if not is_temporal(left):
        return "UNKNOWN" if is_temporal(right) else None
    if is_temporal(right):
        if dialect == "oracle":
            return "DOUBLE" if is_oracle_date(left) and is_oracle_date(right) else "INTERVAL"
        if dialect == "postgres":
            return "INT" if is_date(left) and is_date(right) else "INTERVAL"
        return "UNKNOWN"
    if is_interval(right):
        if dialect == "mysql" and is_date(left):
            return "DATE" if unit_name(right) in ("DAY", "WEEK", "MONTH", "QUARTER", "YEAR") else "DATETIME"
        return "TIMESTAMP" if dialect == "postgres" else "DATETIME" if is_oracle_date(left) else "TIMESTAMP"
    if is_numeric(right) and dialect != "mysql":
        return "DATE" if is_date(left) and dialect == "postgres" else "DATETIME"
    return "UNKNOWN"


def is_oracle_date(node: exp.Expr) -> bool:
    """``DATE`` de Oracle o literal ``DATE '…'``; un ``TIMESTAMP`` no: su aritmética da intervalos o pierde decimales."""
    return type_of(node) in (_Type.DATETIME, _Type.DATE)


def unit_name(node: Any) -> str:
    unit: Any = node.args.get("unit")
    return str(unit.name).upper() if unit is not None else "DAY"


def annotate(tree: Any, schema: MappingSchema | None, dialect: str) -> Any:
    """``annotate_types`` de sqlglot con el tipo que da cada motor a la suma y la resta de fechas.

    sqlglot da a ``fecha - fecha`` el tipo de los operandos. Aquí es un número o un intervalo, de modo que también queda
    bien el tipo de lo que lo contiene (``NVL(fin - ini, 0) + 1``) y el de las columnas de subconsultas y CTE.
    """
    if dialect == "oracle":  # SYSDATE es un DATE; sqlglot lo anota como TIMESTAMP
        for node in list(tree.find_all(exp.CurrentTimestamp)):
            if node.args.get("sysdate"):
                node.replace(exp.Cast(this=node.copy(), to=exp.DataType.build("DATETIME"), sysdate=True))
    metadata: dict[Any, Any] = dict(Dialect.get_or_raise(dialect).EXPRESSION_METADATA)
    for cls in (exp.Add, exp.Sub):
        metadata[cls] = {"annotator": _arithmetic_annotator(metadata[cls]["annotator"], dialect)}
    tree = annotate_types(tree, schema=schema, dialect=dialect, expression_metadata=metadata)
    for node in list(tree.find_all(exp.Cast)):
        if node.args.get("sysdate"):
            inner = node.this.copy()
            inner.type = exp.DataType.build("DATETIME")
            node.replace(inner)
    return tree


def _arithmetic_annotator(default: Any, dialect: str) -> Any:
    def annotator(annotate_with: Any, node: Any) -> Any:
        result = default(annotate_with, node)
        own = _date_arithmetic_type(node, dialect)
        if own is not None:
            node.type = exp.DataType.build(own)
        return result

    return annotator


__all__: list[str] = [
    "TEXT_TYPES",
    "NotTranslatable",
    "annotate",
    "column_type",
    "has_decimal_scale",
    "is_date",
    "is_datetime",
    "is_integer",
    "is_interval",
    "is_numeric",
    "is_oracle_date",
    "is_temporal",
    "is_text",
    "is_zoned",
    "render_target_sql",
    "target_sql",
    "type_of",
    "unit_name",
    "unparen",
    "unwrap",
]
