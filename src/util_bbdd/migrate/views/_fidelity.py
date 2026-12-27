"""Comprobaciones de fidelidad de las vistas: lo que sqlglot genera sin error y da otro resultado (sesión 2026-12-25).

Cada función traduce lo que tiene un equivalente comprobado en motor real y lanza :class:`~._nodes.NotTranslatable` con
lo demás, para que la vista se emita sin reescribir. Requieren los tipos de :func:`._nodes.annotate`.
"""

from __future__ import annotations

import datetime as dt
import re

from typing import Any

from sqlglot import exp

from ._nodes import (
    TEXT_TYPES,
    NotTranslatable,
    cte_of,
    has_decimal_scale,
    is_date,
    is_datetime,
    is_integer,
    is_interval,
    is_numeric,
    is_numeric_trunc,
    is_temporal,
    is_text,
    is_untyped,
    is_zoned,
    names_itself,
    target_sql,
    type_of,
    unparen,
    unwrap,
)

_Type = exp.DataType.Type
_MYSQL = ("mysql", "mariadb")
#: Precisión de ``DECIMAL`` a secas donde no significa «sin límite».
_DEFAULT_DECIMAL = {"sqlserver": "DECIMAL(18,0)", "mysql": "DECIMAL(10,0)", "mariadb": "DECIMAL(10,0)"}
#: La que se pone hacia esos motores si el origen no limita los decimales (decisión D-2).
_WIDE_DECIMAL = "DECIMAL(38,10)"
_COMPACT_DATE = re.compile(r"\d{8}", re.ASCII)
_DATE_TEXT = re.compile(r"\d{4}-\d\d-\d\d([ T]\d\d:\d\d:\d\d(\.\d+)?)?", re.ASCII)


# ─── Número de filas ──────────────────────────────────────────────────────────────


def row_limits(tree: Any, source: str, target: str) -> None:
    """``TOP``/``FETCH`` con ``PERCENT`` o ``WITH TIES``: sqlglot los convierte en un límite de filas normal."""
    for query in list(tree.find_all(exp.Query)):
        limit = query.args.get("limit")
        options = limit.args.get("limit_options") if limit is not None else None
        if options is None:
            continue
        if options.args.get("percent"):
            count = unparen(limit.args.get("expression") or limit.args.get("count"))
            if not (isinstance(count, exp.Literal) and float(count.name) == 100):
                raise NotTranslatable("un límite de filas en PERCENT")
            query.set("limit", None)
        elif options.args.get("with_ties") and {source, target} != {"postgresql", "oracle"}:
            raise NotTranslatable("un límite de filas WITH TIES")


def aggregates(tree: Any, target: str) -> None:
    """``FILTER`` y ``DISTINCT ON`` de PostgreSQL donde sqlglot los deja y el destino no los tiene."""
    if target in _MYSQL and any(tree.find_all(exp.Filter)):
        raise NotTranslatable("un agregado con FILTER")
    if target == "oracle" and any(node.args.get("on") for node in tree.find_all(exp.Distinct)):
        raise NotTranslatable("DISTINCT ON")


# ─── Conversiones de tipo ─────────────────────────────────────────────────────────


def plain_converts(tree: Any) -> None:
    """``CONVERT(tipo, x)`` de SQL Server sin estilo es un ``CAST``. Se cambia antes de resolver los tipos.

    También se escriben los tipos de texto como los entiende el destino: sin longitud son 30 caracteres, y ``MAX`` es un
    texto sin límite.
    """
    for node in reversed(list(tree.find_all(exp.Convert))):
        if not node.args.get("style") and not node.args.get("safe"):
            node.replace(exp.Cast(this=node.expression.copy(), to=node.this.copy()))
    for node in tree.find_all(exp.Cast):
        if node.to.this not in TEXT_TYPES or node.to.this == _Type.TEXT:
            continue
        if not node.to.expressions:
            node.to.set("expressions", [exp.DataTypeParam(this=exp.Literal.number(30))])
        elif node.to.expressions[0].name.upper() == "MAX":
            node.to.replace(exp.DataType.build("TEXT"))


def mark_recursive(tree: Any, source: str) -> None:
    """SQL Server y Oracle no tienen la palabra ``RECURSIVE``; el resto del código cuenta con ella.

    En Oracle, una CTE recursiva lleva siempre su lista de columnas: sin ella, la que lee es la tabla del mismo nombre.
    """
    for clause in tree.find_all(exp.With):
        if any(names_itself(cte) and (source != "oracle" or cte.alias_column_names) for cte in clause.expressions):
            clause.set("recursive", True)


def cte_names(tree: Any, target: str, source_schema: str) -> None:
    """Una CTE y una tabla con el mismo nombre que el destino confundiría.

    Al quitar el schema de la tabla puede pasar a ser la CTE. SQL Server y Oracle, además, toman siempre por recursiva la
    CTE que lee de su propio nombre, y sqlglot lleva en SQL Server las CTE de las subconsultas al principio.
    """
    names = [cte.alias.lower() for cte in tree.find_all(exp.CTE)]
    repeated = target == "sqlserver" and len(names) != len(set(names))
    for table in tree.find_all(exp.Table):
        if table.db.lower() != source_schema.lower() if table.db else table.catalog:
            continue  # conserva su schema: nadie la toma por una CTE
        if cte_of(table) is None and table.name.lower() in names:
            repeated = repeated or target == "sqlserver" or cte_of(table, ignore_schema=True) is not None
            outer = table.find_ancestor(exp.CTE)
            while outer is not None and target == "oracle":  # ORA-32039
                repeated = repeated or outer.alias.lower() == table.name.lower()
                outer = outer.find_ancestor(exp.CTE)
    if repeated:
        raise NotTranslatable("una CTE con el nombre de una tabla")


def recursive_ctes(tree: Any, target: str) -> None:
    """Oracle pide la lista de columnas en una CTE recursiva, y Oracle y SQL Server solo admiten ``UNION ALL``."""
    for clause in tree.find_all(exp.With):
        if clause.args.get("search") or clause.args.get("cycle"):
            raise NotTranslatable("SEARCH o CYCLE en una CTE recursiva")
        for cte in clause.expressions if target in ("oracle", "sqlserver") and clause.args.get("recursive") else []:
            if not names_itself(cte):
                continue
            if cte.this.args.get("distinct"):
                raise NotTranslatable("una CTE recursiva con UNION sin ALL")
            if target == "oracle" and not cte.alias_column_names:
                anchor = cte.this
                while isinstance(anchor, (exp.SetOperation, exp.Subquery)):
                    anchor = anchor.this
                names = [item.args.get("alias") or item.this for item in anchor.selects]
                if all(isinstance(name, exp.Identifier) for name in names):
                    cte.args["alias"].set("columns", [name.copy() for name in names])


def whole_floors(tree: Any) -> None:
    """``FLOOR(entero)`` es el propio entero; en PostgreSQL daría un ``double`` y cambiaría una división entera."""
    for node in reversed(list(tree.find_all(exp.Ceil, exp.Floor))):
        if type_of(node) in exp.DataType.INTEGER_TYPES and node.args.get("decimals") is None:
            node.replace(node.this.copy() if isinstance(node.this, exp.Column) else exp.paren(node.this.copy()))


#: Eligen un instante sin mirar su zona.
_KEEP_INSTANT = (
    *(exp.Paren, exp.Case, exp.If, exp.Coalesce, exp.Max, exp.Min, exp.Greatest, exp.Least),
    *(exp.Lag, exp.Lead, exp.Window, exp.Count),
)


def time_zones(tree: Any, source: str, target: str) -> None:
    """``AT TIME ZONE`` con otra hora en el destino.

    ``GETDATE()`` no lleva zona, y la fecha actual de PostgreSQL y Oracle, sí. Oracle pone a una fecha sin zona la de la
    sesión, no la que se pide. Si a la fecha con su zona recién puesta se le quita la zona o se le extrae una
    parte, PostgreSQL usa la zona de la sesión y SQL Server la pedida.
    """
    engines = {source, target}
    for node in tree.find_all(exp.AtTimeZone):
        moment, parent = unwrap(node.this), node.parent
        while isinstance(parent, _KEEP_INSTANT):
            parent = parent.parent
        current = moment.find(exp.CurrentTimestamp) is not None
        naive = is_temporal(moment) and not current and not isinstance(moment, exp.AtTimeZone)
        zoned_cast = isinstance(parent, exp.Cast) and parent.to.this in (_Type.TIMESTAMPTZ, _Type.TIMESTAMPLTZ)
        if (
            (current and "sqlserver" in engines)
            or (naive and ("oracle" in engines or (isinstance(parent, exp.Func) and not zoned_cast)))
            or (zoned_cast and not naive and "postgresql" in engines)
        ):
            raise NotTranslatable("la zona horaria de AT TIME ZONE")


def current_dates(tree: Any, target: str) -> None:
    """La fecha de hoy sin hora: sqlglot da ``GETDATE()`` en SQL Server y ``CURRENT_DATE`` en Oracle, que la llevan."""
    template = {"sqlserver": "CAST(GETDATE() AS DATE)", "oracle": "TRUNC(CURRENT_DATE)"}.get(target)
    if template is not None:
        for node in list(tree.find_all(exp.CurrentDate)):
            node.replace(target_sql(template, like=node))


def conversions(tree: Any, source: str, target: str) -> None:
    """``CAST``, ``CONVERT`` y ``TRY_CAST`` que dan otro valor en ``target``."""
    for node in tree.find_all(exp.Convert):
        if node.args.get("style"):
            raise NotTranslatable("CONVERT con estilo")
        raise NotTranslatable("una conversión que no falla con valores no válidos")
    # De dentro afuera: algunas conversiones copian su operando, que ya tiene que estar convertido.
    for node in reversed(list(tree.find_all(exp.Cast))):
        if node.args.get("default") is not None or (isinstance(node, exp.TryCast) and source == "sqlserver"):
            raise NotTranslatable("una conversión que no falla con valores no válidos")
        kind = node.to.this
        if kind == _Type.BIT and source == "sqlserver":
            _bit_cast(node, target)
        elif kind == _Type.SMALLDATETIME:
            raise NotTranslatable("una conversión a SMALLDATETIME")
        elif kind in (_Type.DECIMAL, _Type.BIGDECIMAL):
            _decimal_cast(node, source, target)
        elif kind in exp.DataType.INTEGER_TYPES:
            _integer_cast(node, source, target)
        elif kind == _Type.DATE:
            _date_cast(node, source, target)
        elif kind in TEXT_TYPES:
            _check_text_value(unwrap(node.this), source, target)
            if _is_postgres_bit(unwrap(node.this), target):
                node.set("this", target_sql(_BIT_NUMBER, node.this, like=node.this))
            if target == "sqlserver" and _is_whole_float(unwrap(node.this)):
                node.set("this", target_sql(_WHOLE_FLOAT, node.this, like=node.this))
            if target in _MYSQL and kind == _Type.NVARCHAR:  # allí solo se convierte a CHAR; sqlglot cambia VARCHAR
                node.to.set("this", _Type.VARCHAR)
        elif kind == _Type.FLOAT and source in ("sqlserver", "oracle") and not _is_single_float(node.to):
            node.to.replace(exp.DataType.build("DOUBLE"))
        elif target == "oracle" and is_datetime(node) and _is_date_text(node.this):
            node.replace(_oracle_timestamp(node.this.name, like=node))
        elif kind in _DATETIME_CASTS:
            _datetime_cast(node, source, target)
    if target == "oracle":  # DATE(x) de MySQL
        for node in list(tree.find_all(exp.TsOrDsToDate, exp.Date)):
            if is_datetime(unwrap(node.this)):
                node.replace(target_sql("TRUNC({0})", unwrap(node.this), like=node))


_DATETIME_CASTS = (_Type.DATETIME, _Type.DATETIME2, _Type.TIMESTAMP, _Type.TIMESTAMPNTZ)
#: Decimales de los segundos si el tipo no los dice, y los que admite cada destino.
_DATETIME_DIGITS = {"mysql": 0, "mariadb": 0, "sqlserver": 7, "postgresql": 6, "oracle": 6}
_DATETIME_LIMIT = {"mysql": 6, "mariadb": 6, "sqlserver": 7, "postgresql": 6, "oracle": 9}


def _datetime_cast(node: Any, source: str, target: str) -> None:
    """``CAST`` a fecha y hora con los decimales del origen: MySQL redondea al segundo si no se le dicen."""
    value = unwrap(node.this)
    known = is_temporal(value) or is_zoned(value) or isinstance(value, (exp.Null, exp.TimestampTrunc))
    if isinstance(value, exp.AtTimeZone):
        moment = unwrap(value.this)
        known = is_zoned(moment) or (source == "postgresql" and isinstance(moment, exp.CurrentTimestamp))
    if target == "oracle" and not known:
        raise NotTranslatable("una conversión de texto a fecha y hora")
    params = node.to.expressions
    digits = 3 if source == "sqlserver" and node.to.this == _Type.DATETIME else _DATETIME_DIGITS[source]
    if params and params[0].name.isdigit():
        digits = int(params[0].name)
    digits = min(digits, _DATETIME_LIMIT[target])
    default = _DATETIME_DIGITS[target]
    implicit = digits == default or (target == "sqlserver" and digits > 5 and not params)
    name = {"sqlserver": "DATETIME2", "mysql": "DATETIME", "mariadb": "DATETIME"}.get(target, "TIMESTAMP")
    size = "" if implicit and not params else f"({digits})"
    node.to.replace(exp.DataType.build(f"{name}{size}", dialect="tsql" if target == "sqlserver" else None))


#: SQL Server escribe un ``FLOAT`` de un millón como ``1e+006``.
_WHOLE_FLOAT = "CAST({0} AS DECIMAL(38, 0))"


_FLOAT_FUNCTIONS = (
    *(exp.Sqrt, exp.Exp, exp.Ln, exp.Log, exp.Rand, exp.Variance, exp.VariancePop, exp.Stddev, exp.Anonymous),
    *(exp.Pi, exp.Sin, exp.Cos, exp.Tan, exp.Cot, exp.Asin, exp.Acos, exp.Atan, exp.Atan2, exp.Degrees, exp.Radians),
)


def _has_float(node: exp.Expr) -> bool:
    """Interviene un ``FLOAT`` o un ``MONEY`` de SQL Server; sqlglot da también por ``DOUBLE`` ``365.25`` y ``AVG``."""
    kinds = (_Type.FLOAT, _Type.DOUBLE, _Type.MONEY, _Type.SMALLMONEY, _Type.UNKNOWN, None)
    return any(
        isinstance(item, _FLOAT_FUNCTIONS)
        or (isinstance(item, (exp.Column, exp.Cast)) and type_of(item) in kinds)
        or (isinstance(item, exp.Literal) and not item.is_string and "E" in item.name.upper())
        for item in node.find_all(exp.Column, exp.Cast, exp.Literal, *_FLOAT_FUNCTIONS)
    )


def _is_whole_float(node: exp.Expr) -> bool:
    return isinstance(node, (exp.Ceil, exp.Floor)) and type_of(node) in (_Type.DOUBLE, _Type.FLOAT)


def _bit_cast(node: Any, target: str) -> None:
    """``CAST(x AS BIT)`` con el tipo que da el destino a una columna ``BIT`` migrada: booleano en PostgreSQL."""
    if target == "postgresql":
        _check_boolean_use(node)
    node.replace(_bit_value(node.this, target))


#: Un ``BIT`` de SQL Server es texto ``1`` o ``0``; el booleano de PostgreSQL, ``true`` o ``t``.
_BIT_NUMBER = "CAST({0} AS INT)"


def _is_postgres_bit(value: exp.Expr, target: str) -> bool:
    return target == "postgresql" and type_of(value) == _Type.BIT


def _check_boolean_use(node: exp.Expr) -> None:
    """PostgreSQL no compara ni mezcla un booleano con un número: ``CAST(x AS BIT) = 1``."""
    child, parent = node, node.parent
    comparisons = (exp.Binary, exp.In, exp.Between, exp.Nullif)
    while isinstance(parent, (exp.Paren, exp.Coalesce, exp.Case, exp.If, *comparisons)):
        operands: list[Any] = []
        condition = isinstance(parent, exp.If) and parent.this is child
        if condition and isinstance(parent.parent, exp.Case):  # WHEN …
            child, parent = parent, parent.parent
        compared = (
            condition or isinstance(parent, comparisons) or (isinstance(parent, exp.Case) and parent.this is child)
        )
        if isinstance(parent, exp.Case) and compared:
            operands = [parent.this, *(item.this for item in parent.args["ifs"])] if parent.this else []
        elif isinstance(parent, (exp.Coalesce, *comparisons)):
            operands = [parent.this, *(parent.args.get(name) for name in ("expression", "low", "high"))]
            operands += parent.expressions
        elif isinstance(parent, exp.Case):
            operands = [*(item.args["true"] for item in parent.args["ifs"]), parent.args.get("default")]
        elif isinstance(parent, exp.If) and not isinstance(parent.parent, exp.Case):
            operands = [parent.args["true"], parent.args.get("false")]
        if any(
            item is not None and not isinstance(item, exp.Null) and type_of(unparen(item)) != _Type.BIT
            for item in operands
        ) and (compared or not _inside_bit_cast(parent)):
            raise NotTranslatable("una conversión a BIT")
        if compared:
            return
        child, parent = parent, parent.parent


def _inside_bit_cast(node: Any) -> bool:
    """``node`` es, con otros ``CASE`` o ``ISNULL`` por medio, el valor de un ``CAST`` a ``BIT``, que ya lo convierte."""
    while isinstance(node, (exp.Paren, exp.Coalesce, exp.Case, exp.If)):
        node = node.parent
    return isinstance(node, exp.Cast) and bool(node.to.this == _Type.BIT)


def _bit_value(node: Any, target: str) -> exp.Expr:
    """Valor de ``CAST(x AS BIT)`` si ``x`` es 0, 1, ``NULL``, un ``BIT`` o un ``CASE``, ``IIF`` o ``ISNULL`` con ellos."""
    value = unparen(node).copy()
    bit = exp.DataType.build("BIT")
    if isinstance(value, exp.Literal) and value.name in ("0", "1"):
        result = target_sql({"0": "FALSE", "1": "TRUE"}[value.name] if target == "postgresql" else value.name)
        result.type = bit
        return result
    if isinstance(value, exp.Null):
        return value
    if isinstance(value, exp.Coalesce):
        value.set("this", _bit_value(value.this, target))
        value.set("expressions", [_bit_value(item, target) for item in value.expressions])
    elif isinstance(value, (exp.Case, exp.If)):
        for branch in value.args["ifs"] if isinstance(value, exp.Case) else [value]:
            branch.set("true", _bit_value(branch.args["true"], target))
        otherwise = "default" if isinstance(value, exp.Case) else "false"
        if value.args.get(otherwise) is not None:
            value.set(otherwise, _bit_value(value.args[otherwise], target))
    elif type_of(value) != _Type.BIT:
        raise NotTranslatable("una conversión a BIT")
    value.type = bit
    return value


def _decimal_cast(node: Any, source: str, target: str) -> None:
    """``DECIMAL`` sin precisión: entero en SQL Server, MySQL y MariaDB; con todos los decimales en los demás."""
    if node.to.expressions:
        return
    if source in _DEFAULT_DECIMAL:
        node.to.replace(exp.DataType.build(_DEFAULT_DECIMAL[source]))
    elif target in _DEFAULT_DECIMAL:
        value = unparen(node.this)
        # Un literal entero conserva el CAST: sin él, AVG(1) y 1 / 3 serían operaciones de enteros.
        if has_decimal_scale(value) or (isinstance(value, exp.Literal) and not value.is_string and "." in value.name):
            node.replace(value.copy())
        else:
            node.to.replace(exp.DataType.build(_WIDE_DECIMAL))


def _integer_cast(node: Any, source: str, target: str) -> None:
    """Decimal a entero: SQL Server trunca y los demás redondean."""
    if (source == "sqlserver") == (target == "sqlserver"):
        return
    value = unwrap(node.this)
    if type_of(value) in exp.DataType.INTEGER_TYPES or is_text(value):
        return
    if not is_numeric(value):
        raise NotTranslatable("una conversión a entero desde un tipo desconocido")
    template = "TRUNC({0})"
    if target == "sqlserver":
        template = "ROUND({0}, 0)"
    elif target in _MYSQL:
        template = "TRUNCATE({0}, 0)"
    node.set("this", target_sql(template, value, like=value))


def _date_cast(node: Any, source: str, target: str) -> None:
    """``CAST(x AS DATE)``: en Oracle conserva la hora."""
    value = unwrap(node.this)
    if target == "oracle" and _is_date_text(value):  # el CAST de un texto depende de NLS_DATE_FORMAT
        day = exp.DateStrToDate(this=exp.Literal.string(value.name[:10]))
        day.type = exp.DataType.build("DATE")
        node.replace(day)
        return
    if "oracle" not in (source, target) or isinstance(value, exp.Null) or is_date(value) or _is_date_text(value):
        return
    if source == "oracle" or not is_datetime(value):
        raise NotTranslatable("CAST a DATE, que en Oracle conserva la hora")
    node.replace(target_sql("TRUNC({0})", value, like=node))


def _check_text_value(value: exp.Expr, source: str, target: str) -> None:
    """Fecha o número a texto sin formato: cada motor usa el suyo.

    Solo coinciden, fuera de Oracle, el de las fechas sin hora y el de los decimales con los mismos decimales en los dos
    motores (:func:`_same_scale`). Oracle quita los ceros finales.
    """
    if type_of(value) == _Type.BOOLEAN:
        raise NotTranslatable("un valor booleano convertido a texto")
    if is_temporal(value) or is_zoned(value):
        if "oracle" in (source, target) or not is_date(value):
            raise NotTranslatable("una fecha convertida a texto sin formato")
    elif is_numeric(value) and not (is_integer(value) or value.is_number):
        engines = {source, target}
        if "oracle" not in engines and _same_scale(value, rounds="sqlserver" not in engines):
            return
        raise NotTranslatable("un número con decimales convertido a texto")
    elif source == "sqlserver" and _is_whole_float(value) and _has_float(value):  # 1.23457e+006 en el origen
        raise NotTranslatable("un número con decimales convertido a texto")


def _same_scale(node: exp.Expr, *, rounds: bool) -> bool:
    """Decimal con el mismo número de decimales en MySQL, PostgreSQL y SQL Server.

    No lo es una división, ni un ``FLOAT``. ``ROUND(x, n)`` solo si ``rounds``: SQL Server conserva los decimales de
    ``x``, y MySQL no añade ceros si ``x`` tiene menos de ``n``.
    """
    node = unparen(node)
    if isinstance(node, exp.Round) and rounds:
        decimals = node.args.get("decimals")
        wanted = int(decimals.name) if isinstance(decimals, exp.Literal) and decimals.name.isdigit() else -1
        return 0 <= wanted <= _min_scale(node.this)
    if isinstance(node, (exp.Add, exp.Sub, exp.Mul)):
        return _same_scale(node.this, rounds=rounds) and _same_scale(node.expression, rounds=rounds)
    if isinstance(node, (exp.Sum, exp.Max, exp.Min, exp.Neg)):
        return _same_scale(node.this, rounds=rounds)
    if is_integer(node) or (isinstance(node, exp.Literal) and not node.is_string):
        return True
    return isinstance(node, (exp.Column, exp.Cast)) and has_decimal_scale(node)


def _min_scale(node: exp.Expr) -> int:
    """Decimales que tiene al menos el valor en MySQL y PostgreSQL; ``-1`` si no se sabe o es un ``FLOAT``."""
    node = unparen(node)
    if isinstance(node, exp.Div):  # MySQL añade 4 a los del dividendo
        scale = _min_scale(node.this)
        return scale + 4 if scale > 0 and _min_scale(node.expression) >= 0 else -1
    if isinstance(node, (exp.Add, exp.Sub, exp.Mul)):
        scales = (_min_scale(node.this), _min_scale(node.expression))
        return max(scales) if min(scales) >= 0 else -1
    if isinstance(node, (exp.Sum, exp.Max, exp.Min, exp.Neg)):
        return _min_scale(node.this)
    if is_integer(node):
        return 0
    data_type = node.type
    if data_type is None or not isinstance(node, (exp.Column, exp.Cast)) or not has_decimal_scale(node):
        return -1
    params = data_type.expressions
    return int(params[1].name) if len(params) == 2 and params[1].name.isdigit() else -1


def _is_single_float(data_type: Any) -> bool:
    """``FLOAT(n)`` de simple precisión; ``FLOAT`` a secas es doble en SQL Server y Oracle."""
    params = data_type.expressions
    return bool(params) and params[0].name.isdigit() and int(params[0].name) <= 24


def _oracle_timestamp(text: str, *, like: exp.Expr) -> exp.Expr:
    text = text.replace("T", " ")
    return target_sql("TIMESTAMP {0}", exp.Literal.string(text if " " in text else f"{text} 00:00:00"), like=like)


_COMPARISONS = (exp.EQ, exp.NEQ, exp.GT, exp.GTE, exp.LT, exp.LTE, exp.NullSafeEQ, exp.NullSafeNEQ)


def _tsql_text_operand(operand: Any) -> None:
    """SQL Server suma en ``'10' + id``: los números y las fechas de una concatenación necesitan su ``CAST``."""
    value = unwrap(operand)
    if is_untyped(value):
        raise NotTranslatable("una concatenación con un tipo desconocido")
    if is_numeric(value) or is_temporal(value):
        whole = f"CAST({_WHOLE_FLOAT} AS VARCHAR(50))" if _is_whole_float(value) else "CAST({0} AS VARCHAR(50))"
        text = target_sql(whole, value)
        text.type = exp.DataType.build("VARCHAR")
        operand.replace(text)


def implicit_conversions(tree: Any, source: str, target: str) -> None:
    """Fechas y números que el motor convierte sin ``CAST``: al concatenar y al mezclar una fecha con un texto."""
    for node in tree.find_all(exp.Concat, exp.DPipe, exp.GroupConcat):
        for operand in [node.this, node.expression] if isinstance(node, exp.DPipe) else node.expressions or [node.this]:
            value = unwrap(operand)
            while isinstance(value, (exp.Distinct, exp.Order)):
                value = unwrap(value.expressions[0] if isinstance(value, exp.Distinct) else value.this)
            _check_text_value(value, source, target)
            if _is_postgres_bit(value, target):
                value.replace(target_sql(_BIT_NUMBER, value, like=value))
            if target == "sqlserver" and not isinstance(node, exp.GroupConcat):
                _tsql_text_operand(operand)
    if "oracle" not in (source, target):
        return
    for node in list(
        tree.find_all(*_COMPARISONS, exp.Between, exp.In, exp.Coalesce, exp.Greatest, exp.Least, exp.Case)
    ):
        operands = [node.this, node.expression, node.args.get("low"), node.args.get("high"), *node.expressions]
        if isinstance(node, exp.Case):
            operands = [node.this, *(item.this for item in node.args["ifs"])] if node.this else []
        operands = [operand for operand in operands if isinstance(operand, exp.Expr)]
        if not any(is_temporal(unwrap(operand)) or is_zoned(unwrap(operand)) for operand in operands):
            continue
        for operand in operands:
            literal = unwrap(operand)
            if isinstance(literal, exp.Literal) and literal.is_string:
                operand.replace(_oracle_date_text(literal, source))


def _oracle_date_text(literal: Any, source: str) -> exp.Expr:
    """Texto comparado con una fecha, hacia Oracle: allí la conversión depende de ``NLS_DATE_FORMAT``."""
    text = str(literal.name)
    if source == "sqlserver" and _COMPACT_DATE.fullmatch(text):
        text = f"{text[:4]}-{text[4:6]}-{text[6:]}"
    if source == "oracle" or not _is_date_text(exp.Literal.string(text)):
        raise NotTranslatable("una fecha comparada con un texto")
    try:
        dt.date.fromisoformat(text[:10])
    except ValueError:  # '0000-00-00' de MySQL
        raise NotTranslatable("una fecha comparada con un texto") from None
    if len(text) > 10:
        return _oracle_timestamp(text, like=literal)
    return exp.DateStrToDate(this=exp.Literal.string(text))


def _is_date_text(node: exp.Expr) -> bool:
    return isinstance(node, exp.Literal) and node.is_string and _DATE_TEXT.fullmatch(node.name) is not None


# ─── Formatos de fecha ────────────────────────────────────────────────────────────

_ORACLE_MASK = (("YYYY", "%Y"), ("HH24", "%H"), ("MM", "%m"), ("MI", "%M"), ("DD", "%d"), ("SS", "%S"))
_SHARED_MASK = re.compile(r"YYYY|MM|DD|HH24|MI|SS|%[YmdHMS]")
_SHARED_NUMBER_MASK = re.compile(r"[FM90.,]+")
_FORMAT_FUNCTIONS = (exp.TimeToStr, exp.ToChar, exp.StrToTime, exp.StrToDate, exp.NumberToStr)


_TO_TEXT = (exp.TimeToStr, exp.ToChar, exp.NumberToStr)


def date_formats(tree: Any, source: str, target: str) -> None:
    """Máscaras de ``TO_CHAR``, ``FORMAT``, ``DATE_FORMAT`` y ``STR_TO_DATE``: solo las numéricas básicas."""
    if {source, target} == {"postgresql", "oracle"}:
        for node in tree.find_all(*_FORMAT_FUNCTIONS):
            _check_shared_mask(node, source, target)
        return
    if source == "oracle":
        for node in list(tree.find_all(exp.ToChar)):
            mask = _mask(node)
            if mask and is_temporal(unwrap(node.this)):
                mask = mask.upper()
                for oracle, python in _ORACLE_MASK:
                    mask = mask.replace(oracle, python)
                node.replace(exp.TimeToStr(this=node.this.copy(), format=exp.Literal.string(mask)))
    for node in tree.find_all(*_FORMAT_FUNCTIONS):
        value = unwrap(node.this)
        to_text = isinstance(node, _TO_TEXT)
        if isinstance(node, exp.ToChar) and node.args.get("format") is None and _is_plain_text(value, source, target):
            continue
        if to_text and not (is_temporal(value) or is_zoned(value)):
            raise NotTranslatable("un número o un valor de tipo desconocido con formato")
        mask = _mask(node)
        if not mask or re.search(r"[A-Za-z%]", re.sub(r"%[YmdHMS]", "", mask)):
            raise NotTranslatable("un formato de fecha sin equivalente comprobado")
        if not to_text and target not in _MYSQL:
            raise NotTranslatable("un texto convertido a fecha con formato")


def _is_plain_text(value: exp.Expr, source: str, target: str) -> bool:
    """``TO_CHAR(x)`` de Oracle sin máscara: un texto o un entero; con lo demás, renuncia."""
    _check_text_value(value, source, target)
    return is_text(value) or is_integer(value)


def _check_shared_mask(node: Any, source: str, target: str) -> None:
    """PostgreSQL y Oracle comparten las máscaras numéricas; los nombres, ``D`` o ``MS`` no significan lo mismo."""
    value, mask = unwrap(node.this), _mask(node)
    if isinstance(node, exp.ToChar) and node.args.get("format") is None and _is_plain_text(value, source, target):
        return
    if isinstance(node, _TO_TEXT) and is_numeric(value) and _SHARED_NUMBER_MASK.fullmatch(mask):
        return
    if not mask or re.search(r"[A-Za-z%]", _SHARED_MASK.sub("", mask if "%" in mask else mask.upper())):
        raise NotTranslatable("un formato de fecha sin equivalente comprobado")
    # TO_DATE de PostgreSQL quita la hora
    if source == "oracle" and not isinstance(node, _TO_TEXT) and re.search(r"%[HMS]|HH|MI|SS", mask.replace("%m", "")):
        raise NotTranslatable("TO_DATE con hora")


def _mask(node: Any) -> str:
    mask = node.args.get("format")
    return str(mask.name) if isinstance(mask, exp.Literal) and mask.is_string else ""


# ─── Funciones de fecha ───────────────────────────────────────────────────────────

_NATIVE_DATE_FUNCTIONS: frozenset[str] = frozenset(
    {
        "ADDTIME",
        "AGE",
        "DATE_PART",
        "MAKEDATE",
        "NEXT_DAY",
        "NUMTODSINTERVAL",
        "NUMTOYMINTERVAL",
        "PERIOD_ADD",
        "PERIOD_DIFF",
        "SEC_TO_TIME",
        "SUBTIME",
        "TIMEDIFF",
        "TIME_TO_SEC",
        "TO_DSINTERVAL",
        "TO_YMINTERVAL",
        "TRUNC",
    }
)
_DATE_FUNCTIONS = (
    exp.AddMonths,
    exp.DateFromParts,
    exp.DateTrunc,
    exp.DatetimeAdd,
    exp.DatetimeDiff,
    exp.DatetimeSub,
    exp.DatetimeTrunc,
    exp.DayOfWeek,
    exp.DayOfYear,
    exp.Hour,
    exp.Interval,
    exp.LastDay,
    exp.Minute,
    exp.MonthsBetween,
    exp.NextDay,
    exp.Second,
    exp.TimeToUnix,
    exp.TimestampAdd,
    exp.TimestampDiff,
    exp.TimestampSub,
    exp.TimestampTrunc,
    exp.Trunc,
    exp.TsOrDsAdd,
    exp.TsOrDsDiff,
    exp.UnixToTime,
    exp.Week,
    exp.WeekOfYear,
)
_PARTS: frozenset[str] = frozenset({"YEAR", "MONTH", "DAY", "HOUR", "MINUTE", "SECOND"})
#: Días desde un domingo cualquiera: así el día de la semana no depende de DATEFIRST ni de NLS_TERRITORY.
_WEEKDAY = {
    "postgresql": "EXTRACT(DOW FROM {0})",
    "sqlserver": "(DATEDIFF(DAY, '17000103', {0}) % 7)",
    "oracle": "MOD(TRUNC({0}) - DATE '1700-01-03', 7)",
    "mysql": "(DAYOFWEEK({0}) - 1)",
    "mariadb": "(DAYOFWEEK({0}) - 1)",
}


_FRACTIONAL_SECOND = ("postgresql", "oracle")
_WHOLE_SECOND = {
    "postgresql": "FLOOR(EXTRACT(SECOND FROM {0}))",
    "oracle": "FLOOR(EXTRACT(SECOND FROM CAST({0} AS TIMESTAMP)))",
}
_SECOND_WITH_FRACTION = {
    "mysql": "(EXTRACT(SECOND_MICROSECOND FROM {0}) / 1000000)",
    "mariadb": "(EXTRACT(SECOND_MICROSECOND FROM {0}) / 1000000)",
    "sqlserver": "(DATEPART(SECOND, {0}) + DATEPART(MICROSECOND, {0}) / 1000000.0)",
}


def date_functions(tree: Any, source: str, target: str) -> None:
    """Funciones de fecha: traduce las que tienen equivalente comprobado y renuncia con las demás."""
    for node in list(tree.find_all(exp.Extract)):
        _extract_part(node, source, target)
    for node in list(tree.find_all(exp.Hour, exp.Minute, exp.Second)):
        if is_datetime(unwrap(node.this)):
            part = type(node).__name__.upper()
            node.replace(_extract(part, unwrap(node.this), source, target, like=node))
    for node in list(tree.find_all(exp.Year, exp.Month, exp.Day)):
        if target == "oracle":
            node.replace(exp.Extract(this=exp.var(type(node).__name__.upper()), expression=unwrap(node.this).copy()))
    if source == "postgresql":
        for node in list(tree.find_all(exp.TimestampTrunc, exp.DateTrunc)):
            _postgres_date_trunc(node, target)
    for node in list(tree.find_all(exp.LastDay)):
        if is_temporal(unwrap(node.this)):
            node.replace(_last_day(node, unwrap(node.this), source, target))
    for node in list(tree.find_all(exp.DayOfWeek)):
        if source in _MYSQL and is_temporal(unwrap(node.this)):
            node.replace(target_sql(f"({_WEEKDAY[target]} + 1)", unwrap(node.this), like=node))
    for node in list(tree.find_all(exp.Anonymous)):
        if is_numeric_trunc(node):
            template = {"sqlserver": "ROUND({0}, 0, 1)", "postgresql": "TRUNC({0})"}.get(target, "TRUNCATE({0}, 0)")
            node.replace(target_sql(template, node.expressions[0], like=node))
    for node in tree.find_all(*_DATE_FUNCTIONS):
        if not _keeps_meaning(node, source):
            name = node.sql_name() if isinstance(node, exp.Func) else type(node).__name__.upper()
            raise NotTranslatable(f"la función de fecha {name} sin equivalente comprobado")
    for node in tree.find_all(exp.Anonymous):
        if node.name.upper() in _NATIVE_DATE_FUNCTIONS:
            raise NotTranslatable(f"la función de fecha {node.name.upper()} sin equivalente comprobado")


def _keeps_meaning(node: Any, source: str) -> bool:
    """``TRUNC(número, n)`` y ``TRUNC(fecha, 'MM' | 'YYYY')`` de Oracle: sqlglot los traduce bien."""
    if isinstance(node, exp.Trunc):
        return is_numeric(node.this)
    return (
        source == "oracle"
        and isinstance(node, (exp.DateTrunc, exp.TimestampTrunc))
        and str(node.args["unit"].name).upper() in ("MONTH", "YEAR")
    )


def _extract(part: str, value: exp.Expr, source: str, target: str, *, like: exp.Expr) -> exp.Expr:
    if part == "SECOND" and not is_date(value):  # con decimales en PostgreSQL y Oracle; sin ellos en los demás
        fraction = source in _FRACTIONAL_SECOND
        if fraction != (target in _FRACTIONAL_SECOND):
            return target_sql((_SECOND_WITH_FRACTION if fraction else _WHOLE_SECOND)[target], value, like=like)
    if target == "sqlserver":
        return target_sql(f"DATEPART({part}, {{0}})", value, like=like)
    if target == "oracle" and part in ("HOUR", "MINUTE", "SECOND") and not is_interval(value):
        value = exp.Cast(this=value.copy(), to=exp.DataType.build("TIMESTAMP"))
    return exp.Extract(this=exp.var(part), expression=value.copy())


def _extract_part(node: Any, source: str, target: str) -> None:
    part, value = str(node.this.name).upper(), unwrap(node.expression)
    if part in _PARTS:
        node.replace(_extract(part, value, source, target, like=node))
    elif part == "DOW" and source == "postgresql" and is_temporal(value):
        node.replace(target_sql(_WEEKDAY[target], value, like=node))
    else:
        raise NotTranslatable(f"la función de fecha EXTRACT({part}) sin equivalente comprobado")


_TRUNC_MONTH = {
    "mysql": "CAST(DATE_FORMAT({0}, '%Y-%m-01') AS DATETIME)",
    "mariadb": "CAST(DATE_FORMAT({0}, '%Y-%m-01') AS DATETIME)",
    "sqlserver": "DATETIME2FROMPARTS(YEAR({0}), MONTH({0}), 1, 0, 0, 0, 0, 0)",
    "oracle": "TRUNC({0}, 'MM')",
}


def _postgres_date_trunc(node: Any, target: str) -> None:
    """``date_trunc('month' | 'year', x)``; las demás unidades quedan para :func:`_keeps_meaning`."""
    value, unit = unwrap(node.this), node.args.get("unit")
    if isinstance(value, exp.Cast) and is_date(unwrap(value.this)):  # PostgreSQL guarda una fecha como timestamptz
        value = unwrap(value.this)
    name = str(unit.name).upper() if unit is not None else ""
    if not is_temporal(value) or name not in ("MONTH", "YEAR"):
        return
    template = _TRUNC_MONTH[target]
    if name == "YEAR":
        template = template.replace("%m", "01").replace("MONTH({0})", "1").replace("'MM'", "'YYYY'")
    node.replace(target_sql(template, value, like=node))


def _last_day(node: Any, value: exp.Expr, source: str, target: str) -> exp.Expr:
    """Último día del mes: con la hora de la fecha si el origen es Oracle; sin ella en los demás."""
    month_end = "CAST(DATE_TRUNC('MONTH', {0}) + INTERVAL '1 MONTH' - INTERVAL '1 DAY' AS DATE)"
    if source == "oracle":
        template = "DATE_ADD({0}, INTERVAL DATEDIFF(LAST_DAY({0}), {0}) DAY)"
        if target == "postgresql":
            template = f"({{0}} + ({month_end} - CAST({{0}} AS DATE)) * INTERVAL '1 DAY')"
        elif target == "sqlserver":
            template = "DATEADD(DAY, DATEDIFF(DAY, {0}, EOMONTH({0})), {0})"
        return target_sql(template, value, like=node)
    template = {"postgresql": month_end, "sqlserver": "EOMONTH({0})"}.get(target, "LAST_DAY({0})")
    if target == "oracle" and not is_date(value):
        template = "LAST_DAY(TRUNC({0}))"
    return target_sql(template, value, like=node)


# ─── Texto ────────────────────────────────────────────────────────────────────────

_TEXT_FUNCTIONS = (exp.Left, exp.Right, exp.Upper, exp.Lower, exp.Trim, exp.Substring, exp.Concat, exp.DPipe)


def tsql_string_plus(tree: Any) -> None:
    """``a + b`` de SQL Server con operandos de texto → concatenación (``||`` / ``CONCAT`` según el destino)."""

    def textual(node: exp.Expr) -> bool:
        return is_text(node) or isinstance(node, _TEXT_FUNCTIONS)

    # De abajo arriba: en ``a + ' - ' + b`` el ``+`` interior se convierte antes que el exterior.
    for node in reversed(list(tree.find_all(exp.Add))):
        left, right = unparen(node.this), unparen(node.expression)
        if not (textual(left) or textual(right)):
            continue
        if is_numeric(left) or is_numeric(right):  # SQL Server convierte el texto y suma
            raise NotTranslatable("una suma de texto y número")
        if any(is_temporal(side) or is_zoned(side) for side in (left, right)):  # convierte el texto a fecha
            raise NotTranslatable("una suma de fecha y texto")
        joined = exp.DPipe(this=node.this.copy(), expression=node.expression.copy(), safe=False)
        joined.type = exp.DataType.build("VARCHAR")
        node.replace(joined)


def oracle_target_text(tree: Any, source: str) -> None:
    """``LEFT`` y ``RIGHT`` no existen en Oracle. ``LEFT(x, -2)`` de PostgreSQL quita los dos últimos caracteres."""
    for node in list(tree.find_all(exp.Left)):
        length = unparen(node.expression)
        if source == "postgresql" and not (isinstance(length, exp.Literal) and length.is_int):
            raise NotTranslatable("LEFT con una longitud que puede ser negativa")
        _check_text_value(unwrap(node.this), source, "oracle")
        node.replace(target_sql("SUBSTR({0}, 1, {1})", node.this, node.expression, like=node))
    if any(tree.find_all(exp.Right)):
        raise NotTranslatable("RIGHT, que no existe en Oracle")


__all__: list[str] = [
    "aggregates",
    "conversions",
    "current_dates",
    "date_formats",
    "date_functions",
    "implicit_conversions",
    "oracle_target_text",
    "plain_converts",
    "row_limits",
    "tsql_string_plus",
]
