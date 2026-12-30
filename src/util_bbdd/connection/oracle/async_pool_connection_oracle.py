"""Pool async para Oracle basado en python-oracledb."""

from __future__ import annotations

import logging

from typing import Any

from util_bbdd._core.exceptions import ConnectionError, PoolTimeoutError, ValidationError
from util_bbdd._core.sanitize import mask_connection_error

from ...async_utils import maybe_await
from ..close import (
    FORCE_CLOSE_TIMEOUT_SECONDS,
    AsyncCloseMode,
    normalize_close_mode,
    run_close_operation_async,
)
from ..params import ConnectionParamsManager
from ._dsn import apply_call_timeout, build_oracle_dsn, oracle_session_kwargs
from ._pool import ORACLE_POOL_IDLE_TIMEOUT_SECONDS, is_pool_wait_timeout
from ._thick_mode import reject_async_thick_mode


class AsyncOraclePool:
    """Pool de conexiones async para Oracle."""

    logger: logging.Logger = logging.getLogger(__name__)

    def __init__(
        self,
        pool: Any,
        close_timeout_seconds: float | None,
        call_timeout: int | None = None,
        acquire_timeout_seconds: float | None = None,
    ):
        self._pool: Any = pool
        self._close_timeout_seconds: float | None = close_timeout_seconds
        self._closed: bool = False
        #: ``Connection.call_timeout`` (ms) de cada conexión entregada (``query_timeout``); ``None`` = sin límite.
        self._session_params: dict[str, Any] = {"call_timeout": call_timeout}
        #: ``pool_timeout`` (``wait_timeout`` del pool), solo para el mensaje de :class:`PoolTimeoutError`.
        self._acquire_timeout_seconds: float | None = acquire_timeout_seconds

    @staticmethod
    def _build_pool_params(
        oracledb_module: Any, conn_params: dict[str, Any], pool_timeout: int | None = None
    ) -> dict[str, Any]:
        """Construye parámetros efectivos para create_pool_async.

        Con ``pool_timeout``, la espera de una conexión con el pool agotado dura como mucho esos segundos
        (``POOL_GETMODE_TIMEDWAIT``); sin él, ``POOL_GETMODE_WAIT`` espera sin límite (hotfix B2).
        """
        pool_size: int = int(conn_params.get("pool_size", 5))
        max_overflow: int = int(conn_params.get("max_overflow", 10))
        max_lifetime: int = int(conn_params.get("max_lifetime", 3600))

        dsn_value: str = build_oracle_dsn(oracledb_module, conn_params)

        wait_mode: dict[str, Any] = (
            {"getmode": getattr(oracledb_module, "POOL_GETMODE_WAIT", None)}
            if pool_timeout is None
            else {
                "getmode": getattr(oracledb_module, "POOL_GETMODE_TIMEDWAIT", None),
                "wait_timeout": pool_timeout * 1000,  # milisegundos
            }
        )
        return {
            "user": conn_params.get("user"),
            "password": conn_params.get("password"),
            "dsn": dsn_value,
            "min": 1,
            # 9.0.0: hasta max_overflow sesiones extra en los picos; ``timeout`` cierra las inactivas por encima de min.
            "max": pool_size + max_overflow,
            "increment": 1,
            **wait_mode,
            "timeout": ORACLE_POOL_IDLE_TIMEOUT_SECONDS,
            "max_lifetime_session": max_lifetime,
            **oracle_session_kwargs(conn_params),
        }

    @classmethod
    async def create(cls, conn_params: dict[str, Any]) -> AsyncOraclePool:
        """Crea un pool async de Oracle; :class:`ConnectionError` si se pide el modo thick."""
        reject_async_thick_mode(conn_params)
        try:
            import oracledb

            pool_config = ConnectionParamsManager.get_pool_config("oracle", conn_params)
            sanitized_pool_params: dict[str, Any] = pool_config.to_driver_kwargs()
            create_params: dict[str, Any] = cls._build_pool_params(
                oracledb, sanitized_pool_params, pool_timeout=pool_config.pool_timeout
            )
            close_timeout_seconds: float | None = pool_config.close_timeout

            create_pool_async = getattr(oracledb, "create_pool_async", None)
            if create_pool_async is None:
                raise RuntimeError(
                    "La versión instalada de oracledb no expone create_pool_async. "
                    "Actualice python-oracledb para usar modo async."
                )

            cls.logger.debug("🔗 Creando pool Oracle async")
            # python-oracledb 4.0.1 (verificado): create_pool_async es una función normal que devuelve el pool (no una corrutina).
            pool: Any = await maybe_await(create_pool_async(**create_params))
            cls.logger.info("✅ Pool Oracle async creado")
            return cls(
                pool,
                close_timeout_seconds=close_timeout_seconds,
                call_timeout=sanitized_pool_params.get("call_timeout"),
                acquire_timeout_seconds=pool_config.pool_timeout,
            )
        except ImportError as err:
            cls.logger.error("❌ Error: módulo oracledb no disponible")
            raise ConnectionError(
                "Módulo oracledb no disponible", db_type="oracle", details=str(err), category="driver"
            ) from err
        except ValidationError:
            raise  # un parámetro que no vale llega con su código, no como fallo de conexión
        except Exception as err:
            safe, leaks = mask_connection_error(err, conn_params.get("dsn"))  # DPY-4018 copia el dsn
            cls.logger.error(f"❌ Error creando pool Oracle async: {safe}")
            raise ConnectionError(f"Error creando pool Oracle async: {safe}", db_type="oracle", details=safe) from (
                None if leaks else err
            )

    async def acquire(self) -> Any:
        """Obtiene conexión del pool."""
        try:
            connection = await self._pool.acquire()
        except Exception as err:
            if is_pool_wait_timeout(err):
                raise PoolTimeoutError(
                    f"Timeout esperando conexión del pool async de Oracle ({self._acquire_timeout_seconds}s)",
                    timeout_seconds=self._acquire_timeout_seconds,
                    operation="acquire",
                    db_type="oracle",
                ) from err
            raise
        return apply_call_timeout(connection, self._session_params)

    async def release(self, connection: Any) -> None:
        """Devuelve conexión al pool."""
        await self._pool.release(connection)

    async def close(self, mode: AsyncCloseMode | str = "immediate") -> None:
        """Cierra pool async en modo inmediato o graceful."""
        if self._closed:
            return
        close_mode: AsyncCloseMode = normalize_close_mode(mode)
        self._closed = True

        async def _force_close() -> None:
            try:
                await maybe_await(self._pool.close(force=True))
            except TypeError:
                self.logger.warning("⚠️ Pool Oracle async no soporta force=True; reintentando close()")
                await maybe_await(self._pool.close())

        if close_mode == "immediate":
            await run_close_operation_async(
                _force_close(),
                FORCE_CLOSE_TIMEOUT_SECONDS,
                "cierre inmediato pool Oracle async",
                "oracle",
            )
            return

        closed: bool = await run_close_operation_async(
            maybe_await(self._pool.close()),
            self._close_timeout_seconds,
            "cierre pool Oracle async",
            "oracle",
        )
        if closed:
            return

        await run_close_operation_async(
            _force_close(),
            FORCE_CLOSE_TIMEOUT_SECONDS,
            "cierre forzado pool Oracle async",
            "oracle",
        )
