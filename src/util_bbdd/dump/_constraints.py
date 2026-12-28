"""Gestión dialect-specific de constraints para volcado de datos.

Soporta: SQL Server (mssql), MariaDB/MySQL, PostgreSQL, Oracle y, desde 11.0.0, SQLite.
Otros dialectos: no-op con advertencia.

Diario (G31 de util_bbdd_web, 4.4.0): en SQL Server, PostgreSQL y Oracle lo desactivado queda desactivado en el
catálogo si el proceso muere a mitad. Con ``journal_path``, ``disable_all`` escribe antes de tocar nada qué va a
desactivar, y :func:`restore_constraints` lo reactiva desde otro proceso. En MariaDB/MySQL la desactivación es de la
sesión (``FOREIGN_KEY_CHECKS``) y muere con ella: no hay diario. En SQLite, igual (``PRAGMA foreign_keys``).
"""

from __future__ import annotations

import json
import logging
import os

from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import Any, ClassVar

from sqlalchemy import Engine, MetaData, Table, event, text
from sqlalchemy.exc import SQLAlchemyError

from util_bbdd._core.exceptions import InvalidArgumentError

from .._core.exceptions import DumpConstraintError
from ..bulk._support.constraints_journal import JOURNAL_FORMAT, JOURNAL_FORMAT_VERSION, write_constraints_journal
from ..bulk._support.dialect import (
    MYSQL_FAMILY,
    disable_table_integrity_sql,
    integrity_restore_sql,
    integrity_states,
    pending_constraints,
)
from ..bulk._support.fk_orphans import orphan_check_sql
from ..connection.sqlite._foreign_keys import foreign_keys_enforced, set_foreign_keys
from ..metadata import facts
from ..metadata.model import Kind, SchemaSnapshot
from ..metadata.source import CatalogSource
from ._models import ConstraintResult
from ._sql_utils import error_message, plain_text, quote_identifier, quote_table

_SUPPORTED_DIALECTS = frozenset({"mssql", "mariadb", "mysql", "oracle", "postgresql", "sqlite"})
#: Motores en los que lo desactivado sobrevive al proceso (catálogo) y que, por tanto, llevan diario.
_JOURNALED_DIALECTS = frozenset({"mssql", "oracle", "postgresql"})
#: Nombre del diario en ``DumpConfig.output_dir``.
JOURNAL_FILENAME = "constraints_journal.json"
#: ``info`` de una conexión de SQLite con las FK apagadas: cuántas veces la ha sacado del pool cada volcado.
_SQLITE_FKS_OFF = "util_bbdd.dump.sqlite_fks_off"
#: ``info`` de una conexión de MariaDB o MySQL que ha salido del pool con ``FOREIGN_KEY_CHECKS = 0``.
_MARIADB_FKS_OFF = "util_bbdd.dump.mariadb_fks_off"


def _sqlite_checkin(dbapi_conn: Any, record: Any) -> None:
    """Listener ``checkin``: enciende las FK de una conexión que apagó el volcado cuando ya nadie las necesita apagadas."""
    uses = record.info.get(_SQLITE_FKS_OFF)
    if dbapi_conn is None or uses is None:  # sin conexión: el pool la descartó
        return
    for owner in list(uses):
        uses[owner] -= 1
        if not uses[owner]:
            del uses[owner]
    if not uses:
        del record.info[_SQLITE_FKS_OFF]
        set_foreign_keys(dbapi_conn, True)


def reactivate_sqlite_foreign_keys(conn: Any) -> bool:
    """Vuelve a activar las FK en ``conn`` (recién sacada del pool) si las apagó el volcado; ``True`` si lo hace.

    Lo usa el vaciado del destino: con las FK apagadas, SQLite dejaría huérfanas las hijas que no se vuelcan. La conexión
    las conserva hasta que vuelve al pool; la carga usa otras, con las FK apagadas.
    """
    if not conn.info.get(_SQLITE_FKS_OFF):
        return False
    set_foreign_keys(conn.connection, True)
    return True


class ConstraintManager:
    """Gestiona la desactivación/reactivación de constraints en el motor destino.

    Usar como context manager garantiza que ``enable_all()`` se llama incluso
    si la carga lanza una excepción. Los resultados quedan en
    ``constraint_results`` tras salir del bloque ``with``.

    Ejemplo::

        mgr = ConstraintManager(target_engine, schema="dbo")
        with mgr:
            mgr.disable_all(tables=load_order)
            # ... cargar datos ...
        print(mgr.constraint_results)
    """

    logger: ClassVar[logging.Logger] = logging.getLogger(__name__)

    def __init__(
        self,
        engine: Engine,
        schema: str | None = None,
        *,
        validate_fks_after: bool = True,
        journal_path: Path | None = None,
    ) -> None:
        self._engine = engine
        self._schema = schema
        self._dialect = engine.dialect.name
        #: Diario de lo desactivado (4.4.0): se escribe antes de desactivar y se borra cuando todo se reactiva.
        self.journal_path: Path | None = journal_path
        # MariaDB/MySQL (v3.3.0, DumpConfig.validate_fks_after): comprobar huérfanos al reactivar FOREIGN_KEY_CHECKS
        self._validate_fks_after = validate_fks_after
        self._tables: list[str] = []
        # Oracle / PostgreSQL: (tabla, nombre_constraint) desactivadas
        self._disabled: list[tuple[str, str]] = []
        # PostgreSQL: tablas con triggers desactivados (para re-activar solo las afectadas)
        self._disabled_pg: list[str] = []
        # SQL Server: tablas con NOCHECK aplicado
        self._nocheck_tables: list[str] = []
        #: Lo que ya no estaba en su estado normal antes de desactivar: tabla → [(nombre, estado)] (D-5, 9.6.0).
        self._previous: dict[str, list[tuple[str, str]]] = {}
        #: PostgreSQL: no se pudieron leer las FK al reactivar, así que no se han validado (DP-11, 11.1.0).
        self._fks_unread = False
        # MariaDB y MySQL: listener ``checkout``; ``None`` si no se ha puesto
        self._mariadb_checkout: Callable[..., None] | None = None
        # SQLite: listener ``checkout``; ``None`` si no se ha puesto
        self._sqlite_owner = object()  # identifica este volcado en ``info``; un ``id()`` se podría repetir
        self._sqlite_checkout: Callable[..., None] | None = None
        # Resultados accesibles tras __exit__
        self.constraint_results: list[ConstraintResult] = []
        # Error general de reactivación (fallo no recuperable en enable_all), accesible tras __exit__
        self.reactivation_error: str | None = None

    # ------------------------------------------------------------------
    # Context manager
    # ------------------------------------------------------------------

    def __enter__(self) -> ConstraintManager:
        return self

    def __exit__(self, exc_type: object, exc_val: object, exc_tb: object) -> None:
        try:
            self.constraint_results = self.enable_all()
        except Exception as exc:  # noqa: BLE001
            # Primera línea saneada, como los error_msg por constraint y tabla (G34, 4.4.0; hasta 4.3.0 el mensaje
            # completo, decisión A-07 de 2026-10-16): sin la sentencia ni sus parámetros. La traza completa va al log.
            self.reactivation_error = error_message(exc)
            self.logger.exception("Error al rehabilitar constraints — la excepción original no se enmascara")

    # ------------------------------------------------------------------
    # API pública
    # ------------------------------------------------------------------

    def disable_all(self, tables: list[str]) -> None:
        """Desactiva constraints en las tablas indicadas del motor destino.

        Los fallos por constraint/tabla individual se degradan a warning (best-effort,
        ver los métodos `_disable_*`); un fallo real que impida desactivar constraints
        en absoluto (p.ej. conexión perdida a mitad de la operación) se relanza como
        `DumpConstraintError` en vez de propagar la excepción cruda de SQLAlchemy.

        Con ``journal_path`` (SQL Server, PostgreSQL y Oracle), escribe el diario antes de desactivar la primera.

        Args:
            tables: Tablas del destino cuyas constraints se desactivan.

        Raises:
            DumpConstraintError: Si falla la desactivación de forma no recuperable o no se puede escribir el diario.
        """
        dialect = self._dialect
        if dialect not in _SUPPORTED_DIALECTS:
            self.logger.warning(
                "Dialect '%s' no soportado para gestión de constraints. Se continúa sin desactivar.", dialect
            )
            return

        self._tables = list(tables)
        try:
            if dialect in MYSQL_FAMILY:
                self._disable_mariadb()
            elif dialect == "mssql":
                self._disable_sqlserver(tables)
            elif dialect == "postgresql":
                self._disable_postgresql(tables)
            elif dialect == "oracle":
                self._disable_oracle(tables)
            elif dialect == "sqlite":
                self._disable_sqlite()
        except SQLAlchemyError as exc:
            raise DumpConstraintError(f"Error desactivando constraints en destino ({dialect}): {exc}") from exc

    def enable_all(self) -> list[ConstraintResult]:
        """Reactiva todas las constraints desactivadas. Retorna resultado por constraint.

        Igual que `disable_all`: fallos por constraint individual se reflejan en el
        `ConstraintResult` correspondiente (status="failed"); un fallo real no
        recuperable se relanza como `DumpConstraintError`.

        Con diario, lo borra si ninguna queda ``"failed"`` y, en PostgreSQL, se han podido leer las FK para validarlas
        (11.1.0); si no (o si se lanza), el diario sigue para reintentar con :func:`restore_constraints`.

        Raises:
            DumpConstraintError: Si falla la reactivación de forma no recuperable.
        """
        dialect = self._dialect
        if dialect not in _SUPPORTED_DIALECTS:
            return []

        try:
            if dialect in MYSQL_FAMILY:
                results = self._enable_mariadb()
            elif dialect == "mssql":
                results = self._enable_sqlserver()
            elif dialect == "postgresql":
                results = self._enable_postgresql()
            elif dialect == "sqlite":
                results = self._enable_sqlite()
            else:
                results = self._enable_oracle()
        except SQLAlchemyError as exc:
            raise DumpConstraintError(f"Error reactivando constraints en destino ({dialect}): {exc}") from exc
        if self.journal_path is not None and not self._fks_unread and not any(r.status == "failed" for r in results):
            self.journal_path.unlink(missing_ok=True)
        return results

    # ------------------------------------------------------------------
    # Diario (G31, 4.4.0)
    # ------------------------------------------------------------------

    def _write_journal(self, *, tables: Sequence[str] = (), constraints: Sequence[tuple[str, str]] = ()) -> None:
        """Escribe el diario (atómico: fichero temporal + ``os.replace``) antes de desactivar nada."""
        path = self.journal_path
        if path is None or self._dialect not in _JOURNALED_DIALECTS:
            return
        server, database = self._server_identity()
        try:
            write_constraints_journal(
                path,
                dialect=self._dialect,
                schema=self._schema,
                tables=tables,
                constraints=constraints,
                previous_states=[(t, name, state) for t, states in self._previous.items() for name, state in states],
                server=server,
                database=database,
            )
        except OSError as exc:
            raise DumpConstraintError(f"No se pudo escribir el diario de constraints {path}: {exc}") from exc

    def _server_identity(self) -> tuple[str | None, str | None]:
        """``(servidor, base de datos)`` del destino; ``None`` lo que no se pueda saber."""
        try:
            with self._engine.connect() as conn:
                return facts.server_identity(conn)
        except SQLAlchemyError as exc:
            self.logger.warning("No se pudo leer en qué servidor y base están las constraints: %s", error_message(exc))
            return None, None

    def _check_same_database(self, data: Mapping[str, Any], journal: Path) -> None:
        """El diario se escribió en la base de datos del engine (DP-12, 11.1.0); lo que no se sepa no se compara.

        En otra base con las mismas tablas, restaurar no haría nada y borraría el diario: la primera se quedaría con las
        constraints desactivadas.
        """
        expected = (data.get("server"), data.get("database"))
        if expected == (None, None):
            return  # diario anterior a la 11.1.0
        current = self._server_identity()
        if all(a is None or b is None or a == b for a, b in zip(expected, current, strict=True)):
            return
        raise InvalidArgumentError(
            f"El diario {journal} es de la base {expected[1]} ({expected[0]}) y el engine está en {current[1]} "
            f"({current[0]}): no se ha cambiado nada. Si es la misma con otro nombre, usa check_database=False",
            code="DUMP_JOURNAL_DATABASE_MISMATCH",
            params={
                "journal": str(journal),
                "journal_server": expected[0],
                "journal_database": expected[1],
                "engine_server": current[0],
                "engine_database": current[1],
            },
        )

    @classmethod
    def from_journal(cls, engine: Engine, journal: Path, *, check_database: bool = True) -> ConstraintManager:
        """Gestor con el estado de un diario, listo para :meth:`enable_all` (lo usa :func:`restore_constraints`).

        Raises:
            ValueError: Si el fichero no es un diario válido, es de otro motor que ``engine`` o, con ``check_database``,
                de otra base de datos.
            OSError: Si no se puede leer.
        """
        try:
            data = json.loads(journal.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            raise InvalidArgumentError(
                f"{journal} no es un diario de constraints (JSON no válido): {exc}",
                code="DUMP_JOURNAL_INVALID",
                params={"journal": str(journal), "error": str(exc)},
            ) from exc
        dialect, schema, tables, constraints = cls._parse_journal(data, journal)
        if dialect != engine.dialect.name:
            raise InvalidArgumentError(
                f"El diario {journal} es de {dialect} y el engine es {engine.dialect.name}",
                code="DUMP_JOURNAL_ENGINE_MISMATCH",
                params={"journal": str(journal), "journal_dialect": dialect, "engine_dialect": engine.dialect.name},
            )
        manager = cls(engine, schema, journal_path=journal)
        if check_database:
            manager._check_same_database(data, journal)
        manager._tables = tables
        manager._nocheck_tables = tables if dialect == "mssql" else []
        manager._disabled_pg = tables if dialect == "postgresql" else []
        manager._disabled = constraints
        for table, name, state in cls._previous_states(data, journal):
            manager._previous.setdefault(table, []).append((name, state))
        return manager

    @staticmethod
    def _previous_states(data: Mapping[str, Any], journal: Path) -> list[tuple[str, str, str]]:
        """``previous_states`` de un diario (9.6.0); vacío en los de versiones anteriores."""
        rows = data.get("previous_states", [])
        if not isinstance(rows, list) or not all(
            isinstance(r, list) and len(r) == 3 and all(isinstance(x, str) for x in r) for r in rows
        ):
            raise InvalidArgumentError(
                f"{journal} no es un diario de constraints válido: previous_states",
                code="DUMP_JOURNAL_INVALID",
                params={"journal": str(journal), "error": "previous_states"},
            )
        return [(r[0], r[1], r[2]) for r in rows]

    def _table(self, name: str) -> Table:
        return Table(name, MetaData(), schema=self._schema)

    def _read_previous(self, conn: Any, tables: Sequence[str]) -> None:
        """Anota lo que ya estaba desactivado o sin validar en ``tables``; si no se puede leer, se avisa (D-5, 9.6.0)."""
        for table in tables:
            try:
                states = integrity_states(conn, self._engine.dialect, self._table(table))
            except SQLAlchemyError as exc:
                conn.rollback()
                self.logger.warning(
                    "'%s': no se pudo leer qué estaba ya desactivado; se activará todo al terminar: %s", table, exc
                )
                continue
            if states:
                self._previous[table] = states

    def _restore_table(self, conn: Any, table: str) -> None:
        """Devuelve la integridad de ``table`` a como estaba antes del volcado."""
        states = self._previous.get(table, [])
        for sql in integrity_restore_sql(conn, self._engine.dialect, self._table(table), states):
            conn.execute(plain_text(sql))

    def _unvalidated_before(self, table: str) -> list[ConstraintResult]:
        """Constraints que ya estaban sin validar: siguen así y no cuentan como fallo."""
        return [
            ConstraintResult(
                table, name, self._dialect, "unverified", "Ya estaba sin validar antes del volcado y sigue así."
            )
            for name, state in self._previous.get(table, [])
            if state == "N"
        ]

    @staticmethod
    def _parse_journal(data: Any, journal: Path) -> tuple[str, str | None, list[str], list[tuple[str, str]]]:
        """Valida el contenido de un diario: ``(dialect, schema, tables, constraints)``; si no, ``ValueError``."""

        def invalid(reason: str) -> ValueError:
            return ValueError(f"{journal} no es un diario de constraints válido: {reason}")

        if not isinstance(data, dict) or data.get("format") != JOURNAL_FORMAT:
            raise invalid(f"falta format={JOURNAL_FORMAT!r}")
        if data.get("format_version") != JOURNAL_FORMAT_VERSION:
            raise invalid(f"format_version {data.get('format_version')!r} no soportado")
        dialect, schema = data.get("dialect"), data.get("schema")
        if dialect not in _JOURNALED_DIALECTS:
            raise invalid(f"motor {dialect!r} sin diario")
        if schema is not None and not isinstance(schema, str):
            raise invalid("schema debe ser texto o null")
        tables = data.get("tables", [])
        if not isinstance(tables, list) or not all(isinstance(t, str) for t in tables):
            raise invalid("tables debe ser una lista de nombres")
        pairs = data.get("constraints", [])
        if not isinstance(pairs, list) or not all(
            isinstance(p, list) and len(p) == 2 and all(isinstance(x, str) for x in p) for p in pairs
        ):
            raise invalid("constraints debe ser una lista de [tabla, constraint]")
        return dialect, schema, tables, [(p[0], p[1]) for p in pairs]

    # ------------------------------------------------------------------
    # MariaDB / MySQL  (event listener sobre el engine pool)
    # ------------------------------------------------------------------

    @staticmethod
    def _exec_session_var(dbapi_conn: Any, sql: str) -> None:
        """Ejecuta una sentencia SET de sesión sobre la conexión DBAPI cruda.

        PD-09 (performance-audit de dump 2026-09-25): una conexión invalidada (p. ej. tras un error en la carga) vuelve al
        pool con ``dbapi_conn=None``; el ``AttributeError`` de ``None.cursor()`` sustituía a la excepción original. No hay
        nada que restaurar: el pool descarta esa conexión y no se reutiliza con ``FOREIGN_KEY_CHECKS = 0``.
        """
        if dbapi_conn is None:
            return
        cursor = dbapi_conn.cursor()
        try:
            cursor.execute(sql)
        finally:
            cursor.close()

    @staticmethod
    def _mariadb_checkin(dbapi_conn: Any, record: Any) -> None:
        """Listener ``checkin``: vuelve a activar las FK de una conexión que salió del pool con ellas apagadas."""
        if record.info.pop(_MARIADB_FKS_OFF, False):
            ConstraintManager._exec_session_var(dbapi_conn, "SET SESSION FOREIGN_KEY_CHECKS = 1")

    def _disable_mariadb(self) -> None:
        """Apaga las FK de cada conexión al salir del pool y las enciende al volver.

        Vale también para las conexiones ya creadas y, a diferencia de ``dispose()``, no cierra las que estén en uso.
        """

        def _fk_off(dbapi_conn: Any, record: Any, _proxy: Any) -> None:
            record.info[_MARIADB_FKS_OFF] = True
            self._exec_session_var(dbapi_conn, "SET SESSION FOREIGN_KEY_CHECKS = 0")

        self._mariadb_checkout = _fk_off
        if not event.contains(self._engine, "checkin", self._mariadb_checkin):
            event.listen(self._engine, "checkin", self._mariadb_checkin)
        event.listen(self._engine, "checkout", _fk_off)

    def _enable_mariadb(self) -> list[ConstraintResult]:
        """Deja de apagarlas y comprueba las tablas volcadas.

        El listener de devolución se queda, uno por Engine: otro hilo puede tener una conexión que salió durante el volcado.
        """
        if self._mariadb_checkout is None:
            return []
        event.remove(self._engine, "checkout", self._mariadb_checkout)
        self._mariadb_checkout = None
        if self._validate_fks_after:
            return self._validate_fks_mariadb()
        # MariaDB no valida integridad retroactiva al reactivar FK checks
        return [
            ConstraintResult(
                table_name="*",
                constraint_name="FOREIGN_KEY_CHECKS",
                dialect=self._dialect,
                status="unverified",
                error_msg="MariaDB no valida integridad retroactiva al reactivar FK checks.",
            ),
        ]

    # ------------------------------------------------------------------
    # SQLite  (PRAGMA foreign_keys por conexión, 11.0.0)
    # ------------------------------------------------------------------

    def _disable_sqlite(self) -> None:
        """Apaga las FK de cada conexión al salir del pool y las enciende al volver, solo si las tenía activas.

        Un Engine que no las comprueba se queda como está. El estado va en ``info`` de cada conexión, por volcado: otro
        a la vez en el mismo Engine también las necesita apagadas hasta que termine. Se cuentan las salidas porque
        ``StaticPool`` entrega la misma conexión a varios a la vez; como solo avisa de la primera devolución,
        :meth:`_enable_sqlite` enciende las que queden.
        """
        with self._engine.connect() as conn:
            if not conn.info.get(_SQLITE_FKS_OFF):  # apagadas por otro volcado: al terminar se vuelven a comprobar
                raw = conn.connection  # sin pasar por SQLAlchemy: un evento ``begin`` abriría una transacción
                if not foreign_keys_enforced(raw):
                    return
                set_foreign_keys(raw, False)
                if foreign_keys_enforced(raw):
                    self.logger.warning(
                        "SQLite no deja apagar las claves foráneas (¿Engine con autocommit=False?): se comprueban durante la carga"
                    )
                    return
                set_foreign_keys(raw, True)
        owner = self._sqlite_owner

        def _fk_off(dbapi_conn: Any, record: Any, _proxy: Any) -> None:
            uses = record.info.get(_SQLITE_FKS_OFF)
            if uses is None:
                if not foreign_keys_enforced(dbapi_conn):
                    return
                uses = record.info[_SQLITE_FKS_OFF] = {}
                set_foreign_keys(dbapi_conn, False)
            uses[owner] = uses.get(owner, 0) + 1

        self._sqlite_checkout = _fk_off
        if not event.contains(self._engine, "checkin", _sqlite_checkin):
            event.listen(self._engine, "checkin", _sqlite_checkin)
        event.listen(self._engine, "checkout", _fk_off)
        with self._engine.connect() as conn:
            if foreign_keys_enforced(conn.connection):
                # Con ``:memory:``, un hilo que ya tiene la conexión fuera la recibe otra vez sin pasar por ``checkout``
                self.logger.warning(
                    "Este hilo ya tenía abierta una conexión del Engine de SQLite: las claves foráneas se comprueban durante la carga. "
                    "Ciérrala antes del volcado"
                )

    def _enable_sqlite(self) -> list[ConstraintResult]:
        """Deja de apagarlas y busca filas huérfanas en las tablas volcadas (``PRAGMA foreign_key_check``).

        El listener de devolución se queda, uno por Engine: otro hilo puede tener una conexión que salió durante el volcado.
        """
        if self._sqlite_checkout is None:
            return []
        event.remove(self._engine, "checkout", self._sqlite_checkout)
        self._sqlite_checkout = None
        results: list[ConstraintResult] = []
        with self._engine.connect() as conn:
            uses = conn.info.get(_SQLITE_FKS_OFF)
            if uses is not None:
                uses.pop(self._sqlite_owner, None)  # ``StaticPool``: la conexión no ha llegado a volver al pool
                if not uses:
                    del conn.info[_SQLITE_FKS_OFF]
                    set_foreign_keys(conn.connection, True)
            for table in self._tables:
                try:
                    keys = facts.foreign_key_orphans(conn, self._schema, table)
                except SQLAlchemyError as exc:
                    results.append(
                        ConstraintResult(table, "FOREIGN KEY", self._dialect, "unverified", error_message(exc))
                    )
                    self._rollback_quietly(conn)
                    continue
                for key in keys:
                    name = f"FOREIGN KEY ({', '.join(key.columns)})"
                    if not key.rows:
                        results.append(ConstraintResult(table, name, self._dialect, "enabled"))
                        continue
                    msg = f"Hay {key.rows} filas en '{table}' sin fila referenciada en '{key.parent}' ({name})."
                    self.logger.warning(msg)
                    results.append(ConstraintResult(table, name, self._dialect, "failed", msg))
        return results

    # ------------------------------------------------------------------
    # SQL Server  (NOCHECK / WITH CHECK por tabla — catalog-level)
    # ------------------------------------------------------------------

    def _disable_sqlserver(self, tables: list[str]) -> None:
        self._nocheck_tables = list(tables)
        if not tables:
            return
        with self._engine.connect() as conn:
            self._read_previous(conn, tables)
        self._write_journal(tables=tables)
        with self._engine.begin() as conn:
            for table in tables:
                conn.execute(plain_text(disable_table_integrity_sql("mssql", self._qt(table))))

    def _enable_sqlserver(self) -> list[ConstraintResult]:
        results: list[ConstraintResult] = []
        with self._engine.connect() as conn:
            for table in self._nocheck_tables:
                try:
                    self._restore_table(conn, table)
                    conn.commit()
                    results.append(
                        ConstraintResult(
                            table_name=table,
                            constraint_name="ALL",
                            dialect=self._dialect,
                            status="enabled",
                        ),
                    )
                    results.extend(self._unvalidated_before(table))
                except SQLAlchemyError as exc:
                    self._rollback_quietly(conn)
                    results.extend(self._enable_one_by_one(conn, table, error_message(exc)))
        return results

    def _enable_one_by_one(self, conn: Any, table: str, error: str) -> list[ConstraintResult]:
        """SQL Server: activa por separado las constraints de ``table`` cuando ha fallado activarlas juntas (11.2.0).

        Una fila que incumple una sola las dejaba todas desactivadas. Si no se puede leer cuáles son, el fallo es de ``ALL``.
        """
        failed_all = [ConstraintResult(table, "ALL", self._dialect, "failed", error)]
        try:
            pending = pending_constraints(conn, self._engine.dialect, self._table(table), self._previous.get(table, []))
        except SQLAlchemyError as exc:
            self._rollback_quietly(conn)
            self.logger.warning("'%s': no se pudo leer qué constraints siguen desactivadas: %s", table, exc)
            return failed_all
        results: list[ConstraintResult] = []
        for name, sql in pending:
            try:
                conn.execute(plain_text(sql))
                conn.commit()
            except SQLAlchemyError as exc:
                self._rollback_quietly(conn)
                results.append(ConstraintResult(table, name, self._dialect, "failed", error_message(exc)))
            else:
                results.append(ConstraintResult(table, name, self._dialect, "enabled"))
        if not results:
            return failed_all
        unvalidated = self._unvalidated_before(table)
        names = {r.constraint_name for r in unvalidated}
        return [r for r in results if r.status == "failed" or r.constraint_name not in names] + unvalidated

    # ------------------------------------------------------------------
    # PostgreSQL  (DISABLE TRIGGER ALL — catalog-level, requiere OWNER)
    # ------------------------------------------------------------------

    def _disable_postgresql(self, tables: list[str]) -> None:
        self._disabled_pg = []
        if tables:
            with self._engine.connect() as conn:
                self._read_previous(conn, tables)
            self._write_journal(tables=tables)
        with self._engine.connect() as conn:
            for table in tables:
                try:
                    conn.execute(plain_text(disable_table_integrity_sql("postgresql", self._qt(table))))
                    conn.commit()
                    self._disabled_pg.append(table)
                except SQLAlchemyError as exc:
                    conn.rollback()
                    self.logger.warning("No se pudo deshabilitar triggers en '%s' (¿falta permiso?): %s", table, exc)

    def _enable_postgresql(self) -> list[ConstraintResult]:
        results: list[ConstraintResult] = []
        # Usar solo las tablas que fueron desactivadas (no todas las del schema)
        tables = list(self._disabled_pg)
        snapshot = self._snapshot({Kind.FOREIGN_KEYS}, tables) if tables else None
        self._fks_unread = bool(tables) and snapshot is None
        # Tablas donde ENABLE TRIGGER falló — no intentar VALIDATE CONSTRAINT en ellas (C3)
        failed_trigger: set[str] = set()

        with self._engine.connect() as conn:
            # Fase A: reactivar triggers
            for table in tables:
                try:
                    self._restore_table(conn, table)
                    conn.commit()
                except SQLAlchemyError as exc:
                    conn.rollback()
                    failed_trigger.add(table)
                    self.logger.warning("Error reactivando triggers en '%s': %s", table, exc)
                    # 9.6.0: antes solo iba al log y el diario se borraba con los triggers aún desactivados.
                    results.append(ConstraintResult(table, "TRIGGERS", self._dialect, "failed", error_message(exc)))

            # Fase B: validar FKs usando savepoints para aislar errores por constraint
            for table in tables:
                if table in failed_trigger:
                    continue
                if snapshot is None:
                    results.append(
                        ConstraintResult(
                            table, "FOREIGN KEYS", self._dialect, "unverified", "No se pudieron leer las FK."
                        )
                    )
                    continue
                unvalidated = self._unvalidated_before(table)
                results.extend(unvalidated)
                skip = {r.constraint_name for r in unvalidated}
                fks = [{"name": fk.name} for fk in snapshot.foreign_keys(table) if fk.name not in skip]
                self._validate_fks_pg(conn, table, fks, results)
            conn.commit()
        return results

    def _validate_fks_pg(
        self,
        conn: Any,
        table: str,
        fks: Sequence[Mapping[str, Any]],
        results: list[ConstraintResult],
    ) -> None:
        """Valida cada FK de una tabla PostgreSQL con savepoints para aislar fallos."""
        for fk in fks:
            fk_name: str | None = fk.get("name")
            if not fk_name:
                continue
            try:
                conn.execute(text("SAVEPOINT sp_validate"))
                conn.execute(
                    plain_text(f"ALTER TABLE {self._qt(table)} VALIDATE CONSTRAINT {self._qi(fk_name)}"),
                )
                orphan_msg = self._find_fk_orphan_pg(conn, table, fk_name)
                conn.execute(text("RELEASE SAVEPOINT sp_validate"))
                if orphan_msg is not None:
                    results.append(
                        ConstraintResult(
                            table_name=table,
                            constraint_name=fk_name,
                            dialect=self._dialect,
                            status="failed",
                            error_msg=orphan_msg,
                        ),
                    )
                    continue
                results.append(
                    ConstraintResult(
                        table_name=table,
                        constraint_name=fk_name,
                        dialect=self._dialect,
                        status="enabled",
                    ),
                )
            except SQLAlchemyError as exc:
                conn.execute(text("ROLLBACK TO SAVEPOINT sp_validate"))
                results.append(
                    ConstraintResult(
                        table_name=table,
                        constraint_name=fk_name,
                        dialect=self._dialect,
                        status="failed",
                        error_msg=error_message(exc),
                    ),
                )

    # Definición de una FK desde el catálogo (tabla referenciada y columnas citadas); SQL en metadata/postgresql (Regla #1).
    def _find_fk_orphan_pg(self, conn: Any, table: str, fk_name: str) -> str | None:
        """Busca una fila de ``table`` que incumpla la FK ``fk_name``; devuelve el mensaje de error o ``None``.

        PD-04 (performance-audit de dump 2026-09-25): ``DISABLE TRIGGER ALL`` no marca la FK como ``NOT VALID``, así que
        ``VALIDATE CONSTRAINT`` no comprueba nada y una fila huérfana cargada con los triggers desactivados pasaba como
        ``enabled``. Semántica ``MATCH SIMPLE`` (la de por defecto): una fila con alguna columna de la FK a NULL cumple.
        """
        definition = facts.foreign_key_definition(conn, self._qt(table), fk_name)
        if definition is None or not definition[1] or not definition[2]:
            return None
        parent, child_cols, parent_cols = definition
        not_null = " AND ".join(f"c.{col} IS NOT NULL" for col in child_cols)
        match = " AND ".join(f"p.{pcol} = c.{ccol}" for ccol, pcol in zip(child_cols, parent_cols, strict=True))
        orphan = conn.execute(
            plain_text(
                f"SELECT 1 FROM {self._qt(table)} c WHERE {not_null} "
                f"AND NOT EXISTS (SELECT 1 FROM {parent} p WHERE {match}) LIMIT 1"
            )
        ).first()
        if orphan is None:
            return None
        return (
            f"Hay filas en '{table}' que no cumplen la FK '{fk_name}' (sin fila referenciada en {parent}); se "
            "cargaron con los triggers desactivados. La FK sigue marcada como válida en el catálogo."
        )

    # ------------------------------------------------------------------
    # Oracle  (DISABLE/ENABLE VALIDATE por constraint — catalog-level)
    # ------------------------------------------------------------------

    def _disable_oracle(self, tables: list[str]) -> None:
        self._disabled = []
        snapshot = self._snapshot({Kind.FOREIGN_KEYS, Kind.CHECKS, Kind.UNIQUES}, tables)
        # Nombres como los da la reflexión de SQLAlchemy (Oracle: minúsculas si no se crearon entre comillas), para que
        # quote_identifier los cite igual que antes.
        normalize = self._engine.dialect.normalize_name
        planned: list[tuple[str, str]] = []
        for table in tables:
            if snapshot is None:
                break
            names: list[str] = [fk.name for fk in snapshot.foreign_keys(table) if fk.name]
            names.extend(
                c.name
                for c in snapshot.checks(table)
                if c.name and not c.name.upper().startswith("SYS_C")  # filtrar constraints de sistema Oracle
            )
            names.extend(u.name for u in snapshot.uniques(table) if u.name)
            planned.extend((table, str(normalize(n))) for n in names)
        planned = self._without_previously_disabled(planned)
        if planned:
            self._write_journal(constraints=planned)

        with self._engine.connect() as conn:
            for table, name in planned:
                try:
                    conn.execute(plain_text(f"ALTER TABLE {self._qt(table)} DISABLE CONSTRAINT {self._qi(name)}"))
                    self._disabled.append((table, name))
                except SQLAlchemyError as exc:
                    self.logger.warning("No se pudo deshabilitar '%s.%s': %s", table, name, exc)
            conn.commit()

    def _without_previously_disabled(self, planned: list[tuple[str, str]]) -> list[tuple[str, str]]:
        """Oracle: ``planned`` sin las que ya estaban desactivadas; anota las que estaban sin validar (D-5, 9.6.0)."""
        dialect = self._engine.dialect

        def stored(name: str) -> str:
            return str(dialect.denormalize_name(name))

        schema = stored(self._schema) if self._schema else None
        disabled: dict[str, set[str]] = {}
        with self._engine.connect() as conn:
            for table in dict.fromkeys(t for t, _name in planned):
                try:
                    disabled[table] = facts.disabled_constraints(conn, schema, stored(table))
                    names = facts.unvalidated_constraints(conn, schema, stored(table), "oracle")
                except SQLAlchemyError as exc:
                    self.logger.warning("'%s': no se pudo leer qué estaba ya desactivado: %s", table, exc)
                    continue
                if names:
                    self._previous[table] = [(str(dialect.normalize_name(n)), "N") for n in names]
        already = [pair for pair in planned if stored(pair[1]) in disabled.get(pair[0], set())]
        if already:
            self.logger.warning(
                "Ya estaban desactivadas antes del volcado y seguirán así: %s",
                ", ".join(f"{t}.{n}" for t, n in already),
            )
        return [pair for pair in planned if pair not in already]

    def _enable_oracle(self) -> list[ConstraintResult]:
        results: list[ConstraintResult] = []
        with self._engine.connect() as conn:
            # Al revés que al desactivar: una UNIQUE solo se pudo desactivar después de las FK que la usan, y esas no se
            # pueden reactivar antes que ella (11.2.0). Vale también para los diarios de versiones anteriores.
            for table, constraint_name in reversed(self._disabled):
                unvalidated = (constraint_name, "N") in self._previous.get(table, [])
                mode = "NOVALIDATE" if unvalidated else "VALIDATE"
                try:
                    conn.execute(
                        plain_text(
                            f"ALTER TABLE {self._qt(table)} ENABLE {mode} CONSTRAINT {self._qi(constraint_name)}"
                        ),
                    )
                    conn.commit()
                    if unvalidated:
                        results.extend(
                            r for r in self._unvalidated_before(table) if r.constraint_name == constraint_name
                        )
                        continue
                    results.append(
                        ConstraintResult(
                            table_name=table,
                            constraint_name=constraint_name,
                            dialect=self._dialect,
                            status="enabled",
                        ),
                    )
                except SQLAlchemyError as exc:
                    conn.rollback()
                    results.append(
                        ConstraintResult(
                            table_name=table,
                            constraint_name=constraint_name,
                            dialect=self._dialect,
                            status="failed",
                            error_msg=error_message(exc),
                        ),
                    )
        results.reverse()
        return results

    def _validate_fks_mariadb(self) -> list[ConstraintResult]:
        """``validate_fks_after``: un ``NOT EXISTS`` por FK de las tablas volcadas (``bulk/_support/fk_orphans.py``)."""
        snapshot = self._snapshot({Kind.FOREIGN_KEYS}, self._tables)
        if snapshot is None:
            return [
                ConstraintResult("*", "FOREIGN_KEY_CHECKS", self._dialect, "unverified", "No se pudieron leer las FK.")
            ]
        prep = self._engine.dialect.identifier_preparer
        results: list[ConstraintResult] = []
        with self._engine.connect() as conn:
            for table in self._tables:
                for fk in snapshot.foreign_keys(table):
                    spec = {
                        "constrained_columns": list(fk.columns),
                        "referred_schema": fk.ref_schema,
                        "referred_table": fk.ref_table,
                        "referred_columns": list(fk.ref_columns),
                    }
                    sql = orphan_check_sql(self._dialect, prep, self._qt(table), spec)
                    if sql is None:
                        continue
                    name = fk.name or "?"
                    try:
                        orphan = conn.execute(plain_text(sql)).first()
                    except SQLAlchemyError as exc:
                        results.append(
                            ConstraintResult(table, name, self._dialect, "unverified", self._orphan_check_error(exc))
                        )
                        # Sin rollback, una conexión perdida deja las FK siguientes en «Can't reconnect until invalid
                        # transaction is rolled back» sin comprobarse (hotfix 9.2.0); con él, la siguiente reconecta.
                        self._rollback_quietly(conn)
                        continue
                    if orphan is None:
                        results.append(ConstraintResult(table, name, self._dialect, "enabled"))
                        continue
                    msg = f"Hay filas en '{table}' sin fila referenciada en '{fk.ref_table}' (FK '{name}')."
                    self.logger.warning(msg)
                    results.append(ConstraintResult(table, name, self._dialect, "failed", msg))
        return results

    @staticmethod
    def _orphan_check_error(exc: SQLAlchemyError) -> str:
        """Mensaje de una comprobación de huérfanos fallida; si se perdió la conexión, la causa probable y qué hacer."""
        message = error_message(exc)
        if not getattr(exc, "connection_invalidated", False):
            return message
        return (
            f"{message}. La comprobación de huérfanos tardó más que el read_timeout de la conexión (30 s por defecto "
            "en MariaDB/MySQL): súbelo en conn_params (read_timeout) o comprueba esta FK a mano con un NOT EXISTS."
        )

    def _rollback_quietly(self, conn: Any) -> None:
        """``rollback()`` tras un error para que la conexión vuelva a ser usable; si falla, solo se registra."""
        try:
            conn.rollback()
        except SQLAlchemyError as exc:
            self.logger.warning("No se pudo deshacer la comprobación de huérfanos fallida: %s", exc)

    # ------------------------------------------------------------------
    # Helpers de quoting
    # ------------------------------------------------------------------

    def _snapshot(self, kinds: set[Kind], tables: list[str]) -> SchemaSnapshot | None:
        """Metadatos ``kinds`` de ``tables`` del destino, una consulta por tipo (ADR-003, D2); ``None`` si no se puede."""
        try:
            return CatalogSource.from_engine(self._engine).snapshot(self._schema, kinds=kinds, tables=tables)
        except Exception as exc:  # motor sin catálogo, engine simulado o sin permisos
            self.logger.warning("No se pudieron leer las constraints del destino: %s", exc)
            return None

    def _qi(self, name: str) -> str:
        """Quoted identifier según el dialect del engine destino."""
        return quote_identifier(name, self._engine)

    def _qt(self, table: str) -> str:
        """Tabla quoted con prefijo de schema opcional."""
        return quote_table(table, self._schema, self._engine)


def restore_constraints(
    engine: Engine, journal: str | os.PathLike[str], *, check_database: bool = True
) -> list[ConstraintResult]:
    """Reactiva lo que dejó desactivado un volcado interrumpido, a partir de su diario (G31 de util_bbdd_web, 4.4.0).

    Si el proceso de ``DumpOrchestrator.run()`` muere con las constraints desactivadas (SQL Server, PostgreSQL, Oracle),
    queda ``constraints_journal.json`` en ``DumpConfig.output_dir``. Esta función reactiva cada tabla o constraint del
    diario como lo haría el volcado al terminar (``ConstraintManager.enable_all``) y borra el diario si ninguna falla.
    Es idempotente: reactivar lo ya activo no hace nada, y sin diario (ya restaurado) devuelve ``[]``.

    Args:
        engine: Engine del destino del volcado (mismo motor que el diario).
        journal: Ruta del diario.
        check_database: Comprueba que ``engine`` está en el servidor y la base donde se escribió el diario (11.1.0).
            ``False`` si es la misma base y ha cambiado de nombre o de servidor. Un diario anterior a la 11.1.0 no lo
            lleva anotado y no se comprueba.

    Returns:
        Resultado por tabla o constraint; las ``"failed"`` (p. ej. filas que incumplen una FK) dejan el diario para
        reintentar tras corregir los datos. En PostgreSQL también lo dejan las ``"unverified"`` de ``FOREIGN KEYS``: los
        triggers están activos, pero no se pudieron leer las FK para validarlas.

    Raises:
        ValueError: Si el fichero no es un diario válido, es de otro motor o de otra base de datos
            (``DUMP_JOURNAL_DATABASE_MISMATCH``); no se cambia nada.
        DumpConstraintError: Si falla la reactivación de forma no recuperable (p. ej. conexión perdida).

    Example:
        >>> from util_bbdd.dump import restore_constraints
        >>> results = restore_constraints(target_engine, "salida/constraints_journal.json")  # doctest: +SKIP
        >>> [r.status for r in results]  # doctest: +SKIP
        ['enabled', 'enabled']
    """
    path = Path(journal)
    if not path.exists():
        return []
    return ConstraintManager.from_journal(engine, path, check_database=check_database).enable_all()
