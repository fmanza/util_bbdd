"""``BIT`` de SQL Server y ``BOOLEAN`` de PostgreSQL: números en unos motores y valores lógicos en otros (2026-12-26).

Va en dos pasos. :func:`same_kinds` deja el mismo SQL, válido en el origen, con las conversiones a la vista
(``flag = 1`` → ``flag = CAST(1 AS BIT)``) y vuelve a calcular los tipos, para que también los sepan las columnas que
leen esos valores desde otra consulta u otra vista. :func:`booleans` traduce ya con esos tipos.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from sqlglot import exp

from ._functions import repeatable
from ._nodes import NotTranslatable, integer_sql, is_numeric, is_target_sql, is_text, is_when, type_of, unparen

_Type = exp.DataType.Type
_MYSQL = ("mysql", "mariadb")
_CONDITIONS = (exp.Predicate, exp.Connector, exp.Not, exp.Escape)
#: No valen por sí solos: van dentro de una comparación (``id > ALL (SELECT …)``).
_QUANTIFIERS = (exp.Any, exp.All)
_COMPARISONS = (exp.EQ, exp.NEQ, exp.GT, exp.GTE, exp.LT, exp.LTE, exp.NullSafeEQ, exp.NullSafeNEQ)
_ARITHMETIC = (exp.Add, exp.Sub, exp.Mul, exp.Div, exp.Mod)
#: Cada pasada resuelve un nivel de subconsultas.
_MAX_PASSES = 30


def same_kinds(tree: Any, source: str, target: str, annotate: Callable[[Any], Any]) -> Any:
    """Convierte los valores lógicos que se mezclan con números. ``annotate`` vuelve a calcular los tipos."""
    if source in _MYSQL and target not in _MYSQL:
        # Allí no hay booleanos: ``a > 0`` es un 0, un 1 o ``NULL``, y ``TRUE`` es 1.
        _without_xor(tree)
        _known_truth(tree, "{0} <> 0")
        return annotate(tree) if _to_number(tree, target) else tree
    if source != "sqlserver":
        return tree
    _bit_functions(tree)
    if target != "postgresql":
        for node in tree.find_all(exp.Coalesce, exp.Nullif):  # ISNULL(flag, 5) da 1 en SQL Server
            values = [node.args.get("expression"), *node.expressions]
            if (isinstance(node, exp.Nullif) or node.args.get("is_null")) and _is_bit(node.this):
                if any(
                    isinstance(item, exp.Literal) and item.name not in ("0", "1")
                    for item in map(unparen, values)
                    if item
                ):
                    raise NotTranslatable("una conversión a BIT")
        return tree
    bitwise = tree.find_all(exp.BitwiseAnd, exp.BitwiseOr, exp.BitwiseXor)
    if any(_is_bit(item) for node in bitwise for item in (node.this, node.expression)):
        raise NotTranslatable("una operación de bits sobre un BIT")
    for _ in range(_MAX_PASSES):
        if not _bits(tree):
            return tree
        tree = annotate(tree)
    raise NotTranslatable("una conversión a BIT")


def booleans(tree: Any, source: str, target: str) -> None:
    """Deja cada valor lógico como lo admite el destino donde se usa."""
    if source in _MYSQL:
        _bit_columns(tree, target)
        for node in _values_as_condition(tree):
            if isinstance(node, exp.MatchAgainst):
                raise NotTranslatable("un texto usado como condición")
            if is_numeric(node) or type_of(node) in (_Type.BIT, _Type.BOOLEAN):
                _compare(node, exp.NEQ, 0)
            elif is_text(node):
                raise NotTranslatable("un texto usado como condición")
            elif isinstance(node, exp.Null) and target != "postgresql":  # COUNT(a > 5 OR NULL)
                _compare(node, exp.EQ, 1)
        return
    if source == "postgresql" and target != "postgresql":
        _boolean_casts(tree)
    if source == "postgresql" and target in ("sqlserver", "oracle"):
        _known_truth(tree, "{0} = 1")
        _to_number(tree, target)
        for node in _values_as_condition(tree):
            _compare(node, exp.EQ, 1)


def _compare(node: Any, comparison: type[exp.Expr], value: int) -> None:
    """``flag`` → ``flag <> 0`` donde va una condición. Los paréntesis de alrededor dejan de ser un número."""
    condition = comparison(this=node.copy(), expression=_number(value))
    condition.type = exp.DataType.build("BOOLEAN")
    parent = node.parent
    node.replace(condition)
    while isinstance(parent, exp.Paren):
        parent.type = exp.DataType.build("BOOLEAN")
        parent = parent.parent


def _number(value: int) -> exp.Expr:
    node = exp.Literal.number(value)
    node.type = exp.DataType.build("INT")
    return node


# ─── SQL Server ───────────────────────────────────────────────────────────────────


def _is_bit(node: Any) -> bool:
    return bool(type_of(unparen(node)) == _Type.BIT)


def _bit_functions(tree: Any) -> None:
    """``~flag`` cambia todos los bits en los demás motores, y solo SQL Server lee ``'true'`` como 1."""
    if any(_is_bit(node.this) for node in tree.find_all(exp.BitwiseNot)):
        raise NotTranslatable("una operación de bits sobre un BIT")
    for node in tree.find_all(*_COMPARISONS, exp.In):
        operands = [unparen(item) for item in (node.this, node.args.get("expression"), *node.expressions) if item]
        if any(map(_is_bit, operands)):
            for item in operands:
                if isinstance(item, exp.National) or (isinstance(item, exp.Literal) and item.is_string):
                    if item.name.lower() not in ("true", "false", "0", "1"):
                        raise NotTranslatable("un BIT comparado con un texto")
                    item.replace(_number(int(item.name.lower() in ("true", "1"))))


def _bits(tree: Any) -> bool:
    """Un paso: los de dentro primero, porque lo que da un ``CASE`` o un ``UNION`` decide cómo se compara fuera."""
    return _mixed_results(tree) or _as_number(tree) or _first_type(tree) or _compared(tree)


def _as_number(tree: Any) -> bool:
    """``CAST(flag AS FLOAT)`` y ``ABS(flag)``: PostgreSQL solo convierte un booleano a ``INT``."""
    changed = False
    for node in list(tree.find_all(exp.Cast, exp.Abs, exp.Sign)):
        number = not isinstance(node, exp.Cast) or (
            node.to.this in exp.DataType.NUMERIC_TYPES and node.to.this not in (_Type.INT, _Type.BIT)
        )
        value = unparen(node.this)
        if number and _is_bit(value):
            value.replace(exp.Cast(this=value.copy(), to=exp.DataType.build("INT")))
            changed = True
    return changed


def _mixed_results(tree: Any) -> bool:
    """En SQL Server, un ``CASE`` o un ``UNION`` de ``BIT`` y número da un número, y con ``BIT`` no se opera."""
    changed = False
    for union in list(tree.find_all(exp.SetOperation)):
        if not isinstance(union.parent, exp.SetOperation):
            for column in zip(*(query.selects for query in _branches(union)), strict=False):
                changed |= _mix([item.this if isinstance(item, exp.Alias) else item for item in column], literals=False)
    for node in reversed(list(tree.find_all(exp.Case, exp.If, exp.Coalesce, exp.Greatest, exp.Least, *_ARITHMETIC))):
        if isinstance(node, exp.Case):
            operands = [*(item.args["true"] for item in node.args["ifs"]), node.args.get("default")]
        elif isinstance(node, exp.If):
            operands = [] if is_when(node) else [node.args["true"], node.args.get("false")]
        else:
            operands = [] if node.args.get("is_null") else [node.this, node.args.get("expression"), *node.expressions]
        changed |= _mix(operands, literals=False)
    return changed


def _first_type(tree: Any) -> bool:
    """``ISNULL``, ``NULLIF``, ``LAG`` y ``LEAD`` dan el tipo del primer valor."""
    changed = False
    for node in tree.find_all(exp.Lag, exp.Lead):
        changed |= _mix([node.this, node.args.get("default")], first=True)
    for node in reversed(list(tree.find_all(exp.Coalesce, exp.Nullif))):
        if isinstance(node, exp.Nullif) or node.args.get("is_null"):
            changed |= _mix([node.this, node.args.get("expression"), *node.expressions], first=True)
    return changed


def _compared(tree: Any) -> bool:
    changed = False
    for node in list(tree.find_all(*_COMPARISONS, exp.In, exp.Between, exp.Case)):
        if isinstance(node, exp.Case):
            operands = [] if node.this is None else [node.this, *(item.this for item in node.args["ifs"])]
        else:
            operands = [node.this, *(node.args.get(name) for name in ("expression", "low", "high")), *node.expressions]
            if node.args.get("query") is not None:  # IN (SELECT …)
                for query in _branches(node.args["query"]):
                    item = query.selects[0]
                    changed |= _mix([node.this, item.this if isinstance(item, exp.Alias) else item], literals=False)
        changed |= _mix(operands)
    return changed


def _branches(query: Any) -> list[Any]:
    query = query.unnest()
    if isinstance(query, exp.SetOperation):
        return [*_branches(query.this), *_branches(query.expression)]
    return [query]


def _mix(items: list[Any], *, literals: bool = True, first: bool = False) -> bool:
    """Pone ``items`` del mismo tipo; dice si ha cambiado algo.

    Con ``literals``, un 0 o un 1 escritos en la vista pasan a ``BIT``; si no, los ``BIT`` pasan a número. Con ``first``,
    el resultado tiene el tipo del primero, y si es ``BIT`` no se puede cambiar.
    """
    values = [unparen(item) for item in items if item is not None]
    bits = [item for item in values if _is_bit(item)]
    others = [item for item in values if not _is_bit(item) and not isinstance(item, exp.Null)]
    if not bits or not others:
        return False
    if any(is_text(item) for item in others):
        raise NotTranslatable("un BIT comparado con un texto")
    if (
        literals
        and not (first and not _is_bit(values[0]))
        and all(isinstance(item, exp.Literal) and item.name in ("0", "1") for item in others)
    ):
        for item in others:
            item.replace(exp.Cast(this=item.copy(), to=exp.DataType.build("BIT")))
        return True
    if first and _is_bit(values[0]):
        raise NotTranslatable("una conversión a BIT")
    for item in bits:
        item.replace(exp.Cast(this=item.copy(), to=exp.DataType.build("INT")))
    return True


# ─── MySQL y PostgreSQL ───────────────────────────────────────────────────────────


def _bit_columns(tree: Any, target: str) -> None:
    """``BIT(n)`` de MySQL es un número allí. ``BIT(1)`` se convierte; los más largos son otra cosa en SQL Server y en Oracle."""
    for node in [item for item in tree.find_all(exp.Column) if type_of(item) == _Type.BIT]:
        if isinstance(node.parent, (exp.Alias, exp.Select, exp.Group, exp.Ordered)):
            continue
        size = node.type.expressions
        if target != "postgresql" and size and size[0].name != "1":
            raise NotTranslatable("una columna BIT usada como número")
        if target == "oracle":  # BIT(1) es allí un NUMBER(1)
            continue
        node.replace(integer_sql("CAST({0} AS INT)", node))


def _is_condition(node: Any) -> bool:
    return isinstance(node, _CONDITIONS) and not isinstance(node, _QUANTIFIERS)


def _condition_places(tree: Any) -> list[Any]:
    """Lo que hay donde se espera una condición."""
    places: list[Any] = [node.this for node in tree.find_all(exp.Where, exp.Having, exp.Not, exp.Escape)]
    places += [node.args["on"] for node in tree.find_all(exp.Join) if node.args.get("on") is not None]
    for node in tree.find_all(exp.If):
        if not (is_when(node) and node.parent.this is not None):
            places.append(node.this)
    places += [side for node in tree.find_all(exp.Connector) for side in (node.this, node.expression)]
    # ``CASE WHEN {0} THEN 1 …`` ya puesto por estas mismas funciones
    places += [
        item
        for node in tree.find_all(exp.Anonymous)
        if is_target_sql(node)
        for item in node.expressions
        if _is_condition(unparen(item))
    ]
    return [unparen(node) for node in places]


def _values_as_condition(tree: Any) -> list[Any]:
    """Valores usados como condición sin compararlos: ``WHERE flag``, ``NOT flag``, ``CASE WHEN flag``."""
    found = {id(node) for node in _condition_places(tree)}
    # Primero los de dentro: el de fuera se copia ya cambiado.
    return [
        node
        for node in reversed(list(tree.walk()))
        if id(node) in found and not _is_condition(node) and not isinstance(node, exp.Boolean)
        if not (is_target_sql(node) and type_of(node) != _Type.INT)
    ]


def _without_xor(tree: Any) -> None:
    """``a XOR b`` solo existe en MySQL y MariaDB."""
    for node in reversed(list(tree.find_all(exp.Xor))):
        repeatable(node.this, node.expression)
        left, right = (exp.Paren(this=item.copy()) for item in (node.this, node.expression))
        one = exp.Paren(this=exp.And(this=left, expression=exp.Not(this=right)))
        other = exp.Paren(this=exp.And(this=exp.Not(this=left.copy()), expression=right.copy()))
        node.replace(exp.Paren(this=exp.Or(this=one, expression=other)))


def _known_truth(tree: Any, true: str) -> None:
    """``x IS TRUE`` e ``x IS FALSE``: nunca dan ``NULL``. ``true`` es cuándo vale verdadero un número."""
    for node in reversed(list(tree.find_all(exp.Is))):
        wanted, value = unparen(node.expression), unparen(node.this)
        if not isinstance(wanted, exp.Boolean):
            continue
        if _is_condition(value):
            condition = f"CASE WHEN {'{0}' if wanted.this else 'NOT ({0})'} THEN 1 ELSE 0 END"
            node.replace(exp.EQ(this=integer_sql(condition, value), expression=_number(1)))
        else:
            known = exp.Coalesce(this=value.copy(), expressions=[_number(0 if wanted.this else 1)])
            compare = exp.NEQ if wanted.this and "<>" in true else exp.EQ
            node.replace(compare(this=known, expression=_number(int(bool(wanted.this) and "<>" not in true))))


def _never_null(node: Any) -> bool:
    node = unparen(node)
    return isinstance(node, (exp.Is, exp.Exists)) or (isinstance(node, exp.Not) and _never_null(node.this))


def _to_number(tree: Any, target: str) -> bool:
    """``SELECT a > 0`` o ``SUM(a > 0)``: una comparación usada como valor es un 0, un 1 o ``NULL``."""
    places = {id(node) for node in _condition_places(tree)}
    values = [
        node
        for node in reversed(list(tree.find_all(*_CONDITIONS, exp.Boolean)))
        if id(node) not in places and not isinstance(node, _QUANTIFIERS)
    ]
    for node in values:
        if isinstance(node, exp.Boolean):
            if not isinstance(node.parent, exp.Is):
                node.replace(_number(int(bool(node.this))))
        elif target == "postgresql":
            node.replace(integer_sql("CAST({0} AS INT)", exp.Paren(this=node.copy())))
        elif _never_null(node):
            node.replace(integer_sql("CASE WHEN {0} THEN 1 ELSE 0 END", node))
        else:
            repeatable(node)
            node.replace(integer_sql("CASE WHEN {0} THEN 1 WHEN NOT ({0}) THEN 0 END", node))
    for node in reversed(list(tree.find_all(exp.LogicalOr, exp.LogicalAnd))):
        name = "MAX" if isinstance(node, exp.LogicalOr) else "MIN"
        if isinstance(node.parent, exp.Filter) and target != "postgresql":
            condition = node.parent.expression.this
            if not _is_condition(unparen(condition)):
                condition = exp.EQ(this=condition.copy(), expression=_number(1))
            chosen = integer_sql(f"{name}(CASE WHEN {{0}} THEN CAST({{1}} AS INT) END)", condition, node.this)
            node.parent.replace(chosen)
        else:
            node.replace(integer_sql(f"{name}(CAST({{0}} AS INT))", node.this))
    return bool(values)


def _boolean_casts(tree: Any) -> None:
    """``x::boolean`` de PostgreSQL: un entero es verdadero si no es 0."""
    for node in reversed(list(tree.find_all(exp.Cast))):
        if node.to.this != _Type.BOOLEAN:
            continue
        value = unparen(node.this)
        if isinstance(value, exp.Literal) and value.is_string and value.name.lower() in ("t", "true", "f", "false"):
            node.replace(exp.Boolean(this=value.name.lower() in ("t", "true")))
        elif isinstance(value, (exp.Boolean, exp.Null)) or _is_condition(value) or type_of(value) == _Type.BOOLEAN:
            node.replace(value.copy())
        elif is_numeric(value):
            node.replace(exp.Paren(this=exp.NEQ(this=value.copy(), expression=_number(0))))
        else:
            raise NotTranslatable("una conversión a BIT")


__all__: list[str] = ["booleans", "same_kinds"]
