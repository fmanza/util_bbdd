"""Sesión compartida por los ejecutores de una ``BulkCrud`` y cadencia de commit (``commit_every_n_chunks``).

R14 (refactor de reutilización 2026-09-26): antes ``BulkCrud`` fijaba y reiniciaba a mano los atributos privados de
``BatchStatementExecutor`` y ``DeleteBatchExecutor`` (conexión activa, gancho de commit, contadores). Ahora los dos
ejecutores comparten un :class:`SessionScope` y cada uno lleva su :class:`CommitCadence`:

- El contador de lotes es de cada ejecutor. El del INSERT/UPDATE se arrastra entre llamadas dentro de una sesión; el
  del DELETE empieza en cada llamada.
- Las filas pendientes y confirmadas (:class:`RowLedger`) son de la sesión: un commit confirma la transacción entera,
  lo haga el ejecutor que lo haga (2a, 2026-09-27: el commit periódico del DELETE confirmaba filas de INSERT que no se
  contaban). Desde v0.18.0 las filas del DELETE también se cuentan (ver ``BulkCrud.rows_committed``).
- Desde v4.5.0 (G37 de util_bbdd_web) el libro cuenta también sin cadencia: las filas quedan pendientes hasta el commit
  de la transacción de la operación o de la sesión, que las confirma (antes, en modo atómico, no se anotaban).
"""

from __future__ import annotations

from collections.abc import Callable, Generator
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import Any, NoReturn

from sqlalchemy.exc import DBAPIError

from util_bbdd._core.exceptions import DatabaseOperationError

from .._support.dialect import MYSQL_FAMILY
from .._support.rejects import native_error_numbers

_LOST_NOTE = (
    "bulk: con este error el servidor ha deshecho la transacción entera, también lo que la sesión había cargado antes: "
    "bulk_session() no puede seguir"
)


@dataclass
class RowLedger:
    """Filas ejecutadas pendientes de commit y filas ya confirmadas (BLK-08), en total y de la operación en curso.

    El sub-libro de operación (B-11, performance-audit de bulk 2026-10-01) da el prefijo confirmado de **una**
    operación: un commit periódico confirma toda la transacción, también filas pendientes de operaciones anteriores de la
    misma sesión, así que la diferencia de ``committed`` antes y después de una llamada no lo es.
    """

    #: Filas confirmadas por commits desde que se creó el libro.
    committed: int = 0
    #: Filas ejecutadas desde el último commit.
    pending: int = 0
    #: Filas de la operación en curso (o de la última) confirmadas por commits.
    op_committed: int = 0
    #: Filas de la operación en curso ejecutadas desde el último commit.
    op_pending: int = 0

    def add(self, rows: int) -> None:
        """Anota ``rows`` filas ejecutadas (pendientes de commit) en el total y en la operación en curso."""
        self.pending += rows
        self.op_pending += rows

    def start_operation(self) -> None:
        """Empieza a contar una operación nueva (las pendientes de la anterior siguen en el total)."""
        self.op_committed = 0
        self.op_pending = 0

    def confirm(self) -> None:
        """Tras un commit: las filas pendientes pasan a confirmadas."""
        self.committed += self.pending
        self.pending = 0
        self.op_committed += self.op_pending
        self.op_pending = 0

    def discard(self) -> None:
        """Tras un rollback: se descartan las filas pendientes."""
        self.pending = 0
        self.op_pending = 0

    def record_committed(self, rows: int) -> None:
        """Anota ``rows`` filas confirmadas fuera de la transacción del libro (carga paralela: cada partición la suya)."""
        self.committed += rows
        self.op_committed += rows


@dataclass
class CommitCadence:
    """Commit cada ``every`` lotes (``None`` = sin cadencia); las filas se anotan en ``ledger``.

    Args:
        every: Lotes entre commits periódicos, o ``None``.
        ledger: Libro de filas; por defecto uno propio. Los ejecutores de una ``BulkCrud`` usan el de su sesión.
        count_rows: Si ``False``, los lotes cuentan para la cadencia pero sus filas no se anotan.
    """

    every: int | None
    ledger: RowLedger = field(default_factory=RowLedger)
    count_rows: bool = True
    #: Lotes ejecutados desde el último commit.
    batches: int = field(default=0, init=False)

    @property
    def rows_committed(self) -> int:
        """Filas confirmadas del libro."""
        return self.ledger.committed

    @property
    def rows_pending(self) -> int:
        """Filas pendientes del libro."""
        return self.ledger.pending

    def restart(self) -> None:
        """Vuelve a contar lotes desde 0 (inicio de sesión o de una llamada fuera de sesión)."""
        self.batches = 0

    def on_batch(self, rows: int) -> bool:
        """Registra un lote de ``rows`` filas; ``True`` si toca un commit periódico.

        Sin cadencia las filas también se anotan (pendientes hasta el commit de la transacción, G37), pero nunca toca un
        commit periódico.
        """
        if self.count_rows:
            self.ledger.add(rows)
        if self.every is None:
            return False
        self.batches += 1
        return self.batches >= self.every

    def confirm(self) -> None:
        """Tras un commit: el contador de lotes vuelve a 0 y las filas pendientes del libro pasan a confirmadas."""
        self.batches = 0
        self.ledger.confirm()

    def discard_pending(self) -> None:
        """Tras un rollback: el contador de lotes vuelve a 0 y se descartan las filas pendientes del libro."""
        self.batches = 0
        self.ledger.discard()


@dataclass
class SessionScope:
    """Conexión de ``BulkCrud.bulk_session()``, su gancho de commit y el libro de filas, compartidos por los ejecutores."""

    #: Conexión de la sesión abierta; ``None`` fuera de sesión (cada ejecución abre su propia transacción).
    connection: Any | None = None
    #: Commit periódico dentro de la sesión (``BulkPersistenceManager.commit``: vuelca también la auditoría, M-1).
    commit_hook: Callable[[Any], None] | None = None
    #: Filas pendientes y confirmadas de todos los ejecutores que comparten la sesión.
    rows: RowLedger = field(default_factory=RowLedger)
    #: Acciones para cuando la sesión haya terminado (tras su commit o rollback), p. ej. reactivar constraints de Oracle
    #: tras un error: su DDL confirmaría lo pendiente si se ejecutara antes del rollback (H-31).
    after_end: list[Callable[[], None]] = field(default_factory=list)
    #: SQL Server: identidad de la transacción de la sesión; ``None`` si no se ha leído o no se puede saber.
    _transaction: Any | None = field(default=None, init=False, repr=False)
    #: Error con el que el servidor deshizo la transacción de la sesión con filas ya cargadas.
    _lost: BaseException | None = field(default=None, init=False, repr=False)

    def run_after_end(self) -> list[Exception]:
        """Ejecuta y vacía :attr:`after_end`; devuelve los errores (no se propagan: la sesión ya terminó)."""
        actions, self.after_end = self.after_end, []
        errors: list[Exception] = []
        for action in actions:
            try:
                action()
            except Exception as exc:  # noqa: BLE001 - se informan al llamador; no deben ocultar el error de la sesión
                errors.append(exc)
        return errors

    @property
    def active(self) -> bool:
        """``True`` si hay una sesión abierta."""
        return self.connection is not None

    @contextmanager
    def bind(self, connection: Any, commit_hook: Callable[[Any], None] | None = None) -> Generator[Any]:
        """Publica ``connection`` (y ``commit_hook``) para los ejecutores mientras dura el bloque, también si falla."""
        self.connection, self.commit_hook = connection, commit_hook
        self._transaction = self._lost = None
        try:
            yield connection
        finally:
            self.connection = self.commit_hook = None
            self._transaction = self._lost = None

    @contextmanager
    def guard(self) -> Generator[Any]:
        """Conexión de la sesión para una operación; anota si un error deshizo la transacción entera (11.2.6).

        Si quien llama capturaba el error y seguía, la sesión terminaba sin error y lo anterior se perdía sin aviso:

        - SQL Server: 241, 245, 8114, 8023, interbloqueos. Se confirmaba solo lo posterior.
        - MySQL y MariaDB: interbloqueos y los demás de :func:`_mysql_rolled_back`. También solo lo posterior.
        - PostgreSQL: cualquiera. Anula la transacción, y su ``COMMIT`` la deshace sin dar error.

        Raises:
            DatabaseOperationError: Si ya se perdió; ver :meth:`require_transaction`.
        """
        self.require_transaction()
        if self._transaction is None:
            self.transaction_started()
        try:
            yield self.connection
        except Exception as error:
            self._note_if_lost(error)
            raise

    def transaction_started(self) -> None:
        """Anota la transacción abierta: en la primera operación de la sesión y tras cada commit periódico."""
        self._transaction = None
        if self.connection is None or self.connection.dialect.name != "mssql":
            return
        identity = _mssql_transaction(self.connection)
        # Sin transacción (engine en AUTOCOMMIT) cada sentencia se confirma sola: no hay nada que perder.
        self._transaction = identity if identity is not None and identity[0] else None

    def require_transaction(self) -> None:
        """Falla si el servidor ya deshizo la transacción de la sesión: lo que siguiera se confirmaría sin lo anterior.

        Raises:
            DatabaseOperationError: ``BULK_SESSION_TRANSACTION_LOST``, con el error que la deshizo como causa.
        """
        if self._lost is not None:
            _raise_transaction_lost(self._lost)

    def require_committable(self) -> None:
        """:meth:`require_transaction` antes del commit final.

        En PostgreSQL mira también la transacción: la puede haber anulado un error de fuera de :meth:`guard`.
        """
        self.require_transaction()
        connection: Any = self.connection
        if self.rows.pending and connection.dialect.name == "postgresql" and _pg_aborted(connection):
            _raise_transaction_lost(None)

    def _note_if_lost(self, error: Exception) -> None:
        if getattr(error, "connection_invalidated", False):  # SQLAlchemy ya no deja seguir
            return
        dialect = self.connection.dialect.name if self.connection is not None else ""
        if dialect == "mssql":
            lost = self._mssql_lost()
        elif not self.rows.pending:  # no había nada cargado
            return
        elif dialect in MYSQL_FAMILY:
            lost = _mysql_rolled_back(self.connection, error)
        else:
            lost = dialect == "postgresql" and _pg_aborted(self.connection)
        if lost:
            self._lost = error
            error.add_note(_LOST_NOTE)

    def _mssql_lost(self) -> bool:
        if self._transaction is None:
            return False
        identity = _mssql_transaction(self.connection)
        if identity is None or identity == self._transaction:
            return False
        if self.rows.pending or not identity[0]:  # sin transacción, lo siguiente se confirmaría sentencia a sentencia
            return True
        self._transaction = identity  # no había nada cargado: se puede seguir en la transacción nueva
        return False


def _raise_transaction_lost(cause: BaseException | None) -> NoReturn:
    raise DatabaseOperationError(
        "El servidor deshizo la transacción de bulk_session() con un error anterior y se perdió lo cargado antes en la "
        "sesión: no se carga nada más ni se confirma. Repite la sesión entera sin los datos que fallan",
        code="BULK_SESSION_TRANSACTION_LOST",
    ) from cause


#: Errores con los que InnoDB deshace la transacción entera (medidos en MySQL 8.4 y MariaDB 11.4): 1213, interbloqueo, y
#: 1020, fila cambiada desde que se leyó (MariaDB con ``innodb_snapshot_isolation``).
_MYSQL_ROLLBACK_ERRORS: frozenset[int] = frozenset({1213, 1020})
_MYSQL_LOCK_WAIT_TIMEOUT = 1205


def _mysql_rolled_back(connection: Any, error: Exception) -> bool:
    """Si MySQL o MariaDB deshicieron la transacción con ``error``.

    La espera de un bloqueo agotada (1205) solo deshace la sentencia, salvo con ``innodb_rollback_on_timeout``. En
    ``AUTOCOMMIT`` lo anterior ya estaba confirmado.
    """
    if not isinstance(error, DBAPIError):
        return False
    numbers = native_error_numbers(error.orig)
    if _MYSQL_ROLLBACK_ERRORS.isdisjoint(numbers) and _MYSQL_LOCK_WAIT_TIMEOUT not in numbers:
        return False
    try:
        autocommit, on_timeout = connection.exec_driver_sql("SELECT @@autocommit, @@innodb_rollback_on_timeout").one()
    except DBAPIError:
        autocommit, on_timeout = 0, 1  # sin poder saberlo, no se confirma
    return not autocommit and (bool(on_timeout) or not _MYSQL_ROLLBACK_ERRORS.isdisjoint(numbers))


def _pg_aborted(connection: Any) -> bool:
    """Si PostgreSQL ha anulado la transacción: rechaza cualquier sentencia (``25P02``)."""
    try:
        connection.exec_driver_sql("SELECT 1")
    except DBAPIError:
        return True
    return False


def _mssql_transaction(connection: Any) -> tuple[Any, ...] | None:
    """``(@@TRANCOUNT, identidad)``; ``None`` si no se puede leer.

    La identidad es de SQL Server 2016 o posterior (y Azure, cuyo número de versión es menor). Sin ella solo se nota la
    pérdida con ``pymssql``, que se queda sin transacción; ``pyodbc`` y ``mssql-python`` abren otra.
    """
    for identity in ("CURRENT_TRANSACTION_ID()", "0"):
        try:
            return tuple(connection.exec_driver_sql(f"SELECT @@TRANCOUNT, {identity}").one())
        except DBAPIError:
            continue
    return None


__all__: list[str] = ["CommitCadence", "RowLedger", "SessionScope"]
