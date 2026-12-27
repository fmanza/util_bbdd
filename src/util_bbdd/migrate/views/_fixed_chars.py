"""Textos ``CHAR(n)`` más cortos que ``n``: cada motor los da con sus espacios finales o sin ellos.

SQL Server y Oracle los completan al leerlos; MySQL y MariaDB los quitan; PostgreSQL los quita en ``||`` y en casi todas las
funciones, pero no en ``concat``, ``LIKE`` ni ``octet_length``. La reescritura los quita (``RTRIM``) o los pone (``RPAD``)
donde cambiarían el resultado. Una columna que solo se muestra o se compara con un literal u otro ``CHAR`` queda igual:
ahí los espacios no cuentan.

En Oracle, un ``CHAR`` corto no es igual al mismo texto en un ``VARCHAR2``; en los demás, sí. Esa diferencia no se traduce
desde Oracle: allí esas comparaciones solo aciertan con valores que ocupan todo el tamaño, y esos no cambian.
"""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass
from typing import Any

from sqlglot import exp

from ._nodes import (
    TEXT_TYPES,
    NotTranslatable,
    cte_of,
    is_target_sql,
    is_when,
    names_itself,
    target_sql,
    type_of,
    unparen,
)

_Type = exp.DataType.Type
_MYSQL = ("mysql", "mariadb")
#: Completan con espacios lo que leen de una columna ``CHAR(n)``.
_PADDED = ("sqlserver", "oracle")
_FIXED = (_Type.CHAR, _Type.NCHAR, _Type.BPCHAR)
#: ``CAST(x AS VARCHAR)`` sin longitud, en SQL Server.
_CAST_SIZE = 30
#: Longitud máxima de un ``CHAR`` de Oracle.
_ORACLE_MAX = 2000
#: Funciones que cuentan bytes y que sqlglot no interpreta.
BYTE_FUNCTIONS = ("LENGTHB", "OCTET_LENGTH", "DATALENGTH")

_COMPARISONS = (exp.EQ, exp.NEQ, exp.GT, exp.GTE, exp.LT, exp.LTE, exp.NullSafeEQ, exp.NullSafeNEQ, exp.Between, exp.In)
_LIKES = (exp.Like, exp.ILike)
_REGEXPS = (exp.RegexpLike, exp.RegexpILike)
#: Dan el mismo valor, con el mismo tipo.
_SAME = (exp.Paren, exp.Max, exp.Min, exp.Lag, exp.Lead, exp.FirstValue, exp.LastValue, exp.Window)
#: Conservan los espacios del final.
_CASED = (exp.Upper, exp.Lower)
_CUTS = (exp.Substring, exp.Left)
#: Los espacios del final cambian lo que dan.
_TEXT_USES = (
    exp.Concat,
    exp.ConcatWs,
    exp.DPipe,
    exp.GroupConcat,
    exp.Length,
    exp.RegexpReplace,
    exp.Replace,
    exp.Right,
)
#: Muestran, agrupan, ordenan o cuentan la columna sin cambiarla.
_HARMLESS = (
    exp.Alias,
    exp.Count,
    exp.Distinct,
    exp.Group,
    exp.Is,
    exp.Order,
    exp.Ordered,
    exp.Query,
    exp.Tuple,
    exp.Window,
)


def fixed_chars(tree: Any, source: str, target: str) -> None:
    """Quita o pone los espacios finales de los ``CHAR(n)`` para que den lo mismo que en el origen.

    Raises:
        NotTranslatable: Si se concatena o se mide una columna que mezcla ``CHAR(n)`` con otros textos.
    """
    _cast_sizes(tree, source)
    # De dentro afuera: una consulta exterior encuentra ya traducidas las columnas de la interior
    for node in reversed(list(tree.find_all(exp.Column, exp.Cast))):
        size = _fixed_size(node, source)
        if size.length < 2:
            continue
        use = _use(node, source, target)
        padding = _like_padding(node, use, source, target) if _is_like(use) else _padding(use, source, target)
        if padding == "RTRIM":
            _replace(node, "RTRIM({0})")
        elif padding == "RPAD":
            if not size.exact:
                raise NotTranslatable("una columna que mezcla textos CHAR(n) con otros")
            _replace(use.nullif or node, f"RPAD({{0}}, {size.length}, ' ')")


def char_size(node: Any) -> int:
    """``n`` si ``node`` es de tipo ``CHAR(n)``; 1 si no lo es o no se sabe."""
    kind = node.to if isinstance(node, exp.Cast) else node.type
    if not isinstance(kind, exp.DataType) or kind.this not in _FIXED or not kind.expressions:
        return 1
    size = kind.expressions[0].this
    return int(size.name) if isinstance(size, exp.Literal) and size.name.isdigit() else 1


def _cast_sizes(tree: Any, source: str) -> None:
    for node in tree.find_all(exp.Cast):
        size = node.to.expressions
        if source in _MYSQL and node.to.this in _FIXED:
            # CAST(x AS CHAR(n)) da un VARCHAR; sin longitud, el texto entero
            node.to.replace(exp.DataType(this=_Type.VARCHAR if size else _Type.TEXT, expressions=[*size]))
        elif source == "sqlserver" and not size and node.to.this in (*_FIXED, _Type.VARCHAR, _Type.NVARCHAR):
            node.to.set("expressions", [exp.DataTypeParam(this=exp.Literal.number(_CAST_SIZE))])


def _replace(node: Any, template: str) -> None:
    kind = "NVARCHAR" if type_of(node) == _Type.NCHAR else "VARCHAR"
    result = target_sql(template, node)
    result.type = exp.DataType.build(kind)
    node.replace(result)


# ─── Dónde se usa ─────────────────────────────────────────────────────────────────


@dataclass
class _Use:
    """Lo que recibe el valor de un ``CHAR(n)`` tras las funciones que lo dejan pasar.

    Attributes:
        node: Último nodo que da ese valor; ``parent`` es el que lo usa.
        parent: Nodo que lo usa; ``None`` si es la raíz.
        mixed: Pasa por un ``COALESCE`` o un ``CASE``, con otros valores: ya no es un ``CHAR(n)``.
        cased: Pasa por ``UPPER`` o ``LOWER``.
        cut: Pasa por ``SUBSTR`` o ``LEFT``.
        nullif: El ``NULLIF`` más exterior: compara sin los espacios, así que se ponen a su resultado.
    """

    node: Any
    parent: Any
    mixed: bool = False
    cased: bool = False
    cut: bool = False
    nullif: Any = None


def _use(node: Any, source: str, target: str) -> _Use:
    use = _Use(node, node.parent)
    through_functions = source in _PADDED  # en los demás, una función ya recibe el texto sin espacios
    while use.parent is not None:
        parent, first = use.parent, use.node.arg_key == "this"
        if isinstance(parent, _SAME) and first:
            pass
        elif isinstance(parent, exp.Coalesce) or _is_result(use.node):
            use.mixed = True
        elif isinstance(parent, exp.Nullif) and first:
            use.nullif = parent
        elif through_functions and isinstance(parent, _CASED):
            use.cased = True
        elif through_functions and isinstance(parent, _CUTS) and first:
            use.cut = True
        else:
            break
        use.node, use.parent = parent, parent.parent
    query = use.parent.parent if isinstance(use.parent, exp.Alias) else use.parent
    if isinstance(query, exp.Select) and isinstance(query.parent, exp.Subquery):
        query = query.parent
    if isinstance(query, exp.Query) and isinstance(query.parent, exp.In):  # x IN (SELECT ch …): se compara con x
        use.node, use.parent = query, query.parent
    return use


def _is_result(node: Any) -> bool:
    """``node`` es un resultado de un ``CASE`` o de un ``IF``, no una condición; o la rama ``WHEN`` que lo contiene."""
    parent = node.parent
    if isinstance(parent, exp.If):
        return node.arg_key in ("true", "false")
    return isinstance(parent, exp.Case) and (node.arg_key == "default" or is_when(node))


def _padding(use: _Use, source: str, target: str) -> str | None:
    """``RTRIM``, ``RPAD`` o nada, según quien recibe el valor (:func:`_like_padding` si es un ``LIKE``)."""
    parent = use.parent
    joins = isinstance(parent, (exp.Concat, exp.ConcatWs))
    if source not in _PADDED and target not in _PADDED:
        if source == "postgresql":
            return "RPAD" if joins else None
        return "RTRIM" if isinstance(parent, exp.ConcatWs) and target == "postgresql" else None
    if source in _PADDED and target in _PADDED:
        return "RTRIM" if source == "sqlserver" and _compares_spaces(use) else None
    if target in _PADDED:
        if source == "postgresql" and (joins or isinstance(parent, _REGEXPS) or _is_byte_function(parent)):
            return None
        if use.mixed or use.nullif is not None:
            return "RTRIM"
        if isinstance(parent, _COMPARISONS) or _is_subject(use.node):
            return "RTRIM" if target == "oracle" and _compares_spaces(use) else None
        if isinstance(parent, exp.Cast):
            return "RTRIM" if parent.to.this in TEXT_TYPES and parent.to.this not in _FIXED else None
        return None if parent is None or isinstance(parent, _HARMLESS) or _trims_end(parent) else "RTRIM"
    to_text = isinstance(parent, exp.Cast) and parent.to.this in TEXT_TYPES and parent.to.this not in _FIXED
    leading = isinstance(parent, exp.Trim) and not _trims_end(parent)
    return "RPAD" if to_text or leading or isinstance(parent, _TEXT_USES) or _is_byte_function(parent) else None


def _compares_spaces(use: _Use) -> bool:
    """En Oracle, esta comparación tiene en cuenta los espacios del final: algún lado no es ``CHAR`` ni un literal."""
    parent = use.parent
    if _is_subject(use.node):
        others = [item.this for item in parent.args["ifs"]]
    elif isinstance(parent, exp.In):
        query = parent.args.get("query")
        inner = query.this if isinstance(query, exp.Subquery) else query
        others = [*parent.expressions, *(inner.selects if isinstance(inner, exp.Query) else [])]
        others += [parent.this] if use.node.arg_key != "this" else []
    elif isinstance(parent, _COMPARISONS):
        others = [item for item in parent.iter_expressions() if item is not use.node]
    else:
        return False
    return use.mixed or use.cut or not all(_is_plain(item) for item in others)


def _is_plain(node: Any) -> bool:
    node = unparen(node.this if isinstance(node, exp.Alias) else node)
    if isinstance(node, exp.Cast) and node.to.this in TEXT_TYPES:  # PostgreSQL guarda 'abc' como 'abc'::bpchar
        return isinstance(node.this, exp.Literal) or node.to.this in _FIXED
    return isinstance(node, (exp.Literal, exp.National, exp.Null)) or type_of(node) in _FIXED


def _is_subject(node: Any) -> bool:
    """``node`` es la ``x`` de ``CASE x WHEN …``."""
    return isinstance(node.parent, exp.Case) and node.arg_key == "this"


def _trims_end(node: Any) -> bool:
    """``RTRIM`` o ``TRIM`` de espacios."""
    position = str(node.args.get("position") or "").upper() if isinstance(node, exp.Trim) else "LEADING"
    return position != "LEADING" and node.args.get("expression") is None


def _is_byte_function(node: Any) -> bool:
    return isinstance(node, exp.Anonymous) and not is_target_sql(node) and node.name.upper() in BYTE_FUNCTIONS


def _is_like(use: _Use) -> bool:
    return isinstance(use.parent, _LIKES) and use.node.arg_key == "this"


def _like_padding(node: Any, use: _Use, source: str, target: str) -> str | None:
    """``ch LIKE '%c'``: PostgreSQL, Oracle y el ``NCHAR`` de SQL Server miran los espacios; MySQL y ``CHAR``, no."""
    pattern = unparen(use.parent.expression)
    if isinstance(pattern, exp.Cast):
        pattern = unparen(pattern.this)
    if isinstance(pattern, exp.Literal) and pattern.name.endswith("%") and not set(pattern.name) & {"_", " "}:
        return None  # 'a%' y '%b%' dan lo mismo con espacios o sin ellos
    before = source in ("postgresql", "oracle") or (source == "sqlserver" and type_of(node) == _Type.NCHAR)
    after = target not in _MYSQL and not (target == "postgresql" and (use.cased or use.cut))
    if before == after:
        return None
    return "RPAD" if before else "RTRIM"


# ─── Qué columnas son CHAR(n) ─────────────────────────────────────────────────────


@dataclass(frozen=True)
class _Size:
    """``length``: la mayor de los textos ``CHAR(n)`` que da un nodo; 1 si ninguno. ``exact``: todos la tienen."""

    length: int = 1
    exact: bool = True


def _fixed_size(node: Any, source: str, depth: int = 0) -> _Size:
    if isinstance(node, exp.Cast):
        size = char_size(node)
        # Más de lo que admite un CHAR de Oracle: es la ruta de una jerarquía, ya escrita para MySQL
        return _Size() if source == "oracle" and size > _ORACLE_MAX else _Size(size)
    if not isinstance(node, exp.Column) or depth > 50:
        return _Size()
    if node.name.lower().startswith("cb_"):  # ruta de una jerarquía de Oracle convertida: no es una columna suya
        return _Size()
    origins = _projections(node)
    if origins is None:
        return _Size(char_size(node))
    return _join([_value_size(item, source, depth + 1) for item in origins])


def _value_size(node: Any, source: str, depth: int) -> _Size:
    """Tamaño de lo que da una columna de una subconsulta o de una CTE."""
    while isinstance(node, (exp.Alias, *_SAME, *_CASED, exp.Nullif)):
        node = node.this
    if isinstance(node, exp.Coalesce):
        return _join([_value_size(item, source, depth) for item in (node.this, *node.expressions)])
    if isinstance(node, (exp.Case, exp.If)):
        branches = [item.args.get("true") for item in node.args.get("ifs") or [node]]
        branches.append(node.args.get("default") or node.args.get("false"))
        return _join([_value_size(item, source, depth) for item in branches if item is not None])
    return _fixed_size(node, source, depth)


def _join(sizes: list[_Size]) -> _Size:
    length = max((size.length for size in sizes), default=1)
    return _Size(length, all(size.exact and size.length == length for size in sizes))


def _projections(column: Any) -> list[Any] | None:
    """Expresiones que dan ``column`` si viene de una subconsulta o de una CTE; ``None`` si es de una tabla."""
    select = column.parent
    while select is not None:
        if isinstance(select, exp.Select):
            sources = [item for join in _froms(select) for item in _sources(join.this)]
            named = [item for item in sources if item.alias_or_name.lower() == column.table.lower()]
            for item in named or (sources if not column.table and len(sources) == 1 else []):
                return _selected(item, column.name.lower())
        select = select.parent
    return None


def _froms(node: Any) -> list[Any]:
    origin = node.args.get("from_") or node.args.get("from")
    return [*([origin] if origin is not None else []), *(node.args.get("joins") or [])]


def _sources(item: Any) -> Iterator[Any]:
    """Tablas y subconsultas de un ``FROM``; MySQL guarda sus ``JOIN`` entre paréntesis: ``(a JOIN b ON …)``."""
    if isinstance(item, (exp.Paren, exp.Subquery)) and not isinstance(item.this, exp.Query):
        yield from _sources(item.this)
    elif isinstance(item, (exp.Table, exp.Subquery)):
        yield item
    for join in item.args.get("joins") or []:
        yield from _sources(join.this)


def _selected(item: Any, name: str) -> list[Any] | None:
    origin = cte_of(item) if isinstance(item, exp.Table) else item
    if origin is None:
        return None
    query = origin.this
    if isinstance(origin, exp.CTE) and names_itself(origin):
        query = query.this  # la primera consulta de una CTE recursiva da los tipos
    selects = list(_branches(query))
    if not selects:
        return None
    names = [str(text).lower() for text in (origin.alias_column_names or selects[0].named_selects)]
    if name not in names:
        return None
    place = names.index(name)
    return [select.selects[place] for select in selects if place < len(select.selects)]


def _branches(query: Any) -> Iterator[Any]:
    if isinstance(query, exp.SetOperation):
        yield from _branches(query.this)
        yield from _branches(query.expression)
    elif isinstance(query, exp.Subquery):
        yield from _branches(query.this)
    elif isinstance(query, exp.Select):
        yield query


__all__ = ["BYTE_FUNCTIONS", "char_size", "fixed_chars"]
