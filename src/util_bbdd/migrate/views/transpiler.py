"""Transpilado de vistas entre motores con sqlglot (V1, sesión 2026-09-29c-migrate-views).

Para cada vista: analiza el SQL en el dialecto origen; convierte ``(+)``, ``ROWNUM`` y las jerarquías simples
``CONNECT BY`` de Oracle (CTE recursiva, V4); si quedan construcciones sin traducción fiable o no se puede analizar o
generar, la emite sin reescribir (*pass-through*) con un aviso ``WARNING``. Si no, corrige los artefactos del texto de
catálogo, resuelve y anota tipos con el esquema del plan, traduce la aritmética de fechas (``_dates.py``) y comprueba lo
que sqlglot genera con otro resultado (``_fidelity.py``), recoloca nombres (tablas, vistas y columnas del plan con el nombre
y las comillas del destino; sin el esquema origen) y genera el SQL del destino. Detalle y evidencias:
``.ai/sessions/2026-09-29c-migrate-views/v0/V0_SPIKE.md``.
"""

from __future__ import annotations

import re

from collections.abc import Callable
from copy import deepcopy
from dataclasses import dataclass, field
from graphlib import CycleError, TopologicalSorter
from typing import Any

import sqlglot

from sqlalchemy.dialects.mssql.base import RESERVED_WORDS as _SQLSERVER_WORDS
from sqlalchemy.dialects.mysql.reserved_words import RESERVED_WORDS_MARIADB, RESERVED_WORDS_MYSQL
from sqlalchemy.dialects.oracle.base import RESERVED_WORDS as _ORACLE_WORDS
from sqlalchemy.dialects.postgresql.base import RESERVED_WORDS as _POSTGRESQL_WORDS
from sqlglot import exp
from sqlglot.errors import ErrorLevel
from sqlglot.optimizer.qualify import qualify
from sqlglot.schema import MappingSchema

from ..ir.models import CanonicalView, MigrationWarning, WarningCode
from . import _booleans, _connect_by, _fidelity, _fixed_chars, _functions, _missing, _patterns, _rewrites, _zones
from ._connect_by import ConnectByOutcome
from ._dates import date_arithmetic
from ._dialects import SQLGLOT_DIALECT
from ._nodes import NotTranslatable, annotate, column_type, cte_of, render_target_sql

#: Identificador válido sin comillas en los 5 motores (Oracle no admite empezar por dígito ni por ``_``).
_SIMPLE_IDENTIFIER: re.Pattern[str] = re.compile(r"^[A-Za-z]\w*$", re.ASCII)  # ASCII: sin él, \w admite letras Unicode

#: Cómo guarda cada destino un nombre sin comillas; el resto, tal como se escribe.
_FOLD: dict[str, Callable[[str], str]] = {"oracle": str.upper, "postgresql": str.lower}
#: Las que faltan en la lista de SQLAlchemy: Oracle 23 las rechaza como alias o como ``t.nombre``.
_MORE_ORACLE_WORDS: frozenset[str] = frozenset(
    "access add audit column except file immediate increment initial maxextents mlslabel modify noaudit offline online row "
    "rowid rownum rows session successful sysdate validate whenever".split()
)
#: Idem en PostgreSQL 17.
_MORE_POSTGRESQL_WORDS: frozenset[str] = frozenset(
    {"collation", "concurrently", "lateral", "system_user", "tablesample"}
)
#: Palabras reservadas de cada motor, en minúsculas: las que SQLAlchemy toma de su documentación, y las que le faltan.
_RESERVED_WORDS: dict[str, frozenset[str]] = {
    "mariadb": frozenset(RESERVED_WORDS_MARIADB),
    "mysql": frozenset(RESERVED_WORDS_MYSQL),
    "oracle": frozenset(word.lower() for word in _ORACLE_WORDS) | _MORE_ORACLE_WORDS,
    "postgresql": frozenset(_POSTGRESQL_WORDS) | _MORE_POSTGRESQL_WORDS,
    "sqlserver": frozenset(_SQLSERVER_WORDS),
}
#: Orígenes en los que dos columnas pueden diferenciarse solo en las mayúsculas y la definición las conserva.
_CASE_SENSITIVE_COLUMNS: frozenset[str] = frozenset({"postgresql"})

_ENGINE_LABEL: dict[str, str] = {
    "mysql": "MySQL",
    "mariadb": "MariaDB",
    "postgresql": "PostgreSQL",
    "sqlserver": "SQL Server",
    "oracle": "Oracle",
}


@dataclass(frozen=True)
class ViewTranspileContext:
    """Lo que el transpilador necesita del plan.

    Attributes:
        source_engine: Motor origen (``"mysql"``, ``"mariadb"``, ``"postgresql"``, ``"sqlserver"``, ``"oracle"``).
        target_engine: Motor destino.
        source_schema: Schema origen migrado (sus referencias explícitas se quitan).
        object_names: Nombre origen en minúsculas → nombre destino, de tablas y vistas del plan.
        column_names: Nombre de columna origen en minúsculas → nombre destino (solo los no ambiguos entre tablas).
        column_types: Tabla origen → columna → tipo origen, para resolver y anotar tipos.
        integer_columns: Tabla origen → columnas enteras (escala 0), para aceptar ``SYS_CONNECT_BY_PATH`` sobre ellas.
    """

    source_engine: str
    target_engine: str
    source_schema: str
    object_names: dict[str, str] = field(default_factory=dict)
    column_names: dict[str, str] = field(default_factory=dict)
    column_types: dict[str, dict[str, str]] = field(default_factory=dict)
    integer_columns: dict[str, frozenset[str]] = field(default_factory=dict)


def _warning(
    view: CanonicalView, code: WarningCode, target_type: str, message: str, severity: str = "WARNING"
) -> MigrationWarning:
    return MigrationWarning(
        table=view.name,
        column=None,
        category="VIEW",
        target_type=target_type,
        message=message,
        severity=severity,  # type: ignore[arg-type]
        code=code,
    )


def _passthrough(view: CanonicalView, reason: str) -> CanonicalView:
    result = deepcopy(view)
    result.warnings.append(
        _warning(
            view,
            "VIEW_NOT_REWRITTEN",
            "VIEW (sin reescribir)",
            f"Vista emitida sin reescribir el SQL ({reason}); revisar manualmente su compatibilidad con el destino",
        )
    )
    return result


def _schema_for_sqlglot(ctx: ViewTranspileContext, dialect: str) -> MappingSchema:
    """Esquema de tipos del plan para sqlglot, con todas las columnas aunque su tipo no se conozca.

    Es un ``MappingSchema`` y no un ``dict`` porque sqlglot vuelve a normalizar el ``dict`` entero en cada llamada, dos
    por vista (M-1, 9.7.0). ``normalize=False``: los nombres son los del catálogo, y pasarlos a minúsculas haría que no
    se encontrara ``"MiTabla"`` de PostgreSQL u Oracle.
    """
    schema: dict[str, object] = {
        _schema_name(table, dialect): {
            _schema_name(column, dialect): column_type(
                type_name, dialect, integer=column in ctx.integer_columns.get(table, ())
            )
            for column, type_name in columns.items()
        }
        for table, columns in ctx.column_types.items()
        if columns
    }
    return MappingSchema(schema, dialect=dialect, normalize=False)


def _schema_name(name: str, dialect: str) -> str:
    """Nombre como lo deja ``qualify``: SQL Server no distingue mayúsculas y sqlglot lo pasa todo a minúsculas."""
    return name.lower() if dialect == "tsql" else name


def _register_view(tree: Any, view: CanonicalView, schema: MappingSchema, dialect: str) -> None:
    """Añade las columnas de la vista al esquema, con su tipo, para las vistas que la leen."""
    selects = tree.selects if isinstance(tree, exp.Query) else []
    names = view.columns if len(view.columns) == len(selects) else [item.alias_or_name for item in selects]
    if not names or not all(names) or any(item.is_star for item in selects):
        return
    columns = {
        _schema_name(name, dialect): item.type.copy()
        if isinstance(item.type, exp.DataType)
        else exp.DataType.build("UNKNOWN")
        for name, item in zip(names, selects, strict=True)
    }
    # Como identificador: un ``str`` se analizaría como SQL, y un nombre puede llevar espacios, puntos o comillas.
    table = exp.Table(this=exp.to_identifier(_schema_name(view.original_name, dialect), quoted=True))
    schema.add_table(table, columns, normalize=False)


def _is_local(table: Any, source_schema: str) -> bool:
    """Sin schema o con el que se migra. ``bd..tabla`` de SQL Server es de otra base."""
    return table.db.lower() == source_schema if table.db else not table.catalog


def _external_tables(tree: exp.Expr, ctx: ViewTranspileContext) -> list[str]:
    """Tablas referenciadas de otro schema o que no están en el plan (se dejan como están)."""
    external: list[str] = []
    source_schema = ctx.source_schema.lower()
    ctes = {cte.alias_or_name.lower() for cte in tree.find_all(exp.CTE)}
    for table in tree.find_all(exp.Table):
        name = table.name.lower()
        if (name in ctes and _is_local(table, source_schema)) or name == "dual":
            continue
        if not _is_local(table, source_schema) or name not in ctx.object_names:
            external.append(table.sql())
    return external


def _apply_names(tree: exp.Expr, ctx: ViewTranspileContext) -> None:
    """Nombres del destino: objetos y columnas del plan con su nombre y comillas; el resto sin comillas.

    Los emitters crean tablas y columnas entrecomilladas con el nombre del plan (Oracle en mayúsculas), así que las
    referencias se entrecomillan igual. Alias, CTE y demás identificadores se dejan sin comillas: cada motor los
    resuelve con su regla de mayúsculas, igual en la definición que en el uso.
    """
    upper = ctx.target_engine == "oracle"
    source_schema = ctx.source_schema.lower()
    table_idents = _apply_table_names(tree, ctx, source_schema, upper)
    for column in tree.find_all(exp.Column):
        db = column.args.get("db")
        if db is not None and db.name.lower() == source_schema:
            column.set("db", None)
            column.set("catalog", None)
    _apply_column_names(tree, ctx, table_idents, upper)


def _apply_table_names(tree: exp.Expr, ctx: ViewTranspileContext, source_schema: str, upper: bool) -> set[int]:
    """Tablas: sin el schema origen; las del plan con su nombre entrecomillado. Devuelve los ``id`` de sus
    identificadores, para que :func:`_apply_column_names` no los trate como columnas."""
    table_idents: set[int] = set()
    cte_references = {id(table) for table in tree.find_all(exp.Table) if cte_of(table) is not None}
    for table in tree.find_all(exp.Table):
        if _is_local(table, source_schema):
            table.set("db", None)
            table.set("catalog", None)
        ident = table.this
        if not isinstance(ident, exp.Identifier):
            continue
        table_idents.add(id(ident))
        if id(table) in cte_references:  # con comillas sería la tabla del plan que se llama igual
            reserved = ident.name.lower() in _RESERVED_WORDS[ctx.target_engine]
            if reserved:  # como la escribe _apply_column_names al definirla
                ident.set("this", _FOLD.get(ctx.target_engine, str)(ident.name))
            ident.set("quoted", reserved or not _SIMPLE_IDENTIFIER.match(ident.name))
            continue
        target = ctx.object_names.get(ident.name.lower())
        if target is not None:
            ident.set("this", target.upper() if upper else target)
        ident.set("quoted", target is not None)
    return table_idents


def _reserved_names(tree: exp.Expr, target_engine: str) -> set[str]:
    """Nombres de la vista (alias, o identificadores con comillas) que son palabras reservadas del destino, en minúsculas.

    Un nombre sin comillas que no es un alias puede ser una función sin paréntesis (``USER``): se deja como está.
    """
    words = _RESERVED_WORDS[target_engine]
    return {
        ident.name.lower()
        for ident in tree.find_all(exp.Identifier)
        if ident.name.lower() in words
        and (ident.args.get("quoted") or isinstance(ident.parent, (exp.Alias, exp.TableAlias)))
    }


def _apply_column_names(tree: exp.Expr, ctx: ViewTranspileContext, table_idents: set[int], upper: bool) -> None:
    """Columnas del plan (referencia o alias) con su nombre entrecomillado; el resto, sin comillas si se puede."""
    fold = _FOLD.get(ctx.target_engine, str)
    reserved = _reserved_names(tree, ctx.target_engine)
    for ident in tree.find_all(exp.Identifier):
        if id(ident) in table_idents:
            continue
        target = ctx.column_names.get(ident.name.lower())
        is_column = isinstance(ident.parent, (exp.Column, exp.Alias)) and ident.arg_key in ("this", "alias")
        if target is not None and (
            is_column or (isinstance(ident.parent, exp.TableAlias) and ident.arg_key == "columns")
        ):
            ident.set("this", target.upper() if upper else target)
            ident.set("quoted", True)
        else:
            # Alias generados (``SELECT 1 AS 1``, ``_col_0``) solo son válidos entrecomillados en algunos motores.
            quoted = not _SIMPLE_IDENTIFIER.match(ident.name)
            if ident.name.lower() in reserved:  # sin comillas no vale; con ellas, como lo guardaría el destino
                quoted = True
                ident.set("this", fold(ident.name))
            ident.set("quoted", quoted)


_HEADER_COLUMNS_CODE: WarningCode = "VIEW_HEADER_COLUMNS"


def _apply_header_columns(tree: exp.Expr, view: CanonicalView, source_engine: str) -> bool:
    """Los nombres de columna de la vista que su consulta no da, como alias (``CREATE VIEW v (a, b) AS ...``).

    ``view.columns`` trae los del catálogo; desde 10.8.0, en todos los orígenes (Oracle no guarda la cabecera con la
    consulta). Solo se aplican si la consulta tiene exactamente tantas columnas como nombres; en una unión, en la primera
    rama (la que da nombre a la vista). El ``ORDER BY`` que usaba el alias anterior pasa al nuevo; dentro de una
    expresión, donde PostgreSQL y SQL Server no admiten un alias, a lo que el alias nombra.
    """
    select: Any = tree
    while isinstance(select, (exp.SetOperation, exp.Subquery)):
        select = select.this
    if not isinstance(select, exp.Select) or len(select.expressions) != len(view.columns):
        return False
    if any(projection.is_star for projection in select.expressions):
        return False
    fold = str if source_engine in _CASE_SENSITIVE_COLUMNS else str.lower
    renamed: dict[str, tuple[str, Any]] = {}
    for projection, name in zip(list(select.expressions), view.columns, strict=True):
        previous = projection.alias_or_name
        if fold(previous) != fold(name):
            base = projection.this if isinstance(projection, exp.Alias) else projection
            projection.replace(exp.alias_(base.copy(), name, quoted=True))
            if isinstance(projection, exp.Alias) or select is not tree:
                renamed[fold(previous)] = (name, base.copy())
    order = tree.args.get("order") if renamed else None
    for column in list(order.find_all(exp.Column)) if order is not None else ():
        if column.table or fold(column.name) not in renamed:
            continue
        name, base = renamed[fold(column.name)]
        if isinstance(column.parent, exp.Ordered) or select is not tree:
            column.set("this", exp.to_identifier(name, quoted=True))
        elif source_engine in ("postgresql", "sqlserver"):  # en ellos es la columna de la tabla, no el alias
            same = (c for c in base.find_all(exp.Column) if fold(c.name) == fold(column.name))
            column.replace(next(same, column).copy())
        else:
            column.replace(exp.paren(base.copy()) if isinstance(base, (exp.Binary, exp.Unary)) else base.copy())
    return True


def _hierarchy_message(target_engine: str, *, nocycle: bool = False, siblings: bool = False) -> str:
    """Aviso de una jerarquía CONNECT BY convertida en CTE recursiva: límite de recursión, ciclos y orden."""
    label = _ENGINE_LABEL.get(target_engine, target_engine)
    limit = _connect_by.CONNECT_BY_RECURSION_LIMIT.get(target_engine)
    if nocycle:
        path = "un array" if target_engine == "postgresql" else "un texto separado por CHAR(31), comparado en binario,"
        depth = (
            f"NOCYCLE se traduce con {path} de los valores de la columna de PRIOR en el camino: la fila que cerraría un "
            "ciclo no sale y su padre cuenta como hoja, como en Oracle, si esa columna identifica la fila"
        )
        if limit is not None:
            depth += f"; {label} corta la CTE recursiva a los {limit} niveles y una vista no puede ampliarlo"
    elif limit is not None:
        depth = (
            f"{label} corta la CTE recursiva a los {limit} niveles y una vista no puede ampliarlo; una jerarquía más "
            "profunda o un ciclo en los datos dan error al consultar la vista"
        )
    else:
        depth = (
            f"{label} no limita la CTE recursiva: un ciclo en los datos (que Oracle rechaza con ORA-01436) hace que la "
            "consulta no termine"
        )
    if not siblings:
        order = "Sin ORDER BY, el orden en profundidad de Oracle no se conserva"
    elif target_engine == "sqlserver":
        order = (
            f"{label} no admite ORDER BY en una vista: el orden de ORDER SIBLINGS BY no se conserva (las filas son las "
            "mismas; ordenar al consultar la vista)"
        )
    else:
        order = "ORDER SIBLINGS BY se conserva con una ruta de orden por niveles (cb_order)"
    return f"CONNECT BY convertido en CTE recursiva; {depth}. {order}"


def transpile_view(view: CanonicalView, ctx: ViewTranspileContext) -> CanonicalView:
    """Devuelve ``view`` con el SQL en el dialecto destino, o sin reescribir con aviso si no es fiable."""
    return transpile_views([view], ctx)[0]


def _transpile_view(view: CanonicalView, ctx: ViewTranspileContext, tree: Any, schema: MappingSchema) -> CanonicalView:
    """Reescribe ``view``, ya analizada en ``tree``; ``schema`` se comparte entre las vistas del plan (H-14)."""
    source_dialect = SQLGLOT_DIALECT[ctx.source_engine]
    target_dialect = SQLGLOT_DIALECT[ctx.target_engine]

    connect_by: ConnectByOutcome = None
    siblings = False
    if ctx.source_engine == "oracle":
        tree, connect_by, siblings = _oracle_source_rewrites(tree, ctx)

    unsupported = _unsupported_reason(tree, ctx, connect_by)
    if unsupported is not None:
        return _passthrough(view, unsupported)

    external = _external_tables(tree, ctx)

    # A. Artefactos del texto de catálogo
    if ctx.source_engine in ("mysql", "mariadb"):
        tree = _rewrites.mysql_charset_casts(tree)
        tree = _rewrites.mysql_to_days_difference(tree)
        if source_dialect != target_dialect:
            tree = _rewrites.mysql_now(tree)

    elif ctx.source_engine == "sqlserver":
        _fidelity.plain_converts(tree)
    elif ctx.source_engine == "postgresql" and source_dialect != target_dialect:
        tree = _rewrites.postgres_any_array(_rewrites.postgres_like_escape(tree))
    if ctx.source_engine in ("sqlserver", "oracle"):
        _fidelity.mark_recursive(tree, ctx.source_engine)

    tree = _resolve_types(tree, source_dialect, schema)
    try:
        tree = _booleans.same_kinds(
            tree, ctx.source_engine, ctx.target_engine, lambda changed: _annotated(changed, source_dialect, schema)
        )
    except NotTranslatable as err:
        _register_view(tree, view, schema, source_dialect)
        return _passthrough(view, _unsupported_text(str(err)))
    _register_view(tree, view, schema, source_dialect)

    header_columns_applied = False
    if view.columns:
        header_columns_applied = _apply_header_columns(tree, view, ctx.source_engine)

    try:
        tree = _source_rewrites(tree, ctx)
    except NotTranslatable as err:
        return _passthrough(view, _unsupported_text(str(err)))
    _apply_names(tree, ctx)
    tree = _target_rewrites(tree, ctx.target_engine)

    try:
        query = render_target_sql(tree, target_dialect).sql(dialect=target_dialect, unsupported_level=ErrorLevel.RAISE)
    except Exception as err:  # noqa: BLE001 - UnsupportedError u otro fallo de generación
        return _passthrough(view, f"sqlglot no lo traduce: {str(err).splitlines()[0][:120]}")
    if ctx.source_engine != ctx.target_engine:
        try:
            _missing.missing_functions(query, ctx.target_engine, target_dialect)
        except NotTranslatable as err:
            return _passthrough(view, _unsupported_text(str(err)))

    result = deepcopy(view)
    result.query = query
    if header_columns_applied:
        # Los nombres de la cabecera ya van como alias en la consulta: el aviso de pérdida de nombres ya no aplica.
        result.warnings = [w for w in result.warnings if w.code != _HEADER_COLUMNS_CODE]
    result.warnings.extend(_rewritten_warnings(view, ctx, connect_by, siblings, external))
    return result


def _oracle_source_rewrites(tree: Any, ctx: ViewTranspileContext) -> tuple[Any, ConnectByOutcome, bool]:
    """Outer join ``(+)``, ``ROWNUM`` y ``CONNECT BY`` de Oracle: (árbol, resultado de CONNECT BY, ORDER SIBLINGS BY)."""
    try:
        tree = _rewrites.oracle_join_marks(tree)
    except Exception:  # noqa: BLE001 - la salvaguarda de después detecta el (+) que quede
        pass
    tree = _rewrites.oracle_rownum_limit(tree)
    order = tree.args.get("order") if isinstance(tree, exp.Select) else None
    siblings = order is not None and bool(order.args.get("siblings"))
    tree, connect_by = _connect_by.oracle_connect_by(
        tree,
        target_engine=ctx.target_engine,
        column_types=ctx.column_types,
        integer_columns=ctx.integer_columns,
        reserved_names=set(ctx.object_names) | set(ctx.object_names.values()),
    )
    return tree, connect_by, siblings


def _unsupported_reason(tree: Any, ctx: ViewTranspileContext, connect_by: ConnectByOutcome) -> str | None:
    """Motivo del pass-through si la vista tiene construcciones sin traducción fiable; ``None`` si no las tiene."""
    unsupported = _rewrites.unsupported_constructs(tree, ctx.source_engine)
    if not unsupported:
        return None
    if connect_by is not None and connect_by not in _connect_by.CONNECT_BY_CONVERTED:
        unsupported = [f"CONNECT BY ({connect_by})" if item == "CONNECT BY" else item for item in unsupported]
    return _unsupported_text(", ".join(unsupported))


def _unsupported_text(constructs: str) -> str:
    return f"contiene {constructs}, sin traducción automática fiable"


def _resolve_types(tree: Any, source_dialect: str, schema: MappingSchema) -> Any:
    """Columnas y tipos resueltos con el esquema del plan; si falla, se sigue sin tipos."""
    try:
        if not schema.empty:
            tree = qualify(
                tree,
                schema=schema,
                dialect=source_dialect,
                validate_qualify_columns=False,
                quote_identifiers=False,
                identify=False,
            )
    except Exception:  # noqa: BLE001 - p. ej. referencias externas no resolubles
        pass
    return _annotated(tree, source_dialect, schema)


def _annotated(tree: Any, source_dialect: str, schema: MappingSchema) -> Any:
    try:
        return annotate(tree, schema, source_dialect)
    except Exception:  # noqa: BLE001
        return tree


def _source_rewrites(tree: Any, ctx: ViewTranspileContext) -> Any:
    """Deja en ``tree`` lo que da el mismo resultado en el destino.

    Raises:
        NotTranslatable: Si algo no tiene un equivalente comprobado.
    """
    source, target = ctx.source_engine, ctx.target_engine
    if source == "postgresql":
        tree = _rewrites.postgres_redundant_text_casts(tree)
        if target != "postgresql" and _rewrites.leftover_arrays(tree):
            raise NotTranslatable("una comparación con una matriz")
    if target == "mariadb":
        _missing.mariadb_operators(tree, source)
    if SQLGLOT_DIALECT[source] == SQLGLOT_DIALECT[target]:  # MySQL y MariaDB entre sí
        return tree
    if source == "sqlserver":
        _fidelity.tsql_string_plus(tree)
    _fidelity.cte_names(tree, target, ctx.source_schema)
    _zones.time_zones(tree, source, target)
    _patterns.like_patterns(tree, source, target)
    _booleans.booleans(tree, source, target)
    _missing.bitwise(tree, source, target)
    _fixed_chars.fixed_chars(tree, source, target)
    _functions.averages(tree, source, target)
    _functions.rounding(tree, source, target)
    _functions.statistics(tree, source, target)
    _functions.sums(tree, source, target)
    _functions.lengths(tree, source, target)
    _functions.positions(tree, source, target)
    _functions.substrings(tree, source, target)
    _functions.edges(tree, source, target)
    _functions.extremes(tree, source, target)
    _functions.concatenations(tree, source, target)
    _functions.national_texts(tree, source, target)
    _fidelity.recursive_ctes(tree, target)
    if target == "postgresql":
        _fidelity.whole_floors(tree)
    _fidelity.current_dates(tree, target)
    _fidelity.row_limits(tree, source, target)
    _fidelity.aggregates(tree, target)
    _fidelity.conversions(tree, source, target)
    _fidelity.implicit_conversions(tree, source, target)
    tree = date_arithmetic(tree, source, target)
    _fidelity.date_formats(tree, source, target)
    _fidelity.date_functions(tree, source, target)
    if target == "oracle":
        _fidelity.oracle_target_text(tree)
    _zones.naive_results(tree, source, target)
    return tree


def _target_rewrites(tree: Any, target_engine: str) -> Any:
    """Ajustes del destino: tipos (Oracle), agregados de texto (PostgreSQL) e ILIKE (SQL Server)."""
    if target_engine == "oracle":
        for clause in tree.find_all(exp.With):  # no tiene la palabra RECURSIVE
            clause.set("recursive", False)
        tree = _rewrites.oracle_target_types(tree)
        tree = _rewrites.oracle_target_wrappers(tree)
    elif target_engine == "postgresql":
        tree = _rewrites.postgres_target_text_aggregate(tree)
    elif target_engine == "sqlserver":
        tree = _rewrites.tsql_target_ilike(_rewrites.tsql_target_unicode(tree))
    return tree


def _rewritten_warnings(
    view: CanonicalView,
    ctx: ViewTranspileContext,
    connect_by: ConnectByOutcome,
    siblings: bool,
    external: list[str],
) -> list[MigrationWarning]:
    """Avisos de una vista reescrita: reescritura, semántica Oracle, jerarquía y referencias externas."""
    source_label = _ENGINE_LABEL.get(ctx.source_engine, ctx.source_engine)
    target_label = _ENGINE_LABEL.get(ctx.target_engine, ctx.target_engine)
    warnings = [
        _warning(
            view,
            "VIEW_REWRITTEN",
            "VIEW (reescrita)",
            f"SQL de la vista reescrito de {source_label} a {target_label} (sqlglot); revisar que la semántica se "
            "conserva (NULL, collation, redondeos)",
            severity="INFO",
        )
    ]
    if "oracle" in (ctx.source_engine, ctx.target_engine):
        warnings.append(
            _warning(
                view,
                "VIEW_ORACLE_SEMANTICS",
                "VIEW (semántica Oracle)",
                "En Oracle la cadena vacía es NULL y '||' ignora los NULL; en el resto de motores no: los filtros "
                "IS NULL, COALESCE, DISTINCT y las concatenaciones pueden dar otro resultado",
            )
        )
    if connect_by in ("hierarchy", "hierarchy_nocycle"):
        warnings.append(
            _warning(
                view,
                "VIEW_HIERARCHY",
                "VIEW (jerarquía)",
                _hierarchy_message(ctx.target_engine, nocycle=connect_by == "hierarchy_nocycle", siblings=siblings),
            )
        )
    if external:
        warnings.append(
            _warning(
                view,
                "VIEW_EXTERNAL_REFERENCE",
                "VIEW (referencia externa)",
                f"La vista usa objetos fuera del schema migrado ({', '.join(sorted(set(external)))}); verificar que "
                "existen en el destino",
            )
        )
    return warnings


def transpile_views(views: list[CanonicalView], ctx: ViewTranspileContext) -> list[CanonicalView]:
    """Transpila todas las vistas (ver :func:`transpile_view`), en el orden recibido.

    El esquema de tipos de sqlglot se construye una vez para todas: rehacerlo por vista costaba O(vistas × columnas del
    plan) (H-14, sesión 2026-10-03-metadata-centralization). Cada vista se resuelve después de las que lee, para conocer
    el tipo de sus columnas.
    """
    dialect = SQLGLOT_DIALECT[ctx.source_engine]
    schema = _schema_for_sqlglot(ctx, dialect)
    trees: dict[int, Any] = {}
    done: dict[int, CanonicalView] = {}
    for index, view in enumerate(views):
        if not view.query:
            done[index] = deepcopy(view)
            continue
        try:
            trees[index] = _parse(view.query, dialect)
        except Exception as err:  # noqa: BLE001 - cualquier fallo de análisis → pass-through
            done[index] = _passthrough(view, f"sqlglot no pudo analizarlo: {str(err).splitlines()[0][:120]}")
    for index in _dependency_order(views, trees):
        done[index] = _transpile_view(views[index], ctx, trees.pop(index), schema)
    return [done[index] for index in range(len(views))]


def _parse(query: str, dialect: str) -> Any:
    tree: Any = sqlglot.parse_one(query.strip().rstrip(";"), read=dialect)
    if dialect == "postgres" and any(isinstance(cast.this, exp.Literal) for cast in tree.find_all(exp.Cast)):
        # ``to_char(x, 'YYYY-MM'::text)``: sqlglot solo interpreta la máscara si es un literal sin cast.
        tree = sqlglot.parse_one(_rewrites.postgres_redundant_text_casts(tree).sql(dialect=dialect), read=dialect)
    return tree


def _dependency_order(views: list[CanonicalView], trees: dict[int, Any]) -> list[int]:
    """Índices de ``trees``, cada vista después de las que lee; el orden recibido si hubiera un ciclo."""
    by_name = {views[index].original_name.lower(): index for index in trees}
    reads = {
        index: {
            by_name[table.name.lower()]
            for table in tree.find_all(exp.Table)
            if by_name.get(table.name.lower(), index) != index
        }
        for index, tree in trees.items()
    }
    try:
        return list(TopologicalSorter(reads).static_order())
    except CycleError:
        return list(trees)


__all__: list[str] = ["ViewTranspileContext", "transpile_view", "transpile_views"]
