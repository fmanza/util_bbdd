"""Reflexión SQLAlchemy por lotes (vista «reflexión» de ADR-003): una consulta por schema y tipo de objeto.

Movido desde ``comparar/_prefetch.py`` (grupo B1): la reflexión con ``Inspector`` vive en ``metadata/`` y la usan
quienes necesitan tipos u objetos de SQLAlchemy (``comparar``; ``bulk`` y ``dump`` en C5/D2). Quien solo lee metadatos
usa ``CatalogSource`` (modelo neutro).

``Inspector.get_columns``/``get_pk_constraint``/``get_indexes``/``get_foreign_keys``/``get_table_comment`` hacen
una consulta por tabla. Los ``get_multi_*`` de SQLAlchemy 2.0 leen todas las tablas pedidas a la vez: en PostgreSQL y
Oracle con una consulta por schema (≈ 2,1-2,4 s → 0,06-0,09 s por lado con 200 tablas, auditoría de ``comparar``
2026-10-02); en el resto de dialects SQLAlchemy los resuelve tabla a tabla.

MySQL/MariaDB (H-29): SQLAlchemy lee un ``SHOW CREATE TABLE`` por tabla (y en MySQL 8 otra consulta por tabla para
corregir las mayúsculas de las FKs). Aquí ese texto se reconstruye para todo el schema con cinco consultas a
``information_schema`` (``metadata.mariadb._show_create``) y lo interpreta el parser del dialecto con una caché de
reflexión privada: mismos tipos, defaults, ``computed``, índices y FKs que tabla a tabla (comparar con 5000 tablas:
10 010 → 20 consultas).

SQL Server no tiene ``get_multi_*`` nativos: PK, índices, FKs y comentarios se leen con una consulta por schema de
``metadata.sqlserver`` y se construyen con el mismo formato que ``MSDialect`` tabla a tabla (verificado en
``tests/integration/test_comparar_prefetch_engines.py``). Las columnas también (B1): la misma consulta ``sys.*`` que
``MSDialect.get_columns`` para todo el schema y la misma conversión a tipos de SQLAlchemy (``ischema_names`` del
dialecto); con 5000 tablas, ``get_multi_columns`` tabla a tabla eran 224 de los 229 s de catálogo de ``comparar``.

Lo que no se pueda precargar (método inexistente o no soportado, error, tabla ausente del resultado) se queda fuera
del :class:`TableMetadata` y el comparador lo consulta tabla a tabla, como antes: los errores de introspección se
propagan igual que sin precarga.
"""

from __future__ import annotations

import itertools
import logging
import re

from collections import Counter
from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Literal, overload

import sqlalchemy

from sqlalchemy import Table, event, inspect, text, types as sqltypes
from sqlalchemy.engine import Connection, Engine
from sqlalchemy.engine.reflection import ReflectionDefaults
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.util import warn

from util_bbdd._core.exceptions import MetadataError, MetadataIntrospectionError
from util_bbdd._core.names import by_any_case, named
from util_bbdd.metadata.catalog_registry import CatalogDialectNotFoundError, get_catalog_dialect
from util_bbdd.metadata.mariadb._show_create import (
    COLUMNS_SQL as _MY_COLUMNS_SQL,
    FK_COLUMNS_SQL as _MY_FK_COLUMNS_SQL,
    FK_RULES_SQL as _MY_FK_RULES_SQL,
    TABLES_SQL as _MY_TABLES_SQL,
    SchemaRows,
    build_show_create,
    fk_rules_from_ddl,
    statistics_sql,
)
from util_bbdd.metadata.mariadb.common import show_create_table_sql
from util_bbdd.metadata.model import UNKNOWN_EXPRESSION, CheckMeta, IndexMeta, Kind, RoutineMeta, SchemaSnapshot
from util_bbdd.metadata.postgresql.catalog import FK_COPIES_SQL
from util_bbdd.metadata.source import CatalogSource, SqlAlchemyCatalogExecutor
from util_bbdd.metadata.sqlserver._definitions import COMPUTED_OR_NULL, DEFAULT_OR_NULL, UNREAD_COLUMNS_SQL
from util_bbdd.metadata.sqlserver.constraints import fetch_schema_fk_details_sql
from util_bbdd.metadata.sqlserver.tables import (
    fetch_index_columns_for_schema_sql,
    fetch_index_details_for_schema_sql,
    fetch_pk_details_for_schema_sql,
    fetch_table_comments_for_schema_sql,
)

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable, Mapping, Sequence

    from sqlalchemy.engine import Inspector
    from sqlalchemy.engine.interfaces import (
        ReflectedColumn,
        ReflectedForeignKeyConstraint,
        ReflectedIndex,
        ReflectedPrimaryKeyConstraint,
    )

logger: logging.Logger = logging.getLogger(__name__)

type MetadataKind = Literal["columns", "pk", "indexes", "fks", "comments"]
type _MssqlBuilder = Callable[[list[Sequence[Any]], str | None, str, Sequence[str], Any], dict[str, Any]]

_MULTI_METHODS: dict[MetadataKind, str] = {
    "columns": "get_multi_columns",
    "pk": "get_multi_pk_constraint",
    "indexes": "get_multi_indexes",
    "fks": "get_multi_foreign_keys",
    "comments": "get_multi_table_comment",
}


@dataclass
class TableMetadata:
    """Metadatos de las tablas de un lado de la comparación: precargados o, si no, consultados tabla a tabla."""

    inspector: Inspector
    schema: str | None
    prefetched: dict[MetadataKind, dict[str, Any]] = field(default_factory=dict)

    @overload
    def get(self, kind: Literal["columns"], table: str) -> list[ReflectedColumn]: ...
    @overload
    def get(self, kind: Literal["pk"], table: str) -> ReflectedPrimaryKeyConstraint: ...
    @overload
    def get(self, kind: Literal["indexes"], table: str) -> list[ReflectedIndex]: ...
    @overload
    def get(self, kind: Literal["fks"], table: str) -> list[ReflectedForeignKeyConstraint]: ...
    @overload
    def get(self, kind: Literal["comments"], table: str) -> str: ...

    def get(self, kind: MetadataKind, table: str) -> Any:
        """Metadatos ``kind`` de ``table`` (nombre real del motor); el comentario de tabla, como texto."""
        cached: dict[str, Any] = self.prefetched.get(kind, {})
        if table in cached:
            return cached[table]
        return _FALLBACKS[kind](self.inspector, table, self.schema)


def prefetch_table_metadata(
    inspector: Inspector,
    schema: str | None,
    names: Sequence[str],
    *,
    kinds: Iterable[MetadataKind],
) -> TableMetadata:
    """Precarga los metadatos ``kinds`` de las tablas ``names`` (nombres reales del motor) del ``schema``."""
    meta = TableMetadata(inspector, schema)
    if not names:
        return meta
    mysql = _mysql_states(inspector, schema, names) if _dialect_name(inspector) in ("mysql", "mariadb") else None
    for kind in kinds:
        prefetched: dict[str, Any] | None = None
        if mysql is not None:
            prefetched = _mysql_build(kind, inspector, schema, *mysql)
        elif _dialect_name(inspector) == "mssql":
            prefetched = _mssql_prefetch(inspector, kind, schema, names)
        elif _dialect_name(inspector) == "oracle" and kind == "columns":
            prefetched = _oracle_columns(inspector, schema, names)
        if prefetched is None:
            prefetched = _multi(inspector, _MULTI_METHODS[kind], schema, names)
            if kind == "fks" and _dialect_name(inspector) == "postgresql":
                prefetched = _without_fk_copies(inspector, schema, prefetched)
        if kind == "comments":
            prefetched = {table: _comment_text(comment) for table, comment in prefetched.items()}
        meta.prefetched[kind] = prefetched
    return meta


def _get_indexes(inspector: Inspector, table: str, schema: str | None) -> list[Any]:
    """Índices de una tabla; lista vacía si el dialect no los soporta."""
    try:
        return list(inspector.get_indexes(table, schema=schema))
    except NotImplementedError:
        return []


def _comment_text(comment: Any) -> str:
    """Texto de un ``ReflectedTableComment`` (``{"text": ...}``); cadena vacía si no hay comentario."""
    return str(comment.get("text") or "") if comment else ""


def _get_table_comment(inspector: Inspector, table: str, schema: str | None) -> str:
    """Comentario de una tabla; cadena vacía si el dialect no lo soporta."""
    try:
        return _comment_text(inspector.get_table_comment(table, schema=schema))
    except NotImplementedError:
        return ""


def _get_columns(inspector: Inspector, table: str, schema: str | None) -> list[Any]:
    bind = getattr(inspector, "bind", None)
    if _dialect_name(inspector) == "oracle" and isinstance(bind, Engine):
        with bind.connect() as conn, _oracle_invisible_columns(conn):
            return list(inspect(conn).get_columns(table, schema=schema))
    return list(inspector.get_columns(table, schema=schema))


def _get_pk(inspector: Inspector, table: str, schema: str | None) -> Any:
    return inspector.get_pk_constraint(table, schema=schema)


def _get_foreign_keys(inspector: Inspector, table: str, schema: str | None) -> list[Any]:
    found = list(inspector.get_foreign_keys(table, schema=schema))
    if _dialect_name(inspector) == "postgresql":
        return list(_without_fk_copies(inspector, schema, {table: found})[table])
    return found


def _without_fk_copies(inspector: Inspector, schema: str | None, fks: dict[str, Any]) -> dict[str, Any]:
    """``fks`` sin las copias que PostgreSQL guarda, una por partición, de una FK hacia una tabla particionada (10.8.0)."""
    bind = getattr(inspector, "bind", None)
    if not isinstance(bind, Engine | Connection) or not any(len(found) > 1 for found in fks.values()):
        return fks  # una copia siempre acompaña a su original
    owner = schema or inspector.default_schema_name or ""
    try:
        rows = SqlAlchemyCatalogExecutor(bind).fetch_all(FK_COPIES_SQL, {"schema": owner})
    except SQLAlchemyError as exc:
        logger.warning("No se pudo comprobar si hay claves foráneas repetidas (%s).", type(exc).__name__)
        return fks
    copies = {(str(table), str(name)) for table, name in rows}
    return {table: [fk for fk in found if (table, fk["name"]) not in copies] for table, found in fks.items()}


#: Consulta tabla a tabla de cada tipo de metadato (lo que hacía el comparador antes de la precarga).
_FALLBACKS: dict[MetadataKind, Callable[[Inspector, str, str | None], Any]] = {
    "columns": _get_columns,
    "pk": _get_pk,
    "indexes": _get_indexes,
    "fks": _get_foreign_keys,
    "comments": _get_table_comment,
}


def _dialect_name(inspector: Inspector) -> str:
    return str(getattr(getattr(inspector, "dialect", None), "name", ""))


def _multi(inspector: Inspector, method: str, schema: str | None, names: Sequence[str]) -> dict[str, Any]:
    """``Inspector.get_multi_*`` indexado por nombre de tabla; ``{}`` si no está disponible o falla."""
    fn = getattr(inspector, method, None)
    if fn is None:
        return {}
    try:
        raw = fn(schema=schema, filter_names=list(names))
    except (NotImplementedError, SQLAlchemyError) as exc:
        logger.debug("%s no disponible (%s); se consulta tabla a tabla.", method, exc)
        return {}
    if not isinstance(raw, dict):  # Inspector simulado o incompatible
        return {}
    # Claves (schema, tabla): el schema es el pedido (None para el de por defecto); basta el nombre.
    return {key[1]: value for key, value in raw.items() if isinstance(key, tuple) and len(key) == 2}


#: Filtro de ``OracleDialect._column_query``, con el alias o el nombre de ``ALL_TAB_COLS``
_ORACLE_NOT_HIDDEN = re.compile(r"((?:[\w\"]+\.)*)hidden_column = (:\w+)", re.IGNORECASE)
_ORACLE_COLUMN_ORDER = re.compile(r"((?:[\w\"]+\.)*)column_id\s*\Z", re.IGNORECASE)


def _with_invisible(
    _conn: Any, _cursor: Any, statement: str, parameters: Any, _context: Any, _executemany: bool
) -> tuple[str, Any]:
    widened, found = _ORACLE_NOT_HIDDEN.subn(r"(\g<0> OR \1user_generated = 'YES')", statement)
    # Las ocultas no tienen ``column_id``: sin esto, entre ellas llegaban en cualquier orden
    return (_ORACLE_COLUMN_ORDER.sub(r"\g<0>, \1internal_column_id", widened) if found else statement), parameters


@contextmanager
def _oracle_invisible_columns(conn: Any) -> Iterator[None]:
    """La reflexión de columnas sobre ``conn`` incluye las ``INVISIBLE`` de Oracle 12c+, que SQLAlchemy omite (10.8.0).

    Para el motor son columnas ocultas creadas por el usuario; las demás ocultas son internas.
    """
    if conn.dialect.name != "oracle" or (conn.dialect.server_version_info or (0,)) < (12,):
        yield
        return
    event.listen(conn, "before_cursor_execute", _with_invisible, retval=True)
    try:
        yield
    finally:
        event.remove(conn, "before_cursor_execute", _with_invisible)


def _oracle_columns(inspector: Inspector, schema: str | None, names: Sequence[str]) -> dict[str, Any] | None:
    """Columnas de las tablas ``names``, con las ``INVISIBLE``; ``None`` si el ``Inspector`` no tiene ``Engine``."""
    bind = getattr(inspector, "bind", None)
    if not isinstance(bind, Engine):
        return None
    with bind.connect() as conn, _oracle_invisible_columns(conn):
        return _multi(inspect(conn), "get_multi_columns", schema, names)


def _mssql_prefetch(
    inspector: Inspector, kind: MetadataKind, schema: str | None, names: Sequence[str]
) -> dict[str, Any] | None:
    """Metadatos ``kind`` de las tablas ``names`` con consultas por schema; ``None`` si no se pueden leer así."""
    spec = _MSSQL_QUERIES.get(kind)
    bind = getattr(inspector, "bind", None)
    if spec is None or not isinstance(bind, Engine) or (schema is not None and "." in schema):
        # Un schema de varias partes ("bd.owner") no lo resuelve SCHEMA_ID: daría cero filas sin error.
        return None
    owner: str = schema or inspector.default_schema_name or "dbo"
    sql_builders, build = spec
    try:
        existing = {*inspector.get_table_names(schema=schema), *inspector.get_view_names(schema=schema)}
        with bind.connect() as conn:
            results = [conn.execute(text(sql()), {"schema": owner}).all() for sql in sql_builders]
    except (NotImplementedError, SQLAlchemyError) as exc:
        logger.debug("Consulta de %s por schema falló (%s); se consulta tabla a tabla.", kind, exc)
        return None
    resolved = _resolve_requested(names, existing)
    present = [name for name in names if name in resolved.values()]
    return build([_as_requested(rows, resolved) for rows in results], schema, owner, present, inspector.dialect)


def _resolve_requested(names: Sequence[str], existing: Iterable[str]) -> dict[str, str]:
    """``{nombre real: nombre pedido}`` de los nombres pedidos que corresponden a una sola tabla o vista existente.

    Vale el nombre exacto o, si no existe, el único que coincide sin distinguir mayúsculas (SQL Server suele no
    distinguirlas; ``dump`` recibe nombres del usuario). Con varias candidatas (collation sensible a mayúsculas:
    ``Users`` y ``users``) o varios nombres pedidos que coinciden así, no se adivina. Los que no se resuelven no se
    precargan: se consultan tabla a tabla y fallan como allí (F3: antes una tabla inexistente recibía PK y FK vacías;
    F4: antes ``users`` recibía también las columnas de ``Users``).
    """
    actual_names = set(existing)
    by_fold: dict[str, list[str]] = {}
    for actual in actual_names:
        by_fold.setdefault(actual.casefold(), []).append(actual)
    requested_folds = Counter(name.casefold() for name in names)
    resolved: dict[str, str] = {}
    for name in names:
        if name in actual_names:
            resolved[name] = name
            continue
        candidates = by_fold.get(name.casefold(), [])
        if len(candidates) == 1 and requested_folds[name.casefold()] == 1 and candidates[0] not in resolved:
            resolved[candidates[0]] = name
    return resolved


def _as_requested(rows: Sequence[Sequence[Any]], resolved: Mapping[str, str]) -> list[Sequence[Any]]:
    """Filas con la tabla (primera columna) renombrada al nombre pedido (``resolved``: real → pedido); el resto, igual."""
    return [(resolved[str(row[0])], *row[1:]) if str(row[0]) in resolved else row for row in rows]


def _mssql_build_fks(
    results: list[Sequence[Any]], schema: str | None, owner: str, names: Sequence[str], _dialect: Any
) -> dict[str, Any]:
    """FKs con el formato de ``MSDialect.get_foreign_keys``."""
    result: dict[str, list[dict[str, Any]]] = {name: [] for name in names}
    by_name: dict[tuple[str, str], dict[str, Any]] = {}
    for table, fk_name, column, ref_schema, ref_table, ref_column, on_delete, on_update in results[0]:
        if table not in result:
            continue
        fk = by_name.get((table, fk_name))
        if fk is None:
            fk = {
                "name": fk_name,
                "constrained_columns": [],
                # Como MSDialect.get_foreign_keys: None si se pidió el schema por defecto y la FK no sale de él
                "referred_schema": ref_schema if schema is not None or ref_schema != owner else None,
                "referred_table": ref_table,
                "referred_columns": [],
                "options": _mssql_fk_options(on_delete, on_update),
            }
            by_name[(table, fk_name)] = fk
            result[table].append(fk)
        fk["constrained_columns"].append(column)
        fk["referred_columns"].append(ref_column)
    return result


def _mssql_build_pks(
    results: list[Sequence[Any]], _schema: str | None, _owner: str, names: Sequence[str], _dialect: Any
) -> dict[str, Any]:
    """PK con el formato de ``MSDialect.get_pk_constraint`` (sin PK: el valor por defecto de SQLAlchemy)."""
    result: dict[str, Any] = {name: ReflectionDefaults.pk_constraint() for name in names}
    with_pk: set[str] = set()
    for table, pk_name, column, is_clustered in results[0]:
        if table not in result:
            continue
        if table not in with_pk:
            with_pk.add(table)
            result[table] = {
                "constrained_columns": [],
                "name": pk_name,
                "dialect_options": {"mssql_clustered": is_clustered},
            }
        result[table]["constrained_columns"].append(column)
    return result


def _mssql_index_options(index_type: int, filter_definition: str | None) -> dict[str, Any]:
    """``dialect_options`` de un índice según ``sys.indexes.type`` (1/2: rowstore, 5/6: columnstore) y su filtro."""
    options: dict[str, Any] = {}
    if index_type in {1, 2}:
        options["mssql_clustered"] = index_type == 1
    if index_type in {5, 6}:
        options["mssql_clustered"] = index_type == 5
        options["mssql_columnstore"] = True
    if filter_definition is not None:
        options["mssql_where"] = filter_definition
    return options


def _mssql_add_index_column(index: dict[str, Any], column: str, is_included: Any) -> None:
    """Añade ``column`` a ``column_names`` o ``include_columns`` de ``index`` (en columnstore no hay incluidas)."""
    is_columnstore = index["dialect_options"].get("mssql_columnstore")
    if is_columnstore and index["dialect_options"].get("mssql_clustered"):
        return  # un columnstore clustered incluye todas las columnas, pero no se listan en su definición
    if is_included and not is_columnstore:
        index["include_columns"].append(column)
    else:
        index["column_names"].append(column)


def _sqlalchemy_before(major: int, minor: int) -> bool:
    """``True`` si la versión instalada de SQLAlchemy es anterior a ``major.minor``."""
    parts: list[int] = []
    for part in sqlalchemy.__version__.split(".")[:2]:
        digits = "".join(itertools.takewhile(str.isdigit, part))
        parts.append(int(digits or 0))
    return tuple(parts) < (major, minor)


#: La lectura por lotes de SQL Server reproduce ``MSDialect`` de la versión instalada de SQLAlchemy (hotfix 2026-10-19:
#: con 2.1.5, ``test_prefetch_matches_per_table_reflection[mssql]`` fallaba). Diferencias de 2.1 frente a 2.0:
#: ``get_indexes`` ya no devuelve ``include_columns`` (obsoleto; queda ``dialect_options["mssql_include"]``), ``TEXT`` y
#: ``NTEXT`` no llevan longitud (``max_length`` es el puntero LOB) y ``Float`` deja de heredar de ``Numeric``.
_SQLALCHEMY_2_0: bool = _sqlalchemy_before(2, 1)
_MSSQL_INDEX_HAS_INCLUDE_COLUMNS: bool = _SQLALCHEMY_2_0
_MSSQL_TEXT_HAS_LENGTH: bool = _SQLALCHEMY_2_0
#: Base de los tipos numéricos con precisión (``NumericCommon`` en 2.1, que incluye ``Float``; ``Numeric`` en 2.0).
_NUMERIC_BASE: Any = getattr(sqltypes, "NumericCommon", sqltypes.Numeric)


def _mssql_build_indexes(
    results: list[Sequence[Any]], _schema: str | None, _owner: str, names: Sequence[str], _dialect: Any
) -> dict[str, Any]:
    """Índices con el formato de ``MSDialect.get_indexes`` (mismas reglas de columnas incluidas y columnstore)."""
    index_rows, column_rows = results
    result: dict[str, list[dict[str, Any]]] = {name: [] for name in names}
    by_id: dict[tuple[str, int], dict[str, Any]] = {}
    for table, index_id, index_name, is_unique, index_type, filter_definition in index_rows:
        if table not in result:
            continue
        index: dict[str, Any] = {
            "name": index_name,
            "unique": is_unique == 1,
            "column_names": [],
            "include_columns": [],
            "dialect_options": _mssql_index_options(index_type, filter_definition),
        }
        by_id[(table, index_id)] = index
        result[table].append(index)
    for table, index_id, column, is_included in column_rows:
        found = by_id.get((table, index_id))
        if found is not None:
            _mssql_add_index_column(found, column, is_included)
    for indexes in result.values():
        for index in indexes:
            included = index["include_columns"] if _MSSQL_INDEX_HAS_INCLUDE_COLUMNS else index.pop("include_columns")
            index["dialect_options"]["mssql_include"] = included
    return result


def _mssql_build_comments(
    results: list[Sequence[Any]], _schema: str | None, _owner: str, names: Sequence[str], _dialect: Any
) -> dict[str, Any]:
    """Comentarios de tabla con el formato de ``MSDialect.get_table_comment``."""
    result: dict[str, Any] = {name: ReflectionDefaults.table_comment() for name in names}
    for table, comment in results[0]:
        if table in result and comment:
            result[table] = {"text": comment}
    return result


#: Columnas de todas las tablas y vistas de un schema: la consulta de ``MSDialect.get_columns`` con el nombre de la tabla.
_MSSQL_COLUMNS_SQL = (
    f"SELECT o.name, c.name, t.name, bt.name, c.is_nullable, c.max_length, c.precision, c.scale, {DEFAULT_OR_NULL}, "
    f"c.collation_name, {COMPUTED_OR_NULL}, cc.is_persisted, ic.is_identity, CAST(ic.seed_value AS NUMERIC(38, 0)), "
    "CAST(ic.increment_value AS NUMERIC(38, 0)), CAST(ep.value AS NVARCHAR(MAX)) "  # sql_variant: pymssql da bytes
    "FROM sys.columns c "
    "JOIN sys.objects o ON o.object_id = c.object_id AND o.type IN ('U', 'V') "
    "JOIN sys.types t ON t.user_type_id = c.user_type_id "
    "LEFT JOIN sys.types bt ON bt.system_type_id = t.system_type_id AND bt.user_type_id = bt.system_type_id "
    "LEFT JOIN sys.default_constraints dc ON dc.object_id = c.default_object_id AND dc.parent_column_id = c.column_id "
    "LEFT JOIN sys.computed_columns cc ON cc.object_id = c.object_id AND cc.column_id = c.column_id "
    "LEFT JOIN sys.identity_columns ic ON ic.object_id = c.object_id AND ic.column_id = c.column_id "
    "LEFT JOIN sys.extended_properties ep ON ep.class = 1 AND ep.name = 'MS_Description' "
    "AND ep.major_id = c.object_id AND ep.minor_id = c.column_id "
    "WHERE o.schema_id = SCHEMA_ID(:schema) ORDER BY o.name, c.column_id"
)


def _mssql_columns_sql() -> str:
    return _MSSQL_COLUMNS_SQL


def _mssql_length_kwargs(coltype: Any, maxlen: Any, collation: Any) -> dict[str, Any]:
    """``length`` (y ``collation`` en los de texto) de los tipos binarios y de texto; ``max_length`` -1 es ``MAX``.

    En los tipos ``N*`` ``max_length`` va en bytes: la longitud en caracteres es la mitad.
    """
    from sqlalchemy.dialects.mssql import base as mssql

    if coltype in (mssql.MSBinary, mssql.MSVarBinary, sqltypes.LargeBinary):
        return {"length": maxlen if maxlen != -1 else None}
    text_types = () if _MSSQL_TEXT_HAS_LENGTH else (mssql.MSText, mssql.MSNText)
    if coltype in text_types:
        kwargs: dict[str, Any] = {}  # SQLAlchemy 2.1: TEXT/NTEXT sin longitud, solo collation
    elif coltype in (mssql.MSString, mssql.MSChar, mssql.MSText):
        kwargs = {"length": maxlen if maxlen != -1 else None}
    elif coltype in (mssql.MSNVarchar, mssql.MSNChar, mssql.MSNText):
        kwargs = {"length": maxlen // 2 if maxlen != -1 else None}
    else:
        return {}
    if collation:
        kwargs["collation"] = collation
    return kwargs


def _mssql_column_type(dialect: Any, type_name: str, base_type: str | None, maxlen: Any, prec: Any, scale: Any,
                       collation: Any) -> Any:  # fmt: skip
    """Tipo de SQLAlchemy de una columna con las reglas de ``MSDialect.get_columns`` de la versión instalada."""

    coltype = dialect.ischema_names.get(type_name)
    if coltype is None and base_type is not None and base_type != type_name:
        coltype = dialect.ischema_names.get(base_type)
    if coltype is None:  # ``geography``, ``hierarchyid``…: lo mismo que da ``MSDialect.get_columns``, con su aviso
        warn(f"Did not recognize type '{type_name}'")
        return sqltypes.NULLTYPE
    kwargs: dict[str, Any] = _mssql_length_kwargs(coltype, maxlen, collation)
    if issubclass(coltype, _NUMERIC_BASE):
        kwargs["precision"] = prec
        if not issubclass(coltype, sqltypes.Float):
            kwargs["scale"] = scale
    return coltype(**kwargs)


def _mssql_identity(coltype: Any, seed: Any, increment: Any) -> dict[str, Any]:
    """``identity`` de una columna IDENTITY: vacío sin semilla o incremento; enteros si el tipo es entero."""
    if seed is None or increment is None:
        return {}
    if isinstance(coltype, sqltypes.Integer):
        return {"start": int(seed), "increment": int(increment)}
    return {"start": seed, "increment": increment}


def _mssql_build_columns(
    results: list[Sequence[Any]], _schema: str | None, _owner: str, names: Sequence[str], dialect: Any
) -> dict[str, Any]:
    """Columnas con el formato de ``MSDialect.get_columns``.

    Una columna de tipo desconocido no saca a su tabla de la precarga: tabla a tabla no se distingue el DEFAULT que no se
    puede leer del que no existe (:mod:`util_bbdd.metadata.sqlserver._definitions`).
    """
    result: dict[str, list[dict[str, Any]]] = {name: [] for name in names}
    for row in results[0]:
        (table, name, type_name, base_type, is_nullable, maxlen, prec, scale, default, collation, definition,
         is_persisted, is_identity, seed, increment, comment) = row  # fmt: skip
        if table not in result:
            continue
        coltype = _mssql_column_type(dialect, type_name, base_type, maxlen, prec, scale, collation)
        column: dict[str, Any] = {
            "name": name,
            "type": coltype,
            "nullable": is_nullable == 1,
            "default": default,
            "autoincrement": is_identity is not None,
            "comment": comment,
        }
        if definition is not None and is_persisted is not None:
            column["computed"] = {"sqltext": definition, "persisted": is_persisted}
        if is_identity is not None:
            column["identity"] = _mssql_identity(coltype, seed, increment)
        result[table].append(column)
    # Sin filas (tabla inexistente): fuera de la precarga, se consulta tabla a tabla
    return {table: columns for table, columns in result.items() if columns}


#: Consultas por schema de ``metadata.sqlserver`` y constructor del formato de ``MSDialect`` para cada metadato.
_MSSQL_QUERIES: dict[MetadataKind, tuple[tuple[Callable[[], str], ...], _MssqlBuilder]] = {
    "columns": ((_mssql_columns_sql,), _mssql_build_columns),
    "pk": ((fetch_pk_details_for_schema_sql,), _mssql_build_pks),
    "indexes": ((fetch_index_details_for_schema_sql, fetch_index_columns_for_schema_sql), _mssql_build_indexes),
    "fks": ((fetch_schema_fk_details_sql,), _mssql_build_fks),
    "comments": ((fetch_table_comments_for_schema_sql,), _mssql_build_comments),
}


def _mssql_fk_options(on_delete: str | None, on_update: str | None) -> dict[str, str]:
    """``options`` como las da SQLAlchemy: solo las acciones distintas de ``NO ACTION`` (``SET_NULL`` → ``SET NULL``)."""
    options: dict[str, str] = {}
    for key, action in (("onupdate", on_update), ("ondelete", on_delete)):
        rule = (action or "NO_ACTION").replace("_", " ")
        if rule != "NO ACTION":
            options[key] = rule
    return options


# ─── MySQL/MariaDB: SHOW CREATE TABLE reconstruido por schema (H-29) ──────────


def _mysql_states(
    inspector: Inspector, schema: str | None, names: Sequence[str]
) -> tuple[dict[str, Any], dict[Any, Any]] | None:
    """``({tabla: ReflectedState}, caché privada de reflexión)`` con cinco consultas por schema; ``None`` si falla.

    El texto de ``SHOW CREATE TABLE`` se reconstruye desde ``information_schema`` (``metadata.mariadb._show_create``)
    y lo interpreta el parser del dialecto; la caché privada (no la del ``Inspector`` del llamador) lleva el estado de
    cada tabla con la clave de ``_setup_parser``, de modo que ``get_columns``/``get_pk_constraint``/``get_indexes``/
    ``get_table_comment`` del dialecto devuelven lo mismo que tabla a tabla sin consultar nada.
    """
    bind = getattr(inspector, "bind", None)
    dialect: Any = inspector.dialect
    if not isinstance(bind, Engine) or schema is not None and "." in schema:
        return None
    server = "mariadb" if getattr(dialect, "is_mariadb", False) else "mysql"
    if server == "mysql" and (getattr(dialect, "server_version_info", None) or (0,)) < (8, 0, 13):
        return None  # sin STATISTICS.EXPRESSION ni el formato de defaults medido
    owner: str = schema or inspector.default_schema_name or ""
    try:
        with bind.connect() as conn:
            results = [
                conn.execute(text(sql), {"schema": owner}).all()
                for sql in (
                    _MY_TABLES_SQL,
                    _MY_COLUMNS_SQL,
                    statistics_sql(server),
                    _MY_FK_COLUMNS_SQL,
                    _MY_FK_RULES_SQL,
                )
            ]
            rows = SchemaRows.from_results(*results)
            _read_hidden_rules(conn, owner, names, rows)
    except SQLAlchemyError as exc:
        logger.debug("Lectura por schema de MySQL/MariaDB fallida (%s); se refleja tabla a tabla.", exc)
        return None
    quote = dialect.identifier_preparer.quote_identifier
    parser = dialect._tabledef_parser  # noqa: SLF001 - el mismo parser que usa la reflexión tabla a tabla
    charset = getattr(dialect, "_connection_charset", None)
    states: dict[str, Any] = {}
    cache: dict[Any, Any] = {}
    for name in names:
        if name not in rows.tables:
            continue  # vista, tabla creada después o distinta capitalización: tabla a tabla
        state = parser.parse(build_show_create(server, owner, name, rows, quote), charset)
        states[name] = state
        # Clave de sqlalchemy.engine.reflection.cache: el decorador pasa ``schema`` como argumento con nombre
        cache[("_setup_parser", (name,), (("schema", schema),))] = state
    return states, cache


def _read_hidden_rules(conn: Any, schema: str, names: Sequence[str], rows: SchemaRows) -> None:
    """Completa ``rows.rules`` con ``SHOW CREATE TABLE``: MariaDB no las enseña a quien solo tiene ``SELECT`` (10.8.0)."""
    for table in names:
        if all((table, name) in rows.rules for name in rows.fks.get(table, ())):
            continue
        try:
            ddl = SqlAlchemyCatalogExecutor(conn).fetch_all(show_create_table_sql(schema, table), {})[0][1]
        except SQLAlchemyError as exc:
            logger.warning("No se pudieron leer las acciones de las FK de %s (%s).", table, type(exc).__name__)
            continue
        for name, rule in fk_rules_from_ddl(ddl).items():
            rows.rules.setdefault((table, name), rule)


def _mysql_build(
    kind: MetadataKind, inspector: Inspector, schema: str | None, states: dict[str, Any], cache: dict[Any, Any]
) -> dict[str, Any]:
    """Metadato ``kind`` de cada tabla con los métodos del dialecto sobre la caché privada (sin consultas)."""
    dialect: Any = inspector.dialect
    if kind == "fks":
        return {table: _mysql_foreign_keys(dialect, state, schema) for table, state in states.items()}
    method = {
        "columns": dialect.get_columns,
        "pk": dialect.get_pk_constraint,
        "indexes": dialect.get_indexes,
        "comments": dialect.get_table_comment,
    }[kind]
    return {table: method(None, table, schema, info_cache=cache) for table in states}


def _mysql_foreign_keys(dialect: Any, state: Any, schema: str | None) -> list[Any]:
    """``MySQLDialect.get_foreign_keys`` sin la consulta de corrección de mayúsculas de MySQL 8 (bugs 88718/96365).

    Esa consulta lleva tabla, schema y columnas referenciadas a como los guarda ``information_schema``, que es de donde
    ya salen aquí.
    """
    fkeys: list[Any] = []
    for spec in state.fk_constraints:
        ref_schema = len(spec["table"]) > 1 and spec["table"][-2] or schema
        if not ref_schema and schema == dialect.default_schema_name:
            ref_schema = schema
        options = {
            opt: spec[opt] for opt in ("onupdate", "ondelete") if spec.get(opt, False) not in ("NO ACTION", None)
        }
        fkeys.append(
            {
                "name": spec["name"],
                "constrained_columns": spec["local"],
                "referred_schema": ref_schema,
                "referred_table": spec["table"][-1],
                "referred_columns": spec["foreign"],
                "options": options,
            }
        )
    return fkeys


# ─── vistas y routines de un Inspector, por lotes (comparar, grupo C4) ────────


def catalog_source(inspector: Inspector) -> CatalogSource | None:
    """``CatalogSource`` sobre la conexión del ``Inspector`` (caché propia: datos frescos); ``None`` sin dialecto."""
    try:
        dialect = get_catalog_dialect(_dialect_name(inspector))
    except CatalogDialectNotFoundError:
        return None
    bind = inspector.bind
    engine = bind if isinstance(bind, Engine) else bind.engine
    return CatalogSource(
        dialect, SqlAlchemyCatalogExecutor(bind), source_id=engine.url.render_as_string(hide_password=True)
    )


def _sqlite_details(inspector: Inspector, kind: Kind, names: Iterable[str]) -> tuple[Any, ...]:
    """CHECK (los interpreta SQLAlchemy) e índices de SQLite con su sentencia original, que los PRAGMA no dan."""
    if kind is Kind.CHECKS:
        return tuple(
            CheckMeta(table, str(check.get("name") or ""), str(check["sqltext"]))
            for table in names
            for check in inspector.get_check_constraints(table)
        )
    sql = "SELECT name, tbl_name, sql FROM sqlite_master WHERE type = 'index' AND sql IS NOT NULL"
    return tuple(
        IndexMeta(str(row[1]), str(row[0]), (), "UNIQUE" in str(row[2]).split("(")[0].upper(), definition=str(row[2]))
        for row in SqlAlchemyCatalogExecutor(inspector.bind).fetch_all(sql, {})
    )


def schema_details(
    inspector: Inspector, schema: str | None, names: Sequence[str], *, kinds: Iterable[Kind]
) -> SchemaSnapshot | None:
    """Lo que el ``Inspector`` no da (o da a medias) de las tablas ``names``: columnas, índices y ``CHECK`` del catálogo.

    Tipo nativo, ``ON UPDATE`` y atributos de las columnas; expresiones, predicado, ``INCLUDE``, orden, prefijos y
    método de los índices. Una consulta por schema y tipo de objeto de ``kinds`` (``COLUMNS``, ``INDEXES``, ``CHECKS``).

    Returns:
        ``None`` si el motor no tiene ``CatalogDialect`` (o el ``Inspector`` es simulado). Un tipo de objeto que no se
        pueda leer (permisos, versión del motor) queda fuera de ``loaded``, con un aviso en el log.
    """
    source = catalog_source(inspector)
    if source is None:
        return None
    sqlite = _dialect_name(inspector) == "sqlite"
    data: dict[Kind, tuple[Any, ...]] = {}
    owner = schema or ""
    for kind in kinds:
        try:
            if sqlite and kind in (Kind.CHECKS, Kind.INDEXES):
                data[kind] = _sqlite_details(inspector, kind, names)
            else:
                snapshot = source.snapshot(schema, kinds={kind}, tables=names)
                owner, data[kind] = snapshot.schema, snapshot.data[kind]
        except (SQLAlchemyError, MetadataError) as exc:
            logger.warning("No se pudieron leer los detalles de %s (%s).", kind.name, type(exc).__name__)
    return SchemaSnapshot(source.dialect.name, owner, data)


def _view_definition(inspector: Inspector, view: str, schema: str | None) -> str:
    """Definición de una vista con el ``Inspector``; ``""`` si el dialect no la da o falla (sin permisos…)."""
    try:
        return str(inspector.get_view_definition(view, schema=schema) or "")
    except NotImplementedError:
        return ""
    except SQLAlchemyError as exc:
        logger.warning("No se pudo obtener definición de vista '%s': %s", view, exc)
        return ""


def view_names(inspector: Inspector, schema: str | None) -> list[str]:
    """Vistas del schema según el ``Inspector`` (6.0.0: ``comparar/`` no llama al catálogo, ADR-003).

    ``comparar`` sigue reflejando con el ``Inspector`` y no con ``SchemaSnapshot``: compara los tipos genéricos de
    SQLAlchemy (``VARCHAR(50)``), que es lo que permite comparar motores distintos; el snapshot da el tipo nativo de cada
    motor (``character varying(50)``). Ver las excepciones registradas de ADR-003.
    """
    return list(inspector.get_view_names(schema=schema))


def view_definitions(
    inspector: Inspector, schema: str | None, names: Sequence[str], source: CatalogSource | None = None
) -> dict[str, str]:
    """``{nombre: definición}`` de las vistas ``names`` con una consulta por schema (``Kind.VIEWS``).

    La definición es la que guarda el motor (:class:`~util_bbdd.metadata.model.ViewMeta`): ``SELECT`` en PostgreSQL,
    Oracle y MySQL/MariaDB; ``CREATE VIEW`` completo en SQL Server y SQLite. Sin ``CatalogDialect`` para el motor, o si
    la lectura por lotes falla, se consulta vista a vista con el ``Inspector``. ``""`` si no está disponible.
    """
    if not names:
        return {}
    source = source if source is not None else catalog_source(inspector)
    if source is not None:
        try:
            views = source.snapshot(schema, kinds={Kind.VIEWS}).views()
        except SQLAlchemyError as exc:
            logger.warning("Lectura por lotes de las vistas fallida (%s); se leen una a una.", exc)
        else:
            by_name = by_any_case(views, lambda view: view.name)
            found = {name: named(by_name, name) for name in names}
            return {name: (view.definition or "") if view else "" for name, view in found.items()}
    return {name: _view_definition(inspector, name, schema) for name in names}


def schema_routines(
    inspector: Inspector, schema: str | None, source: CatalogSource | None = None
) -> tuple[RoutineMeta, ...] | None:
    """Functions y procedures del schema con su definición (``Kind.ROUTINES``); ``None`` si el motor no tiene catálogo.

    En Oracle solo las sueltas: los packages y sus miembros (``PKG.MIEMBRO``) no tienen definición propia.

    Raises:
        MetadataIntrospectionError: Si el catálogo no se puede leer (conexión, permisos): una lista vacía o parcial
            daría falsos "added"/"removed".
    """
    source = source if source is not None else catalog_source(inspector)
    if source is None:
        return None
    try:
        routines = source.snapshot(schema, kinds={Kind.ROUTINES}).routines()
    except SQLAlchemyError as exc:
        raise MetadataIntrospectionError(
            f"No se pudieron listar las routines ({source.dialect.name})",
            operation="get_routines",
            details=f"schema={schema}: {exc}",
        ) from exc
    package_members = source.dialect.name == "oracle"
    return tuple(
        r for r in routines if r.routine_type in ("FUNCTION", "PROCEDURE") and not (package_members and "." in r.name)
    )


# ─── Table de SQLAlchemy reflejada (bulk, grupo C5) ───────────────────────────


def _no_foreign_keys(*_args: Any, **_kwargs: Any) -> dict[Any, list[Any]]:
    """Sustituto de ``Inspector.get_multi_foreign_keys`` que no lee nada."""
    return {}


def _mssql_unread_columns(conn: Any, table: Table) -> dict[str, Any]:
    """``{columna: None si tiene DEFAULT, is_persisted si es calculada}`` de las que SQL Server no deja leer."""
    rows = conn.execute(text(UNREAD_COLUMNS_SQL), {"schema": table.schema, "table": table.name}).all()
    return {str(name): persisted for name, persisted in rows}


def reflect_table(engine: Engine, table: Table, *, foreign_keys: bool = True) -> None:
    """Rellena ``table`` (``Table`` sin columnas) desde la BD, como ``Table(..., autoload_with=engine, resolve_fks=False)``.

    Con ``foreign_keys=False`` no lee las FK (Q9, performance-audit de dump 2026-09-26: en SQL Server son la mitad de la
    reflexión, ≈ 17 de 32 ms por tabla, y ``BulkCrud`` no las usa). ``Inspector.reflect_table`` pide las FK a
    ``get_multi_foreign_keys`` de la misma instancia; si una versión de SQLAlchemy dejara de hacerlo, se volverían a
    reflejar (más lento, mismo resultado para ``bulk``).

    En SQL Server, un DEFAULT o una columna calculada cuyo texto no se puede leer (sin ``VIEW DEFINITION``, o un DEFAULT
    enlazado con ``sp_bindefault``) se refleja como ``UNKNOWN_EXPRESSION`` (10.5.0): SQLAlchemy los da por inexistentes.
    """
    with engine.connect() as conn:
        insp = inspect(conn)
        if not foreign_keys:
            insp.get_multi_foreign_keys = _no_foreign_keys  # type: ignore[method-assign]
        unread = _mssql_unread_columns(conn, table) if conn.dialect.name == "mssql" else {}
        if unread:

            def mark(_inspector: Any, _table: Any, column: Any) -> None:
                if column["name"] not in unread:
                    return
                persisted = unread[column["name"]]
                if persisted is None:
                    column["default"] = UNKNOWN_EXPRESSION
                else:
                    column["computed"] = {"sqltext": UNKNOWN_EXPRESSION, "persisted": bool(persisted)}

            event.listen(table, "column_reflect", mark)
        with _oracle_invisible_columns(conn):
            insp.reflect_table(table, None, resolve_fks=False)


def table_names(inspector: Inspector, schema: str | None) -> list[str]:
    """Tablas del schema con los nombres de SQLAlchemy (los que espera la reflexión de ``Table``/``get_multi_*``)."""
    return list(inspector.get_table_names(schema=schema))


def unreadable_tables(inspector: Inspector, schema: str | None, names: Iterable[str]) -> list[str]:
    """Los ``names`` que no están en ``schema`` o no se pueden leer.

    Los que no salen en la lista de tablas pueden ser vistas o venir con otra caja: valen si se leen sus columnas.
    """
    known = set(table_names(inspector, schema))
    missing: list[str] = []
    for name in names:
        if name in known:
            continue
        try:
            found = bool(inspector.get_columns(name, schema=schema))
        except SQLAlchemyError:
            found = False
        if not found:
            missing.append(name)
    return missing


def inspector_for(bind: Engine) -> Inspector:
    """``Inspector`` de SQLAlchemy sobre ``bind`` para la reflexión por lotes de este módulo (``dump``, ``comparar``)."""
    return inspect(bind)
