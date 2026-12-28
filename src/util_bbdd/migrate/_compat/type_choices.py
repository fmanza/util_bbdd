"""Catálogo de tipos destino elegibles en la migración (``MigrationPlanner(type_overrides=...)``, 6.0.0).

Independiente de los ``proposals`` de los avisos de tipo, que son texto para el usuario: aquí cada alternativa es
un tipo que el emitter puede escribir tal cual. ``{p}`` marca dónde va la precisión fraccionaria de la columna origen
(``(n)``, acotada al máximo del destino); sin precisión conocida se quita.

Claves de origen: el tipo origen en mayúsculas, sin parámetros y con los espacios normalizados (``DATETIME``,
``TIMESTAMP WITH TIME ZONE``). MySQL comparte las tablas de MariaDB, como origen y como destino.

Claves por desbordamiento (9.2.0): ``NVARCHAR(>2000)`` es un ``NVARCHAR(n)`` de más de 2000 caracteres, que hacia
Oracle con ``MAX_STRING_SIZE=STANDARD`` acaba en ``NCLOB``. ``{n}`` marca dónde va la longitud de la columna
(``VARCHAR2({n} CHAR)``); en ``type_overrides``/``column_overrides`` se escribe ``n`` o la longitud de la columna.

Una alternativa puede exigir una versión mínima del motor destino (9.1.0): ``requires`` da, por motor, la versión desde
la que existe el tipo; un motor de la familia que no aparece no lo tiene (``UUID`` existe en MariaDB 10.7+ y no en MySQL).
:func:`type_choices` quita las alternativas que el motor destino no tiene y, con ``target_version``, las que exigen una
versión mayor.
"""

from __future__ import annotations

import re

from collections.abc import Mapping
from dataclasses import dataclass, replace
from typing import NoReturn

from util_bbdd._core.exceptions import InvalidArgumentError, InvalidArgumentTypeError

#: Precisión fraccionaria máxima de cada destino (familias).
_MAX_FSP: dict[str, int] = {"oracle": 9, "mariadb": 6, "postgresql": 6, "sqlserver": 7}

_PARAMS = re.compile(r"\(\s*\d+\s*(?:,\s*\d+\s*)?\)")
#: Tipos destino con precisión fraccionaria, y la precisión escrita en uno (``TIMESTAMP(3) WITH TIME ZONE``).
_FRACTIONAL = re.compile(r"(?:DATETIME2?|DATETIMEOFFSET|TIMESTAMP(?:TZ)?|TIME)\b")
_WRITTEN_FRACTIONS = re.compile(
    r"\b(?:DATETIME2?|DATETIMEOFFSET|TIMESTAMP(?:TZ)?|TIME|SECOND)\s*\(\s*(\d+)\s*\)", re.IGNORECASE
)
#: Marca de la longitud de la columna origen en una plantilla (9.2.0).
_LENGTH = "{n}"
#: Clave por desbordamiento: ``TIPO(>N)``, columnas de más de ``N`` (9.2.0).
_OVERFLOW_KEY = re.compile(r"(.+)\(>(\d+)\)")
#: Sufijo de una alternativa que añade ``CHECK (columna IN (...))`` con los valores de un ``ENUM`` (9.2.0).
CHECK_SUFFIX = " CHECK"
#: Longitud máxima de ``VARCHAR2(n CHAR)`` con ``MAX_STRING_SIZE=STANDARD``.
_ORACLE_STANDARD_MAX = 4000


@dataclass(frozen=True, slots=True)
class TypeChoice:
    """Un tipo origen con alternativas de tipo destino para un par de motores.

    Attributes:
        source_type: Tipo origen (mayúsculas, sin parámetros), la clave de ``type_overrides``.
        default: Tipo destino que se usa sin ``type_overrides``.
        alternatives: Otros tipos destino que admite ``type_overrides`` (sin el ``default``).
        code: Identificador estable del motivo (para componer el texto en otro idioma).
        reason: Por qué hay elección (en español).
        min_version: Versión mínima del motor destino de cada alternativa, en el orden de ``alternatives`` (``None``:
            cualquier versión), p. ej. ``"10.7"`` para ``UUID`` en MariaDB (9.1.0).
        value_adapters: Conversión de valores que necesita cada alternativa al copiar los datos, en el orden de
            ``alternatives`` (``None``: ninguna), p. ej. ``"uuid_from_bytes"`` para ``RAW(16)`` → ``UUID`` (9.1.0,
            TY-13 C). ``BulkCrud`` (y por tanto ``DumpOrchestrator``) la aplica sola según el tipo de la columna
            destino; el nombre sirve para mostrarla (``util_bbdd.bulk.normalize.VALUE_ADAPTERS``).
    """

    source_type: str
    default: str
    alternatives: tuple[str, ...]
    code: str
    reason: str
    min_version: tuple[str | None, ...] = ()
    value_adapters: tuple[str | None, ...] = ()
    #: Plantillas de ``alternatives`` con ``{p}`` donde va la precisión fraccionaria.
    _templates: tuple[str, ...] = ()
    #: Por alternativa, ``((motor, versión mínima), ...)``; vacío si cualquier motor de la familia la tiene.
    _requires: tuple[tuple[tuple[str, str], ...], ...] = ()

    def accepts(self, target_type: str) -> bool:
        """``target_type`` (sin distinguir mayúsculas ni espacios) es el ``default`` o una alternativa."""
        wanted = normalize_type(target_type)
        return (
            wanted == normalize_type(self.default)
            or any(wanted == normalize_type(a) for a in self.alternatives)
            or self._length_match(target_type) is not None
        )

    def requested_length(self, target_type: str) -> int | None:
        """Longitud escrita en una alternativa con ``{n}`` (``VARCHAR2(3000 CHAR)`` → 3000); ``None`` con ``n`` u otra."""
        match = self._length_match(target_type)
        return None if match is None or match[1] == "N" else int(match[1])

    def _length_match(self, target_type: str) -> tuple[str, str] | None:
        """``(plantilla, longitud)`` de la alternativa con ``{n}`` que es ``target_type`` (longitud ``"N"`` o cifras)."""
        wanted = " ".join(target_type.upper().split())  # sin quitar los parámetros: ``(4)`` es la longitud
        for template in self._templates:
            if _LENGTH in template:
                pattern = re.escape(normalize_type(template.replace(_LENGTH, "@"))).replace("@", r"(N|\d+)")
                if (match := re.fullmatch(pattern, wanted)) is not None:
                    return template, match.group(1)
        return None

    def render(
        self,
        target_type: str,
        fractional_precision: int | None,
        target_family: str,
        char_length: int | None = None,
    ) -> str:
        """Tipo destino que se emite para la alternativa ``target_type``, con ``(n)`` si su plantilla lo lleva.

        ``char_length`` es la longitud de la columna origen, para las plantillas con ``{n}`` (9.2.0).
        """
        if (by_length := self._length_match(target_type)) is not None:
            if char_length is None:
                return self.default
            return by_length[0].replace(_LENGTH, str(max(char_length, 1)))
        wanted = normalize_type(target_type)
        # La precisión escrita (``DATETIME(3)``) manda; sin ella, la de la columna, como sin elegir tipo (11.1.0)
        written = _WRITTEN_FRACTIONS.search(target_type)
        precision = fractional_precision if written is None else int(written[1])
        if wanted == normalize_type(self.default) and _FRACTIONAL.match(wanted):
            return self.default if precision is None else _with_fractions(wanted, precision, target_family)
        # Primero con sus parámetros: ``NUMBER(3,0)`` y ``NUMBER(1,0)`` son opciones distintas (10.8.0)
        exact = _compact(target_type)
        if exact == _compact(self.default):
            return self.default
        for alternative, template in zip(self.alternatives, self._templates, strict=True):
            if exact == _compact(alternative) and "{p}" not in template:
                return template
        for alternative, template in zip(self.alternatives, self._templates, strict=True):
            if wanted == normalize_type(alternative):
                if "{p}" not in template:
                    return template
                suffix = "" if precision is None else f"({min(precision, _MAX_FSP[target_family])})"
                return template.replace("{p}", suffix)
        return self.default


def _with_fractions(target_type: str, precision: int, target_family: str) -> str:
    """``target_type`` (sin parámetros) con la precisión, acotada al máximo del destino."""
    digits = min(precision, _MAX_FSP[target_family])
    if digits == 0 and target_family == "mariadb":
        return target_type  # su precisión por defecto
    name, *rest = target_type.split(" ", 1)
    return " ".join([f"{name}({digits})", *rest])


def _compact(value: str) -> str:
    """Tipo en mayúsculas y sin espacios, con sus parámetros."""
    return "".join(value.upper().split())


def normalize_type(value: str) -> str:
    """Tipo en mayúsculas, sin parámetros ``(n)``/``(p,s)`` y con un espacio entre palabras."""
    return " ".join(_PARAMS.sub("", value).upper().split())


def _choice(
    source_type: str,
    default: str,
    templates: tuple[str, ...],
    code: str,
    reason: str,
    requires: tuple[Mapping[str, str] | None, ...] = (),
    adapters: tuple[str | None, ...] = (),
) -> TypeChoice:
    requires = requires or (None,) * len(templates)
    return TypeChoice(
        source_type=source_type,
        default=default,
        alternatives=tuple(" ".join(t.replace("{p}", "").replace(_LENGTH, "n").split()) for t in templates),
        code=code,
        reason=reason,
        min_version=(None,) * len(templates),
        value_adapters=adapters or (None,) * len(templates),
        _templates=templates,
        _requires=tuple(tuple(sorted((r or {}).items())) for r in requires),
    )


_VERSION = re.compile(r"\d+(?:\.\d+)*")


def parse_version(value: str) -> tuple[int, ...]:
    """``"10.11.6-MariaDB"`` → ``(10, 11, 6)``; la primera secuencia de números separados por puntos.

    Raises:
        InvalidArgumentError: ``value`` no contiene ningún número.
    """
    match = _VERSION.search(value)
    if match is None:
        raise InvalidArgumentError(
            f"target_version {value!r} no es una versión (p. ej. '10.11', '19', '15.0')",
            code="MIGRATE_TARGET_VERSION_INVALID",
            params={"target_version": value},
        )
    return tuple(int(part) for part in match.group().split("."))


def _for_engine(choice: TypeChoice, target_engine: str, target_version: str | None) -> TypeChoice | None:
    """``choice`` con las alternativas que tiene ``target_engine`` (y su versión); ``None`` si no queda ninguna."""
    version = parse_version(target_version) if target_version is not None else None
    kept: list[tuple[str, str, str | None, tuple[tuple[str, str], ...], str | None]] = []
    for alternative, template, requires, adapter in zip(
        choice.alternatives, choice._templates, choice._requires, choice.value_adapters, strict=True
    ):
        minimum: str | None = None
        if requires:
            minimum = dict(requires).get(target_engine)
            if minimum is None:
                continue  # el motor no tiene el tipo
            if version is not None and version < parse_version(minimum):
                continue
        kept.append((alternative, template, minimum, requires, adapter))
    if not kept:
        return None
    if len(kept) == len(choice.alternatives) and all(k[2] is None for k in kept):
        return choice
    return replace(
        choice,
        alternatives=tuple(k[0] for k in kept),
        _templates=tuple(k[1] for k in kept),
        min_version=tuple(k[2] for k in kept),
        _requires=tuple(k[3] for k in kept),
        value_adapters=tuple(k[4] for k in kept),
    )


_FRACTIONS = "TYPE_CHOICE_FRACTIONAL_SECONDS"
_NO_TIME_TYPE = "TYPE_CHOICE_NO_TIME_TYPE"
_DATE_HAS_TIME = "TYPE_CHOICE_DATE_HAS_TIME"
_TIME_ZONE = "TYPE_CHOICE_TIME_ZONE"
_NATIVE = "TYPE_CHOICE_NATIVE_TYPE"
_RANGE = "TYPE_CHOICE_SAME_RANGE"
_NARROWER = "TYPE_CHOICE_NARROWER_RANGE"

_JSON_ORACLE = "Oracle 21c+ tiene tipo JSON nativo; CLOB en versiones anteriores"
_INLINE = "TYPE_CHOICE_INLINE_TEXT"
_SMALLER = "TYPE_CHOICE_SMALLER_STORAGE"
_TEXT_TO_ORACLE = (
    "CLOB no admite =, GROUP BY, DISTINCT ni índice B-tree y es más lento de leer y escribir; VARCHAR2(4000 CHAR) "
    "solo si todos los valores caben en 4000 caracteres; VARCHAR2(32767 CHAR) solo con MAX_STRING_SIZE=EXTENDED "
    "(oracle_max_string_size=32767)"
)
#: Alternativa de texto que exige ``MAX_STRING_SIZE=EXTENDED`` en Oracle (``oracle_max_string_size=32767``).
ORACLE_EXTENDED_VARCHAR2 = "VARCHAR2(32767 CHAR)"
_TEXT_TO_SQLSERVER = (
    "VARCHAR(MAX) ocupa la mitad con texto latino, pero solo conserva todos los caracteres con una collation *_UTF8 "
    "(SQL Server 2019+) en la base de datos o en sql_server_collation"
)
_KEY_TEXT = "TYPE_CHOICE_KEY_TEXT"
_TEXT_KEY_SQLSERVER = (
    "NVARCHAR(450) admite clave, índice y DISTINCT rápido (el máximo de una clave, 900 bytes), pero rechaza al cargar "
    "los valores de más de 450 caracteres"
)
_TEXT_KEY_MARIADB = (
    "LONGTEXT no se puede usar en la clave primaria ni, en MySQL, en un índice; VARCHAR(255) sí, pero rechaza al cargar "
    "los valores de más de 255 caracteres"
)
_UUID_MARIADB = "MariaDB 10.7+ tiene UUID (16 bytes en lugar de 36); MySQL no lo tiene"
_JSON_SQLSERVER = "SQL Server 2025 tiene tipo JSON nativo (con validación); NVARCHAR(MAX) en versiones anteriores"
_BOOL_ORACLE = "Oracle 23ai tiene BOOLEAN nativo; NUMBER(1,0) en versiones anteriores"
_ORACLE_21 = ({"oracle": "21"},)
_ORACLE_23 = ({"oracle": "23"},)
_MARIADB_JSON = ({"mariadb": "10.2", "mysql": "5.7"},)
_MARIADB_UUID = ({"mariadb": "10.7"},)
_SQLSERVER_JSON = ({"sqlserver": "17"},)


def _text_to_oracle(source_type: str) -> TypeChoice:
    return _choice(source_type, "CLOB", ("VARCHAR2(4000 CHAR)", ORACLE_EXTENDED_VARCHAR2), _INLINE, _TEXT_TO_ORACLE)


_NATIONAL_TEXT_TO_ORACLE = (
    "NCLOB guarda el texto con el juego de caracteres nacional, como NVARCHAR2; CLOB, con el de la base de datos "
    "(también Unicode si es AL32UTF8). Los dos LOB no admiten =, GROUP BY, DISTINCT ni índice B-tree; VARCHAR2(4000 "
    "CHAR) solo si todos los valores caben en 4000 caracteres; VARCHAR2(32767 CHAR) solo con MAX_STRING_SIZE=EXTENDED "
    "(oracle_max_string_size=32767)"
)


def _national_text_to_oracle(source_type: str) -> TypeChoice:
    """Texto nacional sin límite hacia Oracle: ``NCLOB`` por defecto (C-17 de R-0, 9.3.0); ``CLOB``, el de 9.2.x."""
    return _choice(
        source_type,
        "NCLOB",
        ("VARCHAR2(4000 CHAR)", ORACLE_EXTENDED_VARCHAR2, "CLOB"),
        _INLINE,
        _NATIONAL_TEXT_TO_ORACLE,
    )


_INLINE_MAY_NOT_FIT = "TYPE_CHOICE_INLINE_TEXT_MAY_NOT_FIT"
_NATIONAL_TO_VARCHAR2 = (
    "NVARCHAR2 admite 2000 caracteres con MAX_STRING_SIZE=STANDARD y por encima va a NCLOB; VARCHAR2(n CHAR) lo guarda "
    "en línea (admite =, GROUP BY e índice) con el juego de caracteres de la base de datos, pero sigue limitado a 4000 "
    "bytes: con AL32UTF8 y texto con acentos u otros caracteres de varios bytes puede no caber. Perfila antes los datos "
    "(DumpConfig(profile_data=True))"
)


def _national_overflow(source_type: str) -> TypeChoice:
    return _choice(source_type, "NCLOB", (f"VARCHAR2({_LENGTH} CHAR)",), _INLINE_MAY_NOT_FIT, _NATIONAL_TO_VARCHAR2)


_ENUM_CHECK = "TYPE_CHOICE_ENUM_CHECK"
_ENUM_REASON = (
    "ENUM de MariaDB/MySQL solo admite sus valores; el destino no tiene ENUM: texto sin restricción (por defecto) o "
    "texto del largo del valor más largo con CHECK (columna IN (...)), que rechaza otro valor"
)


def _enum_check(default: str, template: str) -> TypeChoice:
    return _choice("ENUM", default, (f"{template}{CHECK_SUFFIX}",), _ENUM_CHECK, _ENUM_REASON)


def split_check(target_type: str) -> tuple[str, bool]:
    """``("VARCHAR(10)", True)`` para ``"VARCHAR(10) CHECK"`` (9.2.0); el tipo tal cual y ``False`` sin el sufijo."""
    if target_type.upper().endswith(CHECK_SUFFIX):
        return target_type[: -len(CHECK_SUFFIX)].rstrip(), True
    return target_type, False


def _text_to_sqlserver(source_type: str, *, key: bool = False) -> TypeChoice:
    """``key`` (9.7.0, M-5): añade una alternativa con longitud, para orígenes que admiten ese tipo en una clave."""
    if not key:
        return _choice(source_type, "NVARCHAR(MAX)", ("VARCHAR(MAX)",), _SMALLER, _TEXT_TO_SQLSERVER)
    return _choice(
        source_type,
        "NVARCHAR(MAX)",
        ("VARCHAR(MAX)", "NVARCHAR(450)"),
        _SMALLER,
        f"{_TEXT_TO_SQLSERVER}; {_TEXT_KEY_SQLSERVER}",
    )


def _text_to_mariadb(source_type: str) -> TypeChoice:
    return _choice(source_type, "LONGTEXT", ("VARCHAR(255)",), _KEY_TEXT, _TEXT_KEY_MARIADB)


_XML_ORACLE = "Oracle tiene XMLTYPE (valida el XML); CLOB lo guarda como texto"
# TY-13 C (9.1.0): alternativas que convierten los valores al copiar (TypeChoice.value_adapters).
_CONVERTED = "TYPE_CHOICE_VALUE_CONVERSION"
_RAW16_UUID = (
    "RAW(16) suele guardar un UUID (SYS_GUID): el tipo UUID del destino lo hace legible; al copiar, los 16 bytes se "
    "leen en orden RFC 4122"
)
_UUID_RAW16 = "RAW(16) ocupa 16 bytes en lugar de 36; al copiar, el UUID se convierte a bytes (orden RFC 4122)"
_LTZ_MARIADB = (
    "TIMESTAMP WITH LOCAL TIME ZONE guarda un instante: TIMESTAMP de MariaDB/MySQL también (en UTC), pero solo admite "
    "fechas de 1970 a 2038; DATETIME guarda la fecha y hora de la sesión tal cual"
)
_BOOL_CHAR1 = "CHAR(1) con '1'/'0', la convención de Oracle anterior a 23ai; al copiar, el booleano se convierte"
_INTERVAL_MICROS = "BIGINT en microsegundos permite sumar y comparar; al copiar, el intervalo se convierte"
_INTERVAL_TEXT = "Texto ISO 8601 (P1DT2H3M4S), legible; al copiar, el intervalo se convierte"
_UUID_FROM_BYTES = ("uuid_from_bytes",)
_BOOLEAN = "TYPE_CHOICE_BOOLEAN"
_TINYINT1 = (
    "TINYINT(1) es el booleano de MariaDB/MySQL: el tipo lógico del destino solo si la columna guarda 0 y 1 (otro "
    "valor falla o se convierte en verdadero)"
)
_BIT1_MARIADB = (
    "BIT(1) suele ser el booleano de MariaDB/MySQL (Hibernate y JPA lo usan para boolean): NUMBER(1,0) o BOOLEAN; "
    "CHAR(1) guarda el bit como '0'/'1'. Al copiar, el bit se convierte según el tipo elegido"
)
_BIT1_POSTGRESQL = (
    "BIT(1) de PostgreSQL es una cadena de un bit (el booleano es BOOLEAN): CHAR(1) la guarda como '0'/'1'; "
    "NUMBER(1,0) o BOOLEAN, si la columna se usa como booleano. Al copiar, el bit se convierte según el tipo elegido"
)

#: (familia origen, familia destino) → tipo origen → elección.
_CATALOG: dict[tuple[str, str], dict[str, TypeChoice]] = {
    ("mariadb", "oracle"): {
        "ENUM": _enum_check("VARCHAR2(255 CHAR)", f"VARCHAR2({_LENGTH} CHAR)"),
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
        "JSON": _choice("JSON", "CLOB", ("JSON",), _NATIVE, _JSON_ORACLE, _ORACLE_21),
        "LONGTEXT": _text_to_oracle("LONGTEXT"),
        "MEDIUMTEXT": _text_to_oracle("MEDIUMTEXT"),
        # D-6 (9.3.0): el bit lo convierte el volcado por la columna destino (dump/_value_policies._bits_step)
        "BIT(1)": _choice(
            "BIT(1)", "NUMBER(1,0)", ("BOOLEAN", "CHAR(1)"), _BOOLEAN, _BIT1_MARIADB, (_ORACLE_23[0], None)
        ),
        "TINYINT(1)": _choice(
            "TINYINT(1)",
            "NUMBER(3,0)",
            ("NUMBER(1,0)", "BOOLEAN", "CHAR(1)"),
            _BOOLEAN,
            f"{_TINYINT1}; {_BOOL_CHAR1}",
            (None, _ORACLE_23[0], None),
            (None, None, "bool_to_char"),
        ),  # fmt: skip
        "TEXT": _text_to_oracle("TEXT"),
        "UUID": _choice("UUID", "CHAR(36)", ("RAW(16)",), _CONVERTED, _UUID_RAW16, adapters=("uuid_to_bytes",)),
    },
    ("sqlserver", "oracle"): {
        "BIT": _choice(
            "BIT",
            "NUMBER(1,0)",
            ("BOOLEAN", "CHAR(1)"),
            _NATIVE,
            f"{_BOOL_ORACLE}; {_BOOL_CHAR1}",
            (_ORACLE_23[0], None),
            (None, "bool_to_char"),
        ),  # fmt: skip
        "UNIQUEIDENTIFIER": _choice(
            "UNIQUEIDENTIFIER", "CHAR(36)", ("RAW(16)",), _CONVERTED, _UUID_RAW16, adapters=("uuid_to_bytes",)
        ),
        "NCHAR(>2000)": _national_overflow("NCHAR(>2000)"),
        "NTEXT": _national_text_to_oracle("NTEXT"),
        "NVARCHAR(>2000)": _national_overflow("NVARCHAR(>2000)"),
        "NVARCHAR(MAX)": _national_text_to_oracle("NVARCHAR(MAX)"),
        "TEXT": _text_to_oracle("TEXT"),
        "VARCHAR(MAX)": _text_to_oracle("VARCHAR(MAX)"),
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
        # D-6 (9.3.0): el bit lo convierte el volcado por la columna destino (dump/_value_policies._bits_step)
        "BIT(1)": _choice(
            "BIT(1)", "CHAR(1)", ("NUMBER(1,0)", "BOOLEAN"), _BOOLEAN, _BIT1_POSTGRESQL, (None, _ORACLE_23[0])
        ),
        "BOOLEAN": _choice(
            "BOOLEAN",
            "NUMBER(1,0)",
            ("BOOLEAN", "CHAR(1)"),
            _NATIVE,
            f"{_BOOL_ORACLE}; {_BOOL_CHAR1}",
            (_ORACLE_23[0], None),
            (None, "bool_to_char"),
        ),  # fmt: skip
        "UUID": _choice("UUID", "CHAR(36)", ("RAW(16)",), _CONVERTED, _UUID_RAW16, adapters=("uuid_to_bytes",)),
        "JSON": _choice("JSON", "CLOB", ("JSON",), _NATIVE, _JSON_ORACLE, _ORACLE_21),
        "JSONB": _choice("JSONB", "CLOB", ("JSON",), _NATIVE, _JSON_ORACLE, _ORACLE_21),
        "CHARACTER VARYING(MAX)": _text_to_oracle("CHARACTER VARYING(MAX)"),
        "TEXT": _text_to_oracle("TEXT"),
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
        "CHARACTER VARYING(MAX)": _text_to_mariadb("CHARACTER VARYING(MAX)"),
        "TEXT": _text_to_mariadb("TEXT"),
        "JSON": _choice(
            "JSON",
            "LONGTEXT",
            ("JSON",),
            _NATIVE,
            "MariaDB 10.2+ y MySQL 5.7+ tienen JSON (con validación)",
            _MARIADB_JSON,
        ),
        "JSONB": _choice(
            "JSONB",
            "LONGTEXT",
            ("JSON",),
            _NATIVE,
            "MariaDB 10.2+ y MySQL 5.7+ tienen JSON (con validación)",
            _MARIADB_JSON,
        ),
        "UUID": _choice("UUID", "CHAR(36)", ("UUID",), _NATIVE, _UUID_MARIADB, _MARIADB_UUID),
        "INTERVAL": _choice(
            "INTERVAL", "VARCHAR(30)", ("BIGINT",), _CONVERTED, _INTERVAL_MICROS, adapters=("timedelta_to_micros",)
        ),  # fmt: skip
    },
    ("postgresql", "sqlserver"): {
        "JSON": _choice("JSON", "NVARCHAR(MAX)", ("JSON",), _NATIVE, _JSON_SQLSERVER, _SQLSERVER_JSON),
        "JSONB": _choice("JSONB", "NVARCHAR(MAX)", ("JSON",), _NATIVE, _JSON_SQLSERVER, _SQLSERVER_JSON),
        "CHARACTER VARYING(MAX)": _text_to_sqlserver("CHARACTER VARYING(MAX)", key=True),
        "TEXT": _text_to_sqlserver("TEXT", key=True),
        "INTERVAL": _choice(
            "INTERVAL", "VARCHAR(30)", ("BIGINT",), _CONVERTED, _INTERVAL_MICROS, adapters=("timedelta_to_micros",)
        ),  # fmt: skip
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
        "INTERVAL DAY TO SECOND": _choice(
            "INTERVAL DAY TO SECOND",
            "BIGINT",
            ("VARCHAR(30)",),
            _CONVERTED,
            _INTERVAL_TEXT,
            adapters=("timedelta_to_text",),
        ),  # fmt: skip
        "RAW(16)": _choice(
            "RAW(16)", "VARBINARY(16)", ("UUID",), _CONVERTED, _RAW16_UUID, _MARIADB_UUID, _UUID_FROM_BYTES
        ),
        "TIMESTAMP WITH LOCAL TIME ZONE": _choice(
            "TIMESTAMP WITH LOCAL TIME ZONE", "DATETIME", ("TIMESTAMP{p}",), _TIME_ZONE, _LTZ_MARIADB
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
        "RAW(16)": _choice("RAW(16)", "BYTEA", ("UUID",), _CONVERTED, _RAW16_UUID, adapters=_UUID_FROM_BYTES),
        "TIMESTAMP WITH LOCAL TIME ZONE": _choice(
            "TIMESTAMP WITH LOCAL TIME ZONE",
            "TIMESTAMPTZ",
            ("TIMESTAMP{p}",),
            _TIME_ZONE,
            "TIMESTAMP WITH LOCAL TIME ZONE guarda un instante (TIMESTAMPTZ); TIMESTAMP si se quiere la hora tal cual",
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
        "CLOB": _text_to_sqlserver("CLOB"),
        "NCLOB": _text_to_sqlserver("NCLOB"),
        "INTERVAL DAY TO SECOND": _choice(
            "INTERVAL DAY TO SECOND",
            "BIGINT",
            ("VARCHAR(30)",),
            _CONVERTED,
            _INTERVAL_TEXT,
            adapters=("timedelta_to_text",),
        ),  # fmt: skip
        "RAW(16)": _choice(
            "RAW(16)", "VARBINARY(16)", ("UNIQUEIDENTIFIER",), _CONVERTED, _RAW16_UUID, adapters=_UUID_FROM_BYTES
        ),
        "TIMESTAMP WITH LOCAL TIME ZONE": _choice(
            "TIMESTAMP WITH LOCAL TIME ZONE",
            "DATETIME2",
            ("DATETIMEOFFSET{p}",),
            _TIME_ZONE,
            "TIMESTAMP WITH LOCAL TIME ZONE guarda un instante; DATETIMEOFFSET conserva el desfase de la sesión",
        ),
        "XMLTYPE": _choice("XMLTYPE", "XML", ("NVARCHAR(MAX)",), _NATIVE, "XML de SQL Server valida el documento"),
    },
    ("mariadb", "postgresql"): {
        "ENUM": _enum_check("TEXT", f"VARCHAR({_LENGTH})"),
        "JSON": _choice("JSON", "JSONB", ("JSON",), _NATIVE, "JSONB (binario, indexable) o JSON (conserva el texto)"),
        "TIMESTAMP": _choice(
            "TIMESTAMP",
            "TIMESTAMPTZ",
            ("TIMESTAMP{p}",),
            _TIME_ZONE,
            "TIMESTAMP de MariaDB/MySQL se guarda en UTC (TIMESTAMPTZ); TIMESTAMP si se quiere la hora local tal cual",
        ),
        "TINYINT(1)": _choice("TINYINT(1)", "SMALLINT", ("BOOLEAN",), _BOOLEAN, _TINYINT1),
    },
    ("mariadb", "sqlserver"): {
        "ENUM": _enum_check("NVARCHAR(255)", f"NVARCHAR({_LENGTH})"),
        "JSON": _choice("JSON", "NVARCHAR(MAX)", ("JSON",), _NATIVE, _JSON_SQLSERVER, _SQLSERVER_JSON),
        "LONGTEXT": _text_to_sqlserver("LONGTEXT", key=True),
        "MEDIUMTEXT": _text_to_sqlserver("MEDIUMTEXT", key=True),
        "TEXT": _text_to_sqlserver("TEXT", key=True),
        "TINYINT": _choice(
            "TINYINT",
            "SMALLINT",
            ("TINYINT",),
            _NARROWER,
            "TINYINT de SQL Server es 0–255: solo vale si la columna no tiene negativos (p. ej. TINYINT UNSIGNED); "
            "SMALLINT cubre el rango de MariaDB",
        ),
        "TINYINT(1)": _choice("TINYINT(1)", "SMALLINT", ("BIT", "TINYINT"), _BOOLEAN, _TINYINT1),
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
        "UNIQUEIDENTIFIER": _choice("UNIQUEIDENTIFIER", "CHAR(36)", ("UUID",), _NATIVE, _UUID_MARIADB, _MARIADB_UUID),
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


def _engine_choices(source_engine: str, target_engine: str, target_version: str | None) -> dict[str, TypeChoice]:
    """Elecciones del par con las alternativas que tiene ``target_engine`` (en ``target_version``, si se da)."""
    engine = target_engine.strip().lower()
    result: dict[str, TypeChoice] = {}
    for key, choice in _CATALOG.get((family(source_engine), family(target_engine)), {}).items():
        available = _for_engine(choice, engine, target_version)
        if available is not None:
            result[key] = available
    return result


def _without_extended(choice: TypeChoice) -> TypeChoice | None:
    """``choice`` sin las alternativas que exigen ``MAX_STRING_SIZE=EXTENDED``; ``None`` si no queda ninguna."""
    keep = [i for i, a in enumerate(choice.alternatives) if normalize_type(a) != ORACLE_EXTENDED_VARCHAR2]
    if len(keep) == len(choice.alternatives):
        return choice
    if not keep:
        return None

    def pick[T](values: tuple[T, ...]) -> tuple[T, ...]:
        return tuple(values[i] for i in keep) if values else values

    return replace(
        choice,
        alternatives=pick(choice.alternatives),
        _templates=pick(choice._templates),
        min_version=pick(choice.min_version),
        _requires=pick(choice._requires),
        value_adapters=pick(choice.value_adapters),
    )


def validate_max_string_size(value: int | None) -> None:
    """Lanza ``MIGRATE_ORACLE_MAX_STRING_SIZE_INVALID`` si ``value`` no es ``None``, ``4000`` ni ``32767``."""
    if value is not None and value not in (4000, 32767):
        raise InvalidArgumentError(
            f"oracle_max_string_size {value!r} no es válido. Valores aceptados: 4000, 32767",
            code="MIGRATE_ORACLE_MAX_STRING_SIZE_INVALID",
            params={"value": value, "supported": [4000, 32767]},
        )


def type_choices(
    source_engine: str,
    target_engine: str,
    *,
    target_version: str | None = None,
    oracle_max_string_size: int | None = None,
) -> tuple[TypeChoice, ...]:
    """Elecciones de tipo destino del par, ordenadas por tipo origen (vacío si no hay ninguna).

    Solo las alternativas que tiene ``target_engine`` y, con ``target_version``, las de esa versión o anteriores. Con
    destino Oracle y ``oracle_max_string_size=4000`` (9.2.0), sin las que exigen ``MAX_STRING_SIZE=EXTENDED``
    (``VARCHAR2(32767 CHAR)``); con ``32767``, sin las claves por desbordamiento (``NVARCHAR(>2000)``), que con
    ``EXTENDED`` no acaban en LOB; ``None``, todas.
    """
    validate_max_string_size(oracle_max_string_size)
    choices = _engine_choices(source_engine, target_engine, target_version)
    if oracle_max_string_size == 4000 and family(target_engine) == "oracle":
        filtered = {key: _without_extended(choice) for key, choice in choices.items()}
        choices = {key: choice for key, choice in filtered.items() if choice is not None}
    if oracle_max_string_size == 32767 and family(target_engine) == "oracle":
        choices = {key: choice for key, choice in choices.items() if not is_overflow_key(key)}
    return tuple(choices[key] for key in sorted(choices))


def resolve_overrides(
    source_engine: str,
    target_engine: str,
    overrides: Mapping[str, str] | None,
    *,
    target_version: str | None = None,
) -> dict[str, str]:
    """Valida ``overrides`` contra el catálogo del par y lo devuelve con las claves normalizadas.

    Raises:
        ValueError: Un tipo origen sin elección en el par, un tipo destino que no es una de sus alternativas o una
            alternativa que el motor destino (o su ``target_version``) no tiene.
    """
    if target_version is not None:
        parse_version(target_version)
    if not overrides:
        return {}
    family_choices = _CATALOG.get((family(source_engine), family(target_engine)), {})
    choices = _engine_choices(source_engine, target_engine, target_version)
    resolved: dict[str, str] = {}
    for raw_source, raw_target in overrides.items():
        if not isinstance(raw_source, str) or not isinstance(raw_target, str):
            raise InvalidArgumentTypeError(
                f"type_overrides: se esperan textos, no {raw_source!r}: {raw_target!r}",
                code="MIGRATE_TYPE_OVERRIDE_NOT_TEXT",
                params={"source_type": repr(raw_source), "target_type": repr(raw_target)},
            )
        specific = _source_key(raw_source)
        source = specific if specific in family_choices else normalize_type(raw_source)
        choice = choices.get(source)
        full = family_choices.get(source)
        if full is not None and full.accepts(raw_target) and (choice is None or not choice.accepts(raw_target)):
            # Una alternativa del catálogo que este motor o versión no tiene; el default siempre vale.
            if normalize_type(raw_target) != normalize_type(full.default):
                raise_unavailable(full, raw_target, target_engine, target_version)
            resolved[source] = raw_target
            continue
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
        if choice.accepts(raw_target) and choice.requested_length(raw_target) is not None:
            raise InvalidArgumentError(
                f"type_overrides: {raw_target!r} para {source} fija una longitud; la da cada columna: escribe "
                f"{', '.join(choice.alternatives)}",
                code="MIGRATE_TYPE_OVERRIDE_INVALID",
                params={
                    "source_type": source,
                    "target_type": raw_target,
                    "source_engine": source_engine,
                    "target_engine": target_engine,
                    "valid": [choice.default, *choice.alternatives],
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


def raise_unavailable(
    choice: TypeChoice,
    target_type: str,
    target_engine: str,
    target_version: str | None,
    *,
    option: str = "type_overrides",
    code: str = "MIGRATE_TYPE_OVERRIDE_UNAVAILABLE",
) -> NoReturn:
    """Lanza el error de una alternativa del catálogo que ``target_engine`` (o su ``target_version``) no tiene."""
    wanted = normalize_type(target_type)
    requires: dict[str, str] = {}
    for alternative, req in zip(choice.alternatives, choice._requires, strict=True):
        if normalize_type(alternative) == wanted:
            requires = dict(req)
    minimum = requires.get(target_engine.strip().lower())
    detail = (
        f"exige {target_engine} {minimum} o posterior (target_version={target_version!r})"
        if minimum is not None
        else f"no existe en {target_engine} (solo en: {', '.join(f'{e} {v}+' for e, v in sorted(requires.items()))})"
    )
    raise InvalidArgumentError(
        f"{option}: {target_type!r} para {choice.source_type} {detail}",
        code=code,
        params={
            "source_type": choice.source_type,
            "target_type": target_type,
            "target_engine": target_engine,
            "target_version": target_version,
            "min_version": minimum,
        },
    )


def column_key(
    source_type: str,
    *,
    char_length: int | None = None,
    display_width: int | None = None,
    precision: int | None = None,
) -> str | None:
    """Clave con parámetros de una columna (``TINYINT(1)``, ``NVARCHAR(MAX)``, ``BIT(1)``), o ``None`` si no la tiene.

    ``char_length`` ``-1`` es el ``(max)`` de SQL Server; ``display_width``, el ancho de un entero de MariaDB/MySQL.
    ``BIT(n)`` (D-6, 9.3.0) lleva los bits en ``char_length`` (PostgreSQL) o en ``precision`` (MariaDB/MySQL); el
    ``BIT`` de SQL Server no tiene longitud y no da clave.
    El ``CHARACTER VARYING`` sin longitud de PostgreSQL es ``CHARACTER VARYING(MAX)``, texto sin límite como ``TEXT``
    (C-17 de R-0, 9.3.0).
    """
    base = normalize_type(source_type)
    if display_width is not None:
        return f"{base}({display_width})"
    if base == "RAW" and char_length:
        return f"RAW({char_length})"  # RAW(16) de Oracle: UUID (TY-13 C)
    if base == "BIT" and (bits := char_length or precision):
        return f"BIT({bits})"
    if char_length == -1 or (char_length is None and base == "CHARACTER VARYING"):
        return f"{base}(MAX)"
    return None


def _source_key(raw: str) -> str:
    """Tipo origen de ``type_overrides`` en mayúsculas y sin espacios junto a los paréntesis (``tinyint (1)``)."""
    text = " ".join(raw.upper().split())
    return re.sub(r"\s*([(),])\s*", r"\1", text)


def is_overflow_key(key: str) -> bool:
    """``key`` es una clave por desbordamiento (``NVARCHAR(>2000)``, 9.2.0)."""
    return _OVERFLOW_KEY.fullmatch(key) is not None


def choice_for(
    source_engine: str,
    target_engine: str,
    source_type: str,
    *,
    specific: str | None = None,
    char_length: int | None = None,
    oracle_max_string_size: int | None = None,
) -> TypeChoice | None:
    """La elección del tipo origen en el par, o ``None``.

    ``specific`` es la clave con parámetros de la columna (:func:`column_key`): si el catálogo la tiene, gana a la del
    tipo base (``TINYINT(1)`` antes que ``TINYINT``, 9.1.0). Después, con ``char_length``, una clave por desbordamiento
    (``NVARCHAR(>2000)`` para ``NVARCHAR(3000)``, 9.2.0), solo si la alternativa en línea cabe (hasta 4000) y salvo con
    ``oracle_max_string_size=32767``, con el que la columna no acaba en LOB.
    """
    catalog = _CATALOG.get((family(source_engine), family(target_engine)), {})
    if specific is not None and specific in catalog:
        return catalog[specific]
    if char_length is not None and 0 < char_length <= _ORACLE_STANDARD_MAX and oracle_max_string_size != 32767:
        base = normalize_type(source_type)
        for key, choice in catalog.items():
            match = _OVERFLOW_KEY.fullmatch(key)
            if match is not None and match[1] == base and char_length > int(match[2]):
                return choice
    return catalog.get(normalize_type(source_type))


__all__: list[str] = [
    "CHECK_SUFFIX",
    "ORACLE_EXTENDED_VARCHAR2",
    "TypeChoice",
    "choice_for",
    "column_key",
    "family",
    "is_overflow_key",
    "normalize_type",
    "parse_version",
    "raise_unavailable",
    "resolve_overrides",
    "split_check",
    "type_choices",
    "validate_max_string_size",
]
