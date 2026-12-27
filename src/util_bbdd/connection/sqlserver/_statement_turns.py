"""Ejecutor de hilos para aioodbc: una operación a la vez por conexión, y cancelar para la consulta en el servidor.

aioodbc lanza cada operación de pyodbc en un hilo. Al cancelar la tarea, el hilo sigue ejecutando la consulta, y cerrar entonces
su cursor desde otro hilo es un acceso a memoria no válido que termina el proceso de Python. Con este ejecutor el cierre
espera a que acabe la consulta, y la cancelación la interrumpe con ``Cursor.cancel()`` (``SQLCancel``), la única operación de
pyodbc pensada para llamarse desde otro hilo.
"""

from __future__ import annotations

import logging
import threading

from collections import deque
from collections.abc import Callable
from concurrent.futures import Executor, Future, ThreadPoolExecutor
from typing import Any, Final

logger: logging.Logger = logging.getLogger(__name__)

#: ``SQLCancel`` no hace nada si llega justo antes de que el driver empiece la consulta: se repite hasta que termine.
_CANCEL_AGAIN_SECONDS: Final[float] = 0.2
#: Métodos del cursor que no se interrumpen: ``cancel()`` durante ``close()`` usaría un cursor ya liberado.
_NOT_INTERRUPTED: Final[frozenset[str]] = frozenset({"close", "commit", "rollback"})
#: Cada conexión ocupa un hilo como mucho, así que el límite real son las conexiones abiertas. Con el de ``ThreadPoolExecutor``
#: (CPU + 4) un pool más grande no trabajaría entero, y no se podría ampliar con ``loop.set_default_executor()``.
_MAX_THREADS: Final[int] = 512


def _target(function: Callable[..., Any]) -> Any:
    """Objeto de pyodbc al que pertenece ``function`` (un método, o un ``partial`` de un método)."""
    target = getattr(getattr(function, "func", function), "__self__", None)
    return target if type(target).__module__ == "pyodbc" else None


def _interruptible_cursor(function: Callable[..., Any]) -> Any:
    """Cursor cuya consulta se puede parar mientras corre ``function``; ``None`` si no la hay."""
    target = _target(function)
    name = getattr(getattr(function, "func", function), "__name__", "")
    return target if name not in _NOT_INTERRUPTED and callable(getattr(target, "cancel", None)) else None


class _Operation(Future[Any]):
    """Una operación. ``cancel()`` interrumpe en el servidor la que ya está en marcha."""

    def __init__(self, function: Callable[..., Any], args: tuple[Any, ...], kwargs: dict[str, Any]) -> None:
        super().__init__()
        self._call = (function, args, kwargs)
        self._cursor: Any = _interruptible_cursor(function)
        self._guard = threading.Lock()
        self._ended = threading.Event()
        self._interrupting = False

    def run(self) -> None:
        if not self.set_running_or_notify_cancel():
            return
        function, args, kwargs = self._call
        try:
            result = function(*args, **kwargs)
        except BaseException as error:
            self._end()
            self.set_exception(error)
        else:
            self._end()
            self.set_result(result)

    def _end(self) -> None:
        with self._guard:  # espera a un ``Cursor.cancel()`` a medias: después, el cursor ya se puede cerrar
            self._ended.set()

    def cancel(self) -> bool:
        """Como ``Future.cancel()``. No espera: sin respuesta del servidor, ``Cursor.cancel()`` se bloquea."""
        cancelled = super().cancel()
        if not cancelled and self._cursor is not None and not self._interrupting and not self._ended.is_set():
            self._interrupting = True
            threading.Thread(target=self._interrupt, name="util-bbdd-aioodbc-cancel", daemon=True).start()
        return cancelled

    def _interrupt(self) -> None:
        while True:
            with self._guard:
                if self._ended.is_set():
                    return
                try:
                    self._cursor.cancel()
                except Exception:
                    logger.debug("No se pudo cancelar la consulta en SQL Server", exc_info=True)
            if self._ended.wait(_CANCEL_AGAIN_SECONDS):
                return


class StatementTurns(Executor):
    """``executor`` de aioodbc. Sirve para un pool entero: conexiones distintas trabajan a la vez."""

    def __init__(self) -> None:
        self._threads = ThreadPoolExecutor(_MAX_THREADS, thread_name_prefix="util-bbdd-aioodbc")
        self._lock = threading.Lock()
        #: Operaciones en espera de cada conexión con alguna en marcha. La que está en marcha mantiene viva la conexión:
        #: su ``id()`` no se puede repetir mientras está aquí.
        self._waiting: dict[int, deque[_Operation]] = {}

    def submit(self, fn: Callable[..., Any], /, *args: Any, **kwargs: Any) -> Future[Any]:
        """Ejecuta ``fn`` en un hilo cuando acaben las operaciones anteriores de su conexión."""
        operation = _Operation(fn, args, kwargs)
        target = _target(fn)
        if target is None:  # ``pyodbc.connect``: todavía no hay conexión
            self._threads.submit(operation.run)
            return operation
        connection = getattr(target, "connection", target)
        key = id(connection)
        with self._lock:
            waiting = self._waiting.get(key)
            if waiting is not None:
                waiting.append(operation)
                return operation
            self._waiting[key] = deque()
        self._threads.submit(self._work, connection, operation)
        return operation

    def _work(self, connection: Any, operation: _Operation) -> None:
        """Ejecuta ``operation`` y las que hayan llegado mientras; ``connection`` se recibe para mantenerla viva."""
        current: _Operation | None = operation
        while current is not None:
            current.run()
            with self._lock:
                waiting = self._waiting[id(connection)]
                current = waiting.popleft() if waiting else None
                if current is None:
                    del self._waiting[id(connection)]

    def shutdown(self, wait: bool = True, *, cancel_futures: bool = False) -> None:
        self._threads.shutdown(wait=wait, cancel_futures=cancel_futures)


#: Uno para todo el proceso, como el ejecutor por defecto de asyncio: los hilos se crean al usarlos.
STATEMENT_TURNS: Final[StatementTurns] = StatementTurns()


__all__: list[str] = ["STATEMENT_TURNS", "StatementTurns"]
