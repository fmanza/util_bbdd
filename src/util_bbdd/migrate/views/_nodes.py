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


#: Marca de un :func:`target_sql` que es un entero, para conservar el tipo si se vuelven a anotar los tipos.
_INTEGER_SQL = "util_bbdd_integer_sql"


def integer_sql(template: str, *operands: exp.Expr) -> exp.Expr:
    """:func:`target_sql` que da un entero."""
    node = target_sql(template, *operands)
    node.meta[_INTEGER_SQL] = True
    node.type = exp.DataType.build("INT")
    return node


def is_when(node: exp.Expr) -> bool:
    """``node`` es un ``WHEN … THEN …`` de un ``CASE``, no un ``IF`` suelto, aunque esté en su ``ELSE``."""
    return isinstance(node, exp.If) and isinstance(node.parent, exp.Case) and node.arg_key == "ifs"


def is_target_sql(node: exp.Expr) -> bool:
    return isinstance(node, exp.Anonymous) and bool(node.meta.get(_TARGET_SQL))


def render_target_sql(tree: exp.Expr, dialect: str) -> exp.Expr:
    """Sustituye cada :func:`target_sql` por su texto en ``dialect``, empezando por los más interiores."""
    for node in reversed(list(tree.find_all(exp.Anonymous))):
        if not node.meta.get(_TARGET_SQL):
            continue
        operands = [item.sql(dialect=dialect, unsupported_level=ErrorLevel.RAISE) for item in node.expressions]
        text = exp.var(str(node.this).format(*operands))
        text.type = node.type  # sqlglot mira el tipo de los operandos de una división
        node.replace(text)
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


#: Dan siempre un número, aunque sqlglot no les ponga tipo (:func:`_number_annotator`).
_NUMBERS = (
    exp.Ceil,
    exp.Floor,
    exp.Trunc,
    exp.ToNumber,
    exp.Median,
    exp.Variance,
    exp.VariancePop,
    exp.RegexpCount,
    exp.RegexpInstr,
)
#: Las que sqlglot no interpreta, con su tipo.
_NUMBER_FUNCTIONS: dict[str, str] = {
    "BITAND": "INT",
    "CHECKSUM": "INT",
    "DATALENGTH": "INT",
    "ISNUMERIC": "INT",
    "LENGTHB": "INT",
    "OCTET_LENGTH": "INT",
    "PATINDEX": "INT",
    "REGEXP_INSTR": "INT",
    "RATIO_TO_REPORT": "DECIMAL",
    "REMAINDER": "DECIMAL",
}
#: Partes de ``EXTRACT`` que son un número entero; ``SECOND`` y ``EPOCH`` llevan decimales en PostgreSQL y Oracle.
_WHOLE_PARTS: frozenset[str] = frozenset(
    {"YEAR", "QUARTER", "MONTH", "WEEK", "DAY", "HOUR", "MINUTE", "DOW", "DOY", "ISODOW", "ISOYEAR"}
)


def is_untyped(node: exp.Expr) -> bool:
    """No se sabe si es una fecha, un texto o un número."""
    node = unparen(node)
    if isinstance(node, exp.Neg):
        return is_untyped(node.this)
    if isinstance(node, (exp.Literal, exp.Null, exp.Mul, exp.Div, exp.IntDiv, exp.Mod)):
        return False
    return type_of(node) in (None, _Type.UNKNOWN)


def is_integer(node: exp.Expr) -> bool:
    """Número entero seguro: literal, tipo entero o decimal con precisión y sin escala."""
    node = unparen(node)
    if isinstance(node, exp.Neg):
        return is_integer(node.this)
    if isinstance(node, exp.Literal):
        return not node.is_string and node.name.isdigit()
    if isinstance(node, (exp.Ceil, exp.Floor)) and node.args.get("decimals") is None:
        return True
    if isinstance(node, exp.Extract) and node.name.upper() in _WHOLE_PARTS:
        return True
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


def source_column_type(type_name: str, length: int | None, precision: int | None) -> str:
    """Tipo de la columna para reescribir las vistas: añade a ``CHAR`` y ``BIT`` la longitud, que cambia lo que se lee."""
    size = precision if type_name.upper() == "BIT" else length
    fixed = type_name.upper() in ("CHAR", "CHARACTER", "NCHAR", "BIT")
    return f"{type_name}({size})" if fixed and size else type_name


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
    elif dialect == "mysql" and data_type.this == _Type.YEAR:
        return exp.DataType.build("SMALLINT")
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
    if dialect == "oracle":  # SYSDATE y CURRENT_DATE son un DATE con hora; sqlglot los anota como TIMESTAMP y DATE
        for node in list(tree.find_all(exp.CurrentDate)):
            node.replace(exp.CurrentTimestamp(sysdate=True))
        for node in list(tree.find_all(exp.CurrentTimestamp)):
            if node.args.get("sysdate"):
                node.replace(_typed(node, exp.DataType.build("DATETIME")))
    metadata: dict[Any, Any] = dict(Dialect.get_or_raise(dialect).EXPRESSION_METADATA)
    for cls in (exp.Add, exp.Sub):
        metadata[cls] = {"annotator": _arithmetic_annotator(metadata[cls]["annotator"], dialect)}
    if dialect == "postgres":
        metadata[exp.AtTimeZone] = {"annotator": _postgres_zone_annotator}
    metadata |= {
        kind: {"annotator": _exact_annotator(metadata.get(kind, {}), dialect)} for kind in (exp.Avg, exp.Div, exp.Round)
    }
    metadata |= {cls: {"annotator": _number_annotator(dialect)} for cls in _NUMBERS}
    metadata[exp.Anonymous] = {"annotator": _function_annotator(metadata[exp.Anonymous]["annotator"], dialect)}
    if dialect == "oracle":
        metadata |= {cls: {"returns": _Type.VARCHAR} for cls in (exp.Replace, exp.Pad, exp.RegexpReplace)}
        metadata[exp.Nvl2] = {
            "annotator": lambda self, node: _set_common_type(node, [node.args["true"], node.args.get("false")])
        }
        metadata[exp.DecodeCase] = {"annotator": lambda self, node: _set_common_type(node, _decode_results(node))}
    _qualify_aggregates(tree, schema)
    tree = annotate_types(tree, schema=schema, dialect=dialect, expression_metadata=metadata)
    if _type_recursive_columns(tree):
        tree = annotate_types(tree, schema=schema, dialect=dialect, expression_metadata=metadata)
    for node in list(tree.find_all(exp.Cast)):
        if node.meta.get(_TYPED):
            inner = node.this.copy()
            inner.type = node.to.copy()
            node.replace(inner)
    return tree


#: Marca del ``CAST`` provisional que da su tipo a un nodo mientras se anota el árbol.
_TYPED = "util_bbdd_typed"


def _typed(node: exp.Expr, data_type: exp.DataType) -> exp.Expr:
    cast = exp.Cast(this=node.copy(), to=data_type.copy())
    cast.meta[_TYPED] = True
    return cast


def _qualify_aggregates(tree: Any, schema: MappingSchema | None) -> None:
    """Pone su tabla a las columnas de ``HAVING`` y ``ORDER BY`` que ``qualify`` deja sin ella, para que tengan tipo."""
    if schema is None:
        return
    for clause in tree.find_all(exp.Having, exp.Order):
        select = clause.parent
        if not isinstance(select, exp.Select):
            continue
        aliases = {item.alias.lower() for item in select.selects if item.alias}
        sources: list[tuple[str, set[str]]] = []
        for item in (select.args.get("from_") or select.args.get("from"), *(select.args.get("joins") or [])):
            source = item.this if item is not None else None
            if isinstance(source, exp.Table):
                names = _cte_columns(source) or schema.column_names(source)
                sources.append((source.alias_or_name, {name.lower() for name in names}))
            elif isinstance(source, exp.Subquery):
                sources.append((source.alias_or_name, {name.lower() for name in source.named_selects}))
        for column in clause.find_all(exp.Column):
            if column.table or column.parent_select is not select:
                continue
            owners = [name for name, columns in sources if column.name.lower() in columns]
            inside = column.find_ancestor(exp.AggFunc) is not None
            if len(owners) == 1 and (inside or column.name.lower() not in aliases):
                column.set("table", exp.to_identifier(owners[0]))


def names_itself(cte: Any) -> bool:
    """La CTE es una unión que lee de su propio nombre: una CTE recursiva."""
    name = cte.alias.lower()
    return isinstance(cte.this, exp.SetOperation) and any(
        table.name.lower() == name and not table.db for table in cte.this.find_all(exp.Table)
    )


def cte_of(table: Any, *, ignore_schema: bool = False) -> Any:
    """CTE a la que se refiere ``table``; ``None`` si es una tabla o una vista.

    Dentro de una CTE se ven las anteriores, y ella misma solo si es recursiva: en ``WITH e AS (SELECT … FROM e)``, la
    ``e`` de dentro es la tabla. ``ignore_schema``: la que sería si ``table`` no llevara el schema.
    """
    if (table.db or table.catalog) and not ignore_schema:
        return None
    name, node = table.name.lower(), table
    while node.parent is not None:
        inside, node = node, node.parent
        if isinstance(node, exp.With):  # ``inside`` es la CTE que contiene a la tabla
            for cte in node.expressions:
                if cte is inside:
                    if cte.alias.lower() == name and node.args.get("recursive") and names_itself(cte):
                        return cte
                    break
                if cte.alias.lower() == name:
                    return cte
        elif isinstance(node, exp.Query) and not isinstance(inside, exp.With):
            for cte in node.ctes:
                if cte.alias.lower() == name:
                    return cte
    return None


def _cte_columns(table: Any) -> list[str]:
    """Columnas de la CTE a la que nombra ``table``; vacía si es una tabla o una vista."""
    cte = cte_of(table)
    return [] if cte is None else cte.alias_column_names or cte.this.named_selects


def _type_recursive_columns(tree: Any) -> bool:
    """Da a las columnas de una CTE recursiva, dentro de ella, el tipo de su primera consulta; sqlglot no lo hace."""
    changed = False
    for cte in list(tree.find_all(exp.CTE)):
        anchor = cte.this
        while isinstance(anchor, (exp.SetOperation, exp.Subquery)):
            anchor = anchor.this
        if anchor is cte.this or not isinstance(anchor, exp.Select):
            continue
        names = cte.alias_column_names or [item.alias_or_name for item in anchor.selects]
        types = {name.lower(): item for name, item in zip(names, anchor.selects, strict=False) if not is_untyped(item)}
        for table in list(cte.this.find_all(exp.Table)):
            if table.name.lower() != cte.alias.lower() or table.parent_select is None:
                continue
            for column in list(table.parent_select.find_all(exp.Column)):
                source = types.get(column.name.lower())
                # Sin tabla si sqlglot no la ha podido asignar: ninguna otra del SELECT tiene esa columna.
                if column.table.lower() not in ("", table.alias_or_name.lower()):
                    continue
                if source is None or not is_untyped(column):
                    continue
                if isinstance(source.type, exp.DataType):
                    column.replace(_typed(column, source.type))
                    changed = True
    return changed


def _exact_annotator(spec: Any, dialect: str) -> Any:
    """``AVG``, ``ROUND`` y ``/`` de números exactos: sqlglot da ``DOUBLE``, y es un decimal.

    ``ROUND`` de un entero da otro entero, salvo en PostgreSQL, y en SQL Server también ``AVG``.
    """

    def annotator(annotate_with: Any, node: Any) -> Any:
        if "annotator" in spec:
            result = spec["annotator"](annotate_with, node)
        else:
            result = annotate_with._set_type(node, spec.get("returns", _Type.DOUBLE))
        value = unparen(node.this)
        if isinstance(value, exp.Distinct):
            value = unparen(value.expressions[0])
        operands = [value, unparen(node.expression)] if isinstance(node, exp.Div) else [value]
        whole = [is_integer(item) or type_of(item) in exp.DataType.INTEGER_TYPES for item in operands]
        integer = (
            isinstance(node, exp.Round) and dialect != "postgres" or isinstance(node, exp.Avg) and dialect == "tsql"
        )
        if integer and whole[0]:
            node.type = exp.DataType.build("BIGINT")
        elif type_of(node) == _Type.DOUBLE and all(
            entire or type_of(item) == _Type.DECIMAL or _is_decimal_literal(item)
            for entire, item in zip(whole, operands, strict=True)
        ):
            node.type = exp.DataType.build("DECIMAL")
        return result

    return annotator


def _postgres_zone_annotator(annotate_with: Any, node: Any) -> Any:
    """``AT TIME ZONE`` quita la zona a una fecha que la tiene y se la pone a la que no."""
    zoned = is_zoned(unwrap(node.this)) or isinstance(unwrap(node.this), exp.CurrentTimestamp)
    return annotate_with._set_type(node, _Type.TIMESTAMP if zoned else _Type.TIMESTAMPTZ)


def _is_decimal_literal(node: exp.Expr) -> bool:
    return isinstance(node, exp.Literal) and not node.is_string and "E" not in node.name.upper()


def _arithmetic_annotator(default: Any, dialect: str) -> Any:
    def annotator(annotate_with: Any, node: Any) -> Any:
        result = default(annotate_with, node)
        own = _date_arithmetic_type(node, dialect)
        if own is not None:
            node.type = exp.DataType.build(own)
        return result

    return annotator


def _set_common_type(node: Any, results: list[Any]) -> Any:
    """Tipo de ``NVL2`` y ``DECODE``: el de sus resultados si coincide; ``UNKNOWN`` si no."""
    types = [item.type for item in results if item is not None and type_of(item) not in (None, _Type.NULL)]
    kinds = {item.this for item in types}
    if len(kinds) == 1 and len(types) == sum(not isinstance(item, exp.Null) for item in results if item is not None):
        node.type = types[0].copy()
    elif kinds and kinds <= set(exp.DataType.NUMERIC_TYPES):
        node.type = exp.DataType.build("DECIMAL")
    else:
        node.type = exp.DataType.build("UNKNOWN")
    return node


def _decode_results(node: Any) -> list[Any]:
    """Resultados de ``DECODE(x, valor, resultado, ..., [otro])``."""
    items = node.expressions
    return [items[i] for i in range(2, len(items), 2)] + ([items[-1]] if len(items) % 2 == 0 else [])


def _number_annotator(dialect: str) -> Any:
    """Tipo de las funciones de :data:`_NUMBERS`. Importa si es entero (división) y si es ``DOUBLE``.

    PostgreSQL no tiene ``round(double, n)``: sqlglot añade el ``CAST`` que falta si conoce el tipo.
    """

    def annotator(annotate_with: Any, node: Any) -> Any:
        value = type_of(node.this)
        whole = isinstance(node, (exp.Ceil, exp.Floor, exp.Trunc)) and value in exp.DataType.INTEGER_TYPES
        if isinstance(node, (exp.RegexpCount, exp.RegexpInstr)):
            name = "INT"
        elif whole and dialect != "postgres":  # allí floor(integer) es double
            name = "BIGINT"
        elif isinstance(node, exp.ToNumber) or (value == _Type.DECIMAL and not _is_float_variance(node, dialect)):
            name = "DECIMAL"
        else:
            name = "DOUBLE"
        node.type = exp.DataType.build(name)
        return node

    return annotator


def _is_float_variance(node: Any, dialect: str) -> bool:
    return isinstance(node, (exp.Variance, exp.VariancePop)) and dialect in ("mysql", "tsql")


def _function_annotator(default: Any, dialect: str) -> Any:
    """Funciones que sqlglot no interpreta: las numéricas y ``TRUNC(número)`` de Oracle, que también admite fechas."""

    def annotator(annotate_with: Any, node: Any) -> Any:
        result = default(annotate_with, node)
        if node.meta.get(_INTEGER_SQL):
            node.type = exp.DataType.build("INT")
        elif node.name.upper() in _NUMBER_FUNCTIONS:
            node.type = exp.DataType.build(_NUMBER_FUNCTIONS[node.name.upper()])
        elif dialect == "oracle" and is_numeric_trunc(node):
            node.type = node.expressions[0].type.copy()
        return result

    return annotator


def is_numeric_trunc(node: Any) -> bool:
    return node.name.upper() == "TRUNC" and len(node.expressions) == 1 and is_numeric(node.expressions[0])


__all__: list[str] = [
    "TEXT_TYPES",
    "NotTranslatable",
    "annotate",
    "column_type",
    "cte_of",
    "has_decimal_scale",
    "is_date",
    "is_datetime",
    "is_integer",
    "is_interval",
    "is_numeric",
    "is_numeric_trunc",
    "is_oracle_date",
    "integer_sql",
    "is_target_sql",
    "is_when",
    "is_temporal",
    "is_text",
    "is_untyped",
    "is_zoned",
    "names_itself",
    "render_target_sql",
    "target_sql",
    "type_of",
    "unit_name",
    "unparen",
    "unwrap",
]
