"""Catálogo tipado de parámetros de conexión por motor (8.0.0, G78 de util_bbdd_web).

:func:`get_connection_spec` dice a quien construye una conexión *qué* rellenar y *cómo*: grupos en orden fijo,
parámetros con tipo, unidad, rango, opciones, clase (``kind``) y textos localizados, y las reglas entre parámetros
(``one_of``, ``requires``, ``applies_when``). :meth:`ConnectionSpec.validate` comprueba un ``conn_params`` sin conectar;
es la misma validación que aplican :func:`~util_bbdd.connection.build_conn_params` y los managers.

Fuentes: ``data/connection_spec.json`` (estructura y reglas), ``data/i18n/<idioma>/connection.json`` (etiquetas y
ayudas) y las ``*Config`` de ``connection/config.py`` (valores por defecto: no se duplican en el JSON).

Example:
    >>> spec = get_connection_spec("postgresql", locale="en")
    >>> spec.param("port").default, spec.param("port").label
    (5432, 'Port')
    >>> [issue.code for issue in spec.validate({"host": "db"})]
    ['CONNECTION_PARAM_MISSING', 'CONNECTION_PARAM_MISSING', 'CONNECTION_PARAM_MISSING']
"""

from __future__ import annotations

import dataclasses
import json

from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from functools import cache
from pathlib import Path
from types import MappingProxyType
from typing import Any, Final, Literal, cast

from .._core.exceptions import InvalidArgumentError, InvalidDatabaseType
from .._core.i18n import DEFAULT_LOCALE, Locale, Translator, validate_locale
from .close import DEFAULT_CLOSE_TIMEOUT_SECONDS
from .config import (
    HSQLDBConnectionConfig,
    MariaDBConnectionConfig,
    MariaDBPoolConfig,
    MySQLConnectionConfig,
    MySQLPoolConfig,
    OracleConnectionConfig,
    OraclePoolConfig,
    PostgreSQLConnectionConfig,
    PostgreSQLPoolConfig,
    SQLiteConnectionConfig,
    SQLitePoolConfig,
    SQLServerConnectionConfig,
    SQLServerPoolConfig,
)

GroupCode = Literal["target", "auth", "tls", "timeouts", "driver", "pool", "advanced"]
"""Grupo de un parámetro; :attr:`ConnectionSpec.groups` los da en este orden."""

ParamLevel = Literal["basic", "advanced"]
"""``basic``: visible por defecto; ``advanced``: plegado dentro de su grupo."""

ParamType = Literal["str", "int", "float", "bool", "enum", "dict"]
"""Tipo del valor; ``enum`` admite solo :attr:`ConnectionParamSpec.options`."""

ParamUnit = Literal["s", "connections"]
"""Unidad del valor numérico."""

ParamKind = Literal["secret", "host", "port", "path", "blocked", "plain"]
"""Clase de un parámetro (ver :meth:`ConnectionParamsManager.param_kinds`)."""

RuleKind = Literal["one_of", "requires", "applies_when"]
"""Tipo de regla entre parámetros (ver :class:`ParamRule`)."""

#: Valor de una condición de :attr:`ParamRule.when` que se cumple con cualquier valor no vacío.
ANY_VALUE: Final[str] = "*"

_SPEC_PATH: Final[Path] = Path(__file__).resolve().parent.parent / "data" / "connection_spec.json"
_NAMESPACE: Final[str] = "connection"
_TRUE: Final[frozenset[str]] = frozenset({"1", "true", "yes", "y", "on"})
_FALSE: Final[frozenset[str]] = frozenset({"0", "false", "no", "n", "off", ""})

#: Configs de cada motor: de sus campos salen los valores por defecto del spec.
_CONFIGS: Final[Mapping[str, tuple[type, ...]]] = MappingProxyType(
    {
        "mariadb": (MariaDBConnectionConfig, MariaDBPoolConfig),
        "mysql": (MySQLConnectionConfig, MySQLPoolConfig),
        "oracle": (OracleConnectionConfig, OraclePoolConfig),
        "postgresql": (PostgreSQLConnectionConfig, PostgreSQLPoolConfig),
        "hsqldb": (HSQLDBConnectionConfig,),
        "sqlserver": (SQLServerConnectionConfig, SQLServerPoolConfig),
        "sqlite": (SQLiteConnectionConfig, SQLitePoolConfig),
    }
)


@dataclass(frozen=True, slots=True)
class ParamGroup:
    """Grupo de parámetros, con su etiqueta localizada."""

    code: GroupCode
    label: str


@dataclass(frozen=True, slots=True)
class ParamOption:
    """Valor admitido de un parámetro ``enum``, con su etiqueta localizada (el propio valor si no tiene)."""

    value: str
    label: str


@dataclass(frozen=True, slots=True)
class ConnectionParamSpec:
    """Un parámetro de conexión de un motor.

    Attributes:
        name: Nombre en ``conn_params``.
        group: Grupo al que pertenece.
        level: ``basic`` o ``advanced``.
        type: Tipo del valor.
        required: Obligatorio (además de los que exigen las reglas).
        default: Valor por defecto (``None``: sin valor por defecto).
        options: Valores admitidos (solo ``enum``).
        unit: Unidad de un valor numérico.
        min: Mínimo admitido (inclusive).
        max: Máximo admitido (inclusive).
        kind: Clase: ``secret`` (no mostrar ni guardar en claro), ``host``/``port`` (destino de red), ``path`` (ruta
            del sistema de ficheros), ``blocked`` (ejecuta SQL al conectar) o ``plain``.
        label: Etiqueta localizada.
        help: Ayuda localizada.
    """

    name: str
    group: GroupCode
    level: ParamLevel
    type: ParamType
    required: bool
    default: object | None
    options: tuple[ParamOption, ...]
    unit: ParamUnit | None
    min: float | None
    max: float | None
    kind: ParamKind
    label: str
    help: str


@dataclass(frozen=True, slots=True)
class ParamRule:
    """Regla entre parámetros.

    - ``one_of``: exactamente uno de :attr:`params` debe tener valor (Oracle: ``dsn``, ``service_name`` o ``sid``).
    - ``requires``: si se cumple :attr:`when`, todos los :attr:`params` deben tener valor.
    - ``applies_when``: :attr:`params` solo se admiten si se cumple :attr:`when`; con :attr:`values`, solo esos valores
      del parámetro (p. ej. ``tls_mode=verify-full`` solo con ``driver=pyodbc``).

    Una condición ``{"param": valor}`` se cumple si el valor efectivo (el dado o, si falta, el valor por defecto) es
    ``valor``, está en ``valor`` (lista) o, con :data:`ANY_VALUE`, si tiene cualquier valor.
    """

    kind: RuleKind
    params: tuple[str, ...]
    when: Mapping[str, object] = field(default_factory=dict)
    values: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class ParamIssue:
    """Un problema de un ``conn_params``: ``code`` estable (``docs/api/error_codes.md``) y sus ``params``.

    ``params`` nunca lleva el valor de un parámetro ``secret``.
    """

    code: str
    params: Mapping[str, object] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class ConnectionSpec:
    """Catálogo de parámetros de un motor en un idioma (inmutable; :func:`get_connection_spec` lo cachea).

    Attributes:
        db_type: Motor.
        locale: Idioma de las etiquetas y ayudas.
        groups: Grupos con algún parámetro, en orden fijo.
        params: Parámetros, en el orden del catálogo.
        rules: Reglas entre parámetros.
    """

    db_type: str
    locale: Locale
    groups: tuple[ParamGroup, ...]
    params: tuple[ConnectionParamSpec, ...]
    rules: tuple[ParamRule, ...]

    @property
    def names(self) -> frozenset[str]:
        """Nombres de todos los parámetros."""
        return frozenset(param.name for param in self.params)

    def param(self, name: str) -> ConnectionParamSpec:
        """El parámetro ``name``.

        Raises:
            KeyError: Si el motor no tiene ese parámetro.
        """
        for param in self.params:
            if param.name == name:
                return param
        raise KeyError(name)

    def validate(self, conn_params: Mapping[str, Any]) -> tuple[ParamIssue, ...]:
        """Problemas de ``conn_params`` sin conectar (vacío si es válido).

        Comprueba, por este orden: nombres desconocidos (``CONNECTION_PARAM_RENAMED``/``CONNECTION_PARAM_REMOVED`` si
        son de util_bbdd 7.x), obligatorios, tipo/rango/opciones de cada valor y reglas.
        ``None`` y la cadena vacía cuentan como «sin valor». No abre ficheros ni resuelve nombres.

        Args:
            conn_params: Parámetros de conexión.

        Returns:
            Los problemas, en orden estable.
        """
        from .migrate_params import is_removed, renamed_to  # migrate_params importa este módulo

        issues: list[ParamIssue] = []
        known = self.names
        for name in conn_params:
            if name in known:
                continue
            replacement = renamed_to(self.db_type, name)
            if replacement is not None:
                issues.append(_issue("CONNECTION_PARAM_RENAMED", self.db_type, param=name, replacement=replacement))
            elif is_removed(self.db_type, name):
                issues.append(_issue("CONNECTION_PARAM_REMOVED", self.db_type, param=name))
            else:
                issues.append(_issue("CONNECTION_PARAM_UNKNOWN", self.db_type, param=name))
        for param in self.params:
            if param.required and not _has_value(conn_params.get(param.name)):
                issues.append(_issue("CONNECTION_PARAM_MISSING", self.db_type, param=param.name))
        for param in self.params:
            value = conn_params.get(param.name)
            if _has_value(value) or (param.type == "bool" and value is not None):
                issue = _check_value(self.db_type, param, value)
                if issue is not None:
                    issues.append(issue)
        for rule in self.rules:
            issues.extend(self._check_rule(rule, conn_params))
        return tuple(issues)

    def check(self, conn_params: Mapping[str, Any]) -> None:
        """Como :meth:`validate`, pero lanza el primer problema.

        Raises:
            InvalidArgumentError: Con el ``code`` del problema (los obligatorios que faltan, juntos en
                ``CONNECTION_PARAMS_MISSING``; los nombres desconocidos, juntos en ``CONNECTION_PARAM_UNKNOWN``).
        """
        issues = self.validate(conn_params)
        if issues:
            raise issues_error(self, issues)

    def effective(self, conn_params: Mapping[str, Any], name: str) -> object | None:
        """Valor de ``name`` en ``conn_params`` o, si no tiene valor, su valor por defecto."""
        value = conn_params.get(name)
        if _has_value(value):
            return value
        try:
            return self.param(name).default
        except KeyError:
            return None

    def _matches(self, conn_params: Mapping[str, Any], when: Mapping[str, object]) -> bool:
        for name, expected in when.items():
            value = self.effective(conn_params, name)
            if expected == ANY_VALUE:
                if not _has_value(value):
                    return False
            elif isinstance(expected, (list, tuple)):
                if not any(_same(value, item) for item in expected):
                    return False
            elif not _same(value, expected):
                return False
        return True

    def _check_rule(self, rule: ParamRule, conn_params: Mapping[str, Any]) -> list[ParamIssue]:
        present = [name for name in rule.params if _has_value(conn_params.get(name))]
        if rule.kind == "one_of":
            if len(present) != 1:
                return [_issue("CONNECTION_PARAMS_ONE_OF", self.db_type, params=list(rule.params), present=present)]
            return []
        if not self._matches(conn_params, rule.when):
            if rule.kind == "applies_when":
                return [
                    _issue("CONNECTION_PARAM_NOT_APPLICABLE", self.db_type, param=name, when=dict(rule.when))
                    for name in present
                    if not rule.values or str(conn_params[name]).strip().lower() in rule.values
                ]
            return []
        if rule.kind == "requires":
            missing = [name for name in rule.params if name not in present]
            if missing:
                return [_issue("CONNECTION_PARAM_REQUIRES", self.db_type, params=missing, when=dict(rule.when))]
        return []


def _has_value(value: object) -> bool:
    return value is not None and not (isinstance(value, str) and value.strip() == "")


def _same(value: object, expected: object) -> bool:
    if isinstance(expected, bool):
        parsed = _parse_bool(value)
        return parsed is not None and parsed == expected
    return value is not None and str(value).strip().lower() == str(expected).strip().lower()


def _parse_bool(value: object) -> bool | None:
    if isinstance(value, bool):
        return value
    if isinstance(value, int):
        return value != 0
    if isinstance(value, str) and value.strip().lower() in _TRUE | _FALSE:
        return value.strip().lower() in _TRUE
    return None


def _issue(code: str, db_type: str, **params: object) -> ParamIssue:
    return ParamIssue(code=code, params=MappingProxyType({"db_type": db_type, **params}))


def _number(value: object, parse: Callable[[Any], float]) -> float | None:
    if isinstance(value, bool):
        return float(value)
    try:
        return parse(value)
    except TypeError, ValueError:
        return None


def _check_value(db_type: str, param: ConnectionParamSpec, value: object) -> ParamIssue | None:
    """Problema del valor de ``param`` (tipo, opciones, rango) o ``None``."""
    if param.type == "bool":
        return (
            None
            if _parse_bool(value) is not None
            else _issue("CONNECTION_PARAM_NOT_BOOLEAN", db_type, param=param.name)
        )
    if param.type == "dict":
        return None if isinstance(value, dict) else _issue("CONNECTION_PARAM_INVALID", db_type, param=param.name)
    if param.type == "enum":
        allowed = [option.value for option in param.options]
        normalized = str(value).strip().lower()
        if normalized in {item.lower() for item in allowed}:
            return None
        shown: object = "***" if param.kind == "secret" else str(value)
        return _issue("CONNECTION_PARAM_INVALID", db_type, param=param.name, value=shown, supported=allowed)
    if param.type in ("int", "float"):
        number = _number(value, int if param.type == "int" else float)
        if number is None:
            code = "CONNECTION_PARAM_NOT_INTEGER" if param.type == "int" else "CONNECTION_PARAM_NOT_NUMERIC"
            return _issue(code, db_type, param=param.name)
        if param.min is not None and number < param.min:
            return _issue("CONNECTION_PARAM_BELOW_MINIMUM", db_type, param=param.name, min=_plain(param.min))
        if param.max is not None and number > param.max:
            return _issue("CONNECTION_PARAM_ABOVE_MAXIMUM", db_type, param=param.name, max=_plain(param.max))
    return None


def _plain(number: float) -> int | float:
    return int(number) if float(number).is_integer() else number


_MESSAGES: Final[Mapping[str, str]] = MappingProxyType(
    {
        "CONNECTION_PARAM_UNKNOWN": "Parámetros no válidos para {db_type}: {params}. Parámetros válidos: {valid}",
        "CONNECTION_PARAMS_MISSING": "Faltan parámetros requeridos para {db_type}: {missing}",
        "CONNECTION_PARAM_NOT_BOOLEAN": "Parametro invalido para {db_type}: {param} debe ser booleano",
        "CONNECTION_PARAM_NOT_INTEGER": "Parametro invalido para {db_type}: {param} debe ser entero",
        "CONNECTION_PARAM_NOT_NUMERIC": "Parametro invalido para {db_type}: {param} debe ser numerico",
        "CONNECTION_PARAM_BELOW_MINIMUM": "Parametro invalido para {db_type}: {param} debe ser >= {min}",
        "CONNECTION_PARAM_ABOVE_MAXIMUM": "Parametro invalido para {db_type}: {param} debe ser <= {max}",
        "CONNECTION_PARAM_INVALID": "Parametro invalido para {db_type}: {param}={value} (admitidos: {supported})",
        "CONNECTION_PARAMS_ONE_OF": "Para {db_type} debe informar exactamente uno de: {params}",
        "CONNECTION_PARAM_REQUIRES": "Para {db_type}, con {when}, faltan: {params}",
        "CONNECTION_PARAM_NOT_APPLICABLE": "Para {db_type}, {param} solo se admite con {when}",
        "CONNECTION_PARAM_RENAMED": "Parámetro renombrado en util_bbdd 8.0 para {db_type}: use {replacement} en lugar de {param} "
        "(util_bbdd.connection.migrate_conn_params convierte los parámetros guardados)",
        "CONNECTION_PARAM_REMOVED": "Parámetro retirado en util_bbdd 8.0 para {db_type}: {param} "
        "(util_bbdd.connection.migrate_conn_params lo descarta)",
    }
)


class _Lenient(dict[str, object]):
    def __missing__(self, key: str) -> str:
        return f"{{{key}}}"


def issues_error(spec: ConnectionSpec, issues: tuple[ParamIssue, ...]) -> InvalidArgumentError:
    """Excepción del primer problema de ``issues`` (mensaje en español, como el resto de excepciones).

    Los obligatorios que faltan se agrupan en ``CONNECTION_PARAMS_MISSING`` (``missing``) y los desconocidos en
    ``CONNECTION_PARAM_UNKNOWN`` (``params``, ``valid``), como hasta 7.x. ``params["issues"]`` lleva todos los códigos.
    """
    codes = [issue.code for issue in issues]
    first = issues[0]
    if first.code == "CONNECTION_PARAM_UNKNOWN":
        unknown = [str(i.params["param"]) for i in issues if i.code == "CONNECTION_PARAM_UNKNOWN"]
        first = _issue("CONNECTION_PARAM_UNKNOWN", spec.db_type, params=unknown, valid=sorted(spec.names))
    elif first.code == "CONNECTION_PARAM_MISSING":
        missing = [str(i.params["param"]) for i in issues if i.code == "CONNECTION_PARAM_MISSING"]
        first = _issue("CONNECTION_PARAMS_MISSING", spec.db_type, missing=missing)
    params: dict[str, object] = dict(first.params)
    shown = {key: ", ".join(map(str, value)) if isinstance(value, list) else value for key, value in params.items()}
    message = _MESSAGES.get(first.code, first.code).format_map(_Lenient(shown))
    return InvalidArgumentError(message, code=first.code, params={**params, "issues": codes})


@cache
def _raw_spec() -> Mapping[str, Any]:
    return cast(Mapping[str, Any], json.loads(_SPEC_PATH.read_text(encoding="utf-8")))


@cache
def _config_defaults(db_type: str) -> Mapping[str, object]:
    """Valor por defecto de cada campo de las ``*Config`` de ``db_type`` (más ``close_timeout``)."""
    defaults: dict[str, object] = {"close_timeout": DEFAULT_CLOSE_TIMEOUT_SECONDS}
    for config_cls in _CONFIGS[db_type]:
        for config_field in dataclasses.fields(config_cls):
            if config_field.default is not dataclasses.MISSING:
                defaults[config_field.name] = config_field.default
    return MappingProxyType(defaults)


def _text(tr: Translator, db_type: str, name: str, suffix: str) -> str:
    specific = f"{_NAMESPACE}.param.{db_type}.{name}.{suffix}"
    return tr.t(specific) if tr.has(specific) else tr.t(f"{_NAMESPACE}.param.{name}.{suffix}")


def _option(tr: Translator, name: str, value: str) -> ParamOption:
    key = f"{_NAMESPACE}.option.{name}.{value}"
    return ParamOption(value=value, label=tr.t(key) if tr.has(key) else value)


def _build_param(tr: Translator, db_type: str, raw: Mapping[str, Any]) -> ConnectionParamSpec:
    name = str(raw["name"])
    default = raw["default"] if "default" in raw else _config_defaults(db_type).get(name)
    if raw.get("required"):
        default = None
    return ConnectionParamSpec(
        name=name,
        group=cast(GroupCode, raw["group"]),
        level=cast(ParamLevel, raw.get("level", "basic")),
        type=cast(ParamType, raw["type"]),
        required=bool(raw.get("required", False)),
        default=default,
        options=tuple(_option(tr, name, str(value)) for value in raw.get("options", ())),
        unit=cast(ParamUnit | None, raw.get("unit")),
        min=raw.get("min"),
        max=raw.get("max"),
        kind=cast(ParamKind, raw.get("kind", "plain")),
        label=_text(tr, db_type, name, "label"),
        help=_text(tr, db_type, name, "help"),
    )


def supported_db_types() -> tuple[str, ...]:
    """Motores con catálogo de parámetros."""
    return tuple(_raw_spec()["engines"])


@cache
def _spec(db_type: str, locale: Locale) -> ConnectionSpec:
    engine: Mapping[str, Any] = _raw_spec()["engines"][db_type]
    tr = Translator(locale)
    params = tuple(_build_param(tr, db_type, raw) for raw in engine["params"])
    used = {param.group for param in params}
    groups = tuple(
        ParamGroup(code=cast(GroupCode, code), label=tr.t(f"{_NAMESPACE}.group.{code}"))
        for code in _raw_spec()["groups"]
        if code in used
    )
    rules = tuple(
        ParamRule(
            kind=cast(RuleKind, raw["kind"]),
            params=tuple(raw["params"]),
            when=MappingProxyType(dict(raw.get("when", {}))),
            values=tuple(str(value).lower() for value in raw.get("values", ())),
        )
        for raw in engine.get("rules", ())
    )
    return ConnectionSpec(db_type=db_type, locale=locale, groups=groups, params=params, rules=rules)


def get_connection_spec(db_type: str, *, locale: Locale = DEFAULT_LOCALE) -> ConnectionSpec:
    """Catálogo de parámetros de conexión de ``db_type`` en ``locale`` (8.0.0).

    Args:
        db_type: Motor (``postgresql``, ``mysql``, ``mariadb``, ``sqlserver``, ``oracle``, ``sqlite``, ``hsqldb``).
        locale: Idioma de etiquetas y ayudas (``es`` o ``en``).

    Returns:
        El catálogo (inmutable y cacheado por motor e idioma).

    Raises:
        InvalidDatabaseType: Si el motor no tiene catálogo.
        InvalidArgumentError: Si el idioma no está soportado (``LOCALE_UNSUPPORTED``).

    Example:
        >>> get_connection_spec("sqlite").param("database").kind
        'path'
    """
    normalized = str(db_type).strip().lower()
    if normalized not in _raw_spec()["engines"]:
        raise InvalidDatabaseType(
            message=f"Tipo de base de datos sin catálogo de parámetros de conexión: {db_type}",
            db_type=str(db_type),
        )
    return _spec(normalized, validate_locale(locale))


__all__: list[str] = [
    "ANY_VALUE",
    "ConnectionParamSpec",
    "ConnectionSpec",
    "GroupCode",
    "ParamGroup",
    "ParamIssue",
    "ParamKind",
    "ParamLevel",
    "ParamOption",
    "ParamRule",
    "ParamType",
    "ParamUnit",
    "RuleKind",
    "get_connection_spec",
    "issues_error",
    "supported_db_types",
]
