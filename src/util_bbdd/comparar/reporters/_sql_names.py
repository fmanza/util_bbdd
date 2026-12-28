"""Nombres del destino en el script: los diffs llevan los del origen, que pueden tener otras mayúsculas (10.8.0).

En PostgreSQL y Oracle, ``ALTER TABLE "Pedidos"`` falla si la tabla del destino se llama ``pedidos``.
"""

from __future__ import annotations

import re

from dataclasses import replace
from typing import TYPE_CHECKING

from util_bbdd.comparar._column_list import join_columns, split_columns
from util_bbdd.comparar._ddl import DdlNormalizer

if TYPE_CHECKING:
    from collections.abc import Callable

    from util_bbdd.comparar.models import ForeignKeyDiff, SchemaDiff, TableDiff, TargetName

_WORD = r"""(?:"[^"]*"|[\w$]+)"""
_TYPE = (
    r"(?:time(?:stamp)?(?:\s*\(\s*\d+\s*\))?\s+with(?:out)?\s+time\s+zone|double\s+precision"
    rf"|(?:character|char|bit)\s+varying|(?:{_WORD}\s*\.\s*)*{_WORD})"
)
#: Lo que no es una columna: la marca de un literal apartado por ``DdlNormalizer.map_code``, el tipo de una conversión
#: (``::double precision``, ``AS date``), el campo de ``EXTRACT(year FROM``, ``AT TIME ZONE`` y una función (``lower(``).
_NOT_A_NAME = (
    rf"\x00\d+\x00|::\s*{_TYPE}|\bAS\s+{_TYPE}|\bEXTRACT\s*\(\s*\w+\s+FROM\b|\bAT\s+TIME\s+ZONE\b"
    r"|(?<![\w$#@])[^\W\d][\w$#]*(?=\s*\()"
)
#: Un nombre citado o sin citar, salvo ``skip``.
_NAME: re.Pattern[str] = re.compile(
    rf"""(?P<skip>(?i:{_NOT_A_NAME}))|"(?:[^"]|"")*"|`[^`]*`|\[[^\]]*\]|(?<![\w$#@])[^\W\d][\w$#]*"""
)

_ONE = r"""(?:"(?:[^"]|"")*"|`[^`]*`|\[[^\]]*\]|[\w$#]+)"""
#: La tabla en ``CREATE INDEX … ON tabla [USING método] (columnas)``.
_INDEX_TABLE: re.Pattern[str] = re.compile(rf"\s*(?:ONLY\s+)?{_ONE}(?:\s*\.\s*{_ONE})*")


class TargetNames:
    """Traduce los nombres del origen a los del destino, y al revés para leer el origen."""

    def __init__(self, names: tuple[TargetName, ...], engine: str, quote: Callable[[str], str]) -> None:
        self._engine = engine
        self._quote = quote
        self._target: dict[tuple[str, str, str], str] = {(n.kind, n.table_name, n.name): n.target_name for n in names}
        self._source_tables = {n.target_name: n.name for n in names if n.kind == "TABLE"}
        self._source_columns = {(n.table_name, n.target_name): n.name for n in names if n.kind == "COLUMN"}

    def table(self, name: str) -> str:
        """Nombre en el destino de una tabla del origen."""
        return self._target.get(("TABLE", "", name), name)

    def columns(self, table: str, joined: str) -> str:
        """Nombres en el destino de unas columnas, separadas por comas, de una tabla del origen."""
        return join_columns(self.column(table, name) for name in split_columns(joined))

    def column(self, table: str, name: str) -> str:
        """Nombre en el destino de una columna de una tabla del origen."""
        return self._target.get(("COLUMN", table, name), name)

    def source_table(self, name: str) -> str:
        """Nombre en el origen de una tabla escrita con el del destino."""
        return self._source_tables.get(name, name)

    def source_column(self, table: str, name: str) -> str:
        """Nombre en el origen de una columna; ``table`` y ``name``, con los del destino."""
        return self._source_columns.get((self.source_table(table), name), name)

    def expression(self, table: str, text: str) -> str:
        """``text`` (expresión del origen) con los nombres que las columnas de la tabla tienen en el destino."""
        renamed = {n: t for (kind, owner, n), t in self._target.items() if kind == "COLUMN" and owner == table}
        return self._rename(text, renamed) if text and renamed else text

    def _rename(self, text: str, renamed: dict[str, str]) -> str:
        wanted = {self._stored(name): target for name, target in renamed.items()}

        def replaced(match: re.Match[str]) -> str:
            token = match[0]
            if match["skip"]:
                return token
            quoted = token[0] in '"`['
            name = token[1:-1].replace('""', '"') if quoted else token
            target = wanted.get(
                name if quoted and self._engine in ("oracle", "postgresql") else self._stored(name, written=True)
            )
            return token if target is None else self._quote(target)

        return DdlNormalizer.map_code(text, lambda code: _NAME.sub(replaced, code), self._engine)

    def _stored(self, name: str, *, written: bool = False) -> str:
        """``name`` como lo guarda el motor del origen. SQLAlchemy da en minúsculas los que Oracle guarda en mayúsculas."""
        if self._engine == "postgresql":
            return name.lower() if written else name
        if self._engine == "oracle":
            return name.upper() if written or name.islower() else name
        return name.lower()

    def rewrite(self, diff: SchemaDiff) -> SchemaDiff:
        """El diff con los nombres del destino en lo que ya existe allí; lo nuevo conserva los del origen."""
        if not self._target:
            return diff
        return replace(
            diff,
            table_diffs=tuple(self._rewrite_table(td) for td in diff.table_diffs),
            view_diffs=tuple(
                replace(vd, view_name=self._target.get(("VIEW", "", vd.view_name), vd.view_name))
                if vd.status == "modified"
                else vd
                for vd in diff.view_diffs
            ),
        )

    def _rewrite_table(self, td: TableDiff) -> TableDiff:
        if td.status != "modified":
            return td
        table = td.table_name

        def name(kind: str, own: str) -> str:
            return self._target.get((kind, table, own), own)

        return replace(
            td,
            table_name=self.table(table),
            column_diffs=tuple(
                replace(
                    d,
                    column_name=name("COLUMN", d.column_name),
                    source_value=self.expression(table, d.source_value)
                    if d.attribute == "generated"
                    else d.source_value,
                )
                for d in td.column_diffs
            ),
            index_diffs=tuple(
                replace(
                    d,
                    index_name=name("INDEX", d.index_name),
                    source_columns=self.columns(table, d.source_columns),
                    source_descending=self.columns(table, d.source_descending),
                    source_definition=self._index_definition(table, d.index_name, d.source_definition),
                )
                for d in td.index_diffs
            ),
            fk_diffs=tuple(self._rewrite_fk(table, d) for d in td.fk_diffs),
            comment_diffs=tuple(
                replace(d, column_name=name("COLUMN", d.column_name)) if d.column_name else d for d in td.comment_diffs
            ),
            constraint_diffs=tuple(
                replace(
                    d,
                    constraint_name=name("CHECK", d.constraint_name),
                    column_name=name("COLUMN", d.column_name),
                    source_definition=self.expression(table, d.source_definition),
                )
                for d in td.constraint_diffs
            ),
        )

    def _index_definition(self, table: str, index: str, definition: str) -> str:
        """La sentencia ``CREATE INDEX``: nombre del índice, ``ON``, tabla y, desde ``USING`` o el paréntesis, columnas."""
        head, on, body = definition.partition(" ON ")
        found = _INDEX_TABLE.match(body)
        end = found.end() if found else 0
        owner, columns = body[:end], body[end:]
        if self.table(table) != table:
            owner = self._rename(owner, {table: self.table(table)})
        target = self._target.get(("INDEX", table, index))
        if target is not None:
            head = self._rename(head, {index: target})
        return f"{head}{on}{owner}{self.expression(table, columns)}"

    def _rewrite_fk(self, table: str, fk: ForeignKeyDiff) -> ForeignKeyDiff:
        other = bool(fk.source_referred_schema)  # la tabla de otro schema no se compara
        referred = fk.source_referred_table
        return replace(
            fk,
            fk_name=self._target.get(("FOREIGN KEY", table, fk.fk_name), fk.fk_name),
            source_columns=self.columns(table, fk.source_columns),
            source_referred_table=referred if other else self.table(referred),
            source_referred_columns=fk.source_referred_columns
            if other
            else self.columns(referred, fk.source_referred_columns),
        )


__all__: list[str] = ["TargetNames"]
