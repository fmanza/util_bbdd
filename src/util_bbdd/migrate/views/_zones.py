"""Fechas con zona horaria: qué zona usa cada motor al quitarla, compararla o extraer una parte.

PostgreSQL no guarda la zona, solo el instante, y usa la de la sesión; ``AT TIME ZONE`` da allí una fecha sin zona. SQL
Server y Oracle guardan la zona con la fecha, y su ``AT TIME ZONE`` da otra fecha con zona.
"""

from __future__ import annotations

from typing import Any

from sqlglot import exp

from ._nodes import NotTranslatable, is_temporal, is_zoned, target_sql, type_of, unwrap

_Type = exp.DataType.Type
#: Eligen un instante sin mirar su zona.
_KEEP_INSTANT = (
    *(exp.Paren, exp.Case, exp.If, exp.Coalesce, exp.Max, exp.Min, exp.Greatest, exp.Least),
    *(exp.Lag, exp.Lead, exp.Window, exp.Count),
)
_COMPARISONS = (exp.EQ, exp.NEQ, exp.GT, exp.GTE, exp.LT, exp.LTE, exp.Between, exp.In)
#: Marca de un ``AT TIME ZONE`` que en el origen era ``FROM_TZ``: la zona es la pedida, no la de la sesión.
_ASKED = "util_bbdd_from_tz"
_NAIVE = {"sqlserver": "CAST({0} AS DATETIME2(6))", "oracle": "CAST({0} AS TIMESTAMP(6))"}


def time_zones(tree: Any, source: str, target: str) -> None:
    """``AT TIME ZONE`` con otra hora en el destino.

    ``GETDATE()`` no lleva zona, y la fecha actual de PostgreSQL y Oracle, sí. Oracle pone a una fecha sin zona la de la
    sesión, no la que se pide. Si a la fecha con su zona recién puesta se le quita la zona o se le extrae una
    parte, PostgreSQL usa la zona de la sesión y SQL Server la pedida.
    """
    engines = {source, target}
    if source == "oracle":
        _oracle_source(tree)
    _zoned_values(tree, engines)
    for node in reversed(list(tree.find_all(exp.AtTimeZone))):
        moment, parent = unwrap(node.this), node.parent
        while isinstance(parent, _KEEP_INSTANT):
            parent = parent.parent
        zone = unwrap(node.args["zone"])
        if "sqlserver" in engines and not (isinstance(zone, exp.Literal) and zone.name.upper() == "UTC"):
            raise NotTranslatable("una zona horaria que no se llama igual en SQL Server")
        current = moment.find(exp.CurrentTimestamp) is not None
        naive = is_temporal(moment) and not current and not isinstance(moment, exp.AtTimeZone)
        zoned_cast = isinstance(parent, exp.Cast) and parent.to.this in (_Type.TIMESTAMPTZ, _Type.TIMESTAMPLTZ)
        session = naive and source == "oracle" and not node.meta.get(_ASKED)
        if (
            (current and "sqlserver" in engines)
            or session
            or (naive and isinstance(parent, exp.Func) and not zoned_cast)
            or (zoned_cast and not naive and "postgresql" in engines)
        ):
            raise NotTranslatable("la zona horaria de AT TIME ZONE")
        if naive and target == "oracle":
            node.replace(target_sql("FROM_TZ(CAST({0} AS TIMESTAMP), {1})", node.this, node.args["zone"], like=node))


def _oracle_source(tree: Any) -> None:
    """``FROM_TZ(x, zona)``, y ``EXTRACT`` de una fecha con zona, que Oracle da en UTC."""
    for node in list(tree.find_all(exp.Anonymous)):
        if node.name.upper() == "FROM_TZ" and len(node.expressions) == 2:
            asked = _at(node.expressions[0], node.expressions[1].copy())
            asked.meta[_ASKED] = True
            node.replace(asked)
    for node in tree.find_all(exp.Extract):
        value = unwrap(node.expression)
        if isinstance(value, exp.AtTimeZone) and is_zoned(unwrap(value.this)):
            value = unwrap(value.this)
        if is_zoned(value) and not isinstance(value, (exp.AtTimeZone, exp.CurrentTimestamp)):
            node.set("expression", _at(value, exp.Literal.string("UTC")))


def _at(value: Any, zone: exp.Expr) -> exp.Expr:
    node = exp.AtTimeZone(this=value.copy(), zone=zone)
    node.type = exp.DataType.build("TIMESTAMPTZ")
    return node


def _zoned_values(tree: Any, engines: set[str]) -> None:
    """Una fecha con zona a la que se le quita sin decir cuál, o comparada con otra sin zona."""
    if "postgresql" in engines:
        for node in tree.find_all(exp.Cast, exp.Extract):
            value = unwrap(node.this if isinstance(node, exp.Cast) else node.expression)
            keeps = isinstance(node, exp.Cast) and node.to.this in (_Type.TIMESTAMPTZ, _Type.TIMESTAMPLTZ)
            if is_zoned(value) and not keeps and not isinstance(value, exp.AtTimeZone):
                raise NotTranslatable("una fecha con zona horaria convertida a la de la sesión")
    for node in tree.find_all(*_COMPARISONS):
        sides = [node.this, *(node.args.get(name) for name in ("expression", "low", "high")), *node.expressions]
        values = [unwrap(side) for side in sides if isinstance(side, exp.Expr)]
        naive = any(is_temporal(value) and not isinstance(value, exp.CurrentTimestamp) for value in values)
        if naive and any(map(is_zoned, values)):
            raise NotTranslatable("una fecha con zona horaria comparada con otra sin ella")


def naive_results(tree: Any, source: str, target: str) -> None:
    """``tz AT TIME ZONE z`` de PostgreSQL da una fecha sin zona: se le quita también en el destino."""
    if source != "postgresql" or target not in _NAIVE:
        return
    for node in reversed(list(tree.find_all(exp.AtTimeZone))):
        if type_of(node) == _Type.TIMESTAMP:
            node.replace(target_sql(_NAIVE[target], node, like=node))


__all__: list[str] = ["naive_results", "time_zones"]
