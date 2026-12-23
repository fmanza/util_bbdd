"""Vaciado de las tablas del destino antes de cargar (fase 3 del volcado, ``truncate_target=True``).

Separado de ``orchestrator`` en 9.9.2 (división de ficheros grandes) sin cambios de comportamiento.
"""

from __future__ import annotations

import logging

from typing import Any

from sqlalchemy import Inspector, literal, select, text
from sqlalchemy.exc import SQLAlchemyError

from ..metadata.reflection import table_names
from ._fk_graph import FkEdges, outside_children, referred_tables
from ._models import DumpConfig
from ._sql_utils import error_message, quote_table

# Mismo logger que antes de separar este código de ``orchestrator``: los registros no cambian de nombre.
_log = logging.getLogger("util_bbdd.dump.orchestrator")


def not_truncatable_together(tables: list[str], fk_edges: FkEdges) -> set[str]:
    """PostgreSQL: tablas que harían fallar el ``TRUNCATE`` conjunto (9.6.0).

    Las que tienen una hija fuera del volcado y, en cadena, las que referencian esas: la sentencia exige que vayan en
    ella todas las que apuntan a cada tabla. Antes una sola hacía que no se vaciara ninguna de las referenciadas.
    """
    blocked = set(outside_children(tables, fk_edges))
    if not blocked:
        return blocked
    by_lower = {t.lower(): t for t in tables}
    edges = [(child.lower(), parent.lower()) for child, parent, same in fk_edges() if same]
    pending = [t.lower() for t in blocked]
    while pending:
        current = pending.pop()
        for child, parent in edges:
            if child == current and parent in by_lower and by_lower[parent] not in blocked:
                blocked.add(by_lower[parent])
                pending.append(parent)
    return blocked


class TargetCleaner:
    """Vacía las tablas del destino; ``errors`` guarda las que no se pudieron vaciar y tenían filas, con el motivo."""

    def __init__(self, cfg: DumpConfig, dst_insp: Inspector, fk_edges: FkEdges) -> None:
        self._cfg = cfg
        self._dst_insp = dst_insp
        self._target_fk_edges = fk_edges
        self.errors: dict[str, str] = {}

    def clean(self, reversed_order: list[str], skip: set[str]) -> None:
        """Borra o trunca las tablas destino antes de cargar.

        Para SQL Server: TRUNCATE TABLE en tablas sin FK entrantes (instantáneo)
        y DELETE FROM en las referenciadas. Si TRUNCATE falla (FK de esquema
        externo no detectada), reintenta con DELETE via ``_cleanup_table``.
        Para SQLite: DELETE FROM siempre (no tiene TRUNCATE; un DELETE sin WHERE es su equivalente).
        Para PostgreSQL: un único TRUNCATE con todas las tablas (rechaza truncar una tabla referenciada por FK salvo
        que las que la referencian vayan en la misma sentencia); si falla, tabla a tabla.
        Para otros motores: TRUNCATE TABLE siempre.

        Una tabla que no se pudo vaciar y tiene filas queda en ``errors`` y no se carga (D-3, 9.6.0): cargarla
        duplicaba filas o chocaba con las que había.
        """
        cfg = self._cfg
        dialect = cfg.target_engine.dialect.name
        mssql_referenced: frozenset[str] = (
            self._get_dst_fk_referenced_tables(cfg.target_schema) if dialect == "mssql" else frozenset()
        )
        tables = [t for t in reversed_order if t not in skip]
        with cfg.target_engine.connect() as conn:
            if dialect == "postgresql" and len(tables) > 1:
                blocked = not_truncatable_together(tables, self._target_fk_edges)
                together = [t for t in tables if t not in blocked]
                if len(together) > 1 and self._truncate_together(conn, together):
                    tables = [t for t in tables if t in blocked]
            for table in tables:
                # SQLite no tiene TRUNCATE TABLE: fallaba con un WARNING, el destino no se limpiaba y la carga chocaba
                # con las PK existentes (o duplicaba filas en tablas sin PK).
                use_delete = dialect == "sqlite" or (dialect == "mssql" and table.lower() in mssql_referenced)
                self._cleanup_table(conn, table, cfg.target_schema, use_delete, dialect)

    def _cleanup_failed(self, conn: Any, table: str, quoted: str, exc: SQLAlchemyError) -> None:
        """Anota que ``table`` no se pudo vaciar, salvo que ya estuviera vacía."""
        try:
            has_rows = conn.execute(select(literal(1)).select_from(text(quoted)).limit(1)).first() is not None
        except SQLAlchemyError:
            has_rows = True
        conn.rollback()
        if not has_rows:
            _log.debug("'%s' no se pudo vaciar, pero no tenía filas.", table)
            return
        self.errors[table] = error_message(exc)
        _log.warning("No se pudo vaciar '%s': no se carga. %s", table, error_message(exc))

    def _truncate_together(self, conn: Any, tables: list[str]) -> bool:
        """PostgreSQL: ``TRUNCATE TABLE t1, t2, …`` en una sentencia. Devuelve ``False`` (con rollback) si falla.

        PD-03 (performance-audit de dump 2026-09-25): tabla a tabla, PostgreSQL rechaza truncar las tablas referenciadas
        por FK aunque la hija esté vacía y con los triggers desactivados; el destino conservaba sus filas y la carga
        chocaba con la PK. Sin CASCADE: una FK desde una tabla ajena al volcado hace fallar la sentencia en lugar de
        vaciar esa tabla, y entonces se vuelve a la limpieza tabla a tabla.
        """
        target = self._cfg.target_engine
        quoted = ", ".join(quote_table(t, self._cfg.target_schema, target) for t in tables)
        try:
            conn.execute(text(f"TRUNCATE TABLE {quoted}"))
            conn.commit()
            _log.debug("Limpiadas %d tablas con un único TRUNCATE.", len(tables))
            return True
        except SQLAlchemyError as exc:
            conn.rollback()
            _log.warning("TRUNCATE conjunto falló (%s); se limpia tabla a tabla.", exc)
            return False

    def _cleanup_table(
        self,
        conn: Any,
        table: str,
        schema: str | None,
        use_delete: bool,
        dialect: str,
    ) -> None:
        """Ejecuta DELETE o TRUNCATE en una tabla; reintenta con DELETE si TRUNCATE falla en mssql."""
        quoted = quote_table(table, schema, self._cfg.target_engine)
        sql = f"DELETE FROM {quoted}" if use_delete else f"TRUNCATE TABLE {quoted}"
        try:
            conn.execute(text(sql))
            conn.commit()
            _log.debug("Limpiada tabla '%s' (%s).", table, "DELETE" if use_delete else "TRUNCATE")
        except SQLAlchemyError as exc:
            conn.rollback()
            # Oracle (9.6.0): rechaza TRUNCATE si hay una FK activa hacia la tabla, aunque la hija esté vacía. DELETE sí
            # respeta esa FK. En PostgreSQL no valdría: con los triggers desactivados dejaría hijas huérfanas.
            if not use_delete and dialect in ("mssql", "oracle"):
                self._cleanup_table_delete_fallback(conn, table, quoted)
            else:
                self._cleanup_failed(conn, table, quoted, exc)

    def _cleanup_table_delete_fallback(self, conn: Any, table: str, quoted: str) -> None:
        """Retry DELETE tras TRUNCATE fallido en SQL Server y Oracle (FK de una tabla ajena al volcado)."""
        try:
            conn.execute(text(f"DELETE FROM {quoted}"))
            conn.commit()
            _log.debug("Limpiada tabla '%s' (DELETE fallback).", table)
        except SQLAlchemyError as exc:
            conn.rollback()
            self._cleanup_failed(conn, table, quoted, exc)

    def _get_dst_fk_referenced_tables(self, schema: str | None) -> frozenset[str]:
        """Devuelve el conjunto (lowercase) de tablas destino con FK entrantes.

        Sólo se invoca para SQL Server. Permite usar TRUNCATE TABLE en tablas
        sin referencias FK entrantes. Si falla, devuelve frozenset vacío y el
        retry DELETE en _cleanup actúa como safety net.
        """
        try:
            tables = table_names(self._dst_insp, schema)
            referred = referred_tables(tables, self._dst_insp, schema)
            return frozenset(ref.lower() for refs in referred.values() for ref in refs if ref)
        except SQLAlchemyError:
            _log.warning(
                "No se pudo determinar tablas con FK entrantes en destino SQL Server; "
                "se intentará TRUNCATE y se aplicará fallback DELETE en caso de error."
            )
            return frozenset()
