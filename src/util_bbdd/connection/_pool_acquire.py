"""Espera acotada por ``pool_timeout`` al pedir conexión a un pool async (hotfix B2, 2026-12-17).

asyncpg, aiomysql y aioodbc esperan sin límite en ``acquire()`` cuando el pool está agotado (asyncpg admite
``acquire(timeout=...)``, pero el ``timeout`` que recibe ``create_pool`` es el de conexión, no el de espera). Aquí se
pide la conexión en una tarea y se espera como mucho ``timeout_seconds``. Si vence el plazo, se cancela la petición y,
si la conexión llegó justo al vencer, se devuelve al pool: así no se pierde una conexión prestada que nadie liberaría.
"""

from __future__ import annotations

import asyncio

from typing import Any

from .._core.exceptions import PoolTimeoutError
from ..async_utils import maybe_await


async def acquire_within(pool: Any, *, timeout_seconds: float | None, db_type: str) -> Any:
    """Conexión de ``pool.acquire()`` en ``timeout_seconds`` como mucho (``None``: sin límite).

    Args:
        pool: Pool nativo con ``acquire()`` (awaitable) y ``release(conexión)``.
        timeout_seconds: ``pool_timeout`` del motor.
        db_type: Motor, para el error.

    Raises:
        PoolTimeoutError: Si no hay conexión libre en ``timeout_seconds``.
    """
    if timeout_seconds is None:
        return await pool.acquire()
    task: asyncio.Future[Any] = asyncio.ensure_future(pool.acquire())
    try:
        done, _pending = await asyncio.wait({task}, timeout=timeout_seconds)
    except asyncio.CancelledError:
        await _discard(pool, task)
        raise
    if task in done:
        return task.result()
    await _discard(pool, task)
    raise PoolTimeoutError(
        f"Timeout esperando conexión del pool async de {db_type} ({timeout_seconds}s)",
        timeout_seconds=timeout_seconds,
        operation="acquire",
        db_type=db_type,
    )


async def _discard(pool: Any, task: asyncio.Future[Any]) -> None:
    """Cancela la petición pendiente y devuelve la conexión si llegó a entregarse."""
    task.cancel()
    try:
        connection = await task
    except asyncio.CancelledError, Exception:
        return
    await maybe_await(pool.release(connection))


__all__: list[str] = ["acquire_within"]
