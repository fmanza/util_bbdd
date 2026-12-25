"""Comprobaciones de fidelidad de las vistas: lo que sqlglot genera sin error y da otro resultado (sesión 2026-12-25).

Cada función traduce lo que tiene un equivalente comprobado en motor real y lanza :class:`~._nodes.NotTranslatable` con
lo demás, para que la vista se emita sin reescribir. Requieren los tipos de :func:`._nodes.annotate`.
"""

from __future__ import annotations

import re

from typing import Any

from sqlglot import exp

from ._nodes import (
    TEXT_TYPES,
    NotTranslatable,
    has_decimal_scale,
    is_date,
    is_datetime,
    is_numeric,
    is_temporal,
    is_text,
    is_zoned,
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


def conversions(tree: Any, source: str, target: str) -> None:
    """``CAST``, ``CONVERT`` y ``TRY_CAST`` que dan otro valor en ``target``."""
    if any(node.args.get("style") for node in tree.find_all(exp.Convert)):
        raise NotTranslatable("CONVERT con estilo")
    for node in list(tree.find_all(exp.Cast)):
        if node.args.get("default") is not None or (isinstance(node, exp.TryCast) and source == "sqlserver"):
            raise NotTranslatable("una conversión que no falla con valores no válidos")
        kind = node.to.this
        if kind in (_Type.DECIMAL, _Type.BIGDECIMAL):
            _decimal_cast(node, source, target)
        elif kind in exp.DataType.INTEGER_TYPES:
            _integer_cast(node, source, target)
        elif kind == _Type.DATE:
            _date_cast(node, source, target)
        elif kind in TEXT_TYPES:
            _text_cast(node, source, target)
        elif target == "oracle" and is_datetime(node) and _is_date_text(node.this):
            text = str(node.this.name).replace("T", " ")
            literal = exp.Literal.string(text if " " in text else f"{text} 00:00:00")
            node.replace(target_sql("TIMESTAMP {0}", literal, like=node))
    if target == "oracle":  # DATE(x) de MySQL
        for node in list(tree.find_all(exp.TsOrDsToDate, exp.Date)):
            if is_datetime(unwrap(node.this)):
                node.replace(target_sql("TRUNC({0})", unwrap(node.this), like=node))


def _decimal_cast(node: Any, source: str, target: str) -> None:
    """``DECIMAL`` sin precisión: entero en SQL Server, MySQL y MariaDB; con todos los decimales en los demás."""
    if node.to.expressions:
        return
    if source in _DEFAULT_DECIMAL:
        node.to.replace(exp.DataType.build(_DEFAULT_DECIMAL[source]))
    elif target in _DEFAULT_DECIMAL:
        value = unparen(node.this)
        if has_decimal_scale(value) or (isinstance(value, exp.Literal) and not value.is_string):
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
        node.replace(exp.DateStrToDate(this=exp.Literal.string(value.name[:10])))
        return
    if "oracle" not in (source, target) or is_date(value) or _is_date_text(value):
        return
    if source == "oracle" or not is_datetime(value):
        raise NotTranslatable("CAST a DATE, que en Oracle conserva la hora")
    node.replace(target_sql("TRUNC({0})", value, like=node))


def _text_cast(node: Any, source: str, target: str) -> None:
    """Fecha a texto sin formato: cada motor usa el suyo; solo coincide el de las fechas sin hora fuera de Oracle."""
    value = unwrap(node.this)
    if not (is_temporal(value) or is_zoned(value)):
        return
    if "oracle" in (source, target) or not is_date(value):
        raise NotTranslatable("una fecha convertida a texto sin formato")


def _is_date_text(node: exp.Expr) -> bool:
    return isinstance(node, exp.Literal) and node.is_string and _DATE_TEXT.fullmatch(node.name) is not None


# ─── Formatos de fecha ────────────────────────────────────────────────────────────

_ORACLE_MASK = (("YYYY", "%Y"), ("HH24", "%H"), ("MM", "%m"), ("MI", "%M"), ("DD", "%d"), ("SS", "%S"))
_FORMAT_FUNCTIONS = (exp.TimeToStr, exp.ToChar, exp.StrToTime, exp.StrToDate, exp.NumberToStr)


def date_formats(tree: Any, source: str, target: str) -> None:
    """Máscaras de ``TO_CHAR``, ``FORMAT``, ``DATE_FORMAT`` y ``STR_TO_DATE``: solo las numéricas básicas."""
    if {source, target} == {"postgresql", "oracle"}:  # las mismas máscaras en los dos
        for node in tree.find_all(exp.StrToDate, exp.StrToTime):
            # TO_DATE de PostgreSQL quita la hora
            if source == "oracle" and re.search(r"%[HIMSp]|HH|MI|SS", _mask(node)):
                raise NotTranslatable("TO_DATE con hora")
        return
    if source == "oracle":
        for node in list(tree.find_all(exp.ToChar)):
            mask = _mask(node)
            if mask and is_temporal(unwrap(node.this)):
                for oracle, python in _ORACLE_MASK:
                    mask = mask.replace(oracle, python)
                node.replace(exp.TimeToStr(this=node.this.copy(), format=exp.Literal.string(mask)))
    for node in tree.find_all(*_FORMAT_FUNCTIONS):
        value = unwrap(node.this)
        to_text = isinstance(node, (exp.TimeToStr, exp.ToChar, exp.NumberToStr))
        if to_text and not (is_temporal(value) or is_zoned(value)):
            raise NotTranslatable("un número o un valor de tipo desconocido con formato")
        mask = _mask(node)
        if not mask or re.search(r"[A-Za-z%]", re.sub(r"%[YmdHMS]", "", mask)):
            raise NotTranslatable("un formato de fecha sin equivalente comprobado")
        if not to_text and target not in _MYSQL:
            raise NotTranslatable("un texto convertido a fecha con formato")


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


def date_functions(tree: Any, source: str, target: str) -> None:
    """Funciones de fecha: traduce las que tienen equivalente comprobado y renuncia con las demás."""
    for node in list(tree.find_all(exp.Extract)):
        _extract_part(node, source, target)
    for node in list(tree.find_all(exp.Hour, exp.Minute, exp.Second)):
        if is_datetime(unwrap(node.this)):
            part = type(node).__name__.upper()
            node.replace(_extract(part, unwrap(node.this), target, like=node))
    for node in list(tree.find_all(exp.Year, exp.Month, exp.Day)):
        if target == "oracle":
            node.replace(exp.Extract(this=exp.var(type(node).__name__.upper()), expression=unwrap(node.this).copy()))
    for node in list(tree.find_all(exp.LastDay)):
        if is_temporal(unwrap(node.this)):
            node.replace(_last_day(node, unwrap(node.this), source, target))
    for node in list(tree.find_all(exp.DayOfWeek)):
        if source in _MYSQL and is_temporal(unwrap(node.this)):
            node.replace(target_sql(f"({_WEEKDAY[target]} + 1)", unwrap(node.this), like=node))
    for node in tree.find_all(*_DATE_FUNCTIONS):
        if not _keeps_meaning(node, source):
            name = node.sql_name() if isinstance(node, exp.Func) else type(node).__name__.upper()
            raise NotTranslatable(f"la función de fecha {name} sin equivalente comprobado")
    for node in tree.find_all(exp.Anonymous):
        if node.name.upper() in _NATIVE_DATE_FUNCTIONS:
            raise NotTranslatable(f"la función de fecha {node.name.upper()} sin equivalente comprobado")


def _keeps_meaning(node: Any, source: str) -> bool:
    """``TRUNC(número)`` y ``TRUNC(fecha, 'MM' | 'YYYY')`` de Oracle: sqlglot los traduce bien."""
    if isinstance(node, exp.Trunc):
        return is_numeric(node.this)
    return (
        source == "oracle"
        and isinstance(node, (exp.DateTrunc, exp.TimestampTrunc))
        and str(node.args["unit"].name).upper() in ("MONTH", "YEAR")
    )


def _extract(part: str, value: exp.Expr, target: str, *, like: exp.Expr) -> exp.Expr:
    if target == "sqlserver":
        return target_sql(f"DATEPART({part}, {{0}})", value, like=like)
    if target == "oracle" and part in ("HOUR", "MINUTE", "SECOND"):
        value = exp.Cast(this=value.copy(), to=exp.DataType.build("TIMESTAMP"))
    return exp.Extract(this=exp.var(part), expression=value.copy())


def _extract_part(node: Any, source: str, target: str) -> None:
    part, value = str(node.this.name).upper(), unwrap(node.expression)
    if part in _PARTS:
        node.replace(_extract(part, value, target, like=node))
    elif part == "DOW" and source == "postgresql" and is_temporal(value):
        node.replace(target_sql(_WEEKDAY[target], value, like=node))
    else:
        raise NotTranslatable(f"la función de fecha EXTRACT({part}) sin equivalente comprobado")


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
        joined = exp.DPipe(this=node.this.copy(), expression=node.expression.copy(), safe=False)
        joined.type = exp.DataType.build("VARCHAR")
        node.replace(joined)


def oracle_target_text(tree: Any) -> None:
    """``LEFT`` y ``RIGHT`` no existen en Oracle."""
    for node in list(tree.find_all(exp.Left)):
        node.replace(target_sql("SUBSTR({0}, 1, {1})", node.this, node.expression, like=node))
    if any(tree.find_all(exp.Right)):
        raise NotTranslatable("RIGHT, que no existe en Oracle")


__all__: list[str] = [
    "aggregates",
    "conversions",
    "date_formats",
    "date_functions",
    "oracle_target_text",
    "row_limits",
    "tsql_string_plus",
]
