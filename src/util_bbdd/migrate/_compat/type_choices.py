"""Catálogo de tipos destino elegibles en la migración (``MigrationPlanner(type_overrides=...)``, 6.0.0).

Independiente de los ``proposals`` de los mapas ``type_map_*``, que son texto para el aviso: aquí cada alternativa es
un tipo que el emitter puede escribir tal cual. ``{p}`` marca dónde va la precisión fraccionaria de la columna origen
(``(n)``, acotada al máximo del destino); sin precisión conocida se quita.

Claves de origen: el tipo origen en mayúsculas, sin parámetros y con los espacios normalizados (``DATETIME``,
``TIMESTAMP WITH TIME ZONE``). MySQL comparte las tablas de MariaDB, como origen y como destino.
"""

from __future__ import annotations

import re

from collections.abc import Mapping
from dataclasses import dataclass

from util_bbdd._core.exceptions import InvalidArgumentError, InvalidArgumentTypeError

#: Precisión fraccionaria máxima de cada destino (familias).
_MAX_FSP: dict[str, int] = {"oracle": 9, "mariadb": 6, "postgresql": 6, "sqlserver": 7}

_PARAMS = re.compile(r"\(\s*\d+\s*(?:,\s*\d+\s*)?\)")


@dataclass(frozen=True, slots=True)
class TypeChoice:
    """Un tipo origen con alternativas de tipo destino para un par de motores.

    Attributes:
        source_type: Tipo origen (mayúsculas, sin parámetros), la clave de ``type_overrides``.
        default: Tipo destino que se usa sin ``type_overrides``.
        alternatives: Otros tipos destino que admite ``type_overrides`` (sin el ``default``).
        code: Identificador estable del motivo (para componer el texto en otro idioma).
        reason: Por qué hay elección (en español).
    """

    source_type: str
    default: str
    alternatives: tuple[str, ...]
    code: str
    reason: str
    #: Plantillas de ``alternatives`` con ``{p}`` donde va la precisión fraccionaria.
    _templates: tuple[str, ...] = ()

    def accepts(self, target_type: str) -> bool:
        """``target_type`` (sin distinguir mayúsculas ni espacios) es el ``default`` o una alternativa."""
        wanted = normalize_type(target_type)
        return wanted == normalize_type(self.default) or any(wanted == normalize_type(a) for a in self.alternatives)

    def render(self, target_type: str, fractional_precision: int | None, target_family: str) -> str:
        """Tipo destino que se emite para la alternativa ``target_type``, con ``(n)`` si su plantilla lo lleva."""
        wanted = normalize_type(target_type)
        for alternative, template in zip(self.alternatives, self._templates, strict=True):
            if wanted == normalize_type(alternative):
                if "{p}" not in template:
                    return template
                precision = (
                    "" if fractional_precision is None else f"({min(fractional_precision, _MAX_FSP[target_family])})"
                )
                return template.replace("{p}", precision)
        return self.default


def normalize_type(value: str) -> str:
    """Tipo en mayúsculas, sin parámetros ``(n)``/``(p,s)`` y con un espacio entre palabras."""
    return " ".join(_PARAMS.sub("", value).upper().split())


def _choice(source_type: str, default: str, templates: tuple[str, ...], code: str, reason: str) -> TypeChoice:
    return TypeChoice(
        source_type=source_type,
        default=default,
        alternatives=tuple(" ".join(t.replace("{p}", "").split()) for t in templates),
        code=code,
        reason=reason,
        _templates=templates,
    )


_FRACTIONS = "TYPE_CHOICE_FRACTIONAL_SECONDS"
_NO_TIME_TYPE = "TYPE_CHOICE_NO_TIME_TYPE"
_DATE_HAS_TIME = "TYPE_CHOICE_DATE_HAS_TIME"
_TIME_ZONE = "TYPE_CHOICE_TIME_ZONE"
_NATIVE = "TYPE_CHOICE_NATIVE_TYPE"
_RANGE = "TYPE_CHOICE_SAME_RANGE"
_NARROWER = "TYPE_CHOICE_NARROWER_RANGE"

_JSON_ORACLE = "Oracle 21c+ tiene tipo JSON nativo; CLOB en versiones anteriores"
_XML_ORACLE = "Oracle tiene XMLTYPE (valida el XML); CLOB lo guarda como texto"

#: (familia origen, familia destino) → tipo origen → elección.
_CATALOG: dict[tuple[str, str], dict[str, TypeChoice]] = {
    ("mariadb", "oracle"): {
        "DATETIME": _choice(
            "DATETIME",
            "DATE",
            ("TIMESTAMP{p}",),
            _FRACTIONS,
            "DATE de Oracle no guarda fracciones de segundo: por defecto DATE si la columna no las tiene y "
            "TIMESTAMP(n) si las tiene (DATETIME(n))",
        ),
        "TIME": _choice(
            "TIME",
            "VARCHAR2(15)",
            ("INTERVAL DAY TO SECOND{p}",),
            _NO_TIME_TYPE,
            "Oracle no tiene tipo de hora: texto o intervalo",
        ),
        "TIMESTAMP": _choice(
            "TIMESTAMP",
            "TIMESTAMP",
            ("TIMESTAMP{p} WITH LOCAL TIME ZONE",),
            _TIME_ZONE,
            "TIMESTAMP de MariaDB/MySQL se guarda en UTC; WITH LOCAL TIME ZONE conserva ese comportamiento",
        ),
        "JSON": _choice("JSON", "CLOB", ("JSON",), _NATIVE, _JSON_ORACLE),
    },
    ("sqlserver", "oracle"): {
        "DATETIME": _choice(
            "DATETIME",
            "TIMESTAMP(3)",
            ("DATE",),
            _FRACTIONS,
            "DATETIME de SQL Server tiene milisegundos (precisión de 3,33 ms); DATE de Oracle los pierde",
        ),
        "TIME": _choice(
            "TIME",
            "VARCHAR2(15)",
            ("INTERVAL DAY TO SECOND{p}",),
            _NO_TIME_TYPE,
            "Oracle no tiene tipo de hora: texto o intervalo",
        ),
        "XML": _choice("XML", "CLOB", ("XMLTYPE",), _NATIVE, _XML_ORACLE),
    },
    ("postgresql", "oracle"): {
        "JSON": _choice("JSON", "CLOB", ("JSON",), _NATIVE, _JSON_ORACLE),
        "JSONB": _choice("JSONB", "CLOB", ("JSON",), _NATIVE, _JSON_ORACLE),
        "TIME WITHOUT TIME ZONE": _choice(
            "TIME WITHOUT TIME ZONE",
            "VARCHAR2(15)",
            ("INTERVAL DAY TO SECOND{p}",),
            _NO_TIME_TYPE,
            "Oracle no tiene tipo de hora: texto o intervalo",
        ),
        "XML": _choice("XML", "CLOB", ("XMLTYPE",), _NATIVE, _XML_ORACLE),
    },
    ("postgresql", "mariadb"): {
        "JSON": _choice(
            "JSON", "LONGTEXT", ("JSON",), _NATIVE, "MariaDB 10.2+ y MySQL 5.7+ tienen JSON (con validación)"
        ),
    },
    ("sqlserver", "postgresql"): {
        "MONEY": _choice(
            "MONEY", "NUMERIC(19,4)", ("MONEY",), _NATIVE, "PostgreSQL tiene MONEY (depende de lc_monetary)"
        ),
    },
    ("oracle", "mariadb"): {
        "DATE": _choice(
            "DATE",
            "DATETIME",
            ("DATE",),
            _DATE_HAS_TIME,
            "DATE de Oracle incluye la hora; DATE de MariaDB/MySQL solo si la columna no la usa",
        ),
        "TIMESTAMP WITH TIME ZONE": _choice(
            "TIMESTAMP WITH TIME ZONE",
            "DATETIME(6)",
            ("VARCHAR(35)",),
            _TIME_ZONE,
            "MariaDB/MySQL no tiene tipo con zona: DATETIME la pierde; texto ISO 8601 la conserva",
        ),
    },
    ("oracle", "postgresql"): {
        "DATE": _choice(
            "DATE",
            "TIMESTAMP",
            ("DATE", "TIMESTAMP(0)"),
            _DATE_HAS_TIME,
            "DATE de Oracle incluye la hora (sin fracciones); DATE de PostgreSQL solo si la columna no la usa",
        ),
        "XMLTYPE": _choice("XMLTYPE", "XML", ("TEXT",), _NATIVE, "XML de PostgreSQL valida el documento; TEXT no"),
    },
    ("oracle", "sqlserver"): {
        "DATE": _choice(
            "DATE",
            "DATETIME2",
            ("DATE", "DATETIME2(0)"),
            _DATE_HAS_TIME,
            "DATE de Oracle incluye la hora (sin fracciones); DATE de SQL Server solo si la columna no la usa",
        ),
        "XMLTYPE": _choice("XMLTYPE", "XML", ("NVARCHAR(MAX)",), _NATIVE, "XML de SQL Server valida el documento"),
    },
    ("mariadb", "postgresql"): {
        "JSON": _choice("JSON", "JSONB", ("JSON",), _NATIVE, "JSONB (binario, indexable) o JSON (conserva el texto)"),
        "TIMESTAMP": _choice(
            "TIMESTAMP",
            "TIMESTAMPTZ",
            ("TIMESTAMP{p}",),
            _TIME_ZONE,
            "TIMESTAMP de MariaDB/MySQL se guarda en UTC (TIMESTAMPTZ); TIMESTAMP si se quiere la hora local tal cual",
        ),
    },
    ("mariadb", "sqlserver"): {
        "TINYINT": _choice(
            "TINYINT",
            "SMALLINT",
            ("TINYINT",),
            _NARROWER,
            "TINYINT de SQL Server es 0–255: solo vale si la columna no tiene negativos (p. ej. TINYINT UNSIGNED); "
            "SMALLINT cubre el rango de MariaDB",
        ),
        "TIMESTAMP": _choice(
            "TIMESTAMP",
            "DATETIME2",
            ("DATETIMEOFFSET{p}",),
            _TIME_ZONE,
            "TIMESTAMP de MariaDB/MySQL se guarda en UTC; DATETIMEOFFSET conserva la zona",
        ),
    },
    ("sqlserver", "mariadb"): {
        "DATETIMEOFFSET": _choice(
            "DATETIMEOFFSET",
            "VARCHAR(35)",
            ("DATETIME{p}",),
            _TIME_ZONE,
            "MariaDB/MySQL no tiene tipo con zona: texto (conserva el desfase) o DATETIME (lo pierde)",
        ),
        "TINYINT": _choice(
            "TINYINT",
            "SMALLINT",
            ("TINYINT UNSIGNED",),
            _RANGE,
            "TINYINT de SQL Server es 0–255: TINYINT UNSIGNED tiene el mismo rango",
        ),
    },
}

_FAMILY: dict[str, str] = {"mysql": "mariadb"}


def family(engine: str) -> str:
    """Familia de tipos del motor (MySQL usa las tablas de MariaDB)."""
    name = engine.strip().lower()
    return _FAMILY.get(name, name)


def type_choices(source_engine: str, target_engine: str) -> tuple[TypeChoice, ...]:
    """Elecciones de tipo destino del par, ordenadas por tipo origen (vacío si no hay ninguna)."""
    choices = _CATALOG.get((family(source_engine), family(target_engine)), {})
    return tuple(choices[key] for key in sorted(choices))


def resolve_overrides(source_engine: str, target_engine: str, overrides: Mapping[str, str] | None) -> dict[str, str]:
    """Valida ``overrides`` contra el catálogo del par y lo devuelve con las claves normalizadas.

    Raises:
        ValueError: Un tipo origen sin elección en el par o un tipo destino que no es una de sus alternativas.
    """
    if not overrides:
        return {}
    choices = _CATALOG.get((family(source_engine), family(target_engine)), {})
    resolved: dict[str, str] = {}
    for raw_source, raw_target in overrides.items():
        if not isinstance(raw_source, str) or not isinstance(raw_target, str):
            raise InvalidArgumentTypeError(
                f"type_overrides: se esperan textos, no {raw_source!r}: {raw_target!r}",
                code="MIGRATE_TYPE_OVERRIDE_NOT_TEXT",
                params={"source_type": repr(raw_source), "target_type": repr(raw_target)},
            )
        source = normalize_type(raw_source)
        choice = choices.get(source)
        if choice is None:
            available = sorted(choices) or ["(ninguno)"]
            raise InvalidArgumentError(
                f"type_overrides: el tipo origen {raw_source!r} no tiene alternativas de {source_engine} a "
                f"{target_engine}. Tipos con alternativas: {', '.join(available)}",
                code="MIGRATE_TYPE_OVERRIDE_NO_CHOICES",
                params={
                    "source_type": raw_source,
                    "source_engine": source_engine,
                    "target_engine": target_engine,
                    "available": sorted(choices),
                },
            )
        if not choice.accepts(raw_target):
            raise InvalidArgumentError(
                f"type_overrides: {raw_target!r} no es un tipo destino válido para {source} de {source_engine} a "
                f"{target_engine}. Válidos: {', '.join((choice.default, *choice.alternatives))}",
                code="MIGRATE_TYPE_OVERRIDE_INVALID",
                params={
                    "source_type": source,
                    "target_type": raw_target,
                    "source_engine": source_engine,
                    "target_engine": target_engine,
                    "valid": [choice.default, *choice.alternatives],
                },
            )
        resolved[source] = raw_target
    return resolved


def choice_for(source_engine: str, target_engine: str, source_type: str) -> TypeChoice | None:
    """La elección del tipo origen ``source_type`` (con o sin parámetros) en el par, o ``None``."""
    return _CATALOG.get((family(source_engine), family(target_engine)), {}).get(normalize_type(source_type))


__all__: list[str] = ["TypeChoice", "choice_for", "family", "normalize_type", "resolve_overrides", "type_choices"]
