"""Qué admite cada motor destino, por versión y opciones (R-1 de TY-11, 9.3.0).

Reunió en un sitio los límites que estaban repartidos (R-0 § 4): ``_oracle_strings.py``, ``_mariadb_limits.py``,
``_sqlserver_limits.py``, ``_MAX_FSP`` de ``type_choices.py``, ``identifier_rules.py``, ``unsigned_ints.py`` (retirado
tras R-5), los ``requires`` del catálogo de ``type_choices`` y los ``*_FALLBACK_TYPES`` del planificador. Lo leen los
escritores de tipos. ``tests/unit/migrate/types/test_capabilities.py`` comprueba que cada valor coincide con las
constantes que siguen vivas, que usan otras partes (identificadores, tamaño de fila, ``bulk``), para que no diverjan;
para los enteros sin signo, lo compara con los ``_UNSIGNED_WIDER`` de los escritores.

Límites medidos en MariaDB 11.4, MySQL 8.4 y SQL Server (sesiones de R-0 y R-1).

Unidades: las longitudes de texto de MariaDB/MySQL, SQL Server y PostgreSQL son caracteres; las de Oracle, las de
``length_semantics`` (``VARCHAR2(n CHAR)`` por defecto) con el tope en bytes de ``max_string_size``; las de binario,
bytes.
"""

from __future__ import annotations

import re

from dataclasses import dataclass
from typing import Literal

Engine = Literal["oracle", "mariadb", "mysql", "postgresql", "sqlserver"]
Feature = Literal["json", "boolean", "uuid"]

_ENGINES: tuple[str, ...] = ("mariadb", "mysql", "oracle", "postgresql", "sqlserver")
_VERSION = re.compile(r"\d+(?:\.\d+)*")

#: Fila de MariaDB/MySQL: 65535 bytes entre todas las columnas en línea.
_MARIADB_ROW_BYTES = 65535
#: Bytes por carácter de cada ``charset`` de MariaDB/MySQL que no es de un byte.
_MARIADB_BYTES_PER_CHAR: dict[str, int] = {"utf8mb4": 4, "utf8": 3, "utf8mb3": 3, "ucs2": 2, "utf16": 4, "utf32": 4}

#: Tipo nativo → motor → versión mínima (``()``: en todas las versiones que soporta util_bbdd). Un motor ausente no
#: tiene el tipo en ninguna versión.
_NATIVE_SINCE: dict[str, dict[str, tuple[int, ...]]] = {
    "json": {"oracle": (21,), "mariadb": (10, 2), "mysql": (5, 7), "sqlserver": (17,), "postgresql": ()},
    "boolean": {"oracle": (23,), "postgresql": ()},
    "uuid": {"mariadb": (10, 7), "postgresql": (), "sqlserver": ()},
}


@dataclass(frozen=True, slots=True)
class TypeCapabilities:
    """Lo que admite un motor destino con una versión y unas opciones.

    ``None`` en un límite significa «sin límite que el motor de tipos tenga que aplicar».

    Attributes:
        engine: Motor (``"mysql"`` distinto de ``"mariadb"``: comparten familia pero no tipos).
        family: ``"mariadb"`` para MariaDB y MySQL; el propio motor en el resto.
        version: Versión del destino, o ``None`` (cualquiera: como ``type_choices`` sin ``target_version``).
        max_string_size: Oracle: 4000 (``STANDARD``) o 32767 (``EXTENDED``); ``None`` en el resto.
        length_semantics: Oracle: ``"CHAR"`` o ``"BYTE"``; ``None`` en el resto.
        charset: MariaDB/MySQL: juego de caracteres de la tabla; ``None`` en el resto.
        varchar_max: Longitud máxima de texto variable en línea (``VARCHAR``, ``VARCHAR2``).
        nvarchar_max: Longitud máxima de texto nacional variable en línea; ``None`` si el motor no tiene tipo
            nacional propio (MariaDB/MySQL y PostgreSQL usan el texto normal).
        char_max: Longitud máxima de texto fijo (``CHAR``).
        nchar_max: Longitud máxima de texto nacional fijo (``NCHAR``).
        varbinary_max: Bytes máximos de binario variable en línea (``RAW``, ``VARBINARY``).
        bit_max: Bits máximos de ``BIT(n)``; ``None`` si el motor no tiene cadena de bits de longitud fija limitada
            (en SQL Server ``BIT`` es un booleano).
        bytes_per_char: Bytes máximos de un carácter en el juego del destino (MariaDB/MySQL según ``charset``,
            Oracle ``AL32UTF8``); ``None`` si el límite ya cuenta caracteres.
        row_max_bytes: Bytes máximos de una fila (MariaDB/MySQL); ``None`` si no aplica.
        max_fsp: Decimales de segundo máximos.
        decimal_max_precision: Dígitos máximos de un decimal exacto.
        unsigned_integers: Tiene enteros sin signo.
        identifier_max: Longitud máxima de un identificador, en ``identifier_unit``.
        identifier_unit: ``"CHAR"`` o ``"BYTE"`` (UTF-8).
        has_time_type: Tiene un tipo de solo hora (Oracle no).
        json: Tiene tipo ``JSON`` nativo en ``version``.
        boolean: Tiene tipo ``BOOLEAN`` nativo en ``version``.
        uuid: Tiene tipo ``UUID`` nativo en ``version``.

    Example:
        >>> type_capabilities("mariadb", charset="latin1").varchar_max
        65532
        >>> type_capabilities("oracle", version="19").json
        False
    """

    engine: str
    family: str
    version: tuple[int, ...] | None
    max_string_size: int | None
    length_semantics: str | None
    charset: str | None
    varchar_max: int | None
    nvarchar_max: int | None
    char_max: int | None
    nchar_max: int | None
    varbinary_max: int | None
    bit_max: int | None
    bytes_per_char: int | None
    row_max_bytes: int | None
    max_fsp: int
    decimal_max_precision: int
    unsigned_integers: bool
    identifier_max: int
    identifier_unit: str
    has_time_type: bool
    json: bool
    boolean: bool
    uuid: bool


def parse_version(value: str) -> tuple[int, ...]:
    """``"10.11.6-MariaDB"`` → ``(10, 11, 6)``.

    Raises:
        ValueError: ``value`` no contiene ningún número.
    """
    match = _VERSION.search(value)
    if match is None:
        raise ValueError(f"version {value!r} no es una versión (p. ej. '10.11', '19', '15.0')")
    return tuple(int(part) for part in match.group().split("."))


def native_type_since(feature: Feature, engine: str) -> tuple[int, ...] | None:
    """Versión mínima de ``engine`` con el tipo nativo ``feature`` (``()``: todas), o ``None`` si no lo tiene."""
    return _NATIVE_SINCE[feature].get(engine)


def _has(feature: Feature, engine: str, version: tuple[int, ...] | None) -> bool:
    since = native_type_since(feature, engine)
    return since is not None and (version is None or version >= since)


def type_capabilities(
    engine: str,
    *,
    version: str | None = None,
    max_string_size: int | None = None,
    length_semantics: str | None = None,
    charset: str | None = None,
) -> TypeCapabilities:
    """Capacidades de ``engine`` como destino.

    Args:
        engine: ``"oracle"``, ``"mariadb"``, ``"mysql"``, ``"postgresql"`` o ``"sqlserver"`` (sin distinguir
            mayúsculas).
        version: Versión del destino (``"10.11.6-MariaDB"``, ``"19"``); ``None``, cualquiera.
        max_string_size: Solo Oracle: 4000 (por defecto) o 32767.
        length_semantics: Solo Oracle: ``"CHAR"`` (por defecto) o ``"BYTE"``.
        charset: Solo MariaDB/MySQL: ``"utf8mb4"`` por defecto.

    Raises:
        ValueError: Un motor no soportado, una versión sin números, una opción de otro motor o un valor no válido.
    """
    name = engine.strip().lower()
    if name not in _ENGINES:
        raise ValueError(f"Motor no soportado: {engine!r}. Válidos: {', '.join(_ENGINES)}")
    family = "mariadb" if name == "mysql" else name
    parsed = parse_version(version) if version is not None else None
    if max_string_size is not None and family != "oracle":
        raise ValueError(f"max_string_size solo aplica a Oracle, no a {name}")
    if length_semantics is not None and family != "oracle":
        raise ValueError(f"length_semantics solo aplica a Oracle, no a {name}")
    if charset is not None and family != "mariadb":
        raise ValueError(f"charset solo aplica a MariaDB/MySQL, no a {name}")
    json, boolean, uuid = _has("json", name, parsed), _has("boolean", name, parsed), _has("uuid", name, parsed)
    if family == "oracle":
        size = 4000 if max_string_size is None else max_string_size
        if size not in (4000, 32767):
            raise ValueError(f"max_string_size {max_string_size!r} no es válido: 4000 o 32767")
        semantics = "CHAR" if length_semantics is None else length_semantics.upper()
        if semantics not in ("CHAR", "BYTE"):
            raise ValueError(f"length_semantics {length_semantics!r} no es válido: CHAR o BYTE")
        return TypeCapabilities(
            engine=name,
            family=family,
            version=parsed,
            json=json,
            boolean=boolean,
            uuid=uuid,
            max_string_size=size,
            length_semantics=semantics,
            charset=None,
            varchar_max=size,
            nvarchar_max=size // 2,  # AL16UTF16: dos bytes por carácter
            char_max=2000,
            nchar_max=1000,
            varbinary_max=2000 if size == 4000 else size,
            bit_max=None,
            bytes_per_char=4,  # AL32UTF8
            row_max_bytes=None,
            max_fsp=9,
            decimal_max_precision=38,
            unsigned_integers=False,
            identifier_max=30,  # 12.1 y anteriores; 12.2+ admite 128, se usa el mínimo seguro
            identifier_unit="BYTE",
            has_time_type=False,
        )
    if family == "mariadb":
        chosen = "utf8mb4" if charset is None else charset.lower()
        per_char = _MARIADB_BYTES_PER_CHAR.get(chosen, 1)
        inline = _MARIADB_ROW_BYTES - 3  # 2 bytes de longitud y 1 de la cabecera de NULL
        return TypeCapabilities(
            engine=name,
            family=family,
            version=parsed,
            json=json,
            boolean=boolean,
            uuid=uuid,
            max_string_size=None,
            length_semantics=None,
            charset=chosen,
            varchar_max=inline // per_char,
            nvarchar_max=None,
            char_max=255,
            nchar_max=None,
            varbinary_max=inline,
            bit_max=64,
            bytes_per_char=per_char,
            row_max_bytes=_MARIADB_ROW_BYTES,
            max_fsp=6,
            decimal_max_precision=65,
            unsigned_integers=True,
            identifier_max=64,
            identifier_unit="CHAR",
            has_time_type=True,
        )
    if family == "sqlserver":
        return TypeCapabilities(
            engine=name,
            family=family,
            version=parsed,
            json=json,
            boolean=boolean,
            uuid=uuid,
            max_string_size=None,
            length_semantics=None,
            charset=None,
            varchar_max=8000,
            nvarchar_max=4000,
            char_max=8000,
            nchar_max=4000,
            varbinary_max=8000,
            bit_max=None,
            bytes_per_char=None,
            row_max_bytes=None,
            max_fsp=7,
            decimal_max_precision=38,
            unsigned_integers=False,
            identifier_max=128,
            identifier_unit="CHAR",
            has_time_type=True,
        )
    return TypeCapabilities(  # postgresql
        engine=name,
        family=family,
        version=parsed,
        json=json,
        boolean=boolean,
        uuid=uuid,
        max_string_size=None,
        length_semantics=None,
        charset=None,
        varchar_max=None,
        nvarchar_max=None,
        char_max=None,
        nchar_max=None,
        varbinary_max=None,
        bit_max=None,
        bytes_per_char=None,
        row_max_bytes=None,
        max_fsp=6,
        decimal_max_precision=1000,
        unsigned_integers=False,
        identifier_max=63,
        identifier_unit="BYTE",
        has_time_type=True,
    )


__all__: list[str] = [
    "Engine",
    "Feature",
    "TypeCapabilities",
    "native_type_since",
    "parse_version",
    "type_capabilities",
]
