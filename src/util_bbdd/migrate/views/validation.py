"""Validación de las vistas de un ``MigrationPlan`` contra el motor destino (V3, sesión 2026-09-29c-migrate-views).

- **PostgreSQL y SQL Server** (DDL transaccional): crea las tablas del plan (opcional) y cada vista en su propio
  *savepoint* dentro de una transacción que se deshace al terminar. No deja nada en el destino.
- **MySQL, MariaDB y Oracle** (el DDL hace commit implícito): solo comprueba la sintaxis con sqlglot en el dialecto
  destino; sin sqlglot no valida (``method="none"``).
"""

from __future__ import annotations

import re

from collections.abc import Iterator
from contextlib import contextmanager, nullcontext
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Literal

from util_bbdd._core.exceptions import InvalidArgumentError

from ._dialects import SQLGLOT_DIALECT, sqlglot_available

if TYPE_CHECKING:
    from ..ir.models import MigrationPlan

ValidationMethod = Literal["transaction", "syntax", "none"]
TRANSACTIONAL_DDL_ENGINES: frozenset[str] = frozenset({"postgresql", "sqlserver"})


@dataclass(frozen=True, slots=True)
class ViewValidationResult:
    """Resultado de validar una vista en el destino.

    Attributes:
        view: Nombre de la vista en el destino.
        valid: True/False según la validación; None si no se pudo validar (``method="none"``).
        method: ``"transaction"`` (creada y deshecha en el destino), ``"syntax"`` (solo sintaxis) o ``"none"``.
        error: Mensaje del motor o de sqlglot si no es válida; motivo si no se validó.
    """

    view: str
    valid: bool | None
    method: ValidationMethod
    error: str | None = None


def _sqlalchemy_engine(target: Any) -> Any:
    """Engine de SQLAlchemy desde un ``SyncDatabaseManager`` (``get_sqlalchemy_engine``) o un Engine/Connection."""
    if hasattr(target, "get_sqlalchemy_engine"):
        return target.get_sqlalchemy_engine()
    return target


def _execute_raw(connection: Any, statement: str) -> None:
    """Ejecuta ``statement`` con el cursor del driver y sin parámetros (sin reinterpretar ``%``)."""
    cursor = connection.connection.dbapi_connection.cursor()
    try:
        cursor.execute(statement)
    finally:
        cursor.close()


def _first_line(error: Exception) -> str:
    return str(error).strip().splitlines()[0][:300] if str(error).strip() else type(error).__name__


@dataclass(frozen=True, slots=True)
class ObjectFailure:
    """Tabla, índice, clave o comentario del plan que el destino rechaza (9.7.0).

    Attributes:
        statement: Primera línea de la sentencia rechazada; con ``method="rules"``, la clave o el índice afectado.
        error: Mensaje del motor o de la regla.
    """

    statement: str
    error: str


@dataclass(frozen=True, slots=True)
class PlanValidation:
    """Vistas y objetos validados en el destino; ``complete=False`` si quedó algo sin comprobar."""

    views: list[ViewValidationResult]
    objects: list[ObjectFailure]
    complete: bool = True


#: Espera máxima por un bloqueo al validar todos los objetos: la prueba no debe detener el trabajo del destino.
_LOCK_TIMEOUT_SECONDS = 5


@contextmanager
def _lock_timeout(connection: Any, target_engine: str) -> Iterator[None]:
    """Límite de espera por bloqueos mientras dura la transacción; en SQL Server es de la sesión y se restaura."""
    milliseconds = _LOCK_TIMEOUT_SECONDS * 1000
    if target_engine == "postgresql":  # LOCAL: termina con la transacción
        _execute_raw(connection, f"SET LOCAL lock_timeout = {milliseconds}")
        yield
        return
    previous = int(connection.exec_driver_sql("SELECT @@LOCK_TIMEOUT").scalar())
    _execute_raw(connection, f"SET LOCK_TIMEOUT {milliseconds}")
    try:
        yield
    finally:
        _execute_raw(connection, f"SET LOCK_TIMEOUT {previous}")


_TARGET_TABLE = re.compile(
    r"^(?:CREATE TABLE|ALTER TABLE|CREATE (?:UNIQUE )?INDEX .+? ON|COMMENT ON (?:TABLE|COLUMN)) "
    r"""(?:"((?:[^"]|"")+)"|\[((?:[^\]]|\]\])+)\])""",
    re.MULTILINE,
)


def _table_of(statement: str) -> str | None:
    """Tabla que crea o cambia ``statement`` (sin comillas); ``None`` si no es de una tabla concreta."""
    match = _TARGET_TABLE.search(statement)
    if match is None:
        return None
    return match.group(1).replace('""', '"') if match.group(1) else match.group(2).replace("]]", "]")


def _summary(statement: str) -> str:
    """Primera línea de la sentencia, sin los comentarios que la preceden."""
    lines = [line for line in statement.splitlines() if line.strip() and not line.lstrip().startswith("--")]
    return lines[0].strip()[:300] if lines else ""


@dataclass(frozen=True, slots=True)
class _Step:
    """Lo que se crea de una vez: una sentencia de las tablas o una vista entera."""

    statements: tuple[str, ...]
    view: str | None = None


def _table_steps(plan: MigrationPlan, existing: frozenset[str]) -> list[_Step]:
    """Sentencias de las tablas de ``plan``; sin las de las tablas de ``existing`` ni las que solo son comentario."""
    steps: list[_Step] = []
    for statement in plan.emitter.emit_statements(plan.tables, [], []):
        if not _summary(statement):
            continue
        table = _table_of(statement)
        if existing and (table is None or table.casefold() in existing) and not statement.startswith("SET "):
            continue
        steps.append(_Step((statement,)))
    return steps


class _TransactionLostError(Exception):
    """El destino ha deshecho la transacción entera al rechazar una sentencia (SQL Server, p. ej. el error 1919)."""


def _run_step(connection: Any, step: _Step) -> str | None:
    """Crea ``step`` en su *savepoint*; devuelve el error del motor o ``None``.

    Raises:
        _TransactionLostError: El error ha deshecho también lo anterior; lleva el mensaje del motor.
    """
    savepoint = connection.begin_nested()
    try:
        for statement in step.statements:
            _execute_raw(connection, statement)
        savepoint.commit()
        return None
    except Exception as err:  # noqa: BLE001 - error del motor al crear el objeto
        message = _first_line(err)
        try:
            savepoint.rollback()
        except Exception as lost:  # noqa: BLE001 - ya no hay savepoint al que volver
            raise _TransactionLostError(message) from lost
        return message


#: Veces que se repite lo ya creado cuando el destino deshace la transacción entera.
_MAX_RESTARTS = 10


def _run_steps(
    connection: Any, steps: list[_Step], target_engine: str, limit_locks: bool
) -> tuple[dict[int, str | None], bool]:
    """Error (o ``None``) de cada paso, por posición, y si se comprobaron todos. No deja nada en el destino."""
    errors: dict[int, str | None] = {}
    for _ in range(_MAX_RESTARTS + 1):
        transaction = connection.begin()
        try:
            with _lock_timeout(connection, target_engine) if limit_locks else nullcontext():
                for position, step in enumerate(steps):
                    if errors.get(position) is not None:  # rechazado en una pasada anterior
                        continue
                    try:
                        errors[position] = _run_step(connection, step)
                    except _TransactionLostError as err:
                        errors[position] = str(err)
                        raise
                return errors, True
        except _TransactionLostError:
            continue
        finally:
            transaction.rollback()
    return errors, False


def validate_in_transaction(
    plan: MigrationPlan,
    target: Any,
    *,
    include_tables: bool = True,
    include_views: bool = True,
    existing: frozenset[str] = frozenset(),
    limit_locks: bool = False,
) -> PlanValidation:
    """Crea en el destino las tablas y vistas de ``plan`` dentro de una transacción que se deshace siempre.

    Un error de una sentencia solo deshace esa sentencia. Algunos de SQL Server deshacen la transacción entera: entonces
    se empieza otra sin la sentencia rechazada, hasta 10 veces.

    Args:
        plan: Plan con destino PostgreSQL o SQL Server.
        target: ``SyncDatabaseManager`` (o Engine/Connection de SQLAlchemy) del destino.
        include_tables: Crea las tablas del plan, con sus índices, claves y comentarios.
        include_views: Crea también las vistas.
        existing: Tablas del plan, en minúsculas, que ya existen en el destino y no se tocan.
        limit_locks: Limita la espera por bloqueos del destino (5 segundos por sentencia).
    """
    steps = _table_steps(plan, existing) if include_tables else []
    if include_views:
        steps += [
            _Step(tuple(plan.emitter.emit_statements([], [view], [])), view.name) for view in plan.views if view.query
        ]
    engine = _sqlalchemy_engine(target)
    connection = engine.connect() if hasattr(engine, "connect") else engine
    try:
        errors, complete = _run_steps(connection, steps, plan.target_engine, limit_locks)
    finally:
        if connection is not engine:
            connection.close()
    views: list[ViewValidationResult] = []
    failures: list[ObjectFailure] = []
    for position, step in enumerate(steps):
        error = errors.get(position)
        if step.view is None:
            if error is not None:
                failures.append(ObjectFailure(_summary(step.statements[0]), error))
        elif position not in errors:
            reason = "sin comprobar: el destino ha rechazado demasiados objetos anteriores"
            views.append(ViewValidationResult(view=step.view, valid=None, method="none", error=reason))
        else:
            views.append(ViewValidationResult(step.view, error is None, "transaction", error))
    return PlanValidation(views, failures, complete)


def validate_with_rules(plan: MigrationPlan) -> list[ObjectFailure]:
    """Comprobación parcial sin conectar, para destinos cuyo DDL no se puede deshacer (MySQL, MariaDB y Oracle)."""
    from .._losses import unindexable_keys

    failures = [
        ObjectFailure(f"{table.name}: {key}", f"{plan.target_engine} no admite ese tipo en una clave ni en un índice")
        for table in plan.tables
        for key in unindexable_keys(table, plan.target_engine)
    ]
    failures += [ObjectFailure(w.table, w.message) for w in plan.warnings if w.code == "TABLE_ROW_TOO_LARGE"]
    return failures


def _validate_syntax(plan: MigrationPlan) -> list[ViewValidationResult]:
    if not sqlglot_available():
        return [
            ViewValidationResult(
                view=view.name,
                valid=None,
                method="none",
                error=f"{plan.target_engine}: el DDL no es transaccional y sqlglot no está instalado",
            )
            for view in plan.views
            if view.query
        ]
    import sqlglot

    dialect = SQLGLOT_DIALECT[plan.target_engine]
    results: list[ViewValidationResult] = []
    for view in plan.views:
        if not view.query:
            continue
        try:
            sqlglot.parse_one(view.query, read=dialect)
            results.append(ViewValidationResult(view=view.name, valid=True, method="syntax"))
        except Exception as err:  # noqa: BLE001 - error de análisis de sqlglot
            results.append(ViewValidationResult(view=view.name, valid=False, method="syntax", error=_first_line(err)))
    return results


def validate_plan_views(
    plan: MigrationPlan, target: Any = None, *, include_tables: bool = True
) -> list[ViewValidationResult]:
    """Valida las vistas de ``plan`` (ver docstring del módulo).

    Args:
        plan: Plan de migración.
        target: ``SyncDatabaseManager`` (o Engine/Connection de SQLAlchemy) del destino. Obligatorio si el destino es
            PostgreSQL o SQL Server; se ignora en el resto.
        include_tables: Crea también las tablas del plan dentro de la transacción (validar antes de ejecutar el plan).
            Con False, las tablas deben existir ya en el destino.

    Raises:
        ValueError: Si el destino es transaccional y no se indica ``target``.
    """
    if plan.target_engine in TRANSACTIONAL_DDL_ENGINES:
        if target is None:
            raise InvalidArgumentError(
                f"validate_views con destino {plan.target_engine} necesita la conexión del destino",
                code="MIGRATE_VALIDATE_VIEWS_NEEDS_TARGET",
                params={"target_engine": plan.target_engine},
            )
        return validate_in_transaction(plan, target, include_tables=include_tables).views
    return _validate_syntax(plan)


__all__: list[str] = [
    "TRANSACTIONAL_DDL_ENGINES",
    "ObjectFailure",
    "PlanValidation",
    "ValidationMethod",
    "ViewValidationResult",
    "validate_in_transaction",
    "validate_plan_views",
    "validate_with_rules",
]
