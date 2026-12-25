"""Envío de las sentencias de un ``MigrationPlan`` al destino, una a una (hasta 9.10.0, en ``ir/models.py``)."""

from __future__ import annotations

import time

from collections.abc import Callable, Iterator, Mapping, Sequence
from contextlib import suppress
from typing import TYPE_CHECKING, Any

from .._core.exceptions import MigrationStatementError, OperationCancelledError
from ._statements import FailureTracker, emitted_name, first_sql_line, parse_statement
from .ir.results import ExecutionResult, MissingReference, SkippedStatement, StatementFailure

if TYPE_CHECKING:
    from ..progress import ProgressReporter
    from .ir.models import MigrationPlan

#: ``on_statement(posición, total, sentencia, segundos, error)`` tras cada sentencia de ``execute``.
StatementCallback = Callable[[int, int, str, float, BaseException | None], None]
#: ``on_skipped(posición, total, sentencia)`` por cada sentencia omitida.
SkippedCallback = Callable[[int, int, str], None]

#: Longitud máxima de la causa que se guarda de ``SHOW WARNINGS``.
_DETAIL_LIMIT = 500


def skipped_positions(
    plan: MigrationPlan, statements: Sequence[str], references: Sequence[MissingReference]
) -> dict[int, MissingReference]:
    """``{posición: referencia}`` de las sentencias que crean las claves de ``references``."""
    engine = plan.target_engine
    wanted = {(emitted_name(r.table, engine), emitted_name(r.constraint, engine)): r for r in references}
    found: dict[int, MissingReference] = {}
    for position, statement in enumerate(statements, start=1):
        parsed = parse_statement(statement)
        if parsed.kind == "foreign_key" and (parsed.table or "", parsed.name or "") in wanted:
            found[position] = wanted[parsed.table or "", parsed.name or ""]
    return found


def pending_script(plan: MigrationPlan, skipped: Sequence[SkippedStatement]) -> str:
    """Script con las sentencias omitidas, para lanzarlo tal cual cuando exista lo que referencian."""
    if not skipped:
        return ""
    statements = [item.statement for item in skipped]
    if plan.target_engine == "postgresql":  # el schema lo fija la primera sentencia del plan
        statements = [s for s in plan.emit_statements()[:1] if s.startswith("SET search_path")] + statements
    return ";\n\n".join(statements) + ";\n"


def _search_path(connection: Any) -> str | None:
    """``search_path`` de la sesión de PostgreSQL; ``None`` si no se puede leer."""
    try:
        cursor = connection.cursor()
        try:
            cursor.execute("SELECT current_setting('search_path')")
            return str(cursor.fetchone()[0])
        finally:
            cursor.close()
    except Exception:  # noqa: BLE001 - sin el valor anterior, la conexión se descarta al terminar
        with suppress(Exception):
            connection.rollback()
        return None


def _restore_search_path(connection: Any, previous: str | None) -> None:
    """Deja la sesión con su ``search_path`` anterior; si no puede, descarta la conexión para que no vuelva al pool.

    ``SET search_path`` dura lo que la sesión y el pool no lo deshace: quien usara después esa conexión buscaría las
    tablas en el schema del plan.
    """
    if previous is None:
        with suppress(Exception):
            connection.invalidate()
        return
    try:
        connection.rollback()  # tras un error o una cancelación, la transacción puede estar abortada
        cursor = connection.cursor()
        try:
            literal = previous.replace("'", "''")
            cursor.execute(f"SELECT set_config('search_path', '{literal}', false)")
        finally:
            cursor.close()
        connection.commit()
    except Exception:  # noqa: BLE001 - no debe tapar el resultado de la ejecución
        with suppress(Exception):
            connection.invalidate()


class StatementRunner:
    """Una ejecución de un plan: envía las sentencias y acumula lo aplicado, lo fallido y lo omitido.

    Args:
        plan: Plan que se ejecuta.
        statements: Sentencias que se envían, sin las que solo son comentario.
        skip: Posiciones que no se envían, con la referencia que falta.
        stop_on_error: Detenerse y lanzar la excepción en el primer fallo.
        progress: Progreso y cancelación.
        on_statement: Se llama tras cada sentencia, aplicada o fallida.
        on_skipped: Se llama por cada sentencia omitida.
    """

    def __init__(
        self,
        plan: MigrationPlan,
        statements: Sequence[str],
        *,
        skip: Mapping[int, MissingReference],
        stop_on_error: bool,
        progress: ProgressReporter,
        on_statement: StatementCallback,
        on_skipped: SkippedCallback,
    ) -> None:
        self._plan = plan
        self._statements = tuple(statements)
        self._skip = skip
        self._stop_on_error = stop_on_error
        self._progress = progress
        self._on_statement = on_statement
        self._on_skipped = on_skipped
        self._tracker = FailureTracker(plan, self._statements)
        self._applied: list[int] = []
        self._failures: list[StatementFailure] = []
        self._skipped: list[SkippedStatement] = []

    @property
    def failed(self) -> int:
        """Número de sentencias fallidas."""
        return len(self._failures)

    def result(self) -> ExecutionResult:
        """Lo hecho hasta ahora."""
        return ExecutionResult(
            self._statements,
            len(self._applied),
            tuple(self._failures),
            applied_positions=tuple(self._applied),
            skipped=tuple(self._skipped),
            pending_sql=pending_script(self._plan, self._skipped),
        )

    def run(self, target: Any) -> None:
        """Aplica las sentencias en ``target``: un manager, un ``Engine`` o un objeto con ``execute_custom_one``.

        Raises:
            MigrationStatementError: Una sentencia falló con ``stop_on_error`` por una conexión DB-API.
            OperationCancelledError: Cancelado entre dos sentencias; lleva en ``result`` lo aplicado hasta entonces.
        """
        try:
            if hasattr(target, "get_sqlalchemy_engine") or hasattr(target, "raw_connection"):
                self._run_dbapi(target)
            else:
                self._run_custom_one(target)
        except OperationCancelledError as cancelled:
            cancelled.result = self.result()
            raise

    def _run_dbapi(self, target: Any) -> None:
        """Por una sola conexión: cursor del driver sin parámetros y ``commit`` tras cada sentencia.

        Sin parámetros, los drivers *pyformat* no reinterpretan los ``%`` literales del DDL (``LIKE 'a%'``). El Engine
        de ``get_sqlalchemy_engine()`` se crea para esta ejecución y se libera al terminar; uno recibido se deja abierto.
        """
        owned = hasattr(target, "get_sqlalchemy_engine")
        engine = target.get_sqlalchemy_engine() if owned else target
        try:
            connection = engine.raw_connection()
            # Solo con un Engine recibido: su conexión vuelve al pool y la usará otro.
            keep_path = not owned and any(sql.startswith("SET search_path") for sql in self._statements)
            previous_path = _search_path(connection) if keep_path else None
            try:
                cursor = connection.cursor()
                try:
                    for position, statement in self._pending():
                        started = time.perf_counter()
                        try:
                            cursor.execute(statement)
                            connection.commit()
                        except Exception as err:
                            detail = self._server_detail(connection, err)  # antes del rollback, que lo borra
                            with suppress(Exception):  # un fallo del rollback no debe tapar el error de la sentencia
                                connection.rollback()
                            self._record_failure(position, statement, started, err, detail)
                            if self._stop_on_error:
                                raise self._statement_error(position, statement, err, detail) from err
                            continue
                        self._record_applied(position, statement, started)
                finally:
                    cursor.close()
            finally:
                if keep_path:
                    _restore_search_path(connection, previous_path)
                connection.close()
        finally:
            if owned:
                engine.dispose()

    def _run_custom_one(self, target: Any) -> None:
        """Con ``target.execute_custom_one(sql, {})`` (objetos sin Engine ni ``raw_connection``).

        Con ``stop_on_error`` relanza el error del objeto con una nota que dice qué sentencia falló.
        """
        for position, statement in self._pending():
            started = time.perf_counter()
            try:
                target.execute_custom_one(statement, {})
            except Exception as err:
                self._record_failure(position, statement, started, err, None)
                if self._stop_on_error:
                    err.add_note(f"Sentencia {position}/{len(self._statements)} del plan: {first_sql_line(statement)}")
                    raise
                continue
            self._record_applied(position, statement, started)

    def _pending(self) -> Iterator[tuple[int, str]]:
        """Sentencias que hay que enviar; anota las omitidas y comprueba la cancelación antes de cada una."""
        for position, statement in enumerate(self._statements, start=1):
            self._progress.check("statements")  # entre sentencias: las anteriores ya confirmaron
            reference = self._skip.get(position)
            if reference is None:
                yield position, statement
                continue
            self._skipped.append(SkippedStatement(position, statement, reference))
            self._on_skipped(position, len(self._statements), statement)

    def _record_applied(self, position: int, statement: str, started: float) -> None:
        self._applied.append(position)
        self._on_statement(position, len(self._statements), statement, time.perf_counter() - started, None)

    def _record_failure(
        self, position: int, statement: str, started: float, error: Exception, detail: str | None
    ) -> None:
        self._on_statement(position, len(self._statements), statement, time.perf_counter() - started, error)
        cause = self._tracker.failed(position)
        self._failures.append(
            StatementFailure(position, statement, type(error).__name__, str(error), detail, caused_by=cause)
        )

    def _statement_error(
        self, position: int, statement: str, error: Exception, detail: str | None
    ) -> MigrationStatementError:
        total = len(self._statements)
        message = f"Sentencia {position}/{total} del plan falló ({first_sql_line(statement)}): {error}"
        return MigrationStatementError(
            f"{message} — {detail}" if detail else message,
            "MIGRATE_EXECUTE",
            db_type=self._plan.target_engine,
            position=position,
            total=total,
            statement=statement,
            result=self.result(),
        )

    def _server_detail(self, connection: Any, error: Exception) -> str | None:
        """Causa que MariaDB y MySQL guardan en ``SHOW WARNINGS`` y que el error no dice; ``None`` si no hay más.

        MariaDB responde a una clave imposible con «errno 150» y deja ahí el motivo: «Referenced table … not found».
        """
        if self._plan.target_engine not in ("mariadb", "mysql"):
            return None
        try:
            cursor = connection.cursor()
            try:
                cursor.execute("SHOW WARNINGS")
                messages = [" ".join(str(row[2]).split()) for row in cursor.fetchall()]
            finally:
                cursor.close()
        except Exception:  # noqa: BLE001 - conexión perdida: queda el error de la sentencia
            return None
        known = " ".join(str(error).replace("\\'", "'").split())
        fresh = [message for message in dict.fromkeys(messages) if message not in known]
        return "; ".join(fresh)[:_DETAIL_LIMIT] or None


__all__: list[str] = ["SkippedCallback", "StatementCallback", "StatementRunner", "pending_script", "skipped_positions"]
