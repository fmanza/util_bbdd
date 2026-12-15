"""Catálogo estático de las comprobaciones del readiness (8.0.0, util_bbdd_web G82).

:func:`readiness_catalog` publica el registro de ``_readiness_checks`` con sus textos, sin conectar ni importar
drivers: la web lo usa para explicar qué se comprueba antes de tener una conexión.
"""

from __future__ import annotations

from dataclasses import dataclass

from .._core.exceptions import InvalidDatabaseType
from .._core.i18n import DEFAULT_LOCALE, Translator, validate_locale
from .._drivers import get_supported_db_types
from ._advisory import Category, Purpose
from ._readiness_checks import checks_for

_NAMESPACE = "advisor"


def _key(check_id: str, part: str) -> str:
    """Clave del texto ``part`` (``what``/``why``) de la comprobación en ``advisor.json``."""
    return f"check_{check_id.replace('.', '_').lower()}_{part}"


@dataclass(frozen=True, slots=True)
class ReadinessCheckInfo:
    """Una comprobación del readiness, tal como la describe :func:`readiness_catalog`.

    Attributes:
        id: Identificador estable; es el ``check`` de los hallazgos que emite.
        param: Parámetro o variable que revisa (el ``param`` de sus hallazgos).
        category: Grupo (``connection``, ``pool``, ``server``, ``session``, ``privileges``, ``storage``).
        purposes: Para qué importa (``read``, ``write``, ``bulk``).
        dynamic: True si necesita conexión; False si solo lee ``conn_params``.
        privilege: Privilegio que necesita la consulta, si no basta con conectar.
        min_version: Versión mínima del servidor en la que existe lo que revisa.
        what: Qué se comprueba, en el idioma pedido.
        why: Por qué importa, en el idioma pedido.
    """

    id: str
    param: str
    category: Category
    purposes: frozenset[Purpose]
    dynamic: bool
    privilege: str | None
    min_version: str | None
    what: str
    why: str


def readiness_catalog(db_type: str, *, locale: str = DEFAULT_LOCALE) -> tuple[ReadinessCheckInfo, ...]:
    """Las comprobaciones del readiness de ``db_type`` con sus textos en ``locale``; no conecta.

    Args:
        db_type: Motor de la librería (``postgresql``, ``mysql``, ``mariadb``, ``sqlserver``, ``oracle``, ``sqlite``,
            ``hsqldb``).
        locale: Idioma de ``what``/``why`` (``es`` o ``en``).

    Returns:
        Las comprobaciones en el orden del registro; ``()`` si el motor no tiene (HSQLDB).

    Raises:
        InvalidDatabaseType: Si el motor no existe.
        InvalidArgumentError: Si el idioma no está soportado (``LOCALE_UNSUPPORTED``).

    Example:
        >>> [c.id for c in readiness_catalog("sqlite")][:2]
        ['sqlite.param_value', 'sqlite.database']
    """
    translator = Translator(validate_locale(locale))
    normalized = str(db_type).strip().lower()
    if normalized not in get_supported_db_types():
        raise InvalidDatabaseType(message=f"Tipo de base de datos no soportado: {db_type}", db_type=str(db_type))
    return tuple(
        ReadinessCheckInfo(
            id=check.id,
            param=check.param,
            category=check.category,
            purposes=check.purposes,
            dynamic=check.dynamic,
            privilege=check.privilege,
            min_version=check.min_version,
            what=translator.t(f"{_NAMESPACE}.{_key(check.id, 'what')}"),
            why=translator.t(f"{_NAMESPACE}.{_key(check.id, 'why')}"),
        )
        for check in checks_for(normalized)
    )


__all__: list[str] = ["ReadinessCheckInfo", "readiness_catalog"]
