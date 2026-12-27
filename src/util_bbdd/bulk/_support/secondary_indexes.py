"""Desactivación y restauración de índices durante una carga: estrategia común de bulk y dump.

Modos (``IndexMode``):

- ``"secondary"`` (3.2.0): índices secundarios **no únicos** (``metadata.facts.secondary_nonunique_indexes``).
- ``"all"`` (3.3.0): además, índices únicos y PK/UNIQUE (``facts.unique_indexes``), con las FK que los referencian
  (``facts.inbound_foreign_keys``). La unicidad no se comprueba durante la carga: solo para datos ya validados.

DDL por motor:

- SQL Server: ``ALTER INDEX … DISABLE`` → ``REBUILD`` (NONCLUSTERED; nunca el clustered). En ``"all"``, el motor
  deshabilita las FK que referencian un índice deshabilitado; se reactivan con ``WITH CHECK CHECK CONSTRAINT``.
- Oracle: ``ALTER INDEX … UNUSABLE`` → ``REBUILD`` (el DDL confirma la transacción). En ``"all"``, PK/UNIQUE con
  ``DISABLE CONSTRAINT … CASCADE`` → ``ENABLE VALIDATE`` y después las FK entrantes; nunca la PK de una IOT. Los índices
  únicos sin constraint (``UNUSABLE`` haría fallar el INSERT con ORA-01502), desde 4.0.0: ``DROP INDEX`` → su
  ``DBMS_METADATA.GET_DDL`` (el DDL se loguea antes de borrar); si no se puede obtener (p. ej. sin privilegios de
  catálogo sobre otro esquema), no se tocan y salen en los resultados como ``"skipped"``.
- PostgreSQL: ``DROP INDEX`` → su ``pg_get_indexdef`` con ``IF NOT EXISTS`` (el DDL se loguea antes de borrar). En
  ``"all"``, primero se borran las FK entrantes, después PK/UNIQUE (``pg_get_constraintdef``) e índices únicos; se
  recrean al revés y las FK con ``NOT VALID`` + ``VALIDATE CONSTRAINT``.
- MariaDB/MySQL: MyISAM/Aria, ``DISABLE KEYS`` → ``ENABLE KEYS``; InnoDB, ``DROP INDEX`` → un solo
  ``ALTER TABLE … ADD INDEX …`` por tabla (una pasada); nunca los que usa o referencia una FK ni la PK (el clustered).

Lo planifica :class:`SecondaryIndexPlanner` y lo ejecuta :class:`IndexDdlRunner`, sobre la conexión que se le pase:
``dump.IndexManager`` y ``ParallelBulkLoader`` con una propia y un commit por sentencia; ``BulkCrud.maintenance_scope``
con la de su sesión y un savepoint por sentencia (SQL Server y PostgreSQL). Un paso que falla no detiene a los demás y
se restaura todo lo que se desactivó. Solo se tocan las PK/UNIQUE **activas** al planificar: una que ya desactivó la
ruta de constraints (UNIQUE de Oracle con ``disable_constraints``) queda a cargo de esa ruta.
Medición: ``.ai/sessions/2026-10-18b-index-modes-bulk-dump/03_G0_MEDICION.md``.
"""

from __future__ import annotations

import logging

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any, Literal

from sqlalchemy import Engine, text
from sqlalchemy.exc import SQLAlchemyError

from util_bbdd._core.exceptions import InvalidArgumentError

from ..._core.sanitize import sanitize_error_message
from ...metadata import facts
from .._models import IndexActionResult
from .dialect import MYSQL_FAMILY

#: Modos de gestión de índices. ``"secondary"``: los secundarios no únicos (``True`` equivale a él); ``"all"``: además
#: los únicos y PK/UNIQUE posibles (v3.3.0).
IndexMode = Literal["secondary", "all"]
INDEX_MODES: frozenset[str] = frozenset({"secondary", "all"})
#: Motores con estrategia de índices.
SUPPORTED_DIALECTS: frozenset[str] = frozenset({"mssql", "oracle", "postgresql"}) | MYSQL_FAMILY
_MYISAM_LIKE: frozenset[str] = frozenset({"MYISAM", "ARIA"})
#: Prioridad de restauración (menor primero): índices únicos, secundarios, PK/UNIQUE, FK entrantes, validación de FK.
_UNIQUE_INDEX, _SECONDARY, _CONSTRAINT, _FOREIGN_KEY, _VALIDATE = 0, 1, 2, 3, 4
#: Claves duplicadas que se muestran por índice único que no se pudo reconstruir.
MAX_DUPLICATES = 5


def resolve_index_mode(value: bool | str | None, field: str) -> IndexMode | None:
    """``False``/``None`` → ``None`` (no se tocan); ``True`` → ``"secondary"``; un modo válido, tal cual.

    Raises:
        ValueError: Si ``value`` no es ``bool`` ni un modo de :data:`INDEX_MODES`.
    """
    if value is None or value is False:
        return None
    if value is True or value == "secondary":
        return "secondary"
    if value == "all":
        return "all"
    raise InvalidArgumentError(
        f"{field} debe ser bool, 'secondary' o 'all', recibido: {value!r}",
        code="OPTION_VALUE_INVALID",
        params={"option": field, "value": repr(value), "supported": ["True", "False", "secondary", "all"]},
    )


@dataclass(frozen=True)
class IndexStep:
    """Un índice (o una FK) que se desactiva y su restauración.

    Attributes:
        table: Tabla (como la recibió el planificador; en las FK entrantes, la tabla hija).
        quoted_table: Tabla citada (agrupa la restauración de InnoDB).
        index_name: Nombre del índice, constraint o FK (``"*"`` para ``DISABLE KEYS`` de toda la tabla).
        disable_sql: Sentencia de desactivación; ``""`` si la desactiva el propio motor (FK de SQL Server y Oracle).
        restore_sql: Sentencia de restauración; en InnoDB, la cláusula ``ADD …`` (ver ``grouped``).
        action: Resultado si la restauración va bien.
        recovery_ddl: DDL para recrearlo a mano, que se loguea antes de borrarlo (PostgreSQL e InnoDB).
        grouped: ``True`` si ``restore_sql`` es una cláusula de un ``ALTER TABLE`` común a la tabla (InnoDB).
        priority: Orden de restauración (menor primero).
        step_id: Identificador del paso (por defecto ``table.index_name``).
        depends_on: ``step_id`` que tiene que haberse desactivado para que este paso cuente.
        unique_columns: Columnas citadas de la clave de un índice único (diagnóstico de duplicados si no se reconstruye).
        unique: ``True`` si es un índice único o PK/UNIQUE (``"all"``): si no se reconstruye, ``IndexRebuildError``.
            No depende de ``unique_columns``, que puede quedar vacío si no se conoce la clave.
        exists_check: PostgreSQL: ``(constraint, tabla citada)``; si la constraint ya existe
            (``facts.constraint_exists``), la restauración no se ejecuta (un rollback pudo devolverla).
        skip_reason: Si no es ``None``, no se toca: se avisa y se informa como ``"skipped"`` con este motivo (índice
            único de Oracle sin DDL).
    """

    table: str
    quoted_table: str
    index_name: str
    disable_sql: str
    restore_sql: str
    action: Literal["rebuilt", "recreated"]
    recovery_ddl: str | None = None
    grouped: bool = False
    priority: int = _SECONDARY
    step_id: str = ""
    depends_on: str | None = None
    unique_columns: tuple[str, ...] = ()
    unique: bool = False
    exists_check: tuple[str, str] | None = None
    skip_reason: str | None = None

    @property
    def key(self) -> str:
        return self.step_id or f"{self.table}.{self.index_name}"


class SecondaryIndexPlanner:
    """Decide qué índices de una tabla se desactivan y con qué DDL (ver el docstring del módulo).

    Args:
        dialect: Nombre del dialecto de SQLAlchemy.
        preparer: ``identifier_preparer`` del dialecto (cita índices y esquemas).
    """

    def __init__(self, dialect: str, preparer: Any) -> None:
        self.dialect = dialect
        self._prep = preparer

    def plan(
        self, conn: Any, *, table: str, schema: str | None, quoted_table: str, mode: IndexMode = "secondary"
    ) -> list[IndexStep]:
        """Pasos para la tabla, en orden de desactivación; ``[]`` si no hay nada que tocar o el motor no está soportado."""
        dialect = self.dialect
        if dialect in MYSQL_FAMILY:
            return self._plan_mysql(conn, table, schema, quoted_table, mode)
        if dialect not in SUPPORTED_DIALECTS:
            return []
        steps = self._plan_unique(conn, table, schema, quoted_table) if mode == "all" else []
        for name, ddl in facts.secondary_nonunique_indexes(conn, schema, table, dialect):
            ref = self._qualified(name, schema)
            if dialect == "mssql":
                q = self._prep.quote(name)
                disable, restore = (
                    f"ALTER INDEX {q} ON {quoted_table} DISABLE",
                    f"ALTER INDEX {q} ON {quoted_table} REBUILD",
                )
                steps.append(IndexStep(table, quoted_table, name, disable, restore, "rebuilt"))
            elif dialect == "oracle":
                steps.append(
                    IndexStep(
                        table,
                        quoted_table,
                        name,
                        f"ALTER INDEX {ref} UNUSABLE",
                        f"ALTER INDEX {ref} REBUILD",
                        "rebuilt",
                    )
                )
            elif ddl:  # postgresql: sin su DDL no se podría recrear; no se borra
                steps.append(
                    IndexStep(table, quoted_table, name, f"DROP INDEX {ref}", _if_not_exists(ddl), "recreated", ddl)
                )
        return steps

    # ------------------------------------------------------------------
    # "all": únicos, PK/UNIQUE y FK entrantes
    # ------------------------------------------------------------------

    def _plan_unique(self, conn: Any, table: str, schema: str | None, quoted_table: str) -> list[IndexStep]:
        uniques = facts.unique_indexes(conn, schema, table, self.dialect)
        if not uniques:
            return []
        inbound = facts.inbound_foreign_keys(conn, schema, table, self.dialect)
        if self.dialect == "mssql":
            return self._plan_unique_mssql(table, quoted_table, uniques, inbound)
        if self.dialect == "oracle":
            return self._plan_unique_oracle(table, schema, quoted_table, uniques, inbound)
        return self._plan_unique_postgresql(table, schema, quoted_table, uniques, inbound)

    def _key_columns(self, fact: facts.UniqueIndexFact) -> tuple[str, ...]:
        return fact.key_sql or tuple(self._prep.quote(c) for c in fact.columns)

    def _child(self, fk: facts.InboundForeignKeyFact) -> str:
        return (
            f"{self._prep.quote(fk.schema)}.{self._prep.quote(fk.table)}" if fk.schema else self._prep.quote(fk.table)
        )

    def _plan_unique_mssql(
        self,
        table: str,
        quoted_table: str,
        uniques: Sequence[facts.UniqueIndexFact],
        inbound: Sequence[facts.InboundForeignKeyFact],
    ) -> list[IndexStep]:
        steps: list[IndexStep] = []
        for fact in uniques:
            q = self._prep.quote(fact.name)
            steps.append(
                IndexStep(
                    table,
                    quoted_table,
                    fact.name,
                    f"ALTER INDEX {q} ON {quoted_table} DISABLE",
                    f"ALTER INDEX {q} ON {quoted_table} REBUILD",
                    "rebuilt",
                    priority=_UNIQUE_INDEX,
                    unique_columns=self._key_columns(fact),
                    unique=True,
                )
            )
        disabled = {fact.name for fact in uniques}
        for fk in inbound:
            if fk.referenced not in disabled or not fk.enabled:
                continue  # las deshabilitadas antes se quedan como estaban
            check = "WITH CHECK CHECK" if fk.validated else "CHECK"
            child = self._child(fk)
            steps.append(
                IndexStep(
                    fk.table,
                    child,
                    fk.name,
                    "",  # SQL Server la deshabilita al deshabilitar el índice que referencia
                    f"ALTER TABLE {child} {check} CONSTRAINT {self._prep.quote(fk.name)}",
                    "rebuilt",
                    priority=_FOREIGN_KEY,
                    step_id=f"fk:{child}.{fk.name}",
                    depends_on=f"{table}.{fk.referenced}",
                )
            )
        return steps

    def _plan_unique_oracle(
        self,
        table: str,
        schema: str | None,
        quoted_table: str,
        uniques: Sequence[facts.UniqueIndexFact],
        inbound: Sequence[facts.InboundForeignKeyFact],
    ) -> list[IndexStep]:
        steps: list[IndexStep] = []
        for fact in uniques:
            if fact.kind == "unique_index":  # sin constraint: ninguna FK lo referencia
                steps.append(self._oracle_unique_index(table, schema, quoted_table, fact))
                continue
            q = self._prep.quote(fact.name)
            steps.append(
                IndexStep(
                    table,
                    quoted_table,
                    fact.name,
                    f"ALTER TABLE {quoted_table} DISABLE CONSTRAINT {q} CASCADE",
                    f"ALTER TABLE {quoted_table} ENABLE VALIDATE CONSTRAINT {q}",
                    "rebuilt",
                    priority=_CONSTRAINT,
                    unique_columns=self._key_columns(fact),
                    unique=True,
                )
            )
        for fk in inbound:
            child = self._child(fk)
            validate = "VALIDATE" if fk.validated else "NOVALIDATE"
            steps.append(
                IndexStep(
                    fk.table,
                    child,
                    fk.name,
                    "",  # DISABLE CONSTRAINT … CASCADE la desactiva con la PK/UNIQUE
                    f"ALTER TABLE {child} ENABLE {validate} CONSTRAINT {self._prep.quote(fk.name)}",
                    "rebuilt",
                    priority=_FOREIGN_KEY,
                    step_id=f"fk:{child}.{fk.name}",
                    depends_on=f"{table}.{fk.referenced}",
                )
            )
        return steps

    def _oracle_unique_index(
        self, table: str, schema: str | None, quoted_table: str, fact: facts.UniqueIndexFact
    ) -> IndexStep:
        """DROP + DDL de ``DBMS_METADATA``; sin DDL, un paso que no toca nada (``skip_reason``)."""
        if fact.ddl is None:
            reason = fact.ddl_error or "sin DDL para recrearlo"
            return IndexStep(table, quoted_table, fact.name, "", "", "recreated", skip_reason=reason)
        return IndexStep(
            table,
            quoted_table,
            fact.name,
            f"DROP INDEX {self._qualified(fact.name, schema)}",
            fact.ddl,  # los ':' de sus literales se escapan al ejecutar (IndexDdlRunner._execute)
            "recreated",
            recovery_ddl=fact.ddl,
            priority=_UNIQUE_INDEX,
            unique_columns=self._key_columns(fact),
            unique=True,
        )

    def _plan_unique_postgresql(
        self,
        table: str,
        schema: str | None,
        quoted_table: str,
        uniques: Sequence[facts.UniqueIndexFact],
        inbound: Sequence[facts.InboundForeignKeyFact],
    ) -> list[IndexStep]:
        steps: list[IndexStep] = []
        for fk in inbound:  # primero: PostgreSQL no deja borrar la PK/UNIQUE de la que dependen
            child, name = self._child(fk), self._prep.quote(fk.name)
            ddl = fk.ddl or ""
            not_valid = fk.validated and "NOT VALID" not in ddl.upper()
            fk_id = f"fk:{child}.{fk.name}"
            steps.append(
                IndexStep(
                    fk.table,
                    child,
                    fk.name,
                    f"ALTER TABLE {child} DROP CONSTRAINT {name}",
                    f"ALTER TABLE {child} ADD CONSTRAINT {name} {ddl}{' NOT VALID' if not_valid else ''}",
                    "recreated",
                    recovery_ddl=f"ALTER TABLE {child} ADD CONSTRAINT {name} {ddl}",
                    priority=_FOREIGN_KEY,
                    step_id=fk_id,
                    exists_check=(fk.name, child),
                )
            )
            if not_valid:
                steps.append(
                    IndexStep(
                        fk.table,
                        child,
                        fk.name,
                        "",
                        f"ALTER TABLE {child} VALIDATE CONSTRAINT {name}",
                        "recreated",
                        priority=_VALIDATE,
                        step_id=f"{fk_id}#validate",
                        depends_on=fk_id,
                    )
                )
        for fact in uniques:
            exists: tuple[str, str] | None = None
            if fact.constraint is not None:
                q = self._prep.quote(fact.constraint)
                ddl = f"ALTER TABLE {quoted_table} ADD CONSTRAINT {q} {fact.ddl}"
                disable, restore, priority = f"ALTER TABLE {quoted_table} DROP CONSTRAINT {q}", ddl, _CONSTRAINT
                exists = (fact.constraint, quoted_table)
            else:
                ddl = fact.ddl or ""
                disable, restore, priority = (
                    f"DROP INDEX {self._qualified(fact.name, schema)}",
                    _if_not_exists(ddl),
                    _UNIQUE_INDEX,
                )
            steps.append(
                IndexStep(
                    table,
                    quoted_table,
                    fact.name,
                    disable,
                    restore,
                    "recreated",
                    recovery_ddl=ddl,
                    priority=priority,
                    unique_columns=self._key_columns(fact),
                    unique=True,
                    exists_check=exists,
                )
            )
        return steps

    # ------------------------------------------------------------------
    # MariaDB / MySQL
    # ------------------------------------------------------------------

    def _plan_mysql(
        self, conn: Any, table: str, schema: str | None, quoted_table: str, mode: IndexMode
    ) -> list[IndexStep]:
        myisam = str(facts.storage_engine(conn, schema, table) or "").upper() in _MYISAM_LIKE
        steps: list[IndexStep] = []
        if mode == "all":
            for fact in facts.unique_indexes(conn, schema, table, self.dialect):
                steps.append(self._mysql_drop_add(table, quoted_table, fact.name, fact.ddl or "", fact))
        if myisam:
            steps.append(
                IndexStep(
                    table,
                    quoted_table,
                    "*",
                    f"ALTER TABLE {quoted_table} DISABLE KEYS",
                    f"ALTER TABLE {quoted_table} ENABLE KEYS",
                    "rebuilt",
                )
            )
            return steps
        for name, clause in facts.secondary_nonunique_indexes(conn, schema, table, self.dialect):
            if clause:
                steps.append(self._mysql_drop_add(table, quoted_table, name, clause, None))
        return steps

    def _mysql_drop_add(
        self, table: str, quoted_table: str, name: str, clause: str, unique: facts.UniqueIndexFact | None
    ) -> IndexStep:
        return IndexStep(
            table,
            quoted_table,
            name,
            f"ALTER TABLE {quoted_table} DROP INDEX {self._prep.quote(name)}",
            f"ADD {clause}",
            "recreated",
            recovery_ddl=f"ALTER TABLE {quoted_table} ADD {clause}",
            grouped=True,
            priority=_SECONDARY if unique is None else _UNIQUE_INDEX,
            unique_columns=() if unique is None else self._key_columns(unique),
            unique=unique is not None,
        )

    def _qualified(self, name: str, schema: str | None) -> str:
        quoted = self._prep.quote(name)
        return f"{self._prep.quote(schema)}.{quoted}" if schema else quoted


def _if_not_exists(ddl: str) -> str:
    """``CREATE INDEX x …`` → ``CREATE INDEX IF NOT EXISTS x …``: tras un rollback que deshizo el DROP, no falla."""
    for prefix in ("CREATE INDEX ", "CREATE UNIQUE INDEX "):
        if ddl.startswith(prefix) and not ddl.startswith(f"{prefix}IF NOT EXISTS "):
            return f"{prefix}IF NOT EXISTS {ddl[len(prefix) :]}"
    return ddl


def _escape_colons(sql: str) -> str:
    """``text()``: un ``:`` del DDL no es un parámetro (``' :x'`` en el predicado de un índice parcial sería ``:x``).

    Las sentencias de la estrategia no llevan parámetros: se escapan todas al ejecutarlas.
    """
    return sql.replace(":", "\\:")


def restore_batches(steps: Sequence[IndexStep]) -> list[tuple[str, list[IndexStep]]]:
    """Sentencias de restauración por prioridad; los pasos ``grouped`` de una tabla, en un solo ``ALTER TABLE``."""
    batches: list[tuple[str, list[IndexStep]]] = []
    grouped: dict[str, list[IndexStep]] = {}
    for step in sorted(steps, key=lambda s: s.priority):
        if step.grouped:
            if step.quoted_table not in grouped:
                grouped[step.quoted_table] = []
                batches.append(("", grouped[step.quoted_table]))  # se rellena abajo, manteniendo el orden
            grouped[step.quoted_table].append(step)
        else:
            batches.append((step.restore_sql, [step]))
    return [
        (sql or f"ALTER TABLE {members[0].quoted_table} " + ", ".join(s.restore_sql for s in members), members)
        for sql, members in batches
    ]


def duplicates_sql(dialect: str, quoted_table: str, columns: Sequence[str], limit: int = MAX_DUPLICATES) -> str:
    """SQL con hasta ``limit`` claves repetidas de ``columns`` en la tabla y cuántas veces aparece cada una.

    Los NULL, como los trata cada motor: SQL Server los compara como iguales (todas las claves); Oracle no guarda las
    claves todo-NULL (se excluyen) y usa ``ROWNUM`` (11g no tiene ``FETCH FIRST``); PostgreSQL y MariaDB/MySQL admiten
    varias filas con un NULL en la clave (se excluyen las que tienen alguno). ``columns`` puede llevar expresiones
    (índices basados en función).
    """
    cols = ", ".join(columns)
    if dialect == "mssql":
        return f"SELECT TOP {limit} {cols}, COUNT(*) FROM {quoted_table} GROUP BY {cols} HAVING COUNT(*) > 1"
    if dialect == "oracle":
        all_null = " AND ".join(f"{c} IS NULL" for c in columns)
        return (
            f"SELECT * FROM (SELECT {cols}, COUNT(*) FROM {quoted_table} WHERE NOT ({all_null}) GROUP BY {cols} "
            f"HAVING COUNT(*) > 1) WHERE ROWNUM <= {limit}"
        )
    not_null = " AND ".join(f"{c} IS NOT NULL" for c in columns)
    return (
        f"SELECT {cols}, COUNT(*) FROM {quoted_table} WHERE {not_null} GROUP BY {cols} HAVING COUNT(*) > 1 "
        f"LIMIT {limit}"
    )


class IndexDdlRunner:
    """Ejecuta los pasos de :class:`SecondaryIndexPlanner` sobre una conexión, tolerando el fallo de cada sentencia.

    Args:
        dialect: Nombre del dialecto (va en los resultados).
        logger: Logger del llamador.
        commit: ``True`` (modo autónomo: ``dump`` y carga paralela): commit tras cada sentencia y rollback si falla.
        savepoint: ``True`` (dentro de la transacción de una sesión): cada sentencia en un ``SAVEPOINT``, para que un
            fallo no aborte la sesión (PostgreSQL) ni la deje a medias.

    Attributes:
        duplicates: Tras :meth:`restore`, por índice único que no se reconstruyó (``tabla.índice``), sus claves repetidas.
        recovery_ddl: Tras :meth:`restore`, por índice (o FK de PostgreSQL) borrado que no se pudo recrear, el DDL para
            hacerlo a mano.

    Si falla el ``ALTER TABLE`` común de InnoDB, cada índice se reintenta en el suyo: un único con duplicados no deja
    sin recrear a los demás de la tabla.
    """

    def __init__(self, dialect: str, logger: logging.Logger, *, commit: bool, savepoint: bool) -> None:
        self.dialect = dialect
        self.logger = logger
        self._commit = commit
        self._savepoint = savepoint
        self.duplicates: dict[str, list[str]] = {}
        self.failed_unique: list[str] = []
        self.recovery_ddl: dict[str, str] = {}
        self._restored: list[IndexActionResult] = []

    def disable(self, conn: Any, steps: Sequence[IndexStep]) -> list[IndexStep]:
        """Desactiva los índices; devuelve los que se desactivaron (los que hay que restaurar)."""
        done: list[IndexStep] = []
        done_keys: set[str] = set()
        for step in steps:
            if step.depends_on is not None and step.depends_on not in done_keys:
                continue  # lo que lo provocaba no se desactivó
            if step.skip_reason is not None:
                self.logger.warning(
                    f"No se desactiva el índice único '{step.table}.{step.index_name}' (se mantiene durante la carga): "
                    f"{step.skip_reason}"
                )
                done.append(step)  # restore() lo informa como "skipped"
                continue
            if step.disable_sql and step.recovery_ddl:
                # Antes de borrar: si el proceso cae entre DROP y CREATE, se recupera desde el log.
                self.logger.warning(
                    f"Se borra '{step.table}.{step.index_name}' durante la carga. DDL para recrearlo: {step.recovery_ddl}"
                )
            try:
                if step.disable_sql:
                    self._execute(conn, step.disable_sql)
                done.append(step)
                done_keys.add(step.key)
            except SQLAlchemyError as exc:
                self.logger.warning(f"No se pudo desactivar '{step.table}.{step.index_name}': {exc}")
        return done

    def restore_all(self, engine: Engine, steps: Sequence[IndexStep]) -> list[IndexActionResult]:
        """:meth:`restore` con su propia conexión. Si se pierde, los pasos que faltaban quedan ``"failed"`` (10.8.0)."""
        self._restored = []
        try:
            with engine.connect() as conn:
                return self.restore(conn, steps)
        except SQLAlchemyError as exc:
            self.logger.exception("La reconstrucción de índices no terminó")
            done = {(result.table_name, result.index_name) for result in self._restored}
            pending = [step for step in steps if (step.table, step.index_name) not in done]
            return [*self._restored, *(self._failure(None, step, exc) for step in pending)]

    def restore(self, conn: Any, steps: Sequence[IndexStep]) -> list[IndexActionResult]:
        """Restaura lo desactivado por prioridad; un resultado por paso. Los únicos que fallan, en ``failed_unique``."""
        results = self._restored = [
            IndexActionResult(s.table, s.index_name, self.dialect, "skipped", s.skip_reason)
            for s in steps
            if s.skip_reason is not None
        ]
        for sql, members in restore_batches([s for s in steps if s.skip_reason is None]):
            if len(members) == 1 and self._already_restored(conn, members[0]):
                step = members[0]
                results.append(IndexActionResult(step.table, step.index_name, self.dialect, step.action))
                continue
            try:
                self._execute(conn, sql)
                results.extend(IndexActionResult(s.table, s.index_name, self.dialect, s.action) for s in members)
            except SQLAlchemyError as exc:
                names = ", ".join(f"{s.table}.{s.index_name}" for s in members)
                self.logger.warning(f"Error al restaurar {names}: {exc}")
                if len(members) > 1:
                    # ALTER agrupado de InnoDB: un único con duplicados no debe arrastrar a los demás; uno a uno.
                    results.extend(self._restore_one_by_one(conn, members))
                else:
                    results.append(self._failure(conn, members[0], exc))
        return results

    def _restore_one_by_one(self, conn: Any, members: Sequence[IndexStep]) -> list[IndexActionResult]:
        """Tras fallar el ``ALTER TABLE`` común, cada cláusula en su propio ``ALTER TABLE`` (``recovery_ddl``)."""
        results: list[IndexActionResult] = []
        for step in members:
            try:
                self._execute(conn, step.recovery_ddl or f"ALTER TABLE {step.quoted_table} {step.restore_sql}")
                results.append(IndexActionResult(step.table, step.index_name, self.dialect, step.action))
            except SQLAlchemyError as exc:
                self.logger.warning(f"Error al restaurar {step.table}.{step.index_name}: {exc}")
                results.append(self._failure(conn, step, exc))
        return results

    def _failure(self, conn: Any, step: IndexStep, exc: SQLAlchemyError) -> IndexActionResult:
        """Resultado ``"failed"``; si era único, sus duplicados y ``failed_unique``; si se borró, su DDL.

        ``conn`` es ``None`` si se perdió la conexión: no se buscan duplicados.
        """
        key = f"{step.table}.{step.index_name}"
        message = sanitize_error_message(exc)
        if step.unique:
            self.failed_unique.append(key)
            dups = self._find_duplicates(conn, step) if step.unique_columns and conn is not None else []
            if dups:
                self.duplicates[key] = dups
                message = f"{message} | claves duplicadas: {'; '.join(dups)}"
        if step.recovery_ddl and step.action == "recreated":  # borrado: no queda nada
            self.recovery_ddl[key] = step.recovery_ddl
            message = f"{message} | DDL para recrearlo: {step.recovery_ddl}"
        return IndexActionResult(step.table, step.index_name, self.dialect, "failed", message)

    def _already_restored(self, conn: Any, step: IndexStep) -> bool:
        """``True`` si ``step.exists_check`` encuentra el objeto (ya está: un rollback deshizo su borrado)."""
        if step.exists_check is None:
            return False
        name, table_ref = step.exists_check
        try:
            return facts.constraint_exists(conn, table_ref, name)
        except SQLAlchemyError as exc:
            self.logger.debug(f"No se pudo comprobar si '{step.table}.{step.index_name}' ya existe: {exc}")
            return False

    def _find_duplicates(self, conn: Any, step: IndexStep) -> list[str]:
        """Hasta :data:`MAX_DUPLICATES` claves repetidas (``"valores → repeticiones"``); ``[]`` si no se pueden leer."""
        try:
            sql = _escape_colons(duplicates_sql(self.dialect, step.quoted_table, step.unique_columns))
            rows = conn.execute(text(sql)).fetchall()  # la clave puede ser una expresión con literales
        except SQLAlchemyError as exc:
            self.logger.debug(f"No se pudieron leer las claves duplicadas de {step.table}.{step.index_name}: {exc}")
            if self._commit:
                conn.rollback()
            return []
        return [f"{', '.join(map(str, row[:-1]))} → {row[-1]}" for row in rows]

    def _execute(self, conn: Any, sql: str) -> None:
        statement = text(_escape_colons(sql))
        try:
            if self._savepoint:
                with conn.begin_nested():
                    conn.execute(statement)
            else:
                conn.execute(statement)
            if self._commit:
                conn.commit()
        except SQLAlchemyError:
            if self._commit:
                conn.rollback()
            raise


def rebuild_error(runner: IndexDdlRunner, results: list[IndexActionResult], where: str) -> Exception | None:
    """``IndexRebuildError`` si algún índice único o PK no se reconstruyó (``"all"``); ``None`` si no."""
    if not runner.failed_unique:
        return None
    from ..._core.exceptions import IndexRebuildError

    detail = "; ".join(
        f"{name}: {', '.join(runner.duplicates[name])}" if name in runner.duplicates else name
        for name in runner.failed_unique
    )
    message = f"{where}: no se pudieron reconstruir índices únicos o PK tras la carga (¿claves duplicadas?): {detail}"
    if runner.recovery_ddl:
        ddl = "; ".join(f"{name}: {sql}" for name, sql in runner.recovery_ddl.items())
        message = f"{message}. Quedaron borrados; DDL para recrearlos: {ddl}"
    return IndexRebuildError(
        message, results=results, duplicates=dict(runner.duplicates), recovery_ddl=dict(runner.recovery_ddl)
    )


__all__: list[str] = [
    "INDEX_MODES",
    "MAX_DUPLICATES",
    "SUPPORTED_DIALECTS",
    "IndexDdlRunner",
    "IndexMode",
    "IndexStep",
    "SecondaryIndexPlanner",
    "duplicates_sql",
    "rebuild_error",
    "resolve_index_mode",
    "restore_batches",
]
