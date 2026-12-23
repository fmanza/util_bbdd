"""Qué hace cada sentencia de un ``MigrationPlan``: tipo, objeto y tabla (9.11.0).

El plan guarda tablas y vistas, no sentencias: para omitir una clave, saber qué fallo viene de otro o borrar lo creado
hay que volver de la sentencia al objeto. Solo se mira el principio, sin los comentarios que la preceden y con los
nombres entre las comillas del motor: ni el cuerpo de una vista ni un literal se confunden con otra sentencia.
"""

from __future__ import annotations

import re

from collections.abc import Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING, Literal

if TYPE_CHECKING:
    from .ir.models import CanonicalFK, CanonicalTable, MigrationPlan

StatementKind = Literal["table", "view", "sequence", "trigger", "index", "foreign_key", "comment", "other"]

_NAME = r"""(?:"(?:[^"]|"")+"|`(?:[^`]|``)+`|\[(?:[^\]]|\]\])+\])"""
#: Tipo → principio de la sentencia; ``name`` es el objeto y ``table`` la tabla a la que pertenece.
_HEADS: tuple[tuple[StatementKind, re.Pattern[str]], ...] = (
    ("table", re.compile(rf"CREATE TABLE (?P<name>{_NAME})")),
    ("index", re.compile(rf"CREATE (?:UNIQUE )?INDEX (?P<name>{_NAME}) ON (?P<table>{_NAME})")),
    ("foreign_key", re.compile(rf"ALTER TABLE (?P<table>{_NAME}) ADD CONSTRAINT (?P<name>{_NAME}) FOREIGN KEY\b")),
    ("comment", re.compile(rf"COMMENT ON (?:TABLE|COLUMN) (?P<table>{_NAME})")),
    ("comment", re.compile(rf"COMMENT ON VIEW (?P<name>{_NAME})")),
    ("view", re.compile(rf"CREATE OR (?:REPLACE|ALTER) VIEW (?P<name>{_NAME})")),
    ("sequence", re.compile(rf"CREATE SEQUENCE (?P<name>{_NAME})")),
    ("trigger", re.compile(rf"CREATE OR REPLACE TRIGGER (?P<name>{_NAME})\s+BEFORE INSERT ON (?P<table>{_NAME})")),
)


@dataclass(frozen=True, slots=True)
class ParsedStatement:
    """Tipo, objeto que crea y tabla a la que pertenece (sin comillas; ``None`` si no los tiene)."""

    kind: StatementKind
    name: str | None = None
    table: str | None = None


def _unquote(name: str | None) -> str | None:
    if name is None:
        return None
    closing = name[-1]
    return name[1:-1].replace(closing * 2, closing)


def first_sql_line(statement: str) -> str:
    """Primera línea que no es comentario, truncada a 120 caracteres (mensajes de error)."""
    return next((ln for ln in statement.splitlines() if ln.strip() and not ln.strip().startswith("--")), "")[:120]


def has_sql(statement: str) -> bool:
    """``False`` si la sentencia solo tiene comentarios ``--`` o espacios (Oracle la rechaza con ORA-00900)."""
    return any(line.strip() and not line.strip().startswith("--") for line in statement.splitlines())


def parse_statement(statement: str) -> ParsedStatement:
    """Interpreta una sentencia de ``MigrationPlan.emit_statements``; ``kind="other"`` si no crea un objeto conocido."""
    lines = statement.splitlines()
    while lines and (not lines[0].strip() or lines[0].lstrip().startswith("--")):
        del lines[0]
    code = "\n".join(lines).lstrip()
    for kind, pattern in _HEADS:
        match = pattern.match(code)
        if match is not None:
            groups = match.groupdict()
            return ParsedStatement(kind, _unquote(groups.get("name")), _unquote(groups.get("table")))
    return ParsedStatement("other")


def emitted_name(name: str, target_engine: str) -> str:
    """``name`` como lo escribe el emitter de ``target_engine`` (Oracle, en mayúsculas)."""
    return name.upper() if target_engine == "oracle" else name


def quote_name(name: str, target_engine: str) -> str:
    """``name`` entre las comillas de ``target_engine``, con las que lleve dentro duplicadas."""
    if target_engine in ("mariadb", "mysql"):
        return f"`{name.replace('`', '``')}`"
    if target_engine == "sqlserver":
        return f"[{name.replace(']', ']]')}]"
    return f'"{name.replace(chr(34), chr(34) * 2)}"'


def external_foreign_keys(plan: MigrationPlan) -> list[tuple[CanonicalTable, CanonicalFK]]:
    """Claves de ``plan`` hacia tablas que no crea, con la tabla que las tiene."""
    return [(table, fk) for table in plan.tables for fk in table.foreign_keys if fk.is_external]


class FailureTracker:
    """Relaciona los fallos de una ejecución: qué sentencia falla porque no se creó antes otra cosa.

    Args:
        plan: Plan que se ejecuta.
        statements: Sentencias enviadas, en orden.
    """

    def __init__(self, plan: MigrationPlan, statements: Sequence[str]) -> None:
        self._statements = statements
        self._parsed = [parse_statement(statement) for statement in statements]
        engine = plan.target_engine
        self._foreign_keys = {
            (emitted_name(table.name, engine), emitted_name(fk.name, engine)): emitted_name(fk.ref_table, engine)
            for table in plan.tables
            for fk in table.foreign_keys
        }
        #: Tabla o vista que no se creó → posición del fallo de origen.
        self._not_created: dict[str, int] = {}

    def failed(self, position: int) -> int | None:
        """Anota el fallo de la sentencia ``position`` (desde 1) y devuelve la del fallo del que viene, si viene de otro."""
        parsed = self._parsed[position - 1]
        cause = self._cause(parsed, self._statements[position - 1])
        if parsed.kind in ("table", "view") and parsed.name is not None:
            self._not_created[parsed.name] = cause if cause is not None else position
        return cause

    def _cause(self, parsed: ParsedStatement, statement: str) -> int | None:
        if not self._not_created:
            return None
        if parsed.kind == "table":
            needed: set[str | None] = {
                ref_table
                for (table, constraint), ref_table in self._foreign_keys.items()
                if table == parsed.name and ref_table != table and constraint in statement
            }
        elif parsed.kind == "foreign_key":
            needed = {parsed.table, self._foreign_keys.get((parsed.table or "", parsed.name or ""))}
        elif parsed.kind in ("view", "other"):  # vistas, rutinas y el bloque de comentarios de SQL Server
            needed = {
                name for name in self._not_created if re.search(rf"(?<!\w){re.escape(name)}(?!\w)", statement, re.I)
            }
        else:
            needed = {parsed.table or parsed.name}
        causes = [self._not_created[name] for name in needed if name in self._not_created]
        return min(causes, default=None)


__all__: list[str] = [
    "FailureTracker",
    "ParsedStatement",
    "StatementKind",
    "emitted_name",
    "external_foreign_keys",
    "first_sql_line",
    "has_sql",
    "parse_statement",
]
