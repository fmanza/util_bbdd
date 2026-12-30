"""Protocols e interfaces comunes para util_bbdd.

Define contratos que deben cumplir diferentes componentes
para garantizar compatibilidad y extensibilidad.
"""

from typing import Any, Protocol, runtime_checkable


@runtime_checkable
class ConnectionProviderProtocol(Protocol):
    """Protocol para un objeto proveedor de conexiones (expone ``get_connection()``).

    Distinto de ``_core.types.ConnectionProvider`` (FND-05: AUDIT_CODE 2026-09-22),
    que es un alias de ``Callable[[], Any]`` — un callback plano, no un objeto con
    método nombrado. Antes ambos compartían el nombre ``ConnectionProvider`` y solo
    se distinguían por un alias de import (``as ConnectionProviderProtocol``) en
    ``_core/__init__.py``; renombrado en el origen para que la colisión de nombres
    no dependa de recordar el alias correcto en cada import.
    """

    def get_connection(self) -> Any:
        """Obtiene una conexión a la base de datos.

        Returns:
            Conexión disponible

        Raises:
            ConnectionError: Si no hay conexiones disponibles
            TimeoutError: Si timeout esperando conexión
        """
        ...


@runtime_checkable
class ConnectionReleaserProtocol(Protocol):
    """Protocol para un objeto liberador de conexiones (expone ``close_connection()``).

    Distinto de ``_core.types.ConnectionReleaser`` (``Callable[[Any], None]``) — ver
    nota de ``ConnectionProviderProtocol`` (FND-05).
    """

    def close_connection(self, connection: Any) -> None:
        """Libera/devuelve una conexión.

        Args:
            connection: Conexión a liberar
        """
        ...


__all__ = [
    "ConnectionProviderProtocol",
    "ConnectionReleaserProtocol",
]
