"""Resincronización de contadores PK (sequences, identity, auto_increment) tras carga masiva.

Motores soportados:
  - PostgreSQL: setval() sobre la sequence vinculada (SERIAL / GENERATED AS IDENTITY).
  - SQL Server: DBCC CHECKIDENT con RESEED al MAX actual.
  - MariaDB / MySQL: ALTER TABLE AUTO_INCREMENT = MAX + 1.
  - Oracle >= 12c: ALTER SEQUENCE RESTART START WITH MAX + 1
      (sequence localizada via ALL_TAB_IDENTITY_COLS / USER_TAB_IDENTITY_COLS).
  - Oracle < 12c (trigger + sequence manual): status="unsupported".

El contador solo avanza (B-9, 9.5.0): una tabla vacía no se toca y un contador por delante del máximo se deja, para no
volver a dar ids ya usados. ``allow_rewind=True`` lo iguala al máximo; lo usa ``dump`` cuando ha vaciado antes la tabla.
"""

from __future__ import annotations

import logging

from collections.abc import Callable
from typing import Any, ClassVar, Literal

from sqlalchemy import Column, Engine, Table, func, select, text
from sqlalchemy.exc import SQLAlchemyError

from ..._core.sanitize import sanitize_error_message
from ...metadata import facts
from .._models import PKSyncResult
from .sql_quoting import plain_text, quote_identifier as _qi, quote_table as _qt
from .validation import is_identity_pk

_SUPPORTED_DIALECTS = frozenset({"postgresql", "mssql", "mariadb", "mysql", "oracle"})


# ---------------------------------------------------------------------------
# Clase principal
# ---------------------------------------------------------------------------


class PKSequenceSyncer:
    """Sincroniza los contadores PK tras una carga masiva con PKs explícitas.

    Instancia un handler por dialecto y recorre las columnas PK con semántica
    de autoincrement/identity de cada ``Table`` reflejado.

    Ejemplo::

        syncer = PKSequenceSyncer(engine, schema="dbo")
        results = syncer.sync_all(tables)
        for r in results:
            print(r.table_name, r.column_name, r.status, r.max_value)

    Permisos requeridos por motor:

    - **PostgreSQL**: propietario de la tabla o ``SUPERUSER``.
    - **SQL Server**: ``ALTER TABLE`` permission o membresía en ``db_owner``.
    - **MariaDB/MySQL**: ``ALTER`` privilege sobre la tabla.
    - **Oracle >= 12c**: ``SELECT`` en ``ALL_TAB_IDENTITY_COLS`` (disponible por
      defecto) + ``ALTER ANY SEQUENCE`` o ser propietario de la sequence.
    """

    logger: ClassVar[logging.Logger] = logging.getLogger(__name__)

    def __init__(self, engine: Engine, schema: str | None = None, *, allow_rewind: bool = False) -> None:
        self._engine = engine
        self._schema = schema
        self._allow_rewind = allow_rewind
        self._dialect = engine.dialect.name

    # ------------------------------------------------------------------
    # API pública
    # ------------------------------------------------------------------

    def sync_table(self, table: Table) -> list[PKSyncResult]:
        """Sincroniza los contadores de todas las columnas PK con identity/autoincrement."""
        identity_cols = _get_identity_pk_cols(table)
        if not identity_cols:
            return []

        if self._dialect not in _SUPPORTED_DIALECTS:
            return [
                PKSyncResult(
                    table_name=table.name,
                    column_name=col.name,
                    engine_dialect=self._dialect,
                    max_value=None,
                    status="unsupported",
                    error_msg=f"Dialect '{self._dialect}' not supported for PK sequence sync.",
                )
                for col in identity_cols
            ]

        handler: Callable[[Any, Table, Column], PKSyncResult] = self._get_handler()
        results: list[PKSyncResult] = []

        with self._engine.connect() as conn:
            for col in identity_cols:
                try:
                    result = handler(conn, table, col)
                    results.append(result)
                    self.logger.info(
                        "PK sync [%s] %s.%s → %s (max=%s)",
                        self._dialect,
                        table.name,
                        col.name,
                        result.status,
                        result.max_value,
                    )
                except SQLAlchemyError as exc:
                    message = sanitize_error_message(exc)
                    try:
                        conn.rollback()
                    except Exception:  # noqa: BLE001
                        pass
                    results.append(
                        PKSyncResult(
                            table_name=table.name,
                            column_name=col.name,
                            engine_dialect=self._dialect,
                            max_value=None,
                            status="error",
                            error_msg=message,
                        )
                    )
                    self.logger.warning("PK sync error en %s.%s: %s", table.name, col.name, message)

        return results

    def sync_all(self, tables: list[Table]) -> list[PKSyncResult]:
        """Sincroniza los contadores de todas las tablas de la lista."""
        results: list[PKSyncResult] = []
        for table in tables:
            results.extend(self.sync_table(table))
        return results

    # ------------------------------------------------------------------
    # Dispatch por dialecto
    # ------------------------------------------------------------------

    def _get_handler(self) -> Callable[[Any, Table, Column], PKSyncResult]:
        return {
            "postgresql": self._sync_postgresql,
            "mssql": self._sync_mssql,
            "mariadb": self._sync_mariadb,
            "mysql": self._sync_mariadb,
            "oracle": self._sync_oracle,
        }.get(self._dialect, self._sync_unsupported)

    # ------------------------------------------------------------------
    # Handlers por motor
    # ------------------------------------------------------------------

    def _result(
        self,
        table: Table,
        col: Column,
        status: Literal["synced", "skipped", "no_rows", "unsupported"],
        max_value: int | None = None,
        error_msg: str = "",
    ) -> PKSyncResult:
        return PKSyncResult(
            table_name=table.name,
            column_name=col.name,
            engine_dialect=self._dialect,
            max_value=max_value,
            status=status,
            error_msg=error_msg,
        )

    @staticmethod
    def _max_value(conn: Any, col: Column) -> int | None:
        raw = conn.execute(select(func.max(col))).scalar()
        return None if raw is None else int(raw)

    def _sync_postgresql(self, conn: Any, table: Table, col: Column) -> PKSyncResult:
        """PostgreSQL: setval() sobre la sequence vinculada (SERIAL / IDENTITY)."""
        schema = table.schema or self._schema
        # pg_get_serial_sequence analiza el primer argumento como identificador SQL (sin comillas lo pasa a minúsculas):
        # se cita como el dialecto (auditoría de bulk 2026-09-24, hallazgo 5), si no "Orders" se buscaba como orders.
        table_ref = _qt(table.name, schema, self._engine)
        seq_name: str | None = facts.serial_sequence(conn, table_ref, col.name)
        if seq_name is None:
            return self._result(
                table,
                col,
                "skipped",
                error_msg="No sequence found via pg_get_serial_sequence (UUID or natural PK).",
            )
        max_val = self._max_value(conn, col)
        if max_val is None:
            if self._allow_rewind:  # vuelve a su valor inicial
                conn.execute(plain_text(f"ALTER SEQUENCE {seq_name} RESTART"))
                conn.commit()
            return self._result(table, col, "no_rows")
        if self._allow_rewind or facts.sequence_next_value(conn, seq_name) <= max_val:
            # is_called=true → nextval() devuelve max_val + 1
            conn.execute(text("SELECT setval(:seq, :val, true)"), {"seq": seq_name, "val": max_val})
            conn.commit()
        return self._result(table, col, "synced", max_val)

    def _sync_mssql(self, conn: Any, table: Table, col: Column) -> PKSyncResult:
        """SQL Server: DBCC CHECKIDENT con RESEED al MAX actual."""
        if getattr(col, "identity", None) is None:
            # autoincrement=True pero sin propiedad IDENTITY declarativa
            return self._result(
                table,
                col,
                "skipped",
                error_msg="Column has autoincrement=True but no IDENTITY property in metadata.",
            )
        quoted = _qt(table.name, table.schema or self._schema, self._engine)
        max_val = self._max_value(conn, col)
        if max_val is None and not self._allow_rewind:
            return self._result(table, col, "no_rows")
        last_value, before_seed = facts.identity_last_value(conn, quoted)
        reseed: int | None = None
        if max_val is None:
            # Nueva o truncada (last_value nulo): ya empieza en su semilla, y ahí RESEED n daría n, no n + incremento.
            reseed = None if last_value is None else before_seed
        elif self._allow_rewind or last_value is None or last_value < max_val:
            reseed = max_val
        if reseed is not None:
            # DBCC CHECKIDENT requiere el nombre de tabla como literal de texto: se cita cada parte y se escapan las
            # comillas simples embebidas para no romper el literal ni permitir inyección.
            literal = quoted.replace("'", "''")
            conn.execute(plain_text(f"DBCC CHECKIDENT ('{literal}', RESEED, {reseed})"))
            conn.commit()
        return self._result(table, col, "no_rows" if max_val is None else "synced", max_val)

    def _sync_mariadb(self, conn: Any, table: Table, col: Column) -> PKSyncResult:
        """MariaDB/MySQL: ALTER TABLE AUTO_INCREMENT = MAX + 1."""
        quoted_table = _qt(table.name, table.schema or self._schema, self._engine)
        max_val = self._max_value(conn, col)
        status: Literal["synced", "no_rows"] = "no_rows" if max_val is None else "synced"
        next_val = 1 if max_val is None else max_val + 1
        if self._allow_rewind or (max_val is not None and facts.auto_increment_value(conn, quoted_table) < next_val):
            # DDL en InnoDB → commit implícito; el conn.commit() posterior es no-op
            conn.execute(plain_text(f"ALTER TABLE {quoted_table} AUTO_INCREMENT = {next_val}"))
            conn.commit()
        return self._result(table, col, status, max_val)

    def _sync_oracle(self, conn: Any, table: Table, col: Column) -> PKSyncResult:
        """Oracle >= 12c: ``ALTER TABLE … MODIFY (col GENERATED … AS IDENTITY (START WITH n))``."""
        if getattr(col, "identity", None) is None:
            return self._result(
                table,
                col,
                "unsupported",
                error_msg=(
                    "Oracle pre-12c: trigger+sequence pattern has no declarative metadata. "
                    "Resync manually with ALTER SEQUENCE."
                ),
            )
        schema = table.schema or self._schema
        # Nombres como en el catálogo (auditoría de bulk 2026-09-24, hallazgo 5): denormalize_name pasa a mayúsculas los
        # no sensibles a mayúsculas y deja tal cual los creados entre comillas (p.ej. "orders"), que UPPER() no encontraba.
        denormalize = self._engine.dialect.denormalize_name
        catalog_names = (denormalize(table.name), denormalize(col.name), denormalize(schema) if schema else None)
        # Tipo de identity en el catálogo: hay que repetirlo al modificarla (ALWAYS / BY DEFAULT [ON NULL]).
        identity_row = facts.identity_generation(conn, *catalog_names)
        if identity_row is None:
            return self._result(
                table,
                col,
                "unsupported",
                error_msg="Identity column not found in ALL_TAB_IDENTITY_COLS / USER_TAB_IDENTITY_COLS.",
            )
        max_val = self._max_value(conn, col)
        if max_val is None and not self._allow_rewind:
            return self._result(table, col, "no_rows")
        next_val = 1 if max_val is None else max_val + 1
        if not self._allow_rewind:
            # LAST_NUMBER incluye la caché de la secuencia: el contador puede avanzar hasta ella, nunca retroceder.
            bound = facts.identity_sequence_bound(conn, *catalog_names)
            if bound is None:
                self.logger.warning(
                    "PK sync [oracle] %s.%s: la secuencia de la identity no es visible; se usa el máximo de la tabla.",
                    table.name,
                    col.name,
                )
            next_val = max(next_val, bound or 1)
        self._modify_oracle_identity(conn, table, col, schema, identity_row, next_val)
        return self._result(table, col, "no_rows" if max_val is None else "synced", max_val)

    def _modify_oracle_identity(
        self, conn: Any, table: Table, col: Column, schema: str | None, identity_row: tuple[Any, Any], next_val: int
    ) -> None:
        """``ALTER TABLE … MODIFY`` de la identity, conservando su tipo de generación.

        La secuencia de una identity (ISEQ$$_n) no admite ALTER SEQUENCE: ORA-32793 "Cannot alter a system-generated
        sequence" (auditoría de bulk 2026-09-24, hallazgo 9: la sincronización en Oracle siempre acababa en error).
        """
        generation_type, default_on_null = identity_row
        if generation_type == "ALWAYS":
            generated = "ALWAYS"
        elif default_on_null == "YES":
            generated = "BY DEFAULT ON NULL"
        else:
            generated = "BY DEFAULT"
        quoted_table = _qt(table.name, schema, self._engine)
        quoted_col = _qi(col.name, self._engine)
        conn.execute(
            plain_text(
                f"ALTER TABLE {quoted_table} MODIFY ({quoted_col} GENERATED {generated} AS IDENTITY "
                f"(START WITH {next_val}))"
            )
        )
        conn.commit()

    def _sync_unsupported(self, conn: Any, table: Table, col: Column) -> PKSyncResult:
        return self._result(
            table, col, "unsupported", error_msg=f"Dialect '{self._dialect}' not supported for PK sequence sync."
        )


# ---------------------------------------------------------------------------
# Helpers internos
# ---------------------------------------------------------------------------


def _get_identity_pk_cols(table: Table) -> list[Column]:
    """Devuelve las columnas PK con semántica de autoincrement/identity.

    Mismo criterio que ``get_insert_columns`` (``is_identity_pk``), para detectar igual en insert y sync.
    """
    return [col for col in table.primary_key.columns if is_identity_pk(col)]


__all__: list[str] = ["PKSequenceSyncer"]
