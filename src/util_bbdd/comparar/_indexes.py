"""Índices con todo lo que los define: expresiones, predicado, ``INCLUDE``, orden, prefijos y método (9.8.0).

El ``Inspector`` da ``None`` en lugar de las expresiones y no da el orden ni el método en todos los motores: un script
escrito solo con los nombres de columna crearía un índice distinto. Aquí se completa con el catálogo.
"""

from __future__ import annotations

import re

from dataclasses import dataclass, replace
from typing import TYPE_CHECKING, Any

from util_bbdd._core.names import by_any_case, named

from ._column_list import join_columns
from ._columns import is_unread, unqualify
from ._ddl import MYSQL_ENGINES, DdlNormalizer

if TYPE_CHECKING:
    from collections.abc import Callable, Collection, Mapping

    from ..metadata.model import IndexMeta

#: Métodos que no hay que nombrar al crear el índice, y los que sí con la palabra que va delante de ``INDEX``.
_PLAIN_METHODS: frozenset[str] = frozenset(
    {"", "BTREE", "HASH", "NONCLUSTERED", "NORMAL", "FUNCTION-BASED NORMAL"},
)
_METHOD_KEYWORD: dict[str, str] = {
    "FULLTEXT": "FULLTEXT ",
    "SPATIAL": "SPATIAL ",
    "BITMAP": "BITMAP ",
    "FUNCTION-BASED BITMAP": "BITMAP ",
    "CLUSTERED": "CLUSTERED ",
}


@dataclass(frozen=True)
class IndexInfo:
    """Un índice listo para comparar y para escribir.

    Attributes:
        columns: Nombres de columna separados por comas (``_column_list``); vacío en la parte que sea una expresión.
        descending: Las de ``columns`` en orden descendente.
        definition: ``CREATE INDEX`` completo de un índice propio del motor; vacío si no se puede escribir.
        engine_specific: Tiene expresiones, predicado, ``INCLUDE``, prefijos o método propio.
        features: Qué tiene de lo anterior, para comparar entre motores distintos.
        constraint: Lo mantiene una restricción ``UNIQUE``.
        predicate: Condición con la que termina ``definition`` (``WHERE``); vacía en PostgreSQL y SQLite, que dan la
            sentencia entera.
        engine: Motor de ``definition``.
    """

    name: str
    unique: bool
    columns: str = ""
    descending: str = ""
    definition: str = ""
    engine_specific: bool = False
    features: frozenset[str] = frozenset()
    constraint: bool = False
    predicate: str = ""
    engine: str = ""

    def same_engine_key(self, *, with_predicate: bool = True) -> tuple[Any, ...]:
        """Lo que tiene que coincidir en el mismo motor (la definición, sin el nombre del índice)."""
        body = self.definition.partition(" ON ")[2] if self.definition else ""
        if not with_predicate:
            body = body.removesuffix(f" WHERE {self.predicate}")
        return (
            self.columns.lower(),
            self.unique,
            self.descending.lower(),
            self.engine_specific,
            DdlNormalizer.normalize_for_comparison(body, same_engine=True, engine=self.engine),
            self.definition.partition(" INDEX ")[0],
            sorted(self.features),
        )

    def other_engine_key(self) -> tuple[Any, ...]:
        """Lo comparable entre motores distintos: columnas, unicidad, orden y si tiene o no elementos propios."""
        return self.columns.lower(), self.unique, self.descending.lower(), sorted(self.features)


def predicate_unread(source: IndexInfo, target: IndexInfo) -> bool:
    """Si los dos índices tienen condición y el catálogo no deja leer alguna."""
    return bool(source.predicate and target.predicate) and (is_unread(source.predicate) or is_unread(target.predicate))


def index_info(
    index: Mapping[str, Any],
    meta: IndexMeta | None,
    *,
    table: str,
    columns: Collection[str],
    engine: str,
    schema: str | None,
    quote: Callable[[str], str],
) -> IndexInfo:
    """Une lo que dan el ``Inspector`` (``index``) y el catálogo (``meta``) de un índice de ``table``."""
    name = str(index.get("name") or "")
    unique = bool(index.get("unique", False))
    constraint = bool(index.get("duplicates_constraint"))
    raw: list[str | None] = list(index.get("column_names") or [])
    if meta is None or (not meta.columns and not meta.definition):
        features = frozenset({"expression"}) if None in raw else frozenset[str]()
        return IndexInfo(name, unique, join_columns(raw), engine_specific=bool(features), features=features,
                         constraint=constraint)  # fmt: skip
    if not meta.columns:  # SQLite: solo la sentencia original
        return _from_statement(name, unique, raw, index, unqualify(meta.definition or "", schema, engine))

    by_name = by_any_case(columns, str)
    keys = [named(by_name, _bare(part)) for part in meta.columns]
    flags = meta.descending or (False,) * len(keys)
    features = _features(meta, keys)
    info = IndexInfo(
        name,
        unique,
        join_columns(keys),
        join_columns([k if d else None for k, d in zip(keys, flags, strict=False)]),
        engine_specific=bool(features),
        features=features,
        constraint=constraint,
    )
    if not features:
        return info
    definition = _definition(info, meta, keys, table=table, engine=engine, schema=schema, quote=quote)
    predicate = unqualify(meta.predicate or "", schema, engine) if engine != "postgresql" else ""
    return replace(info, definition=definition, predicate=predicate, engine=engine)


def _bare(part: str) -> str:
    """Nombre sin comillas: PostgreSQL lo cita si hace falta y Oracle guarda ``"B"`` como expresión si va en ``DESC``."""
    return part[1:-1].replace('""', '"') if len(part) > 2 and part[0] == part[-1] == '"' else part


def _method(meta: IndexMeta) -> str:
    return (meta.method or "").upper()


def _features(meta: IndexMeta, keys: list[str | None]) -> frozenset[str]:
    found = {
        "expression": None in keys,
        "predicate": bool(meta.predicate),
        "include": bool(meta.include),
        "prefix": any(meta.prefix_lengths),
        "method": _method(meta) not in _PLAIN_METHODS or (_method(meta) == "HASH" and bool(meta.definition)),
        "options": bool(meta.definition) and not _is_plain_postgresql(meta, keys),
    }
    if any(found[k] for k in ("expression", "predicate", "include", "method")):
        found["options"] = False
    return frozenset(k for k, v in found.items() if v)


def _is_plain_postgresql(meta: IndexMeta, keys: list[str | None]) -> bool:
    """Si la sentencia de PostgreSQL no lleva nada más que columnas y ``DESC`` (clases de operador, ``WITH``…)."""
    body = (meta.definition or "").partition(f" USING {meta.method} ")[2]
    flags = meta.descending or (False,) * len(keys)
    plain = ", ".join(f"{c}{' DESC' if d else ''}" for c, d in zip(meta.columns, flags, strict=False))
    return body == f"({plain})"


def _from_statement(
    name: str, unique: bool, raw: list[str | None], index: Mapping[str, Any], statement: str
) -> IndexInfo:
    options = index.get("dialect_options") or {}
    features = {"expression"} if None in raw or not raw else set()
    if options.get("sqlite_where") is not None or re.search(r"\)\s*WHERE\b", statement, re.IGNORECASE):
        features.add("predicate")
    if not features:
        descending = [c for c in raw if c and re.search(rf'\b{re.escape(c)}\b["`\]]?\s+DESC\b', statement, re.I)]
        return IndexInfo(name, unique, join_columns(raw), join_columns(descending))
    return IndexInfo(
        name,
        unique,
        join_columns(raw),
        definition=statement,
        engine_specific=True,
        features=frozenset(features),
        engine="sqlite",
    )


def _definition(
    info: IndexInfo,
    meta: IndexMeta,
    keys: list[str | None],
    *,
    table: str,
    engine: str,
    schema: str | None,
    quote: Callable[[str], str],
) -> str:
    """``CREATE INDEX`` completo; ``""`` si el índice tiene algo que no se sabe escribir (columnstore, XML, dominio)."""
    unique = "UNIQUE " if info.unique else ""
    if engine == "postgresql":
        body = (meta.definition or "").partition(f" USING {meta.method} ")[2]
        if not body:
            return ""
        tail = unqualify(body, schema, engine)
        return f"CREATE {unique}INDEX {quote(info.name)} ON {quote(table)} USING {meta.method} {tail}"
    method = _method(meta)
    if method not in _PLAIN_METHODS and method not in _METHOD_KEYWORD:
        return ""
    keyword = _METHOD_KEYWORD.get(method, "")
    flags = meta.descending or (False,) * len(keys)
    prefixes = meta.prefix_lengths or (None,) * len(keys)
    parts: list[str] = []
    for part, key, desc, prefix in zip(meta.columns, keys, flags, prefixes, strict=False):
        text = quote(key) if key else _expression(part, engine, schema)
        parts.append(f"{text}{f'({prefix})' if prefix else ''}{' DESC' if desc else ''}")
    include = f" INCLUDE ({', '.join(quote(c) for c in meta.include)})" if meta.include else ""
    where = f" WHERE {unqualify(meta.predicate, schema, engine)}" if meta.predicate else ""
    return f"CREATE {unique}{keyword}INDEX {quote(info.name)} ON {quote(table)} ({', '.join(parts)}){include}{where}"


def _expression(part: str, engine: str, schema: str | None) -> str:
    text = unqualify(part, schema, engine)
    return f"({text})" if engine in MYSQL_ENGINES else text


__all__: list[str] = ["IndexInfo", "index_info", "predicate_unread"]
