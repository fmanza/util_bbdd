"""Lógica idéntica de ``SyncQueryExecutor`` y ``AsyncQueryExecutor`` (FM1 de tech-debt, 2026-12-17).

Solo contiene lo que no necesita ``await``: el resolver ligado a cada motor, la detección de parámetros de enlace y la
búsqueda y sustitución de LOB en un resultado. La lectura de cada LOB se queda en cada ejecutor, porque en async
``read()`` puede ser una corrutina (``oracledb.AsyncLOB``) y hay que esperarla.

Requisitos de la clase consumidora (atributos de instancia):
    resolver:            QueryResolver
    _bound_resolvers:    dict[str, QueryResolver]
"""

from __future__ import annotations

from typing import Any, Final

from ..query.resolver import QueryResolver
from ._placeholders import used_params
from ._transaction import CallTransaction

UNCONFIRMED_WARNING: Final[str] = (
    "La sentencia puede haber escrito y no se ha confirmado: con este driver y sin pool no se sabe si la conexión tiene "
    "otros cambios pendientes. Llama a commit() en get_connection(), o usa el manager con pool"
)
OPENED_WARNING: Final[str] = (
    "La sentencia ha abierto una transacción y no la ha terminado: con pool, lo que haya escrito se pierde al devolver la "
    "conexión. "
    "Termina el texto con COMMIT, o usa el manager con use_pool=False"
)


class QueryExecutorSharedMixin:
    """Métodos comunes de los ejecutores de queries sync y async."""

    # Declarados para mypy; los fija el ``__init__`` de cada ejecutor.
    resolver: QueryResolver
    _bound_resolvers: dict[str, QueryResolver]

    def _get_bound_resolver(self, db_type: str) -> QueryResolver:
        """Obtiene un resolver ligado al motor para reutilizar validaciones/cache."""
        normalized_db_type: str = db_type.lower().strip()
        bound_resolver: QueryResolver | None = self._bound_resolvers.get(normalized_db_type)
        if bound_resolver is None:
            bound_resolver = self.resolver.bind(normalized_db_type)
            self._bound_resolvers[normalized_db_type] = bound_resolver
        return bound_resolver

    @staticmethod
    def _describe(call: CallTransaction, err: Exception) -> str:
        """Mensaje de ``err``; si ha fallado el ``commit()``, lo dice. Con la conexión perdida no se sabe si guardó."""
        return (
            f"no se pudo confirmar la transacción y los cambios pueden no haberse guardado: {err}"
            if call.committing
            else str(err)
        )

    @staticmethod
    def _sql_uses_bind_params(sql: str, params: dict[str, Any], db_type: str = "") -> bool:
        return bool(used_params(sql, params, db_type))

    @staticmethod
    def _resolve_execute_params(sql: str, params: dict[str, Any], db_type: str = "") -> dict[str, Any] | None:
        """Parámetros que se envían con ``sql`` (:func:`used_params`); ``None`` si no usa ninguno."""
        return used_params(sql, params, db_type) or None

    @staticmethod
    def _returned_no_rows(cursor: Any) -> bool:
        """Si la sentencia no devolvió un conjunto de resultados (un ``INSERT``, un DDL): no hay filas que leer."""
        return getattr(cursor, "description", ()) is None

    @staticmethod
    def _is_lob_value(value: Any) -> bool:
        try:
            read = value.read
        except AttributeError:
            return False
        return callable(read)

    @classmethod
    def _collect_lobs(cls, value: Any, lobs: list[Any]) -> None:
        """Añade a ``lobs`` los LOB de ``value`` (una fila, una lista de filas o un valor suelto), en orden."""
        if isinstance(value, (tuple, list)):
            for item in value:
                cls._collect_lobs(item, lobs)
        elif cls._is_lob_value(value):
            lobs.append(value)

    @classmethod
    def _replace_lobs(cls, value: Any, contents: dict[int, Any]) -> Any:
        """Copia de ``value`` con cada LOB sustituido por su contenido (``contents``, indexado por ``id`` del LOB)."""
        if isinstance(value, tuple):
            return tuple(cls._replace_lobs(item, contents) for item in value)
        if isinstance(value, list):
            return [cls._replace_lobs(item, contents) for item in value]
        return contents.get(id(value), value) if cls._is_lob_value(value) else value
