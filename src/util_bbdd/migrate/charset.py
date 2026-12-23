"""Validación y constantes de charset/collation para MariaDB y MySQL."""

from __future__ import annotations

import re

from util_bbdd._core.exceptions import InvalidArgumentError

DEFAULT_CHARSET: str = "utf8mb4"
DEFAULT_COLLATION: str = "utf8mb4_uca1400_ai_ci"
#: Collation por defecto con destino MySQL (MySQL 8): ``utf8mb4_uca1400_ai_ci`` solo existe en MariaDB ≥ 10.10.
DEFAULT_COLLATION_MYSQL: str = "utf8mb4_0900_ai_ci"
#: Collations de ``VALID_COLLATIONS`` que MySQL no reconoce.
MYSQL_UNSUPPORTED_COLLATIONS: frozenset[str] = frozenset({"utf8mb4_uca1400_ai_ci"})

#: Bytes máximos de un carácter en cada charset de MariaDB y MySQL (``information_schema.CHARACTER_SETS.MAXLEN``, MariaDB
#: 11.4 y MySQL 8.4; ``utf8`` es el nombre antiguo de ``utf8mb3``). ``ucs2`` y ``utf8mb3`` no llegan a todo Unicode.
BYTES_PER_CHAR: dict[str, int] = {
    **dict.fromkeys(
        "armscii8 ascii binary cp1250 cp1251 cp1252 cp1256 cp1257 cp850 cp852 cp866 dec8 geostd8 greek hebrew hp8 keybcs2 "
        "koi8r koi8u latin1 latin2 latin5 latin7 macce macroman swe7 tis620".split(),
        1,
    ),
    **dict.fromkeys("big5 cp932 euckr gb2312 gbk sjis ucs2".split(), 2),
    **dict.fromkeys("eucjpms ujis utf8 utf8mb3".split(), 3),
    **dict.fromkeys("gb18030 utf16 utf16le utf32 utf8mb4".split(), 4),
}
#: Charsets que admiten cualquier carácter Unicode.
FULL_UNICODE_CHARSETS: frozenset[str] = frozenset({"gb18030", "utf16", "utf16le", "utf32", "utf8mb4"})
#: Charsets a los que MariaDB aplica las collations ``uca1400_*``, que existen sin charset delante.
_UCA1400_CHARSETS: frozenset[str] = frozenset({"ucs2", "utf16", "utf32", "utf8", "utf8mb3", "utf8mb4"})

#: Charsets que admite el planificador; que exista en el servidor lo comprueba ``check_target(validate_objects=True)``.
VALID_CHARSETS: frozenset[str] = frozenset(BYTES_PER_CHAR)

#: Collations habituales; se admite cualquier otra que empiece por un charset conocido o por ``uca1400_`` (10.0.0).
VALID_COLLATIONS: frozenset[str] = frozenset(
    {
        # utf8mb4 — general
        "utf8mb4_uca1400_ai_ci",
        "utf8mb4_unicode_ci",
        "utf8mb4_unicode_520_ci",
        "utf8mb4_general_ci",
        "utf8mb4_bin",
        "utf8mb4_0900_ai_ci",
        # utf8mb4 — español
        # _spanish2_ci: español moderno (ch y ll NO son letras independientes desde 1994)
        # _spanish_ci:  español tradicional (ch y ll SÍ son letras independientes, pre-1994)
        "utf8mb4_spanish2_ci",
        "utf8mb4_spanish_ci",
        # utf8 — general
        "utf8_general_ci",
        "utf8_unicode_ci",
        "utf8_bin",
        # utf8 — español
        "utf8_spanish2_ci",
        "utf8_spanish_ci",
        # latin1
        "latin1_swedish_ci",
        "latin1_general_ci",
        "latin1_bin",
        "latin1_spanish_ci",
        # otros
        "ascii_general_ci",
        "ascii_bin",
        "binary",
    }
)

# Mapa de compatibilidad charset → collations válidas.
# Solo incluye charsets con collations definidas en VALID_COLLATIONS.
# Para charsets sin entrada (latin2, cp125x, ucs2, utf16, utf32) no se valida la combinación.
CHARSET_COLLATION_MAP: dict[str, frozenset[str]] = {
    "utf8mb4": frozenset(
        {
            "utf8mb4_uca1400_ai_ci",
            "utf8mb4_unicode_ci",
            "utf8mb4_unicode_520_ci",
            "utf8mb4_general_ci",
            "utf8mb4_bin",
            "utf8mb4_0900_ai_ci",
            "utf8mb4_spanish2_ci",
            "utf8mb4_spanish_ci",
        }
    ),
    "utf8": frozenset(
        {
            "utf8_general_ci",
            "utf8_unicode_ci",
            "utf8_bin",
            "utf8_spanish2_ci",
            "utf8_spanish_ci",
        }
    ),
    "latin1": frozenset(
        {
            "latin1_swedish_ci",
            "latin1_general_ci",
            "latin1_bin",
            "latin1_spanish_ci",
        }
    ),
    "ascii": frozenset(
        {
            "ascii_general_ci",
            "ascii_bin",
        }
    ),
    "binary": frozenset({"binary"}),
}


_SIMPLE_NAME: re.Pattern[str] = re.compile(r"[A-Za-z]\w*", re.ASCII)
#: Todas las de MariaDB 11.4 y MySQL 8.4 acaban así, salvo ``binary``.
_COLLATION_NAME: re.Pattern[str] = re.compile(r"[a-z]\w*_(?:ci|cs|bin|ks|w2)", re.ASCII)
_STORAGE_ENGINE_RE: re.Pattern[str] = re.compile(r"^[A-Za-z]\w*$", re.ASCII)  # ASCII: sin él, \w admite letras Unicode


def validate_storage_engine(engine: str) -> str:
    """Valida el motor de almacenamiento de MariaDB/MySQL (``ENGINE=...``) como identificador simple (A9).

    Se escribe sin comillas en el DDL: cualquier otra cosa (``"InnoDB; DROP TABLE x"``) acabaría en el script. No se
    limita a una lista: InnoDB, Aria, MyISAM, ColumnStore, RocksDB... son válidos.

    Args:
        engine: Motor de almacenamiento (ej. ``"InnoDB"``).

    Returns:
        El nombre sin espacios alrededor.

    Raises:
        ValueError: Si no es un identificador simple (letra inicial, luego letras, dígitos o ``_``).
    """
    normalized = engine.strip()
    if not _STORAGE_ENGINE_RE.match(normalized):
        raise InvalidArgumentError(
            f"engine '{engine}' no es un nombre de motor de almacenamiento válido (p. ej. InnoDB, Aria)",
            code="MIGRATE_STORAGE_ENGINE_INVALID",
            params={"engine": engine},
        )
    return normalized


def charset_of_collation(collation: str) -> str | None:
    """Charset de una collation de MariaDB o MySQL, que es el principio de su nombre; ``None`` si no lo lleva.

    Example:
        >>> charset_of_collation("latin1_spanish_ci"), charset_of_collation("uca1400_ai_ci")
        ('latin1', None)
    """
    prefix = collation.strip().lower().split("_", 1)[0]
    return prefix if prefix in VALID_CHARSETS else None


def validate_text_name(name: str) -> str:
    """Comprueba que un charset o una collation es un identificador simple: va sin comillas en el DDL (10.0.0).

    Raises:
        ValueError: Si no lo es.
    """
    if not _SIMPLE_NAME.fullmatch(name):
        raise InvalidArgumentError(
            f"Charset o collation no válidos: {name!r}. Solo letras, dígitos y «_», empezando por letra",
            code="MIGRATE_TEXT_NAME_INVALID",
            params={"name": name},
        )
    return name


def validate_text_options(charset: str | None, collation: str | None, *, mysql: bool) -> tuple[str | None, str | None]:
    """Charset y collation de las tablas, normalizados; ``None`` deja el de la base de datos o el del servidor (10.0.0).

    Raises:
        ValueError: Alguno no es válido o no van juntos.
    """
    chosen = None if charset is None else validate_charset(charset)
    order = None
    if collation is not None:
        order = validate_mysql_collation(collation) if mysql else validate_collation(collation)
    if chosen is not None and order is not None:
        validate_charset_collation_pair(chosen, order)
    return chosen, order


def validate_charset(charset: str) -> str:
    """Valida y normaliza un charset MariaDB.

    Args:
        charset: Nombre del charset (ej. "utf8mb4").

    Returns:
        Charset normalizado en minúsculas.

    Raises:
        ValueError: Si el charset no está en la lista soportada.
    """
    normalized = charset.strip().lower()
    if normalized not in VALID_CHARSETS:
        valid = ", ".join(sorted(VALID_CHARSETS))
        raise InvalidArgumentError(
            f"Charset '{charset}' no soportado. Opciones: {valid}",
            code="MIGRATE_CHARSET_UNSUPPORTED",
            params={"charset": charset, "supported": sorted(VALID_CHARSETS)},
        )
    return normalized


def validate_collation(collation: str) -> str:
    """Valida y normaliza una collation MariaDB.

    Admite las de ``VALID_COLLATIONS`` y, con el final habitual (``_ci``, ``_cs``, ``_bin``), cualquiera que empiece
    por un charset conocido (``utf8mb4_polish_ci``) o por ``uca1400_`` (10.0.0). Que exista en el servidor lo comprueba
    ``MigrationPlan.check_target(validate_objects=True)``.

    Args:
        collation: Nombre de la collation (ej. "utf8mb4_unicode_ci").

    Returns:
        Collation normalizada en minúsculas.

    Raises:
        ValueError: Si la collation no está en la lista soportada.
    """
    normalized = collation.strip().lower()
    known = normalized in VALID_COLLATIONS or (
        _COLLATION_NAME.fullmatch(normalized) is not None
        and (normalized.startswith("uca1400_") or charset_of_collation(normalized) is not None)
    )
    if not known:
        valid = ", ".join(sorted(VALID_COLLATIONS))
        raise InvalidArgumentError(
            f"Collation '{collation}' no soportada: tiene que empezar por un charset o por uca1400_. Opciones: {valid}",
            code="MIGRATE_COLLATION_UNSUPPORTED",
            params={"collation": collation, "supported": sorted(VALID_COLLATIONS)},
        )
    return normalized


def validate_mysql_collation(collation: str) -> str:
    """Valida y normaliza una collation para un destino MySQL.

    Aplica ``validate_collation`` y rechaza las collations que solo existen en MariaDB.

    Args:
        collation: Nombre de la collation (ej. "utf8mb4_0900_ai_ci").

    Returns:
        Collation normalizada en minúsculas.

    Raises:
        ValueError: Si la collation no está soportada o no existe en MySQL.
    """
    normalized = validate_collation(collation)
    if normalized in MYSQL_UNSUPPORTED_COLLATIONS or "uca1400_" in normalized:
        raise InvalidArgumentError(
            f"Collation '{collation}' no existe en MySQL (solo en MariaDB). Use p. ej. '{DEFAULT_COLLATION_MYSQL}'",
            code="MIGRATE_COLLATION_NOT_IN_MYSQL",
            params={"collation": collation, "suggested": DEFAULT_COLLATION_MYSQL},
        )
    return normalized


def validate_charset_collation_pair(charset: str, collation: str) -> None:
    """Valida que charset y collation sean compatibles en MariaDB.

    La collation tiene que empezar por el charset (``utf8`` y ``utf8mb3`` son el mismo) o ser una ``uca1400_*`` con un
    charset Unicode. ``CHARSET_COLLATION_MAP`` da las opciones habituales para el mensaje de error.

    Args:
        charset: Charset ya normalizado (resultado de ``validate_charset``).
        collation: Collation ya normalizada (resultado de ``validate_collation``).

    Raises:
        ValueError: Si la collation no es compatible con el charset indicado.
    """
    aliases = {charset, "utf8", "utf8mb3"} if charset in ("utf8", "utf8mb3") else {charset}
    if charset_of_collation(collation) in aliases or (
        collation.startswith("uca1400_") and charset in _UCA1400_CHARSETS
    ):
        return
    valid_for_charset = CHARSET_COLLATION_MAP.get(charset)
    if valid_for_charset is not None:
        valid = ", ".join(sorted(valid_for_charset))
        raise InvalidArgumentError(
            f"Collation '{collation}' no es compatible con charset '{charset}'. Opciones válidas: {valid}",
            code="MIGRATE_COLLATION_CHARSET_MISMATCH",
            params={"collation": collation, "charset": charset, "supported": sorted(valid_for_charset)},
        )
    # Charsets sin mapa explícito: la collation debe tener el charset como prefijo
    # (ej. latin2 + latin2_general_ci es válido; latin2 + utf8mb4_unicode_ci no lo es)
    raise InvalidArgumentError(
        f"Collation '{collation}' no es compatible con charset '{charset}'. "
        f"Las collations de '{charset}' deben empezar por '{charset}_'.",
        code="MIGRATE_COLLATION_CHARSET_MISMATCH",
        params={"collation": collation, "charset": charset, "supported": []},
    )


__all__: list[str] = [
    "BYTES_PER_CHAR",
    "FULL_UNICODE_CHARSETS",
    "charset_of_collation",
    "validate_text_name",
    "validate_text_options",
    "DEFAULT_CHARSET",
    "DEFAULT_COLLATION",
    "DEFAULT_COLLATION_MYSQL",
    "MYSQL_UNSUPPORTED_COLLATIONS",
    "VALID_CHARSETS",
    "VALID_COLLATIONS",
    "CHARSET_COLLATION_MAP",
    "validate_charset",
    "validate_collation",
    "validate_charset_collation_pair",
    "validate_mysql_collation",
    "validate_storage_engine",
]
