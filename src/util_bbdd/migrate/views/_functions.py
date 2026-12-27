"""Funciones de número, nulos y texto que tienen el mismo nombre y dan otro resultado (sesión 2026-12-26).

Como en :mod:`._fidelity`, cada función traduce lo que tiene un equivalente comprobado en motor real y lanza
:class:`~._nodes.NotTranslatable` con lo demás. Todas recorren el árbol de dentro afuera: una función que copia su operando
lo encuentra ya traducido.
"""

from __future__ import annotations

from typing import Any, cast

from sqlglot import exp

from ._fidelity import check_text_value
from ._nodes import (
    TEXT_TYPES,
    NotTranslatable,
    cte_of,
    is_integer,
    is_numeric,
    is_target_sql,
    is_temporal,
    is_text,
    is_untyped,
    is_when,
    is_zoned,
    target_sql,
    type_of,
    unparen,
    unwrap,
)

_Type = exp.DataType.Type
_MYSQL = ("mysql", "mariadb")
#: Dan ``NULL`` en ``GREATEST`` y ``LEAST`` si algún valor lo es; los demás motores lo ignoran.
_NULL_WINS = (*_MYSQL, "oracle")
#: ``SUBSTR`` con posición negativa cuenta desde el final. En los demás, la posición 0 es la anterior a la primera.
_FROM_END = (*_MYSQL, "oracle")


def _inside_out(tree: Any, *types: type[exp.Expr]) -> list[Any]:
    return list(reversed(list(tree.find_all(*types))))


# ─── Lo que se sabe de un operando ────────────────────────────────────────────────

#: Marca de un :func:`target_sql` cuyo valor nunca es negativo.
_NOT_NEGATIVE = "util_bbdd_not_negative"
_UNREPEATABLE = (exp.Query, exp.Rand, exp.Randn, exp.Uuid, exp.Window)


def _constant(node: Any) -> int | None:
    """Valor de un entero escrito en la vista; PostgreSQL guarda ``-1`` como ``'-1'::integer``."""
    node = unparen(node)
    if isinstance(node, exp.Neg):
        value = _constant(node.this)
        return None if value is None else -value
    if isinstance(node, exp.Cast) and node.to.this in exp.DataType.INTEGER_TYPES:
        node = unparen(node.this)
        if not isinstance(node, exp.Literal):
            return _constant(node)
    if isinstance(node, exp.Literal):
        try:
            return int(node.name)
        except ValueError:
            return None
    return None


def _at_least(node: Any, minimum: int) -> bool:
    """``node`` vale ``minimum`` (0 o 1) o más con cualquier dato, o es ``NULL``."""
    node = unparen(node)
    value = _constant(node)
    if value is not None:
        return value >= minimum
    if isinstance(node, exp.Add):
        sides = (node.this, node.expression)
        return all(_at_least(side, 0) for side in sides) and (minimum == 0 or any(_at_least(s, 1) for s in sides))
    if isinstance(node, exp.Coalesce):
        return all(_at_least(item, minimum) for item in (node.this, *node.expressions))
    return minimum == 0 and (isinstance(node, (exp.Length, exp.StrPosition)) or bool(node.meta.get(_NOT_NEGATIVE)))


def _never_null(node: Any) -> bool:
    node = unparen(node)
    if isinstance(node, (exp.Literal, exp.National, exp.Boolean, exp.Count, exp.CurrentTimestamp, exp.CurrentDate)):
        return True
    if isinstance(node, exp.Window):
        return isinstance(node.this, (exp.RowNumber, exp.Rank, exp.DenseRank, exp.Count))
    if isinstance(node, (exp.Neg, exp.Cast)):
        return _never_null(node.this)
    if isinstance(node, exp.Coalesce):
        return any(_never_null(item) for item in (node.this, *node.expressions))
    return False


def repeatable(*nodes: Any) -> None:
    """La traducción escribe varias veces estos operandos: solo si repetirlos no cambia el resultado ni el coste."""
    for node in nodes:
        for item in node.find_all(*_UNREPEATABLE, exp.Anonymous):
            if not is_target_sql(item):
                raise NotTranslatable("una expresión que habría que calcular varias veces")


def _as_text(node: Any, source: str, target: str) -> Any:
    """Operando de una función de texto. Un entero se convierte: PostgreSQL y SQL Server no lo hacen solos."""
    value = unwrap(node)
    if is_text(value) or is_untyped(value) or not (is_numeric(value) or is_temporal(value) or is_zoned(value)):
        return node.copy()
    check_text_value(value, source, target)
    cast = exp.Cast(this=value.copy(), to=exp.DataType.build("VARCHAR(50)"))
    cast.type = exp.DataType.build("VARCHAR(50)")
    return cast


def _typed(node: exp.Expr, kind: str) -> exp.Expr:
    node.type = exp.DataType.build(kind)
    return node


def _not_null(node: exp.Expr) -> exp.Expr:
    return exp.Not(this=exp.Is(this=node.copy(), expression=exp.Null()))


def _unless_null(operands: list[Any], result: exp.Expr) -> exp.Expr:
    """``CASE WHEN a IS NOT NULL AND … THEN result END`` con los operandos que pueden ser ``NULL``."""
    nullable = [item for item in operands if not _never_null(item)]
    if not nullable:
        return result
    repeatable(*nullable)
    condition = exp.and_(*(_not_null(item) for item in nullable), copy=False)
    case = exp.Case(ifs=[exp.If(this=condition, true=result)])
    case.type = result.type
    return case


# ─── Números y nulos ──────────────────────────────────────────────────────────────

_FLOAT_FUNCTIONS = (
    *(exp.Sqrt, exp.Exp, exp.Ln, exp.Log, exp.Pow, exp.Rand, exp.Variance, exp.VariancePop, exp.Stddev, exp.Anonymous),
    *(exp.StddevPop, exp.StddevSamp, exp.CovarPop, exp.CovarSamp, exp.Corr),
    *(exp.Pi, exp.Sin, exp.Cos, exp.Tan, exp.Cot, exp.Asin, exp.Acos, exp.Atan, exp.Atan2, exp.Degrees, exp.Radians),
)


def _is_float(node: Any) -> bool:
    """El valor es de coma flotante, o puede serlo. sqlglot da por ``DOUBLE`` también ``AVG`` y las divisiones."""
    node = unparen(node)
    if is_integer(node):
        return False
    if isinstance(node, (exp.Column, exp.Cast)):
        return type_of(node) in (_Type.FLOAT, _Type.DOUBLE, _Type.UNKNOWN, None)
    if isinstance(node, exp.Literal):
        return not node.is_string and "E" in node.name.upper()
    if isinstance(node, _FLOAT_FUNCTIONS) and not is_target_sql(node):
        return True
    if isinstance(node, exp.Window):
        return _is_float(node.this)
    if isinstance(node, exp.Case):
        values = [item.args["true"] for item in node.args["ifs"]]
        return any(_is_float(item) for item in [*values, node.args.get("default")] if item is not None)
    if isinstance(node, exp.Query):
        return any(_is_float(item) for item in cast(exp.Query, node.unnest()).selects)
    return any(_is_float(item) for item in node.iter_expressions())


#: En PostgreSQL, además, un entero: ``AVG(x) / 2`` divide entre enteros en SQL Server.
_WHOLE_AVERAGE = {"postgresql": "CAST(TRUNC({0}) AS BIGINT)", "oracle": "TRUNC({0})"}


def averages(tree: Any, source: str, target: str) -> None:
    """``AVG`` de un entero: SQL Server da un entero, sin decimales."""
    if "sqlserver" not in (source, target):
        return
    for node in _inside_out(tree, exp.Avg):
        value = unparen(node.this)
        distinct = isinstance(value, exp.Distinct)
        operand = value.expressions[0] if distinct else value
        if is_untyped(unparen(operand)):
            raise NotTranslatable("AVG de un tipo desconocido")
        if not _is_whole(operand):
            continue
        if target == "sqlserver":
            exact = _typed(exp.Cast(this=operand.copy(), to=exp.DataType.build("DECIMAL(38, 10)")), "DECIMAL(38, 10)")
            operand.replace(exact)
            continue
        window = node.parent if isinstance(node.parent, exp.Window) and node.parent.this is node else node
        template = _WHOLE_AVERAGE.get(target, "TRUNCATE({0}, 0)")
        window.replace(_typed(target_sql(template, window), "BIGINT"))


def _is_whole(node: Any) -> bool:
    return is_integer(node) or type_of(unparen(node)) in exp.DataType.INTEGER_TYPES


def rounding(tree: Any, source: str, target: str) -> None:
    """``ROUND(x, n, 1)`` de SQL Server trunca, y ``ROUND(x)`` no existe allí."""
    for node in _inside_out(tree, exp.Round):
        value, decimals, truncate = unparen(node.this), node.args.get("decimals"), node.args.get("truncate")
        if isinstance(value, exp.Cast) and _is_float(value) and is_integer(value.this):
            # PostgreSQL guarda round(entero) como round(entero::double precision)
            value = _typed(exp.Cast(this=value.this.copy(), to=exp.DataType.build("DECIMAL(38, 0)")), "DECIMAL(38, 0)")
            node.set("this", value)
        mode = 0 if truncate is None else _constant(truncate)
        if mode is None:
            raise NotTranslatable("ROUND con un modo variable")
        if _is_float(value) and not (mode and _constant(decimals) == 0):
            raise NotTranslatable("ROUND de un número en coma flotante")
        node.set("truncate", None)
        if decimals is not None:
            decimals = _position(decimals, target)
            node.set("decimals", decimals)
            divides = any(value.find_all(exp.Div))  # sqlglot la hace en coma flotante
            if divides and (target == "postgresql" or (target == "sqlserver" and not is_integer(value))):
                kind = "DECIMAL" if target == "postgresql" else "DECIMAL(38, 10)"
                value = target_sql(f"CAST({{0}} AS {kind})", value, like=value)
                node.set("this", value)
        elif target == "sqlserver":
            node.set("decimals", _typed(exp.Literal.number(0), "INT"))
        if mode:
            cut = exp.Trunc(this=value.copy(), decimals=None if _constant(decimals) == 0 else decimals.copy())
            cut.type = node.type
            if target in _MYSQL and cut.args.get("decimals") is None:
                cut.set("decimals", exp.Literal.number(0))
            node.replace(cut)
            node = cut
        if source == "sqlserver" and target == "postgresql" and _is_whole(value):
            node.replace(_typed(target_sql("CAST({0} AS BIGINT)", node), "BIGINT"))


def sums(tree: Any, source: str, target: str) -> None:
    """``SUM`` de un ``BIGINT`` es un ``NUMERIC`` en PostgreSQL, y ``SUM(x) / 2`` dejaría de dividir entre enteros."""
    if (source, target) != ("sqlserver", "postgresql"):
        return
    counts = tree.find(exp.Count) is not None  # un COUNT es INT en SQL Server y BIGINT en PostgreSQL
    for node in _inside_out(tree, exp.Sum):
        if _is_whole(node.this) and (counts or any(type_of(item) == _Type.BIGINT for item in node.this.walk())):
            window = node.parent if isinstance(node.parent, exp.Window) and node.parent.this is node else node
            window.replace(_typed(target_sql("CAST({0} AS BIGINT)", window), "BIGINT"))


def _position(node: Any, target: str) -> Any:
    """Posición, longitud o número de decimales. PostgreSQL solo admite ``INT``, no ``BIGINT``."""
    if is_numeric(node) and not _is_whole(node):
        raise NotTranslatable("una posición o una longitud que puede no ser un entero")
    wide = (_Type.BIGINT, _Type.DECIMAL, _Type.UBIGINT, _Type.UINT)
    if target == "postgresql" and any(type_of(item) in wide for item in node.find_all(exp.Column, exp.Cast, exp.Sum)):
        return _typed(exp.Cast(this=node.copy(), to=exp.DataType.build("INT")), "INT")
    return node.copy()


def extremes(tree: Any, source: str, target: str) -> None:
    """``GREATEST`` y ``LEAST`` con un ``NULL``."""
    if (source in _NULL_WINS) == (target in _NULL_WINS):
        return
    for node in _inside_out(tree, exp.Greatest, exp.Least):
        operands = [node.this, *node.expressions]
        if source in _NULL_WINS:
            node.replace(_unless_null(operands, node.copy()))
            continue
        nullable = [item for item in operands if not _never_null(item)]
        if not nullable:
            continue
        repeatable(*operands)
        rest = [item for item in operands if item not in nullable]
        if len(operands) == 2:
            fallback = [*nullable, *rest]
        elif len(nullable) == 1:
            fallback = [type(node)(this=rest[0].copy(), expressions=[item.copy() for item in rest[1:]])]
        else:
            raise NotTranslatable("GREATEST o LEAST con más de dos valores que pueden ser NULL")
        whole = exp.Coalesce(this=node.copy(), expressions=[item.copy() for item in fallback])
        whole.type = node.type
        node.replace(whole)


_STATISTICS = {"STDEVP": exp.StddevPop, "VAR": exp.Variance, "VARP": exp.VariancePop}
#: Nombre en SQL Server y en los demás.
_STATISTIC_NAMES = {
    exp.Stddev: ("STDEV", "STDDEV_SAMP"),
    exp.StddevSamp: ("STDEV", "STDDEV_SAMP"),
    exp.StddevPop: ("STDEVP", "STDDEV_POP"),
    exp.Variance: ("VAR", "VAR_SAMP"),
    exp.VariancePop: ("VARP", "VAR_POP"),
}


def statistics(tree: Any, source: str, target: str) -> None:
    """Desviación y varianza: SQL Server las llama de otra forma y ``STDDEV`` de Oracle da 0 con una sola fila."""
    if source == "sqlserver":
        for node in reversed(list(tree.find_all(exp.Anonymous))):
            if node.name.upper() in _STATISTICS and not is_target_sql(node) and len(node.expressions) == 1:
                node.replace(_typed(_STATISTICS[node.name.upper()](this=node.expressions[0].copy()), "DOUBLE"))
    for node in reversed(list(tree.find_all(*_STATISTIC_NAMES))):
        single = source == "oracle" and isinstance(node, (exp.Stddev, exp.Variance))
        value = node.this
        if isinstance(value, exp.Distinct) and target in (*_MYSQL, "oracle"):
            raise NotTranslatable("una desviación o varianza de valores distintos")
        name = _STATISTIC_NAMES[type(node)][target != "sqlserver"]
        result = target_sql(f"{name}({{0}})", value, like=node)
        window = node.parent if isinstance(node.parent, exp.Window) and node.parent.this is node else None
        if not single:
            node.replace(result)
            continue
        repeatable(value)
        whole: exp.Expr = result
        count: exp.Expr = exp.Count(this=value.copy())
        if window is not None:
            whole, count = window.copy(), window.copy()
            whole.set("this", result)
            count.set("this", exp.Count(this=value.copy()))
        alone = target_sql("CASE WHEN {1} = 1 THEN 0 ELSE {0} END", whole, count, like=node)
        (window if window is not None else node).replace(alone)


# ─── Texto ────────────────────────────────────────────────────────────────────────

_TEXT_USES = (exp.Concat, exp.ConcatWs, exp.DPipe, exp.Length, exp.Replace, exp.Right)


def fixed_chars(tree: Any, source: str, target: str) -> None:
    """``CHAR(n)`` más corto que ``n``: SQL Server y Oracle lo completan con espacios al leerlo; los demás los quitan."""
    padded = ("sqlserver", "oracle")
    for node in _inside_out(tree, exp.Cast):
        size = node.to.expressions
        if source in _MYSQL and node.to.this in _FIXED:
            # CAST(x AS CHAR(n)) da un VARCHAR; sin longitud, el texto entero
            node.to.replace(exp.DataType(this=_Type.VARCHAR if size else _Type.TEXT, expressions=[*size]))
        elif source == "sqlserver" and not size and node.to.this in (*_FIXED, _Type.VARCHAR, _Type.NVARCHAR):
            node.to.set("expressions", [exp.DataTypeParam(this=exp.Literal.number(_CAST_SIZE))])
    if (source in padded) == (target in padded):
        return
    for node in _inside_out(tree, exp.Column, exp.Cast):
        parent = node.parent
        while isinstance(parent, exp.Paren):
            parent = parent.parent
        size = _char_size(node) if isinstance(node, exp.Cast) or _is_padded(node, source) else 1
        to_text = isinstance(parent, exp.Cast) and parent.to.this in TEXT_TYPES and parent.to.this not in _FIXED
        # octet_length de MariaDB
        measured = isinstance(parent, exp.Anonymous) and parent.name.upper() in _BYTE_FUNCTIONS
        if size < 2 or not (to_text or measured or isinstance(parent, _TEXT_USES)):
            continue
        kind = "NVARCHAR" if type_of(node) == _Type.NCHAR else "VARCHAR"
        template = "RTRIM({0})" if target in padded else f"RPAD({{0}}, {size}, ' ')"
        node.replace(_typed(target_sql(template, node), kind))


#: ``CAST(x AS VARCHAR)`` sin longitud, en SQL Server.
_CAST_SIZE = 30


def _is_padded(column: Any, source: str) -> bool:
    """Una columna ``CHAR`` lo es de verdad, y no un ``CAST(x AS CHAR(n))`` de MySQL, que no completa nada.

    Así llegan la ruta de una jerarquía de Oracle (``cb_path_n``) y, desde MySQL, las columnas de una subconsulta.
    """
    if source not in _MYSQL:
        return not column.name.lower().startswith("cb_")
    node = column.parent
    while node is not None:
        if isinstance(node, exp.Select):
            joins = [join.this for join in node.args.get("joins") or []]
            origin = node.args.get("from_")
            for item in [*([origin.this] if origin is not None else []), *joins]:
                if item.alias_or_name.lower() == column.table.lower():
                    return isinstance(item, exp.Table) and cte_of(item) is None
        node = node.parent
    return False


_FIXED = (_Type.CHAR, _Type.NCHAR, _Type.BPCHAR)


def _char_size(node: Any) -> int:
    kind = node.to if isinstance(node, exp.Cast) else node.type
    if not isinstance(kind, exp.DataType) or kind.this not in _FIXED or not kind.expressions:
        return 1
    size = kind.expressions[0].this
    return int(size.name) if isinstance(size, exp.Literal) and size.name.isdigit() else 1


#: Caracteres de un texto, con los espacios del final.
_LENGTH = {
    "mysql": "CHAR_LENGTH({0})",
    "mariadb": "CHAR_LENGTH({0})",
    "postgresql": "LENGTH({0})",
    "oracle": "LENGTH({0})",
    "sqlserver": "CAST(DATALENGTH(CAST({0} AS NVARCHAR(MAX))) / 2 AS INT)",
}
#: ``LEN`` de SQL Server: sin los espacios del final.
_TRIMMED_LENGTH = {
    "mysql": "CHAR_LENGTH(RTRIM({0}))",
    "mariadb": "CHAR_LENGTH(RTRIM({0}))",
    "postgresql": "LENGTH(RTRIM({0}))",
    "oracle": "CASE WHEN {0} IS NOT NULL THEN NVL(LENGTH(RTRIM({0})), 0) END",
}
_BYTES = {
    "mysql": "LENGTH({0})",
    "mariadb": "LENGTH({0})",
    "postgresql": "OCTET_LENGTH({0})",
    "oracle": "LENGTHB({0})",
}
_BYTE_FUNCTIONS = ("LENGTHB", "OCTET_LENGTH", "DATALENGTH")
#: Longitud que SQL Server entiende como «hasta el final».
_TO_THE_END = 2147483647


def _length(text: Any, target: str) -> exp.Expr:
    node = _typed(target_sql(_LENGTH[target], text), "INT")
    node.meta[_NOT_NEGATIVE] = True
    return node


def lengths(tree: Any, source: str, target: str) -> None:
    """``LENGTH`` cuenta bytes en MySQL y ``LEN`` de SQL Server no cuenta los espacios del final."""
    for node in _inside_out(tree, exp.Length, exp.Anonymous):
        bytes_ = node.args.get("binary")
        if isinstance(node, exp.Anonymous):
            if is_target_sql(node) or node.name.upper() not in _BYTE_FUNCTIONS or len(node.expressions) != 1:
                continue
            bytes_ = True
        value = _without_text_cast(node.expressions[0] if isinstance(node, exp.Anonymous) else node.this, source)
        text = _as_text(value, source, target)
        if bytes_ and (source == "sqlserver" or not is_integer(value)):  # DATALENGTH(12) es 4: los bytes de un INT
            fixed = _char_size(value) > 1
            if "sqlserver" in (source, target) or (fixed and source == "postgresql"):  # allí cuenta el relleno
                raise NotTranslatable("la longitud en bytes de un texto")
            if fixed and target == "postgresql" and source in _MYSQL:
                text = _typed(target_sql("CAST({0} AS TEXT)", text), "TEXT")
            result = target_sql(_BYTES[target], text)
        elif source == "sqlserver":
            if target == "oracle":
                repeatable(text)
            result = target_sql(_TRIMMED_LENGTH[target], text)
        elif target == "sqlserver" or isinstance(node, exp.Anonymous):  # octet_length(entero) de MariaDB
            result = _length(text, target)
        else:
            node.set("this", text)
            continue
        result.type = exp.DataType.build("INT")
        result.meta[_NOT_NEGATIVE] = True
        node.replace(result)


def _without_text_cast(node: Any, source: str) -> Any:
    """sqlglot añade ``CAST(x AS TEXT)`` al leer ``LEN``, ``LEFT`` y ``RIGHT`` de SQL Server."""
    added = source == "sqlserver" and isinstance(node, exp.Cast) and node.to.this == _Type.TEXT
    return node.this if added else node


def _empty(text: Any) -> exp.Expr:
    """Texto vacío, o ``NULL`` si ``text`` lo es."""
    return _typed(target_sql("CASE WHEN {0} IS NOT NULL THEN '' END", text), "VARCHAR")


def _not_below_zero(length: Any) -> Any:
    """``length``, o 0 si es negativa: ``INSTR(x, ' ') - 1`` sin espacio. ``GREATEST`` perdería el ``NULL``."""
    if _at_least(length, 0):
        return length.copy()
    repeatable(length)
    return _typed(target_sql("CASE WHEN {0} < 0 THEN 0 ELSE {0} END", length), "INT")


def substrings(tree: Any, source: str, target: str) -> None:
    """``SUBSTR`` con posición 0 o negativa, longitud negativa o sin longitud."""
    for node in _inside_out(tree, exp.Substring):
        node.replace(_substring(node, source, target))


def _substring(node: Any, source: str, target: str) -> exp.Expr:
    start, length = node.args.get("start"), node.args.get("length")
    if start is None or is_text(unparen(start)) and _constant(start) is None:
        raise NotTranslatable("SUBSTRING con una expresión regular")
    text = _as_text(node.this, source, target)
    start = _position(start, target)
    length = _position(length, target) if length is not None else None
    first, size = _constant(start), _constant(length) if length is not None else None
    same = (source in _FROM_END) == (target in _FROM_END)
    if source in _FROM_END and size is not None and size < 0:
        return _empty(text)
    if source in _FROM_END and not same and length is not None:
        length = _not_below_zero(length)
    if _at_least(start, 1):
        pass
    elif first is None:
        if not same or source in _FROM_END:  # MySQL y Oracle no coinciden con el 0
            raise NotTranslatable("SUBSTR con una posición que puede ser 0 o negativa")
    elif source not in _FROM_END:  # las posiciones anteriores a la primera cuentan en la longitud
        if length is not None and size is None:
            if not same:
                raise NotTranslatable("SUBSTR con una posición que puede ser 0 o negativa")
        else:
            if size is not None and size + first <= 1:
                return _empty(text)
            length = None if size is None else _typed(exp.Literal.number(size + first - 1), "INT")
            start = _typed(exp.Literal.number(1), "INT")
    elif first == 0:
        if source != "oracle":
            return _empty(text)
        start = _typed(exp.Literal.number(1), "INT")
    elif not same:
        repeatable(text)
        chars = _length(text, target)
        size_sql = length if length is not None else exp.Literal.number(-first)
        name = "SUBSTRING({0}, {1} - {2}, {3})"
        template = f"CASE WHEN {{1}} < {{4}} THEN '' ELSE {name} END"  # si el texto es NULL, NULL
        operands = (text, chars, exp.Literal.number(-first - 1), size_sql, exp.Literal.number(-first))
        return _typed(target_sql(template, *operands), "VARCHAR")
    if length is None and target == "sqlserver":
        length = _typed(exp.Literal.number(_TO_THE_END), "INT")
    result: exp.Expr = node.copy()
    result.set("this", text)
    result.set("start", start)
    result.set("length", length)
    return result


def edges(tree: Any, source: str, target: str) -> None:
    """``LEFT`` y ``RIGHT`` con longitud negativa: PostgreSQL quita del otro lado, MySQL da vacío y SQL Server falla."""
    for node in _inside_out(tree, exp.Left, exp.Right):
        text = _as_text(_without_text_cast(node.this, source), source, target)
        count = _position(node.expression, target)
        node.set("negative_length_returns_empty", None)
        node.set("this", text)
        value = _constant(count)
        if source in _MYSQL and value is not None and value < 0:
            node.replace(_empty(text))
            continue
        if not _at_least(count, 0):
            if source in _MYSQL and target != "oracle":
                count = _not_below_zero(count)
            elif source == "postgresql":
                repeatable(text, count)
                chars = _length(text, target)
                if value is not None:
                    template = "CASE WHEN {0} > {1} THEN {0} - {1} ELSE 0 END"
                    node.set("expression", _typed(target_sql(template, chars, exp.Literal.number(-value)), "INT"))
                    continue
                template = "CASE WHEN {0} >= 0 THEN {0} WHEN {1} + ({0}) > 0 THEN {1} + ({0}) ELSE 0 END"
                count = _typed(target_sql(template, count, chars), "INT")
        node.set("expression", count)


def positions(tree: Any, source: str, target: str) -> None:
    """``INSTR``, ``LOCATE`` y ``CHARINDEX`` con inicio u ocurrencia."""
    for node in _inside_out(tree, exp.StrPosition):
        start, occurrence = node.args.get("position"), node.args.get("occurrence")
        if occurrence is not None and _constant(occurrence) != 1:
            raise NotTranslatable("INSTR con una ocurrencia distinta de la primera")
        node.set("occurrence", None)
        node.set("this", _as_text(node.this, source, target))
        node.set("substr", _as_text(node.args["substr"], source, target))
        if start is None:
            continue
        start = _position(start, target)
        if not _at_least(start, 1):
            if source != "sqlserver":
                raise NotTranslatable("INSTR con un inicio que puede ser 0 o negativo")
            if _constant(start) is None:
                repeatable(start)
                start = _typed(target_sql("CASE WHEN {0} < 1 THEN 1 ELSE {0} END", start), "INT")
            else:
                start = None
        if start is not None and _constant(start) == 1:
            start = None
        node.set("position", start)
        if target == "postgresql" and start is not None:
            repeatable(node.this, node.args["substr"], start)


def concatenations(tree: Any, source: str, target: str) -> None:
    """Concatenar con ``NULL``: Oracle lo toma por un texto vacío; ``||``, ``+`` y ``CONCAT`` de MySQL dan ``NULL``."""
    if "oracle" not in (source, target):
        return
    for node in _inside_out(tree, exp.Concat, exp.DPipe):
        if isinstance(node, exp.ConcatWs) or (isinstance(node, exp.DPipe) and _is_pipe_operand(node)):
            continue  # con separador, o va con la concatenación que lo contiene
        operands = _pipe_operands(node) if isinstance(node, exp.DPipe) else list(node.expressions)
        if any(isinstance(unparen(item), exp.Array) for item in operands):  # camino de una jerarquía en PostgreSQL
            continue
        texts = [_as_text(item, source, target) for item in operands]
        kind = "NVARCHAR" if any(map(_is_national, texts)) else "VARCHAR"
        if source == "oracle":
            operands_before = [item.copy() for item in operands]
            for text, item in zip(texts, operands, strict=True):
                value = unwrap(text)
                if is_untyped(value):
                    raise NotTranslatable("una concatenación con un tipo desconocido")
                empty = _typed(exp.Literal.string(""), "VARCHAR")
                item.replace(
                    text if _never_null(text) else _typed(exp.Coalesce(this=text, expressions=[empty]), "VARCHAR")
                )
            if not any(map(_never_null, texts)):  # si todos son NULL, NULL
                if target == "postgresql":
                    template, values = "NULLIF({0}, '')", []
                else:  # SQL Server y MariaDB toman los espacios por un texto vacío
                    repeatable(*operands_before)
                    values = operands_before
                    holes = " OR ".join(f"{{{index}}} IS NOT NULL" for index in range(1, len(values) + 1))
                    template = f"CASE WHEN {holes} THEN {{0}} END"
                node.replace(_typed(target_sql(template, node, *values), "VARCHAR"))
            continue
        joined = texts[0]
        for text in texts[1:]:  # CONCAT de Oracle solo admite dos valores antes de la 23
            joined = _typed(exp.DPipe(this=joined, expression=text, safe=True), kind)
        ignores = isinstance(node, exp.Concat) and node.args.get("coalesce")
        node.replace(joined if ignores else _unless_null(operands, joined))


def _is_pipe_operand(node: Any) -> bool:
    parent = node.parent
    while isinstance(parent, exp.Paren):
        parent = parent.parent
    return isinstance(parent, exp.DPipe)


def _pipe_operands(node: Any) -> list[Any]:
    value = unparen(node)
    if isinstance(value, exp.DPipe):
        return [*_pipe_operands(value.this), *_pipe_operands(value.expression)]
    return [node]


def _is_national(node: Any) -> bool:
    """``node`` es ``NVARCHAR``. sqlglot anota ``VARCHAR`` en las funciones de texto, aunque lo sea su operando."""
    node = unparen(node)
    if isinstance(node, exp.Literal):
        return False
    if type_of(node) in (_Type.NVARCHAR, _Type.NCHAR):
        return True
    if isinstance(node, exp.Case):
        operands = [*(item.args["true"] for item in node.args["ifs"]), node.args.get("default")]
    elif isinstance(node, (exp.Coalesce, exp.Concat, exp.DPipe)):
        operands = [node.this, node.args.get("expression"), *node.expressions]
    elif isinstance(node, exp.Func) and not isinstance(node, exp.Cast) and not (is_numeric(node) or is_temporal(node)):
        operands = [node.expressions[0]] if is_target_sql(node) and node.expressions else [node.this]
    else:
        operands = []
    return any(_is_national(item) for item in operands if isinstance(item, exp.Expr))


def national_texts(tree: Any, source: str, target: str) -> None:
    """``ISNULL(nvarchar, '?')`` hacia Oracle: no mezcla ``NVARCHAR2`` con otro texto (ORA-12704)."""
    if (source, target) != ("sqlserver", "oracle"):
        return
    for node in _inside_out(tree, exp.Coalesce, exp.Case, exp.If, exp.Nullif):
        if is_when(node):
            continue
        if isinstance(node, exp.Case):
            operands = [*(item.args["true"] for item in node.args["ifs"]), node.args.get("default")]
        elif isinstance(node, exp.If):
            operands = [node.args["true"], node.args.get("false")]
        else:
            operands = [node.this, *node.expressions, node.args.get("expression")]
        texts = [unparen(item) for item in operands if item is not None]
        if not any(map(_is_national, texts)):
            continue
        for item in texts:
            if isinstance(item, exp.Literal):
                item.replace(_typed(exp.National(this=item.name), "NVARCHAR"))
            elif type_of(item) in TEXT_TYPES and not _is_national(item):
                raise NotTranslatable("una mezcla de VARCHAR y NVARCHAR")
        node.type = exp.DataType.build("NVARCHAR")


__all__: list[str] = [
    "averages",
    "concatenations",
    "edges",
    "extremes",
    "fixed_chars",
    "lengths",
    "national_texts",
    "positions",
    "repeatable",
    "rounding",
    "statistics",
    "substrings",
    "sums",
]
