"""Reescrituras AST de las vistas antes de generar el SQL del destino (V1, sesión 2026-09-29c-migrate-views).

Cada función recibe y devuelve un árbol de sqlglot. Las correcciones salen del spike V0 (``.ai/sessions/
2026-09-29c-migrate-views/v0/V0_SPIKE.md``): artefactos del texto de catálogo, ``ROWNUM`` y ``(+)`` de Oracle, y ajustes
de cada destino. La aritmética de fechas está en ``_dates.py`` y las demás comprobaciones, en ``_fidelity.py``.
Este módulo importa sqlglot: solo se carga si está instalado.
"""

from __future__ import annotations

from typing import Any

from sqlglot import exp, transforms

from ._nodes import TEXT_TYPES, is_numeric, is_temporal, is_text, unparen

_Type = exp.DataType.Type


def _nodes[E: exp.Expr](tree: exp.Expr, *types: type[E]) -> list[E]:
    """Nodos de ``types`` en ``tree``, copiados a una lista antes de recorrerlos.

    ``find_all`` es un generador que recorre el árbol mientras se lee: las reescrituras que hacen ``replace`` sobre
    los nodos lo modificarían a mitad del recorrido.
    """
    return list(tree.find_all(*types))


# ─── A. Artefactos del texto de catálogo ─────────────────────────────────────────


def mysql_charset_casts(tree: exp.Expr) -> exp.Expr:
    """``CAST(x AS CHAR(n) CHARSET utf8mb4)`` → ``CAST(x AS VARCHAR(n))``, o ``TEXT`` si no lleva longitud."""
    for data_type in _nodes(tree, exp.DataType):
        if data_type.this == exp.DataType.Type.CHARACTER_SET:
            length = [param.copy() for param in data_type.expressions]
            data_type.replace(
                exp.DataType.build("VARCHAR", expressions=length) if length else exp.DataType.build("TEXT")
            )
    return tree


def mysql_now(tree: exp.Expr) -> exp.Expr:
    """``now()``, como la guarda el catálogo: sqlglot la deja como función desconocida."""
    for node in _nodes(tree, exp.Anonymous):
        if node.name.upper() == "NOW" and not node.expressions:
            node.replace(exp.CurrentTimestamp())
    return tree


def _to_days_operand(node: exp.Expr) -> exp.Expr | None:
    """Operando ``x`` de ``TO_DAYS(x)`` tal como lo parsea sqlglot: ``DATEDIFF(x, '0000-01-01') + 1``."""
    node = unparen(node)
    if not (isinstance(node, exp.Add) and isinstance(node.expression, exp.Literal) and node.expression.name == "1"):
        return None
    diff = unparen(node.this)
    if not isinstance(diff, exp.DateDiff):
        return None
    origin = diff.expression
    origin = origin.this if isinstance(origin, exp.TsOrDsToDate) else origin
    if not (isinstance(origin, exp.Literal) and origin.name == "0000-01-01"):
        return None
    operand: exp.Expr = diff.this.this if isinstance(diff.this, exp.TsOrDsToDate) else diff.this
    return operand


def mysql_to_days_difference(tree: exp.Expr) -> exp.Expr:
    """``TO_DAYS(a) - TO_DAYS(b)`` (así guarda MySQL ``DATEDIFF(a, b)``) → ``DATEDIFF(a, b)`` en días."""
    for sub in _nodes(tree, exp.Sub):
        left, right = _to_days_operand(sub.this), _to_days_operand(sub.expression)
        if left is not None and right is not None:
            sub.replace(exp.DateDiff(this=left.copy(), expression=right.copy(), unit=exp.var("DAY")))
    return tree


def postgres_redundant_text_casts(tree: exp.Expr) -> exp.Expr:
    """Quita los casts a texto que PostgreSQL añade al guardar la vista (``'x'::text``, ``col::character varying``).

    Solo de literales de texto y de columnas ya textuales (tipos anotados): un ``id::text`` sobre un entero se conserva.
    """
    for cast_node in _nodes(tree, exp.Cast):
        if cast_node.to.this not in TEXT_TYPES or cast_node.to.expressions:
            continue
        inner = unparen(cast_node.this)
        if (isinstance(inner, exp.Literal) and inner.is_string) or (isinstance(inner, exp.Column) and is_text(inner)):
            cast_node.replace(inner.copy())
    return tree


def postgres_like_escape(tree: exp.Expr) -> exp.Expr:
    """PostgreSQL guarda ``x LIKE p ESCAPE '!'`` como ``x LIKE like_escape(p, '!')``."""
    for node in _nodes(tree, exp.Like, exp.ILike):
        pattern = unparen(node.expression)
        if (
            isinstance(pattern, exp.Anonymous)
            and pattern.name.upper() == "LIKE_ESCAPE"
            and len(pattern.expressions) == 2
        ):
            value, escape = pattern.expressions
            like = node.copy()  # conserva NOT LIKE, que sqlglot guarda en el propio nodo
            like.set("expression", value.copy())
            node.replace(exp.Escape(this=like, expression=escape.copy()))
    return tree


def postgres_any_array(tree: exp.Expr) -> exp.Expr:
    """PostgreSQL guarda ``x IN (1, 2)`` como ``x = ANY (ARRAY[1, 2])``, y ``NOT IN`` como ``x <> ALL (ARRAY[1, 2])``."""
    for node in _nodes(tree, exp.EQ, exp.NEQ):
        quantifier: Any = node.expression
        if isinstance(quantifier, exp.Any) and isinstance(node, exp.EQ):
            values = quantifier.this
        elif isinstance(quantifier, exp.Anonymous) and quantifier.name.upper() == "ALL" and isinstance(node, exp.NEQ):
            values = quantifier.expressions[0]  # sqlglot lo lee como una función
        else:
            continue
        while isinstance(values, (exp.Paren, exp.Cast)):
            values = values.this
        if isinstance(values, exp.Array) and values.expressions:
            found: exp.Expr = exp.In(this=node.this.copy(), expressions=[item.copy() for item in values.expressions])
            node.replace(found if isinstance(node, exp.EQ) else exp.Not(this=found))
    return tree


def leftover_arrays(tree: exp.Expr) -> bool:
    """Queda ``x = ANY (matriz)``, que solo existe en PostgreSQL. ``ANY (SELECT …)`` lo tienen todos."""
    if any(not isinstance(node.this.unnest(), exp.Query) for node in _nodes(tree, exp.Any, exp.All)):
        return True
    return any(node.name.upper() in ("ALL", "ANY", "SOME") for node in _nodes(tree, exp.Anonymous))


# ─── Destino Oracle ──────────────────────────────────────────────────────────────


def oracle_target_types(tree: exp.Expr) -> exp.Expr:
    """Texto sin longitud → ``VARCHAR2(4000)``: sqlglot lo genera como ``CLOB`` (no comparable) o ``VARCHAR2``."""
    for data_type in _nodes(tree, exp.DataType):
        if data_type.this in (exp.DataType.Type.TEXT, exp.DataType.Type.CHARACTER_SET) or (
            data_type.this in TEXT_TYPES and not data_type.expressions
        ):
            data_type.replace(exp.DataType.build("VARCHAR(4000)"))
        elif data_type.this in TEXT_TYPES and data_type.this not in (_Type.NVARCHAR, _Type.NCHAR):
            # VARCHAR2(3) son 3 bytes: con acentos cabrían menos caracteres
            for size in data_type.expressions:
                if isinstance(size, exp.DataTypeParam):
                    size.set("expression", exp.var("CHAR"))
    return tree


def oracle_target_wrappers(tree: exp.Expr) -> exp.Expr:
    """Quita los envoltorios de conversión que sqlglot añade al analizar fechas de SQL Server y que Oracle no tiene."""
    for wrapper in _nodes(tree, exp.TimeStrToTime, exp.TsOrDsToDate, exp.TsOrDsToTimestamp):
        if isinstance(wrapper.this, exp.Column):
            wrapper.replace(wrapper.this.copy())
    return tree


# ─── Oracle origen (V2) ──────────────────────────────────────────────────────────


def oracle_join_marks(tree: exp.Expr) -> exp.Expr:
    """Outer join ``(+)`` de Oracle → ``LEFT JOIN`` (``transforms.eliminate_join_marks`` de sqlglot).

    Sin esto sqlglot emite un join interno y la vista devuelve otro resultado sin error (V0).
    """
    return transforms.eliminate_join_marks(tree)


def _is_rownum(node: exp.Expr) -> bool:
    return isinstance(node, exp.Column) and not node.table and node.name.upper() == "ROWNUM"


def _rownum_bound(condition: exp.Expr) -> int | None:
    """Límite de filas de ``ROWNUM <= n``, ``ROWNUM < n``, ``n >= ROWNUM``, ``n > ROWNUM`` o ``ROWNUM = 1``."""
    left, right = condition.args.get("this"), condition.args.get("expression")
    if isinstance(condition, (exp.LTE, exp.LT, exp.EQ)) and left is not None and _is_rownum(left):
        bound, strict = right, isinstance(condition, exp.LT)
    elif isinstance(condition, (exp.GTE, exp.GT)) and right is not None and _is_rownum(right):
        bound, strict = left, isinstance(condition, exp.GT)
    else:
        return None
    if not (isinstance(bound, exp.Literal) and not bound.is_string and bound.name.isdigit()):
        return None
    value = int(bound.name) - (1 if strict else 0)
    if isinstance(condition, exp.EQ) and value != 1:
        return None
    return value


def oracle_rownum_limit(tree: exp.Expr) -> exp.Expr:
    """``WHERE ... AND ROWNUM <= n`` en una consulta **sin** ``ORDER BY`` → ``LIMIT n`` (``TOP``/``FETCH FIRST``).

    En Oracle ``ROWNUM`` se aplica antes del ``ORDER BY`` de la misma consulta: solo se traduce cuando esa consulta no
    ordena (incluido el top-N clásico ``SELECT * FROM (... ORDER BY x) WHERE ROWNUM <= n``). Cualquier otro uso se deja
    y la salvaguarda emite la vista sin reescribir.
    """
    for select in _nodes(tree, exp.Select):
        if not _rownum_limit_applies(select):
            continue
        limit, rest = _split_rownum_bound(select.args["where"])
        if limit is None or any(_is_rownum(col) for cond in rest for col in cond.find_all(exp.Column)):
            continue
        _apply_rownum_limit(select, limit, rest)
    return tree


def _changes_rows(select: exp.Select) -> bool:
    """Agregados, ``DISTINCT`` o ventanas: ``ROWNUM`` limita las filas que leen y ``LIMIT``, las que devuelven."""
    if select.args.get("group") or select.args.get("having") or select.args.get("distinct"):
        return True
    return any(node.find_ancestor(exp.Select) is select for node in select.find_all(exp.AggFunc, exp.Window))


def _rownum_limit_applies(select: exp.Select) -> bool:
    """Consulta con ``WHERE`` y sin ``ORDER BY``, ``LIMIT`` ni ``CONNECT BY``: la única donde se traduce ``ROWNUM``."""
    if select.args.get("where") is None or select.args.get("order") or select.args.get("limit"):
        return False
    if _changes_rows(select) and _ordered_derived_table(select) is None:
        return False
    # En una consulta jerárquica ROWNUM numera en el orden en profundidad de Oracle, que la CTE recursiva no
    # reproduce: se deja y la vista queda sin reescribir (V4).
    return not select.args.get("connect")


def _split_rownum_bound(where: exp.Where) -> tuple[int | None, list[Any]]:
    """Primer límite de ``ROWNUM`` de las condiciones del ``WHERE`` (``AND``) y el resto de condiciones."""
    conjuncts: list[Any] = list(where.this.flatten()) if isinstance(where.this, exp.And) else [where.this]
    limit: int | None = None
    rest: list[Any] = []
    for condition in conjuncts:
        bound = _rownum_bound(condition) if limit is None else None
        if bound is not None:
            limit = bound
        else:
            rest.append(condition)
    return limit, rest


def _apply_rownum_limit(select: exp.Select, limit: int, rest: list[Any]) -> None:
    """Sustituye el ``ROWNUM`` de ``select`` por ``LIMIT limit``; ``rest`` son las demás condiciones del ``WHERE``."""
    ordered_inner = _ordered_derived_table(select)
    if ordered_inner is not None:
        # Top-N clásico: el límite va DENTRO de la subconsulta ordenada. Un ORDER BY en una tabla derivada sin
        # límite lo ignora MariaDB (otras filas, sin error) y SQL Server lo rechaza. Con más condiciones fuera no
        # es equivalente: se deja el ROWNUM y la salvaguarda emite la vista sin reescribir.
        if not rest:
            ordered_inner.set("limit", exp.Limit(expression=exp.Literal.number(limit)))
            select.set("where", None)
        return
    select.set("where", exp.Where(this=exp.and_(*[c.copy() for c in rest])) if rest else None)
    select.set("limit", exp.Limit(expression=exp.Literal.number(limit)))


def _ordered_derived_table(select: exp.Select) -> exp.Select | None:
    """Subconsulta ordenada (sin límite) de ``SELECT ... FROM (SELECT ... ORDER BY ...) alias`` sin joins ni agregados.

    Con otra forma (joins, GROUP BY, DISTINCT...) devuelve ``None`` y el límite se aplica a la consulta exterior.
    """
    if select.args.get("joins") or select.args.get("group") or select.args.get("having") or select.args.get("distinct"):
        return None
    source: Any = select.args.get("from_") or select.args.get("from")
    derived = source.this if source is not None else None
    if not isinstance(derived, exp.Subquery):
        return None
    inner = derived.this
    if isinstance(inner, exp.Select) and inner.args.get("order") and not inner.args.get("limit"):
        return inner
    return None


# ─── Destino SQL Server / PostgreSQL (V2) ─────────────────────────────────────────


#: Longitud máxima de ``NVARCHAR(n)``.
_MAX_NVARCHAR = 4000
_NATIONAL = {
    _Type.CHAR: _Type.NCHAR,
    _Type.BPCHAR: _Type.NCHAR,
    _Type.VARCHAR: _Type.NVARCHAR,
    _Type.TEXT: _Type.NVARCHAR,
}


def tsql_target_unicode(tree: Any) -> Any:
    """Textos en ``NVARCHAR``: en un ``VARCHAR`` se pierden, sin error, los caracteres de fuera de su página de códigos."""
    for text in _nodes(tree, exp.Literal):
        if text.is_string and not text.name.isascii():
            text.replace(exp.National(this=text.name))
    for node in _nodes(tree, exp.Cast):
        value = unparen(node.this)
        if node.to.this not in _NATIONAL or is_numeric(value) or is_temporal(value):
            continue
        size = node.to.expressions[0].name if node.to.expressions else ""
        kind = _NATIONAL[node.to.this]
        if size.isdigit() and int(size) <= _MAX_NVARCHAR:
            node.to.replace(exp.DataType(this=kind, expressions=[exp.DataTypeParam(this=exp.Literal.number(size))]))
        else:
            node.to.replace(exp.DataType.build("NVARCHAR(MAX)", dialect="tsql"))
    return tree


def tsql_target_ilike(tree: exp.Expr) -> exp.Expr:
    """``a ILIKE b`` (PostgreSQL) → ``LOWER(a) LIKE LOWER(b)``: SQL Server no tiene ``ILIKE``."""
    for node in reversed(_nodes(tree, exp.ILike)):
        like = exp.Like(this=exp.Lower(this=node.this.copy()), expression=exp.Lower(this=node.expression.copy()))
        if node.args.get("negate"):  # sqlglot guarda ``NOT ILIKE`` en el propio nodo
            like.set("negate", True)
        node.replace(like)
    return tree


def postgres_target_text_aggregate(tree: exp.Expr) -> exp.Expr:
    """``STRING_AGG`` de PostgreSQL exige texto: el valor agregado (``GROUP_CONCAT``, ``LISTAGG``...) se pasa a texto."""
    for node in _nodes(tree, exp.GroupConcat):
        holder: exp.Expr = node.this if isinstance(node.this, exp.Order) else node
        value = holder.this
        if value is not None and not is_text(value) and not isinstance(value, exp.Cast):
            holder.set("this", exp.Cast(this=value.copy(), to=exp.DataType.build("TEXT")))
    return tree


# ─── Salvaguardas (construcciones sin traducción fiable) ──────────────────────────


def unsupported_constructs(tree: exp.Expr, source_engine: str) -> list[str]:
    """Construcciones del origen que V1 no traduce de forma fiable (V0: error silencioso o fallo)."""
    found: list[str] = []
    if source_engine == "oracle":
        if any(column.args.get("join_mark") for column in tree.find_all(exp.Column)):
            found.append("outer join (+) de Oracle no convertible a LEFT JOIN")
        if any(column.name.upper() == "ROWNUM" and not column.table for column in tree.find_all(exp.Column)):
            found.append("ROWNUM fuera de un límite de filas sin ORDER BY")
        if any(select.args.get("connect") for select in tree.find_all(exp.Select)):
            found.append("CONNECT BY")
    return found


__all__: list[str] = [
    "mysql_charset_casts",
    "mysql_now",
    "mysql_to_days_difference",
    "oracle_join_marks",
    "oracle_rownum_limit",
    "oracle_target_types",
    "oracle_target_wrappers",
    "postgres_redundant_text_casts",
    "postgres_target_text_aggregate",
    "tsql_target_ilike",
    "unsupported_constructs",
]
