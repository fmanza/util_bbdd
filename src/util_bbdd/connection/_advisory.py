"""Tipos compartidos del sistema de verificación de condiciones de ejecución por motor."""

from __future__ import annotations

import logging
import threading

from collections.abc import Callable, Hashable, Mapping
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Literal, Protocol

from .._core.i18n import Translator

#: Catálogo de las recomendaciones: ``data/i18n/<idioma>/advisor.json`` (6.0.0).
_ADVISOR_NAMESPACE = "advisor"
_ES = Translator()

#: Avisos ya emitidos por ``warn_once`` (estado de proceso, como ``EngineReadinessAdvisor.report_once``): la misma
#: configuración se repite en cada conexión de un pool o de un Engine y el aviso solo aporta la primera vez.
_WARNED: set[Hashable] = set()
_WARNED_LOCK = threading.Lock()


def warn_once(logger: logging.Logger, key: Hashable, message: str) -> None:
    """Emite ``message`` como WARNING la primera vez que aparece ``key`` en el proceso."""
    with _WARNED_LOCK:
        if key in _WARNED:
            return
        _WARNED.add(key)
    logger.warning(message)


def reset_warned() -> None:
    """Olvida los avisos emitidos (tests)."""
    with _WARNED_LOCK:
        _WARNED.clear()


@dataclass(frozen=True, slots=True)
class AdvisoryFinding:
    """Un hallazgo del verificador de condiciones de ejecución de un motor de BD.

    Attributes:
        level: Severidad.
        param: Parámetro o variable revisado.
        current: Valor actual.
        recommendation: Recomendación en español (vacía en los OK).
        code: Clave estable de la recomendación en ``data/i18n/<idioma>/advisor.json`` (6.0.0); vacía si no hay.
        params: Valores de los marcadores de la recomendación (6.0.0).
    """

    level: Literal["OK", "INFO", "WARNING", "CRITICAL"]
    param: str
    current: str
    recommendation: str
    code: str = ""
    params: Mapping[str, object] = field(default_factory=dict, hash=False)

    def recommendation_in(self, translator: Translator) -> str:
        """La recomendación en el idioma de ``translator`` (6.0.0); sin ``code``, :attr:`recommendation` tal cual."""
        if not self.code:
            return self.recommendation
        return translator.t(f"{_ADVISOR_NAMESPACE}.{self.code}", **self.params)


def advice(code: str, /, **params: object) -> dict[str, Any]:
    """Argumentos ``recommendation``, ``code`` y ``params`` de un :class:`AdvisoryFinding` (6.0.0).

    La recomendación en español sale del catálogo (``advisor.<code>``), así que es la misma que compone
    :meth:`AdvisoryFinding.recommendation_in` con un ``Translator`` español.

    Example:
        >>> AdvisoryFinding(level="WARNING", param="pool_size", current="2", **advice("mysql_pool_size_min"))
    """
    if not code:
        return {"recommendation": "", "code": "", "params": {}}
    return {"recommendation": _ES.t(f"{_ADVISOR_NAMESPACE}.{code}", **params), "code": code, "params": params}


@dataclass(frozen=True, slots=True)
class EngineReadinessReport:
    """Resultado de :meth:`EngineReadinessAdvisor.assess`: los hallazgos y en qué condiciones se obtuvieron.

    Distingue «sin hallazgos» de «no auditado»: un motor sin checks tiene ``supported=False`` y una verificación sin
    conexión, ``dynamic=False`` con el motivo en ``error``.

    Attributes:
        db_type: Motor verificado, tal como se pidió.
        findings: Hallazgos ordenados por severidad descendente.
        checked_at: Momento de la verificación (UTC, con zona horaria).
        dynamic: True si hubo conexión y se intentaron los checks dinámicos (variables del servidor).
        supported: False si el motor no tiene checks (``findings`` vacío).
        error: Por qué no hubo checks dinámicos; solo el tipo de la excepción, nunca su mensaje (puede llevar la URL).

    Examples:
        >>> report = EngineReadinessAdvisor().assess("postgresql", {"pool_size": 2})
        >>> report.dynamic, report.supported
        (False, True)
    """

    db_type: str
    findings: tuple[AdvisoryFinding, ...]
    checked_at: datetime
    dynamic: bool
    supported: bool
    error: str | None = None


class ConnParamReader:
    """Lee ``conn_params`` con tipo validado para los checks estáticos (T-07, 2026-10-16).

    Antes, ``int()``/``bool()`` sin validar: ``keepalives="false"`` daba ``True`` y un ``"abc"`` hacía perder todos los
    hallazgos del motor. Ahora un valor inválido devuelve ``None`` (su check se omite) y deja un CRITICAL en
    :attr:`invalid`; el resto de checks sigue. Ausente o ``None``: el valor por defecto.

    Examples:
        >>> reader = ConnParamReader({"pool_size": "abc", "keepalives": "false"}, "postgresql")
        >>> reader.as_int("pool_size", 5), reader.as_bool("keepalives", True), [f.param for f in reader.invalid]
        (None, False, ['pool_size'])
    """

    def __init__(self, conn_params: dict[str, Any], db_type: str) -> None:
        self._conn_params: dict[str, Any] = conn_params
        self._db_type: str = db_type
        #: CRITICAL de cada parámetro con un valor inválido, en el orden en que se leyeron.
        self.invalid: list[AdvisoryFinding] = []

    def as_int(self, key: str, default: int) -> int | None:
        """Entero (también ``"10"``); ``None`` si no lo es."""
        from .config import _to_int

        return self._read(
            key, default, lambda value: _to_int(value, key, self._db_type), "connection_param_not_integer"
        )

    def as_float(self, key: str, default: float) -> float | None:
        """Número (también ``"2.5"``); ``None`` si no lo es."""
        from .config import _to_float

        return self._read(
            key, default, lambda value: _to_float(value, key, self._db_type), "connection_param_not_numeric"
        )

    def as_bool(self, key: str, default: bool) -> bool | None:
        """Booleano (``True``/``False``, ``1``/``0``, ``"true"``/``"false"``, ``"yes"``/``"no"``, ``"on"``/``"off"``)."""
        from .config import _to_bool

        return self._read(
            key, default, lambda value: _to_bool(value, key, self._db_type), "connection_param_not_boolean"
        )

    def _read[T](self, key: str, default: T, parse: Callable[[Any], T], code: str) -> T | None:
        value = self._conn_params.get(key)
        if value is None:
            return default
        try:
            return parse(value)
        except ValueError:
            self.invalid.append(
                AdvisoryFinding(level="CRITICAL", param=key, current=str(value), **advice(code, param=key))
            )
            return None


class ReadinessValidator(Protocol):
    """Checks de un motor para ``EngineReadinessAdvisor`` (Strategy; T-06, 2026-10-16).

    Lo cumplen ``PostgreSQLVariableValidator``, ``SQLServerVariableValidator``, ``OracleVariableValidator``,
    ``SQLiteVariableValidator`` y el interno ``MySQLReadinessValidator``. El advisor crea una instancia por verificación,
    llama a :meth:`check_static` y, con conexión, a :meth:`check_dynamic`.
    """

    def check_static(self, conn_params: dict[str, Any]) -> list[AdvisoryFinding]:
        """Hallazgos a partir de ``conn_params`` (sin conexión)."""
        ...

    def check_dynamic(self, connection: Any, conn_params: dict[str, Any]) -> list[AdvisoryFinding]:
        """Hallazgos a partir de los parámetros del servidor leídos con ``connection``."""
        ...


def fmt_bytes(size_bytes: int) -> str:
    """Convierte bytes a formato legible (GB, MB, KB, B)."""
    for unit, div in (("GB", 1_073_741_824), ("MB", 1_048_576), ("KB", 1024)):
        if size_bytes >= div:
            return f"{size_bytes / div:.1f} {unit}"
    return f"{size_bytes} B"


__all__: list[str] = [
    "AdvisoryFinding",
    "ConnParamReader",
    "EngineReadinessReport",
    "ReadinessValidator",
    "advice",
    "fmt_bytes",
    "reset_warned",
    "warn_once",
]
