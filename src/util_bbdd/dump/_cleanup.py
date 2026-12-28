"""Vaciado de las tablas del destino antes de cargar (fase 3 del volcado, ``truncate_target=True``).

Separado de ``orchestrator`` en 9.9.2 (división de ficheros grandes) sin cambios de comportamiento.
"""

from __future__ import annotations

import logging
import re

from typing import Any

from sqlalchemy import Inspector, literal, select
from sqlalchemy.exc import SQLAlchemyError

from ..connection.sqlite._foreign_keys import defer_foreign_keys, set_foreign_keys
from ..metadata import facts
from ..metadata.reflection import table_names
from ._constraints import reactivate_sqlite_foreign_keys
from ._fk_graph import FkEdges, cycle_groups, outside_children, referred_tables
from ._models import DumpConfig
from ._sql_utils import error_message, plain_text, quote_table

# Mismo logger que antes de separar este código de ``orchestrator``: los registros no cambian de nombre.
_log = logging.getLogger("util_bbdd.dump.orchestrator")


#: El motor rechaza el ``TRUNCATE`` porque hay una FK hacia la tabla: SQL Server 4712 y Oracle ORA-02266.
_REFERENCED_BY_FK = re.compile(r"\b4712\b|ORA-02266")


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
        self._inside: set[str] = set()
        self._emptied: set[str] = set()  # ya tratadas: vacías o en ``errors``
        self._separately: set[str] = set()  # por vaciar, de un ciclo que no se pudo vaciar a la vez
        self._delete_rules: list[facts.ForeignKeyDeleteRule] | None = None

    def clean(self, reversed_order: list[str], skip: set[str]) -> None:
        """Borra o trunca las tablas destino antes de cargar.

        Para SQL Server: TRUNCATE TABLE en tablas sin FK entrantes (instantáneo)
        y DELETE FROM en las referenciadas. Si TRUNCATE falla (FK de esquema
        externo no detectada), reintenta con DELETE via ``_cleanup_table``.
        Para SQLite: DELETE FROM siempre (no tiene TRUNCATE; un DELETE sin WHERE es su equivalente), con las FK como
        estaban antes del volcado (11.0.0): si se comprobaban, el motor protege las tablas que no se vuelcan. Las que
        forman un ciclo se vacían a la vez (:meth:`_empty_together`).
        Para PostgreSQL: un único TRUNCATE con todas las tablas (rechaza truncar una tabla referenciada por FK salvo
        que las que la referencian vayan en la misma sentencia); si falla, tabla a tabla.
        Para otros motores: TRUNCATE TABLE siempre.

        Una tabla que no se pudo vaciar y tiene filas queda en ``errors`` y no se carga (D-3, 9.6.0): cargarla
        duplicaba filas o chocaba con las que había. Tampoco se vacía ni se carga si el ``DELETE`` cambiaría filas de
        una tabla que no se vuelca (DP-1, 10.1.0): ver :meth:`_delete_blocked_by`.
        """
        cfg = self._cfg
        dialect = cfg.target_engine.dialect.name
        mssql_referenced: frozenset[str] = (
            self._get_dst_fk_referenced_tables(cfg.target_schema) if dialect == "mssql" else frozenset()
        )
        tables = [t for t in reversed_order if t not in skip]
        self._inside = {t.lower() for t in tables}
        self._emptied = set()
        with cfg.target_engine.connect() as conn:
            enforced = dialect == "sqlite" and reactivate_sqlite_foreign_keys(conn)
            if dialect == "postgresql" and len(tables) > 1:
                blocked = not_truncatable_together(tables, self._target_fk_edges)
                together = [t for t in tables if t not in blocked]
                if len(together) > 1 and self._truncate_together(conn, together):
                    tables = [t for t in tables if t in blocked]
            if dialect in ("mssql", "oracle", "sqlite"):
                tables = self._children_first(conn, tables)
            if enforced:
                tables = self._empty_cycles(conn, tables)
            for table in tables:
                # SQLite no tiene TRUNCATE TABLE: fallaba con un WARNING, el destino no se limpiaba y la carga chocaba
                # con las PK existentes (o duplicaba filas en tablas sin PK).
                use_delete = dialect == "sqlite" or (dialect == "mssql" and table.lower() in mssql_referenced)
                self._cleanup_table(conn, table, cfg.target_schema, use_delete, dialect)
                self._emptied.add(table.lower())

    def _cleanup_failed(self, conn: Any, table: str, quoted: str, exc: SQLAlchemyError) -> None:
        """Anota que ``table`` no se pudo vaciar, salvo que ya estuviera vacía."""
        self._not_emptied(conn, table, quoted, error_message(exc))

    def _not_emptied(self, conn: Any, table: str, quoted: str, reason: str) -> None:
        if not self._has_rows(conn, quoted):
            _log.debug("'%s' no se pudo vaciar, pero no tenía filas.", table)
            return
        self.errors[table] = reason
        _log.warning("No se pudo vaciar '%s': no se carga. %s", table, reason)

    @staticmethod
    def _has_rows(conn: Any, quoted: str) -> bool:
        """Si la tabla tiene filas; ``True`` si no se puede leer."""
        try:
            return conn.execute(select(literal(1)).select_from(plain_text(quoted)).limit(1)).first() is not None
        except SQLAlchemyError:
            return True
        finally:
            conn.rollback()

    def _delete_blocked_by(self, conn: Any, table: str, truncate_error: SQLAlchemyError | None = None) -> str | None:
        """Por qué no se puede vaciar ``table`` con ``DELETE`` sin cambiar otra tabla; ``None`` si se puede (DP-1).

        Con ``ON DELETE CASCADE``, ``SET NULL`` o ``SET DEFAULT``, el ``DELETE`` borraba o modificaba sin avisar las
        filas de una hija que no se vuelca. Cuentan también las del volcado que no se pudieron vaciar.
        """
        try:
            rules = self._rules(conn)
        except SQLAlchemyError as exc:
            return f"no se pudo comprobar si vaciarla cambia otras tablas: {error_message(exc)}"
        if truncate_error is not None and _REFERENCED_BY_FK.search(
            str(getattr(truncate_error, "orig", None) or truncate_error)
        ):
            # Oracle solo rechaza el TRUNCATE por una FK activa; SQL Server, también por una desactivada.
            any_state = self._cfg.target_engine.dialect.name != "oracle"
            if not any(rule.enabled or any_state for rule in rules if self._references(rule, table)):
                return "la referencia por FK una tabla que este usuario no ve, y vaciarla podría cambiar sus filas"
        changed = self._children_changed(conn, table, set())
        if not changed:
            return None
        return (
            f"vaciarla cambiaría filas de tablas que no se vuelcan o no se han podido vaciar: "
            f"{', '.join(sorted(changed))}. Inclúyelas en el volcado"
        )

    def _rules(self, conn: Any) -> list[facts.ForeignKeyDeleteRule]:
        """Reglas ``ON DELETE`` del destino, leídas una vez."""
        if self._delete_rules is None:
            try:
                self._delete_rules = facts.fk_delete_rules(conn, self._cfg.target_schema)
            finally:
                conn.rollback()
        return self._delete_rules

    @staticmethod
    def _references(rule: facts.ForeignKeyDeleteRule, table: str) -> bool:
        """Si es una FK hacia ``table`` desde otra tabla."""
        parent = table.lower()
        return rule.parent.lower() == parent and not (rule.same_schema and rule.child.lower() == parent)

    def _children_changed(self, conn: Any, table: str, visited: set[str]) -> set[str]:
        """Tablas con filas que cambiaría un ``DELETE`` de ``table`` y que no se van a cargar después.

        Una hija del volcado que aún no se ha vaciado (ciclos de FK) arrastraría a las suyas: se sigue la cadena. Si es
        de un ciclo que se vacía tabla a tabla, cuenta como cambiada: puede que después no se pueda vaciar.
        """
        visited.add(table.lower())
        failed = {name.lower() for name in self.errors}
        changed: set[str] = set()
        for rule in self._rules(conn):
            if not rule.changes_child or not self._references(rule, table):
                continue
            child = rule.child.lower()
            if rule.same_schema and child in self._inside and child not in failed and child not in self._separately:
                if child not in self._emptied and child not in visited:
                    changed |= self._children_changed(conn, rule.child, visited)
                continue
            if self._has_rows(conn, quote_table(rule.child, rule.child_schema, self._cfg.target_engine)):
                name = rule.child if rule.same_schema else f"{rule.child_schema}.{rule.child}"
                changed.add(f"{name} (ON DELETE {rule.rule})")
        return changed

    def _children_first(self, conn: Any, tables: list[str]) -> list[str]:
        """``tables`` con las hijas delante según las FK del **destino**; el orden recibido sale de las del origen."""
        try:
            rules = [rule for rule in self._rules(conn) if rule.same_schema and rule.enabled]
        except SQLAlchemyError as exc:
            _log.warning("No se pudieron leer las FK del destino: %s", error_message(exc))
            return tables
        children: dict[str, list[str]] = {}
        for rule in rules:
            children.setdefault(rule.parent.lower(), []).append(rule.child.lower())
        names = {table.lower(): table for table in tables}
        ordered: list[str] = []
        seen: set[str] = set()
        for table in tables:
            stack = [(table.lower(), False)]
            while stack:
                name, expanded = stack.pop()
                if expanded:
                    if name in names:
                        ordered.append(names[name])
                elif name not in seen:
                    seen.add(name)
                    stack.append((name, True))
                    stack.extend((child, False) for child in reversed(children.get(name, [])) if child not in seen)
        return ordered

    def _empty_cycles(self, conn: Any, tables: list[str]) -> list[str]:
        """SQLite con las FK activas: vacía ``tables`` en orden; devuelve ``[]``, o todas si no se pudieron leer las FK.

        Un ciclo no se puede vaciar tabla a tabla, ni una autorreferencia con ``RESTRICT``: van en una transacción. Si no
        se puede, se intenta cada una por separado y el motor rechaza las que no, con su motivo.
        """
        try:
            rules = [rule for rule in self._rules(conn) if rule.enabled]
        except SQLAlchemyError:
            return tables  # ``_delete_blocked_by`` lo repite y anota el motivo en cada tabla
        edges = [(rule.child.lower(), rule.parent.lower()) for rule in rules]
        looped = {child for child, parent in edges if child == parent}
        for group in cycle_groups(tables, edges):
            together = len(group) > 1 or group[0].lower() in looped
            if together and self._empty_together(conn, group, rules):
                self._emptied.update(table.lower() for table in group)
                continue
            pending = list(group)
            self._separately = {table.lower() for table in group} if len(group) > 1 else set()
            while pending:
                table = next((t for t in pending if not self._delete_blocked_by(conn, t)), pending[0])
                self._cleanup_table(conn, table, self._cfg.target_schema, True, "sqlite")
                pending.remove(table)
                self._separately.discard(table.lower())
                self._emptied.add(table.lower())
        return []

    def _empty_together(self, conn: Any, group: list[str], rules: list[facts.ForeignKeyDeleteRule]) -> bool:
        """Vacía ``group`` en una transacción; ``False`` si no se puede sin afectar a otras tablas.

        Las FK se comprueban al confirmar (``defer_foreign_keys``). ``ON DELETE RESTRICT`` no admite ese aplazamiento:
        entre tablas del grupo, se vacían sin FK y solo se confirma si ninguna otra tabla gana filas huérfanas.
        """
        if any(self._delete_blocked_by(conn, table) for table in group):
            return False
        members = {table.lower() for table in group}
        pairs = [rule for rule in rules if rule.parent.lower() in members]
        restricted = any(rule.rule == "RESTRICT" and rule.child.lower() in members for rule in pairs)
        others = sorted({rule.child for rule in pairs if rule.child.lower() not in members})
        raw = conn.connection
        try:
            if restricted:
                conn.rollback()
                set_foreign_keys(raw, False)
            orphans = self._orphans(conn, others) if restricted else []
            if not raw.driver_connection.in_transaction:
                conn.exec_driver_sql("BEGIN")
            if not restricted:
                defer_foreign_keys(raw)
            for table in group:
                conn.execute(
                    plain_text(f"DELETE FROM {quote_table(table, self._cfg.target_schema, self._cfg.target_engine)}")
                )
            if restricted and self._orphans(conn, others) != orphans:
                return False
            conn.commit()
            _log.debug("Limpiadas a la vez %d tablas con FK entre ellas.", len(group))
            return True
        except SQLAlchemyError as exc:
            _log.debug("No se pudieron limpiar a la vez %s: %s", ", ".join(group), error_message(exc))
            return False
        finally:
            conn.rollback()
            raw.rollback()  # si falla el COMMIT, SQLAlchemy da por cerrada la transacción y SQLite la deja abierta
            if restricted:
                set_foreign_keys(raw, True)

    def _orphans(self, conn: Any, tables: list[str]) -> list[list[facts.ForeignKeyOrphans]]:
        return [facts.foreign_key_orphans(conn, self._cfg.target_schema, table) for table in tables]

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
            conn.execute(plain_text(f"TRUNCATE TABLE {quoted}"))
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
        if use_delete and (reason := self._delete_blocked_by(conn, table)):
            self._not_emptied(conn, table, quoted, reason)
            return
        sql = f"DELETE FROM {quoted}" if use_delete else f"TRUNCATE TABLE {quoted}"
        try:
            conn.execute(plain_text(sql))
            conn.commit()
            _log.debug("Limpiada tabla '%s' (%s).", table, "DELETE" if use_delete else "TRUNCATE")
        except SQLAlchemyError as exc:
            conn.rollback()
            if dialect == "sqlite":
                # Si lo que falla es el COMMIT (FK aplazada), SQLAlchemy ya da la transacción por cerrada y SQLite la
                # deja abierta, con la tabla vacía a la vista: se cargaría encima de las filas que siguen ahí
                conn.connection.rollback()
            # Oracle (9.6.0): rechaza TRUNCATE si hay una FK activa hacia la tabla, aunque la hija esté vacía. DELETE sí
            # respeta esa FK. En PostgreSQL no valdría: con los triggers desactivados dejaría hijas huérfanas.
            if not use_delete and dialect in ("mssql", "oracle"):
                self._cleanup_table_delete_fallback(conn, table, quoted, exc)
            else:
                self._cleanup_failed(conn, table, quoted, exc)

    def _cleanup_table_delete_fallback(
        self, conn: Any, table: str, quoted: str, truncate_error: SQLAlchemyError
    ) -> None:
        """Retry DELETE tras TRUNCATE fallido en SQL Server y Oracle (FK de una tabla ajena al volcado)."""
        if reason := self._delete_blocked_by(conn, table, truncate_error):
            self._not_emptied(conn, table, quoted, reason)
            return
        try:
            conn.execute(plain_text(f"DELETE FROM {quoted}"))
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
