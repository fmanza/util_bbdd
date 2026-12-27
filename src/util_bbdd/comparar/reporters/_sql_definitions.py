"""Vistas y rutinas del script de nivelación, con su definición original.

Separado de ``sql_reporter`` en 9.9.2 (división de ficheros grandes) sin cambios en el script generado.
"""

from __future__ import annotations

import re

from graphlib import CycleError, TopologicalSorter
from typing import TYPE_CHECKING, Literal

from ._base import DdlNormalizer
from ._sql_syntax import SqlSyntax, one_line

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable, Iterator, Sequence

    from util_bbdd.comparar.models import RoutineDiff, ViewDiff

    from ._sql_source import SourceSchema


#: Qué devuelve una función de SQL Server: ``int`` (escalar), ``TABLE`` (en línea) o ``@t TABLE`` (varias sentencias).
_RETURNS: re.Pattern[str] = re.compile(r"\bRETURNS\s+(@\w+\s+)?(TABLE\b)?", re.IGNORECASE)
#: El primer ``CREATE``: en el cuerpo puede haber más (``CREATE TABLE #t``).
_CREATE: re.Pattern[str] = re.compile(r"\bCREATE\b(\s+OR\s+ALTER\b)?", re.IGNORECASE)


def _function_kind(definition: str) -> tuple[bool, bool, bool]:
    """Clase de una rutina de SQL Server (función, con variable, de tabla): ``ALTER`` no la puede cambiar (error 2010)."""
    match = _RETURNS.search(DdlNormalizer.blank(definition, "sqlserver"))
    return match is not None, bool(match and match[1]), bool(match and match[2])


def _or_alter(definition: str) -> str:
    """``CREATE`` → ``CREATE OR ALTER``: si la sentencia falla, el objeto del destino sigue como estaba."""
    match = _CREATE.search(DdlNormalizer.blank(definition, "sqlserver"))
    if match is None or match[1]:
        return definition
    return f"{definition[: match.end()]} OR ALTER{definition[match.end() :]}"


_NAME = r"""(?:"[^"]*"|\[[^\]]*\]|`[^`]*`|[\w$#]++)"""
_ANY_NAME: re.Pattern[str] = re.compile(_NAME)
#: Lo que se lee tras ``FROM`` o ``JOIN``: seguro que es una tabla o una vista, no una columna o un alias.
_READ: re.Pattern[str] = re.compile(rf"\b(?:FROM|JOIN)[\s(]+(?:ONLY\s+)?((?:{_NAME}\s*\.\s*)*{_NAME})", re.IGNORECASE)
#: También los nombres sin paréntesis detrás: si no, las comillas de cierre de uno abrirían el siguiente.
_CALL: re.Pattern[str] = re.compile(rf"({_NAME})\s*(\()?")
#: Fuera de SQL Server y SQLite, los corchetes no citan nombres: ``ARRAY[f(x)]`` de PostgreSQL llama a ``f``.
_CALL_NO_BRACKETS: re.Pattern[str] = re.compile(r"""("[^"]*"|`[^`]*`|[\w$#]++)\s*(\()?""")
#: Lo que se crea o se referencia: ``CREATE TABLE pedidos (`` no llama a una función ``pedidos``. ``ON``, solo el de un índice.
_NOT_A_CALL: re.Pattern[str] = re.compile(
    rf"\b(?:TABLE|EXISTS|REFERENCES|VIEW|FUNCTION|PROCEDURE|INDEX\s+{_NAME}\s+ON)\s+{_NAME}(?:\s*\.\s*{_NAME})*",
    re.IGNORECASE,
)


def _calls(sql: str, engine: str) -> set[str]:
    """Nombres, en minúsculas, a los que se llama en ``sql``: sin contar literales, comentarios ni lo que crea o referencia."""
    code = _NOT_A_CALL.sub(" ", DdlNormalizer.blank(sql, engine))
    found = _CALL.findall(code)
    if engine not in ("sqlserver", "sqlite"):  # también los dos si no se sabe el motor (``generic`` o un diff guardado)
        found += _CALL_NO_BRACKETS.findall(code)
    return {name.strip('"`[]').lower() for name, paren in found if paren}


def _in_cycles(uses: dict[int, set[int]]) -> set[int]:
    """Los nodos que se usan a sí mismos a través de otros."""
    cyclic: set[int] = set()
    while True:
        try:
            TopologicalSorter({i: used - cyclic for i, used in uses.items() if i not in cyclic}).prepare()
        except CycleError as error:
            cyclic.update(error.args[1])
        else:
            return cyclic


class DefinitionSql:
    """``CREATE``/``DROP`` de vistas y rutinas."""

    def __init__(self, sql: SqlSyntax, src: SourceSchema) -> None:
        self._sql = sql
        self._src = src

    # ------------------------------------------------------------------
    # Vistas
    # ------------------------------------------------------------------

    def _build_view_create_sql(self, view_name: str, raw_ddl: str, or_replace: bool = False) -> str:
        """``CREATE [OR REPLACE] VIEW`` con el cuerpo original de la vista, sin punto y coma final.

        En el mismo motor, si el catálogo da la sentencia ``CREATE VIEW`` entera (SQL Server, SQLite), se usa tal cual;
        si no, se rehace la cabecera y se conserva la lista de columnas que tuviera.

        Args:
            view_name: Nombre de la vista (sin comillas).
            raw_ddl: DDL crudo procedente de ``ViewDiff.source_definition``.
            or_replace: Si ``True`` genera ``CREATE OR REPLACE VIEW`` o, en SQL Server, ``CREATE OR ALTER VIEW`` (2016 SP1).
                SQLite no lo tiene: se elimina antes la vista.
        """
        original: str = self._src.original(raw_ddl).rstrip(";").rstrip()
        whole = self._src.same_engine and self._sql.dialect in ("sqlserver", "sqlite")
        if whole and DdlNormalizer.is_statement(original, self._src.engine):
            return _or_alter(original) if or_replace and self._sql.dialect == "sqlserver" else original
        columns, body = DdlNormalizer.split_view(original, self._src.engine)
        replace = {"sqlserver": "CREATE OR ALTER VIEW", "sqlite": "CREATE VIEW"}
        header = replace.get(self._sql.dialect, "CREATE OR REPLACE VIEW") if or_replace else "CREATE VIEW"
        return f"{header} {self._sql.quote(view_name)}{f' {columns}' if columns else ''} AS\n{body}"

    def split_views(self, view_diffs: Sequence[ViewDiff]) -> tuple[list[ViewDiff], list[ViewDiff]]:
        """``(las que se eliminan antes que las tablas, el resto)``, cada grupo en orden de dependencia (10.8.0).

        Se elimina antes la que usa a otra y se crea antes la que otra usa. Una vista eliminada que usa la versión actual de
        otra modificada espera a que esa cambie.
        """
        removed = [vd for vd in view_diffs if vd.status == "removed"]
        kept = [vd for vd in view_diffs if vd.status != "removed"]
        target_uses = self._uses(view_diffs, lambda vd: vd.target_definition)
        waiting = {i for vd in kept for i in target_uses[id(vd)]}
        for vd in self._dependent_first(removed, target_uses):
            if id(vd) in waiting:
                waiting |= target_uses[id(vd)]
        ordered = self._dependent_first(removed, target_uses)
        source_uses = self._uses(kept, lambda vd: vd.source_definition)
        first = [vd for vd in ordered if id(vd) not in waiting]
        return first, [
            *reversed(self._dependent_first(kept[::-1], source_uses)),
            *(vd for vd in ordered if id(vd) in waiting),
        ]

    def _uses(self, views: Sequence[ViewDiff], text: Callable[[ViewDiff], str]) -> dict[int, set[int]]:
        """Por vista (``id``), las otras de ``views`` que nombra su definición, sin contar literales ni comentarios."""
        names = {vd.view_name.lower(): id(vd) for vd in views}

        def uses(pick: Callable[[str], list[str]]) -> dict[int, set[int]]:
            result: dict[int, set[int]] = {}
            for vd in views:
                code = DdlNormalizer.blank(text(vd), self._src.engine)
                found = {name.strip('"`[]').lower() for name in pick(code)}
                result[id(vd)] = {names[name] for name in found & names.keys()} - {id(vd)}
            return result

        named = uses(_ANY_NAME.findall)
        # Entre vistas no hay ciclos: una columna o un alias se llama como otra vista. En las del ciclo cuenta solo lo que
        # se lee seguro
        cyclic = _in_cycles(named)
        read = uses(lambda code: [_ANY_NAME.findall(r)[-1] for r in _READ.findall(code)]) if cyclic else {}
        return {i: (used - cyclic) | read[i] if i in cyclic else used for i, used in named.items()}

    @staticmethod
    def _dependent_first(views: Sequence[ViewDiff], uses: dict[int, set[int]]) -> list[ViewDiff]:
        """Cada vista antes que las que usa."""
        pending = list(views)
        ordered: list[ViewDiff] = []
        while pending:
            used = {i for vd in pending for i in uses[id(vd)]}
            ready = [vd for vd in pending if id(vd) not in used] or pending  # un ciclo solo puede ser un falso uso
            ordered += ready
            pending = [vd for vd in pending if vd not in ready]
        return ordered

    def render_view_diffs(self, view_diffs: Sequence[ViewDiff]) -> list[str]:
        lines: list[str] = []
        for vd in view_diffs:
            lines.extend(self._usable(vd.view_name, vd.source_definition, self._render_single_view_diff(vd)))
        return lines

    def _usable(self, name: str, definition: str, lines: list[str]) -> list[str]:
        """``lines``, comentadas si la definición usa una tabla o columna que el script no crea: se perdería la actual."""
        if not self._sql.definition_uses_unread(definition):
            return lines
        return [*self._sql.comment_dependent(name, lines), ""]

    def _render_single_view_diff(self, vd: ViewDiff) -> list[str]:
        drop_tpl: str = SqlSyntax.DROP_VIEW.get(self._sql.dialect, SqlSyntax.DROP_VIEW["generic"])

        if vd.status == "removed":
            return [drop_tpl.format(name=self._sql.quote(vd.view_name)), ""]

        if vd.status == "added" and not vd.source_definition:
            return [
                f"-- {self._sql.t('sql.new_view', view=vd.view_name)}",
                f"-- {self._sql.t('sql.definition_unavailable')}",
                f"-- CREATE VIEW {one_line(vd.view_name)} AS {self._sql.t('sql.placeholder.source_definition')};",
                "",
            ]
        if not vd.source_definition:
            return [f"-- {self._sql.t('sql.view_modified_no_definition', view=vd.view_name)}", ""]

        modified = vd.status == "modified"
        create = self._build_view_create_sql(vd.view_name, vd.source_definition, or_replace=modified)
        drop = [drop_tpl.format(name=self._sql.quote(vd.view_name))]
        if self._sql.dialect == "sqlserver":  # CREATE VIEW tiene que ser la primera sentencia de su lote (C-7)
            return ["GO", create, "GO", ""]
        return [
            *(drop if modified and self._sql.dialect == "sqlite" else []),
            DdlNormalizer.terminated(create, self._src.engine),
            "",
        ]

    # ------------------------------------------------------------------
    # Rutinas
    # ------------------------------------------------------------------

    def render_routine_diffs(self, routine_diffs: tuple[RoutineDiff, ...]) -> list[str]:
        lines: list[str] = []
        for rd in routine_diffs:
            lines.extend(self._usable(rd.routine_name, rd.source_definition, self._render_single_routine_diff(rd)))
        return lines

    def new_functions_used(self, routine_diffs: Iterable[RoutineDiff], lines: Iterable[str]) -> list[RoutineDiff]:
        """Funciones nuevas a las que se llama en ``lines`` y las que ellas usan, cada una detrás de las suyas (10.7.0)."""
        new = [rd for rd in routine_diffs if rd.status == "added" and rd.routine_type == "FUNCTION"]
        if not new:
            return []
        # Una llamada a ``f`` puede ser a cualquiera de sus sobrecargas. Lo anterior al paréntesis, por los diffs guardados
        # antes de la 11.0.2 (``f(integer)`` sin los argumentos aparte): aquí solo decide el orden
        names = [{rd.base_name.lower(), rd.base_name.partition("(")[0].lower()} for rd in new]

        def used(sql: str, engine: str) -> Iterator[int]:
            calls = _calls(sql, engine)
            return iter([i for i, own in enumerate(names) if own & calls])

        found: list[RoutineDiff] = []
        visited: set[int] = set()
        pending: list[tuple[list[RoutineDiff], Iterator[int]]] = [([], used("\n".join(lines), self._sql.dialect))]
        while pending:
            caller, calls = pending[-1]
            called = next((i for i in calls if i not in visited), None)
            if called is None:
                pending.pop()
                found.extend(caller)
            else:
                visited.add(called)
                pending.append(([new[called]], used(new[called].source_definition, self._src.engine)))
        return found

    def _render_single_routine_diff(self, rd: RoutineDiff) -> list[str]:
        drop_tpl: str = self._sql.localize_template(
            SqlSyntax.DROP_ROUTINE.get(self._sql.dialect, SqlSyntax.DROP_ROUTINE["generic"])
        )
        rtype: Literal["PROCEDURE", "FUNCTION"] = rd.routine_type  # "PROCEDURE" | "FUNCTION"

        if rd.status == "removed":
            return [drop_tpl.format(rtype=rtype, name=self._sql.quote_routine(rd)), ""]

        if rd.status == "added" and not rd.source_definition:
            return [
                f"-- {self._sql.t('sql.new_routine', routine=rd.routine_name, rtype=rtype)}",
                f"-- {self._sql.t('sql.definition_unavailable')}",
                "",
            ]
        if not rd.source_definition:
            return [f"-- {self._sql.t('sql.routine_modified_no_definition', routine=rd.routine_name)}", ""]

        definition = self._src.original(rd.source_definition).rstrip(";").rstrip()
        replaces = self._sql.dialect == "sqlserver" and self._src.same_engine
        if rd.status == "modified" and replaces:
            if _function_kind(rd.source_definition) == _function_kind(rd.target_definition):
                return [*self._sql.routine_statement(_or_alter(definition)), ""]
        # Dialectos sin CREATE OR REPLACE PROCEDURE (mariadb, mysql, sqlserver, generic)
        # requieren DROP previo para evitar error si la rutina ya existe en destino.
        lines: list[str] = []
        if rd.status == "modified" and self._sql.dialect in ("mariadb", "mysql", "sqlserver", "generic"):
            lines.append(drop_tpl.format(rtype=rtype, name=self._sql.quote_routine(rd)))
        return [*lines, *self._sql.routine_statement(definition), ""]
