"""Limpieza async que termina aunque se cancele la tarea (10.2.0, CON-1 y COR-03).

Cancelar una tarea interrumpe también los ``await`` de su ``finally``: el ``rollback()`` o la devolución al pool se
quedaban a medias y la conexión no volvía. Aquí la limpieza va en su propia tarea y la cancelación se propaga después.
"""

from __future__ import annotations

import asyncio

from collections.abc import Coroutine
from typing import Any, Final

#: Segundos máximos de cada paso de limpieza que habla con el servidor. Sin límite, una red caída dejaría la tarea
#: cancelada esperando para siempre; al agotarse, la conexión se cierra en lugar de volver al pool.
CLEANUP_TIMEOUT_SECONDS: Final[float] = 10.0


async def run_to_completion[T](cleanup: Coroutine[Any, Any, T]) -> T:
    """Espera ``cleanup`` hasta el final; si se cancela mientras tanto, relanza la cancelación al terminar."""
    task: asyncio.Task[T] = asyncio.ensure_future(cleanup)
    cancelled: asyncio.CancelledError | None = None
    while not task.done():
        try:
            await asyncio.shield(task)
        except asyncio.CancelledError as error:
            if task.cancelled():
                raise
            cancelled = error
        except Exception:
            break  # el error de la limpieza se relanza abajo
    if cancelled is not None:
        if not task.cancelled():
            task.exception()  # se da por leído: manda la cancelación
        raise cancelled
    return task.result()


__all__: list[str] = ["CLEANUP_TIMEOUT_SECONDS", "run_to_completion"]
