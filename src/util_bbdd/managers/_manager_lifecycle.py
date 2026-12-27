"""Helpers internos de lifecycle para managers sync y async."""

from __future__ import annotations

import logging

from collections.abc import Awaitable, Callable, Iterator
from contextlib import contextmanager
from typing import Any

from .._core.async_cleanup import run_to_completion
from .._core.exceptions import DatabaseOperationError
from ..async_utils import maybe_await
from ..connection.close import AsyncCloseMode, run_close_operation_sync


class OpenAttempt[LockT]:
    """Intento de abrir un recurso (pool, conexión o Engine): el turno para abrirlo y su error, si falló o se descartó."""

    __slots__ = ("error", "lock")

    def __init__(self, lock: LockT) -> None:
        self.lock = lock
        self.error: Exception | None = None


class SharedOpening[LockT]:
    """Reparte el fallo de una apertura entre quienes la esperaban, para que no la repitan uno detrás de otro.

    Quien va a abrir pide :meth:`join`, espera su turno (``attempt.lock``) y abre dentro de :meth:`run`. Con el servidor
    caído, los que esperaban reciben el error de ese intento; una llamada posterior lo intenta de nuevo.
    """

    def __init__(self, new_lock: Callable[[], LockT]) -> None:
        self._new_lock = new_lock
        self._current: OpenAttempt[LockT] = OpenAttempt(new_lock())

    def join(self) -> OpenAttempt[LockT]:
        """Intento en curso, o el siguiente si no hay ninguno."""
        return self._current

    def discard(self, error: Exception) -> OpenAttempt[LockT]:
        """``close()`` no espera más: devuelve un intento nuevo, con el turno libre.

        Quien esperaba el intento descartado recibe ``error``; quien lo está abriendo tiene que cerrar lo que obtenga y
        lanzarlo. El turno es otro para que una apertura colgada no bloquee las siguientes.
        """
        self._current.error = error
        self._current = OpenAttempt(self._new_lock())
        return self._current

    @contextmanager
    def run(self, attempt: OpenAttempt[LockT]) -> Iterator[None]:
        """Ejecuta la apertura con el turno ya cogido; si ``attempt`` falló mientras se esperaba, lanza su error."""
        if attempt.error is not None:
            raise attempt.error
        try:
            yield
        except Exception as error:
            attempt.error = error
            if self._current is attempt:  # si se descartó, el actual es de otro
                self._current = OpenAttempt(attempt.lock)
            raise


class SyncConnectionLifecycleManager:
    """Gestiona el ciclo de vida de conexiones sincrónicas (patrón: Manager).

    Centraliza la lógica de adquisición, liberación y cierre de recursos,
    proporcionando logging consistente y manejo uniforme de errores.
    """

    def __init__(self, db_type: str, logger: logging.Logger):
        """Inicializa el manager de ciclo de vida.

        Args:
            db_type: Tipo de base de datos (oracle, postgresql, etc.)
            logger: Logger para eventos de ciclo de vida
        """
        self.db_type: str = db_type
        self.logger: logging.Logger = logger

    def get_connection(
        self,
        *,
        pool_connection: Any,
        connection: Any,
    ) -> Any:
        """Obtiene una conexión sync desde pool o conexión directa.

        Args:
            pool_connection: Pool de conexiones (si disponible)
            connection: Conexión directa (si no hay pool)

        Returns:
            Any: Conexión adquirida

        Raises:
            DatabaseOperationError: Si no se puede adquirir conexión
        """
        if pool_connection:
            try:
                acquired_connection = pool_connection.get_connection()
            except TimeoutError as error:
                raise DatabaseOperationError(
                    f"Timeout obteniendo conexión del pool para {self.db_type}: {error}",
                    operation="CONNECT",
                    db_type=self.db_type,
                ) from error
            except RuntimeError as error:
                raise DatabaseOperationError(
                    f"Pool de conexiones no disponible para {self.db_type}: {error}",
                    operation="CONNECT",
                    db_type=self.db_type,
                ) from error
            except Exception as error:
                raise DatabaseOperationError(
                    f"Error obteniendo conexión del pool para {self.db_type}: {error}",
                    operation="CONNECT",
                    db_type=self.db_type,
                ) from error

            if acquired_connection is None:
                raise DatabaseOperationError(
                    f"Pool de conexiones devolvió conexión nula para {self.db_type}",
                    operation="CONNECT",
                    db_type=self.db_type,
                )

            self.logger.debug(f"[{self.db_type}] 📦 Conexión obtenida del pool")
            return acquired_connection

        if connection is None:
            raise DatabaseOperationError("No hay conexión disponible", db_type=self.db_type)

        return connection

    def release_connection(self, *, pool_connection: Any, connection: Any | None) -> None:
        """Devuelve una conexión sync al pool o la cierra si es directa.

        Args:
            pool_connection: Pool de conexiones (si disponible)
            connection: Conexión a liberar (opcional)
        """
        if connection is None:
            return

        if pool_connection:
            pool_connection.close_connection(connection)
            self.logger.debug(f"[{self.db_type}] 📦 Conexión devuelta al pool")
            return

        connection.close()
        self.logger.debug(f"[{self.db_type}] 🔌 Conexión cerrada")

    def close_resources(
        self,
        *,
        pool_connection: Any,
        cursor: Any,
        connection: Any,
        timeout_seconds: float | None,
        force: bool,
        dispose_engine: Callable[[], None] | None = None,
    ) -> None:
        """Cierra recursos sync y agrega errores si aparecen varios fallos.

        Args:
            pool_connection: Pool a cerrar (si disponible)
            cursor: Cursor a cerrar (si disponible)
            connection: Conexión a cerrar (si disponible)
            timeout_seconds: Timeout para cierre de conexión
            force: Forzar cierre sin graceful shutdown
            dispose_engine: Cierra el Engine de SQLAlchemy (si disponible)

        Raises:
            DatabaseOperationError: Si hay errores al cerrar recursos
        """
        close_errors: list[Exception] = []

        if dispose_engine is not None:
            try:
                dispose_engine()
            except Exception as error:
                close_errors.append(error)
                self.logger.error(f"[{self.db_type}] Error cerrando el Engine: {error}", exc_info=True)

        if pool_connection is not None:
            try:
                pool_connection.close(timeout_seconds=timeout_seconds, force=force)
                self.logger.info(f"[{self.db_type}] 🔗 Pool liberado y cerrado")
            except Exception as error:
                close_errors.append(error)
                self.logger.error(f"[{self.db_type}] Error cerrando pool: {error}", exc_info=True)

        if cursor is not None:
            try:
                run_close_operation_sync(
                    action=lambda: cursor.close(),
                    timeout_seconds=timeout_seconds,
                    action_name=f"cierre cursor {self.db_type}",
                    db_type=self.db_type,
                )
                self.logger.debug(f"[{self.db_type}] ✅ Cursor cerrado")
            except Exception as error:
                close_errors.append(error)
                self.logger.error(f"[{self.db_type}] Error cerrando cursor: {error}", exc_info=True)

        if connection is not None:
            try:
                run_close_operation_sync(
                    action=lambda: connection.close(),
                    timeout_seconds=timeout_seconds,
                    action_name=f"cierre conexión {self.db_type}",
                    db_type=self.db_type,
                )
                self.logger.info(f"[{self.db_type}] ✅ Conexión cerrada")
            except Exception as error:
                close_errors.append(error)
                self.logger.error(f"[{self.db_type}] Error cerrando conexión: {error}", exc_info=True)

        if close_errors:
            error_details: str = " | ".join(str(error) for error in close_errors)
            raise DatabaseOperationError(
                message=f"Errores cerrando recursos de base de datos: {error_details}",
                operation="CLOSE",
                db_type=self.db_type,
            ) from close_errors[0]


async def init_async_resources(
    *,
    use_pool: bool,
    create_pool: Callable[[], Awaitable[Any]],
    create_connection: Callable[[], Awaitable[Any]],
) -> tuple[bool, Any, Any]:
    """Inicializa recursos async resolviendo fallback a conexión directa."""
    resolved_use_pool: bool = use_pool
    pool_connection: Any = None
    connection: Any = None

    if resolved_use_pool:
        try:
            pool_connection = await create_pool()
        except NotImplementedError:
            resolved_use_pool = False

    if not resolved_use_pool:
        connection = await create_connection()

    return resolved_use_pool, pool_connection, connection


async def get_async_connection(
    *,
    initialized: bool,
    ensure_initialized: Callable[[], Awaitable[Any]],
    pool_connection: Any,
    connection: Any,
) -> Any:
    """Obtiene una conexión async inicializando el manager si es necesario."""
    if not initialized:
        await ensure_initialized()

    if pool_connection is not None:
        return await maybe_await(pool_connection.acquire())

    return connection


async def release_async_connection(*, pool_connection: Any, connection: Any) -> None:
    """Libera conexión async al pool o no hace nada si es directa."""
    if pool_connection is None:
        return
    await maybe_await(pool_connection.release(connection))


async def _close(action: Callable[[], Any]) -> None:
    await maybe_await(action())


async def close_async_resources(
    *,
    pool_connection: Any,
    connection: Any,
    close_mode: AsyncCloseMode,
    db_type: str = "unknown",
    logger: logging.Logger | None = None,
    dispose_engine: Callable[[], Awaitable[None]] | None = None,
) -> None:
    """Cierra recursos async compartidos, agregando errores si aparecen varios fallos.

    Espejo async de ``SyncConnectionLifecycleManager.close_resources``: un fallo
    cerrando el Engine o el pool ya no impide intentar cerrar el resto, y los
    fallos se agregan en un único ``DatabaseOperationError``.

    Args:
        pool_connection: Pool a cerrar (si disponible)
        connection: Conexión a cerrar (si disponible)
        close_mode: Política de cierre async
        db_type: Tipo de base de datos, para logging/mensajes de error
        logger: Logger a usar (por defecto, el logger del módulo)
        dispose_engine: Cierra el ``AsyncEngine`` de SQLAlchemy (si disponible)

    Raises:
        DatabaseOperationError: Si hay errores al cerrar recursos
    """
    active_logger: logging.Logger = logger or logging.getLogger(__name__)
    close_errors: list[Exception] = []

    if pool_connection is not None:
        try:
            # Hasta el final aunque se cancele: el pool ya consta como cerrado y un segundo close() no haría nada
            await run_to_completion(_close(lambda: pool_connection.close(mode=close_mode)))
        except Exception as error:
            close_errors.append(error)
            active_logger.error(f"[{db_type}] Error cerrando pool: {error}", exc_info=True)

    if connection is not None and hasattr(connection, "close"):
        try:
            await run_to_completion(_close(connection.close))
        except Exception as error:
            close_errors.append(error)
            active_logger.error(f"[{db_type}] Error cerrando conexión: {error}", exc_info=True)

    # El último: si se cancela aquí, el pool y la conexión ya están cerrados, y ``dispose()`` se puede repetir.
    if dispose_engine is not None:
        try:
            await dispose_engine()
        except Exception as error:
            close_errors.append(error)
            active_logger.error(f"[{db_type}] Error cerrando el Engine: {error}", exc_info=True)

    if close_errors:
        error_details: str = " | ".join(str(error) for error in close_errors)
        raise DatabaseOperationError(
            message=f"Errores cerrando recursos de base de datos: {error_details}",
            operation="CLOSE",
            db_type=db_type,
        ) from close_errors[0]
