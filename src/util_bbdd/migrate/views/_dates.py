"""Aritmética de fechas de las vistas, con la unidad y el resultado del motor origen (sesión 2026-12-25).

Sustituye cada suma, resta o diferencia de fechas por el SQL del destino que da el mismo valor (:func:`date_arithmetic`)
y, si no hay uno comprobado, lanza :class:`~._nodes.NotTranslatable`. Requiere los tipos de :func:`._nodes.annotate`.

Lo que cambia de un motor a otro:

- ``fecha ± n``: días en Oracle, PostgreSQL y SQL Server (con decimales, en los dos últimos no); un número en MySQL.
- ``fecha - fecha``: días con decimales en Oracle, días en PostgreSQL y un intervalo si alguna lleva hora.
- ``DATEDIFF``: SQL Server cuenta los cambios de unidad (de 23:59 a 00:01 hay un día) y MySQL, días sin la hora.
- Sumar meses a un fin de mes: ``ADD_MONTHS`` de Oracle va al último día del mes; los demás conservan el día.
"""

from __future__ import annotations

import re

from fractions import Fraction
from typing import Any

from sqlglot import exp

from ._nodes import (
    NotTranslatable,
    is_date,
    is_integer,
    is_interval,
    is_numeric,
    is_oracle_date,
    is_temporal,
    is_untyped,
    is_zoned,
    target_sql,
    unit_name,
    unparen,
    unwrap,
)

_SECONDS: dict[str, int] = {"SECOND": 1, "MINUTE": 60, "HOUR": 3600, "DAY": 86400, "WEEK": 604800}
_MONTHS: dict[str, int] = {"MONTH": 1, "QUARTER": 3, "YEAR": 12}
_TIME_UNITS: frozenset[str] = frozenset({"SECOND", "MINUTE", "HOUR"})
#: Abreviaturas de ``DATEADD``/``DATEDIFF`` (SQL Server) que sqlglot no normaliza y nombres de PostgreSQL.
_UNIT_ALIASES: dict[str, str] = {
    "HH": "HOUR",
    "MI": "MINUTE",
    "N": "MINUTE",
    "SS": "SECOND",
    "S": "SECOND",
    "DAYOFYEAR": "DAY",
    "DY": "DAY",
    "Y": "DAY",
    "WEEKDAY": "DAY",
    "DW": "DAY",
    "W": "DAY",
    "MON": "MONTH",
    "MIN": "MINUTE",
    "SEC": "SECOND",
}
_PG_INTERVAL = re.compile(r"(-?\d+) (day|mon|year|hour|minute|second|week|month)s?", re.ASCII)
_PG_TIME_INTERVAL = re.compile(r"(-?)(\d+):(\d\d):(\d\d)", re.ASCII)
_DATE_LITERAL = re.compile(r"(\d{4})-?(\d\d)-?(\d\d)", re.ASCII)
_ATOMIC = (exp.Column, exp.Literal, exp.Func, exp.Paren, exp.Subquery)
_MYSQL = ("mysql", "mariadb")


def date_arithmetic(tree: Any, source: str, target: str) -> Any:
    """Sustituye la aritmética de fechas de ``tree`` por su equivalente en ``target``.

    Raises:
        NotTranslatable: Si alguna operación no tiene un equivalente comprobado.
    """
    # De abajo arriba: al reemplazar un nodo, sus ancestros siguen en el árbol y ven el hijo ya reescrito.
    for node in reversed(list(tree.find_all(exp.Add, exp.Sub, exp.DateAdd, exp.DateSub, exp.DateDiff))):
        replacement = _arithmetic(node, source, target)
        if replacement is not None:
            node.replace(replacement)
    return tree


def _arithmetic(node: Any, source: str, target: str) -> exp.Expr | None:
    left, right = unwrap(node.this), unwrap(node.expression)
    if isinstance(node, exp.DateDiff):
        return _boundaries(node, left, right, _unit(unit_name(node)), target)
    subtract = isinstance(node, (exp.Sub, exp.DateSub))
    if isinstance(node, (exp.DateAdd, exp.DateSub)):
        amount = right.this if isinstance(right, exp.Interval) else right
        unit = unit_name(right if isinstance(right, exp.Interval) and right.args.get("unit") else node)
        return _shift(node, left, amount, _unit(unit), subtract=subtract, target=target)
    if is_interval(left) and not subtract:
        left, right = right, left
    if is_interval(right):
        if is_interval(left):
            raise NotTranslatable("operaciones con intervalos")
        amount, unit = _interval(right)
        return _shift(node, left, amount, unit, subtract=subtract, target=target)
    if subtract and is_temporal(left) and is_temporal(right):
        return _difference(node, left, right, source, target)
    return _number_of_days(node, left, right, source, target)


def _number_of_days(node: Any, left: exp.Expr, right: exp.Expr, source: str, target: str) -> exp.Expr | None:
    """``fecha ± n``; ``None`` si ``node`` es una suma o resta sin fechas."""
    subtract = isinstance(node, exp.Sub)
    if not subtract and (is_temporal(right) or is_zoned(right)):
        left, right = right, left
    if not (is_temporal(left) or is_zoned(left)):
        if is_temporal(right) or is_zoned(right):
            raise NotTranslatable("aritmética de fechas sobre un tipo desconocido")
        # En MySQL ``+`` y ``-`` siempre son de números; en los demás, un operando sin tipo podría ser una fecha.
        if source not in _MYSQL and (is_untyped(left) or is_untyped(right)):
            raise NotTranslatable("una suma o resta sobre un tipo desconocido")
        return None
    if any(is_interval(part) for part in right.walk()):  # n * INTERVAL '1 day'
        raise NotTranslatable("operaciones con intervalos")
    if not is_numeric(right):
        raise NotTranslatable("aritmética de fechas sobre un tipo desconocido")
    if source in _MYSQL:
        raise NotTranslatable("una fecha usada como número")
    if source == "oracle" and not is_oracle_date(left):
        raise NotTranslatable("TIMESTAMP ± número")
    seconds = _exact_seconds(right)
    if seconds is not None:
        return _shift(node, left, seconds, "SECOND", subtract=subtract, target=target)
    if source == "oracle" and not is_integer(right):
        # Oracle redondea al segundo: 1/24 de día son 3600 segundos.
        product = exp.Mul(this=_operand(right), expression=exp.Literal.number(86400))
        rounded = exp.Round(this=product, decimals=exp.Literal.number(0))
        return _shift(node, left, rounded, "SECOND", subtract=subtract, target=target, checked=True)
    return _shift(node, left, right, "DAY", subtract=subtract, target=target)


# ─── Sumar o restar una cantidad ──────────────────────────────────────────────────


def _shift(
    node: Any, value: exp.Expr, amount: exp.Expr, unit: str, *, subtract: bool, target: str, checked: bool = False
) -> exp.Expr:
    """``value ± amount unit``; ``checked``: la cantidad ya es entera aunque su tipo no lo diga."""
    if not (is_temporal(value) or is_zoned(value)):
        raise NotTranslatable("aritmética de fechas sobre un tipo desconocido")
    if isinstance(amount, exp.Literal) and amount.is_string:  # MySQL guarda INTERVAL '30' DAY
        amount = _integer(amount.name)
    if not checked and not is_integer(amount):
        raise NotTranslatable("intervalos con una cantidad que no es un entero")
    amount = _operand(amount)
    whole_day = is_date(value) and unit not in _TIME_UNITS
    keeps_date = whole_day and node.type is not None and is_date(node)
    if target in _MYSQL:
        return target_sql(
            f"DATE_{'SUB' if subtract else 'ADD'}({{0}}, INTERVAL {{1}} {unit})", value, amount, like=node
        )
    if target == "sqlserver":
        base = "CAST({0} AS DATETIME2)" if is_date(value) and unit in _TIME_UNITS else "{0}"
        return target_sql(f"DATEADD({unit}, {'-' if subtract else ''}{{1}}, {base})", value, amount, like=node)
    if target == "postgresql":
        sql = _postgres_shift(amount, unit, "-" if subtract else "+")
        return target_sql(f"CAST({sql} AS DATE)" if keeps_date else sql, value, amount, like=node)
    return _oracle_shift(node, value, amount, unit, subtract=subtract)


def _postgres_shift(amount: exp.Expr, unit: str, sign: str) -> str:
    size, unit = (3, "MONTH") if unit == "QUARTER" else (1, unit)
    if isinstance(amount, exp.Literal):
        return f"({{0}} {sign} INTERVAL '{int(amount.name) * size} {unit}')"
    return f"({{0}} {sign} {{1}} * INTERVAL '{size} {unit}')"


def _oracle_shift(node: Any, value: exp.Expr, amount: exp.Expr, unit: str, *, subtract: bool) -> exp.Expr:
    sign = "-" if subtract else "+"
    if unit in _SECONDS:
        size, unit = (7, "DAY") if unit == "WEEK" else (1, unit)
        count = "{1}" if size == 1 else f"{{1}} * {size}"
        if is_date(value) and unit == "DAY":
            return target_sql(f"({{0}} {sign} {count})", value, amount, like=node)
        return target_sql(f"({{0}} {sign} NUMTODSINTERVAL({count}, '{unit}'))", value, amount, like=node)
    months = f"{'-' if subtract else ''}{{1}}" + (f" * {_MONTHS[unit]}" if _MONTHS[unit] > 1 else "")
    # ADD_MONTHS lleva un fin de mes al fin de mes (29-02 + 1 mes = 31-03); el mínimo con «día 1 + los días que
    # llevaba» da lo mismo que los demás motores.
    day = "{0}" if is_date(value) else "TRUNC({0})"
    shifted = (
        f"LEAST(ADD_MONTHS({day}, {months}), ADD_MONTHS(TRUNC({{0}}, 'MM'), {months}) + ({day} - TRUNC({{0}}, 'MM')))"
    )
    if is_date(value):
        return target_sql(shifted, value, amount, like=node)
    return target_sql(f"({{0}} + NUMTODSINTERVAL({shifted} - {day}, 'DAY'))", value, amount, like=node)


# ─── Diferencias ──────────────────────────────────────────────────────────────────


def _difference(node: Any, end: exp.Expr, start: exp.Expr, source: str, target: str) -> exp.Expr | None:
    """``fecha - fecha``; ``None`` si el destino da lo mismo con la misma resta."""
    if source == "postgresql" and is_date(end) and is_date(start):
        return _boundaries(node, end, start, "DAY", target)
    if source == "postgresql" and target == "oracle" and not (is_date(end) or is_date(start)):
        return None  # un intervalo en los dos
    if source != "oracle" or not (is_oracle_date(end) and is_oracle_date(start)):
        raise NotTranslatable("la resta de fechas con hora (un intervalo o un número, según el motor)")
    if target in _MYSQL:
        return target_sql("(TIMESTAMPDIFF(SECOND, {1}, {0}) / 86400E0)", end, start, like=node)
    if target == "sqlserver":
        return target_sql("(DATEDIFF_BIG(SECOND, {1}, {0}) / 86400E0)", end, start, like=node)
    first, second = (f"CAST({{{i}}} AS TIMESTAMP)" if is_date(x) else f"{{{i}}}" for i, x in enumerate((end, start)))
    return target_sql(f"(EXTRACT(EPOCH FROM ({first} - {second})) / 86400)", end, start, like=node)


def _boundaries(node: Any, end: exp.Expr, start: exp.Expr, unit: str, target: str) -> exp.Expr:
    """``DATEDIFF``: cambios de ``unit`` entre ``start`` y ``end`` (en días, también la función de MySQL)."""
    end, start = _date_literal(end), _date_literal(start)
    if not (is_temporal(end) and is_temporal(start)):
        raise NotTranslatable("aritmética de fechas sobre un tipo desconocido")
    if unit == "WEEK":  # el primer día de la semana depende del motor y de su configuración
        raise NotTranslatable("DATEDIFF en semanas")
    if target == "sqlserver":
        return target_sql(f"DATEDIFF({unit}, {{1}}, {{0}})", end, start, like=node)
    return target_sql(_boundaries_sql(end, start, unit, target), end, start, like=node)


def _boundaries_sql(end: exp.Expr, start: exp.Expr, unit: str, target: str) -> str:
    def part(name: str) -> tuple[str, str]:
        return _part(name, 0, end, target), _part(name, 1, start, target)

    if unit == "DAY":
        return _days(end, start, target)
    if unit in _MONTHS:
        years = "({} - {})".format(*part("YEAR"))
        if unit == "YEAR":
            return years
        last, first = part("MONTH")
        if unit == "MONTH":
            return f"({years} * 12 + {last} - {first})"
        return f"({years} * 4 + FLOOR(({last} + 2) / 3) - FLOOR(({first} + 2) / 3))"
    sql = f"({_days(end, start, target)} * 24 + {' - '.join(part('HOUR'))})"
    if unit != "HOUR":
        sql = f"({sql} * 60 + {' - '.join(part('MINUTE'))})"
    if unit == "SECOND":
        sql = f"({sql} * 60 + {' - '.join(part('SECOND'))})"
    return sql


def _days(end: exp.Expr, start: exp.Expr, target: str) -> str:
    if target in _MYSQL:
        return "DATEDIFF({0}, {1})"
    cast = "TRUNC({{{}}})" if target == "oracle" else "CAST({{{}}} AS DATE)"
    return "({} - {})".format(*(f"{{{i}}}" if is_date(x) else cast.format(i) for i, x in enumerate((end, start))))


def _part(name: str, index: int, value: exp.Expr, target: str) -> str:
    if name in _TIME_UNITS and is_date(value):
        return "0"
    operand = f"{{{index}}}"
    if target == "oracle" and name in _TIME_UNITS:  # EXTRACT(HOUR FROM fecha) de Oracle solo admite TIMESTAMP
        operand = f"CAST({operand} AS TIMESTAMP)"
    sql = f"EXTRACT({name} FROM {operand})"
    return f"FLOOR({sql})" if name == "SECOND" else sql  # PostgreSQL y Oracle dan los segundos con decimales


# ─── Unidades, intervalos y literales ─────────────────────────────────────────────


def _unit(name: str) -> str:
    name = name if name in _UNIT_ALIASES else name.removesuffix("S") or name
    name = _UNIT_ALIASES.get(name, name)
    if name not in _SECONDS and name not in _MONTHS:
        raise NotTranslatable(f"la unidad de fecha {name} sin equivalente comprobado")
    return name


def _interval(node: Any) -> tuple[exp.Expr, str]:
    """Cantidad y unidad de un intervalo constante."""
    if isinstance(node, exp.Interval) and node.args.get("unit") is not None:
        return node.this, _unit(unit_name(node))
    value = node.this if isinstance(node, (exp.Interval, exp.Cast)) else None
    if isinstance(value, exp.Literal) and value.is_string:  # '1 day'::interval, '02:00:00'::interval
        if match := _PG_INTERVAL.fullmatch(value.name):
            return exp.Literal.string(match[1]), _unit(match[2].upper())
        if match := _PG_TIME_INTERVAL.fullmatch(value.name):
            seconds = int(match[2]) * 3600 + int(match[3]) * 60 + int(match[4])
            unit = next(name for name in ("HOUR", "MINUTE", "SECOND") if seconds % _SECONDS[name] == 0)
            return exp.Literal.string(f"{match[1]}{seconds // _SECONDS[unit]}"), unit
    raise NotTranslatable("intervalos que no son una cantidad y una unidad")


def _integer(text: str) -> exp.Expr:
    digits = text.strip().removeprefix("+")
    negative = digits.startswith("-")
    digits = digits.removeprefix("-")
    if not (digits.isascii() and digits.isdigit()):
        raise NotTranslatable("intervalos con una cantidad que no es un entero")
    number = exp.Literal.number(int(digits))
    return exp.Neg(this=number) if negative else number


def _exact_seconds(node: exp.Expr) -> exp.Expr | None:
    """Segundos de una constante de días con decimales (``0.5``) si son exactos."""
    node = unparen(node)
    if not isinstance(node, exp.Literal) or node.is_string or node.name.isdigit():
        return None
    seconds = Fraction(node.name) * 86400
    return exp.Literal.number(int(seconds)) if seconds.denominator == 1 else None


def _date_literal(node: exp.Expr) -> exp.Expr:
    """``'2024-01-31'`` o ``'20240131'`` como fecha; cualquier otro nodo, tal cual."""
    if not (isinstance(node, exp.Literal) and node.is_string):
        return node
    match = _DATE_LITERAL.fullmatch(node.name)
    if match is None:
        return node
    # Como TO_DATE con máscara en Oracle: CAST('2024-01-31' AS DATE) depende allí de NLS_DATE_FORMAT.
    date = exp.DateStrToDate(this=exp.Literal.string("-".join(match.groups())))
    date.type = exp.DataType.build("DATE")
    return date


def _operand(node: exp.Expr) -> exp.Expr:
    """``node`` entre paréntesis si hacen falta para operar con él."""
    inner = unparen(node)
    return inner if isinstance(inner, _ATOMIC) else exp.Paren(this=inner.copy())


__all__: list[str] = ["date_arithmetic"]
