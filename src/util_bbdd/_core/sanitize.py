"""Saneado de mensajes de error del motor: sin sentencia, parámetros, URL ni valores de filas (7.1.0).

Antes vivía en ``dump/_sql_utils`` (``error_message``, 4.4.0) y solo lo usaba el volcado; ahora lo comparten ``dump``
y ``bulk`` y se publica en :mod:`util_bbdd.exceptions` (util_bbdd_web G68).
"""

from __future__ import annotations

import re

#: Valores de filas que algunos motores ponen en la primera línea del error (G34 de util_bbdd_web, 4.4.0). Se cambian
#: por ``…``; los nombres de clave, columna, tabla y constraint se conservan. Las expresiones son codiciosas hasta el
#: texto fijo que sigue al valor, para que un valor con comillas o paréntesis no deje una parte a la vista.
_MASKED_QUOTED = r"\1'…'"
_VALUE_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    # MySQL/MariaDB: Duplicate entry '<v>' for key '<k>'
    (re.compile(r"(Duplicate entry )'.*'(?= for key)"), _MASKED_QUOTED),
    # MySQL/MariaDB: Incorrect integer value: '<v>' for column '<c>' (también datetime, decimal, string…)
    (re.compile(r"(value: )'.*'(?= for column)"), _MASKED_QUOTED),
    # SQL Server: The duplicate key value is (<v>).
    (re.compile(r"(duplicate key value is )\(.*?\)(?=\.|\s|$)"), r"\1(…)"),
    # SQL Server: Conversion failed when converting the varchar value '<v>' to data type int.
    (re.compile(r"(converting the \w+ value )'.*'(?= to data type)"), _MASKED_QUOTED),
    # SQL Server: The conversion of the nvarchar value '<v>' overflowed an int column.
    (re.compile(r"(conversion of the \w+ value )'.*'(?= overflowed)"), _MASKED_QUOTED),
    # SQL Server 2019+: String or binary data would be truncated in table '<t>', column '<c>'. Truncated value: '<v>'.
    (re.compile(r"(Truncated value: )'.*'"), _MASKED_QUOTED),
    # MySQL/MariaDB: Truncated incorrect DOUBLE value: '<v>'
    (re.compile(r"(Truncated incorrect [\w ()]+ value: )'.*'"), _MASKED_QUOTED),
    # PostgreSQL: invalid input syntax for type integer: "<v>"
    (re.compile(r'(invalid input syntax for type [\w ]+: )".*"'), r'\1"…"'),
    # PostgreSQL: invalid input value for enum <t>: "<v>"
    (re.compile(r'(invalid input value for enum \S+: )".*"'), r'\1"…"'),
    # PostgreSQL: value "<v>" is out of range for type integer
    (re.compile(r'(\bvalue )".*"(?= is out of range for type)'), r'\1"…"'),
    # PostgreSQL: date/time field value out of range: "<v>"
    (re.compile(r'(field value out of range: )".*"'), r'\1"…"'),
    # Oracle 23ai: ORA-01722: unable to convert string value containing '<v>' to a number: …
    (re.compile(r"(unable to convert string value containing )(?:.*(?= to a number)|.*)"), r"\1…"),
)
_URL = re.compile(r"\b[a-z][a-z0-9+]*://\S+", re.IGNORECASE)

#: Nombres de clave que llevan un secreto (``password``, ``wallet_password``, ``PWD``, ``crypt_key`` de HSQLDB).
_SECRET_NAME = r"(?:password|passwd|pwd|crypt_key)"
_IS_SECRET_NAME = re.compile(_SECRET_NAME, re.IGNORECASE)
#: ``password=…`` de una cadena de conexión: hasta el separador, o el valor entero entre comillas o llaves.
_SECRET_PAIR = re.compile(
    rf"({_SECRET_NAME}\s*=\s*)(?:\"[^\"]*\"|'[^']*'|\{{[^}}]*\}}|[^\s;,&)]+)",
    re.IGNORECASE,
)
#: Propiedad de una URL JDBC: su valor llega hasta el ``;`` y puede tener espacios.
_JDBC_SECRET = re.compile(rf"({_SECRET_NAME}\s*=)[^;]*", re.IGNORECASE)
#: ``usuario/clave@servidor`` (Oracle), también con proxy (``usuario[otro]/…``). La clave puede ir entre comillas y
#: contener ``/`` o ``@``.
#: Con longitudes máximas: sin ellas, un error largo con muchas ``/`` tardaba un tiempo cuadrático.
_ORACLE_LOGIN = re.compile(
    r'(?<![\w/\\.:-])((?:"[^"]{1,128}"|\w[\w$#.]{0,127})(?:\[[^\]]{0,130}\])?)/(?:"[^"]{0,256}"|\S{1,256})@'
)
#: Un secreto dentro de un descriptor ``(…)`` o de los parámetros ``?…`` de un ``dsn``: su valor puede tener espacios.
_DSN_SECRET = re.compile(rf"({_SECRET_NAME}\s*=\s*)(?:\"[^\"]*\"|[^()&]*)", re.IGNORECASE)
_MASK = "***"


def is_secret_name(name: object) -> bool:
    """``True`` si el nombre de un parámetro o propiedad indica que su valor es un secreto."""
    return _IS_SECRET_NAME.search(str(name)) is not None


def mask_credentials(text: str) -> str:
    """``text`` con ``***`` en lugar de las contraseñas de una cadena de conexión (10.2.0, CON-5).

    Examples:
        >>> mask_credentials("scott/tiger@db:1521/ventas")
        'scott/***@db:1521/ventas'
        >>> mask_credentials("jdbc:hsqldb:mem:t;password=secreto;ifexists=true")
        'jdbc:hsqldb:mem:t;password=***;ifexists=true'
    """
    if text.lstrip().lower().startswith("jdbc:"):
        return _JDBC_SECRET.sub(rf"\1{_MASK}", text)
    return _ORACLE_LOGIN.sub(rf"\1/{_MASK}@", _SECRET_PAIR.sub(rf"\1{_MASK}", text))


def mask_connection_string(value: str) -> str:
    """Una ``jdbc_url`` o un ``dsn`` sin contraseñas, también si están mal escritos.

    De un ``dsn`` se quita todo lo que precede a la última ``@``, salvo el usuario si tiene la forma habitual.

    Examples:
        >>> mask_connection_string("scott/tiger@db:1521/ventas")
        'scott/***@db:1521/ventas'
        >>> mask_connection_string("tcps://scott/ti ger@db:2484/ventas")
        '***@db:2484/ventas'
    """
    if value.lstrip().lower().startswith("jdbc:"):
        return mask_credentials(value)
    login, separator, server = value.rpartition("@")
    if not separator:
        return _DSN_SECRET.sub(rf"\1{_MASK}", value)
    usual = _ORACLE_LOGIN.fullmatch(f"{login.strip()}@")
    user = f"{usual[1]}/" if usual else ""
    return f"{user}{_MASK}@{_DSN_SECRET.sub(rf'\1{_MASK}', server)}"


def mask_connection_error(error: BaseException, connection_string: object) -> tuple[str, bool]:
    """Mensaje de un fallo de conexión sin contraseñas, y si las llevaba.

    El driver puede copiar en su error la cadena de conexión. Si la llevaba, quien lo relanza no debe encadenarlo
    (``from None``) ni registrar la traza: las dos enseñarían el mensaje original.
    """
    text = str(error)
    given = str(connection_string or "")
    safe = text
    login = given.rpartition("@")[0]
    if "/" not in login or given.lstrip().lower().startswith(("(", "jdbc:")):
        login = ""  # no es ``usuario/clave``: ya queda oculto con la cadena entera
    for secret, masked in ((given, mask_connection_string(given)), (login, _MASK)):
        for shown in (secret, secret.strip(), repr(secret)[1:-1]):
            if shown.strip():
                safe = safe.replace(shown, masked)
    safe = mask_credentials(safe)
    return safe, safe != text


def sanitize_error_message(error: BaseException | str) -> str:
    """Mensaje de error del motor sin datos de negocio (G34 4.4.0 en dump; pública y también en bulk desde 7.1.0, G68).

    Se queda con la primera línea: los errores de SQLAlchemy añaden después la sentencia (``[SQL: …]``), sus
    parámetros (``[parameters: …]``, filas del origen) y el enlace de ayuda; PostgreSQL pone la clave repetida en
    ``DETAIL`` y Oracle 23ai los valores en ``ORA-03301``, ambos en líneas siguientes. De esa línea quita una URL de
    conexión y las contraseñas (:func:`mask_credentials`, 10.2.0) y enmascara los valores que los motores ponen en ella
    (:data:`_VALUE_PATTERNS`).

    Args:
        error: Excepción o texto ya formado (p. ej. un error de partición de ``ParallelBulkLoader``).

    Returns:
        El mensaje saneado; el nombre de la clase si la excepción no tiene texto.

    Examples:
        >>> sanitize_error_message("Violation of PRIMARY KEY 'PK_t'. The duplicate key value is (42).\\n[SQL: INSERT …]")
        "Violation of PRIMARY KEY 'PK_t'. The duplicate key value is (…)."
    """
    text = str(error).strip()
    if not text:
        return type(error).__name__ if isinstance(error, BaseException) else ""
    line = text.splitlines()[0]
    line = line.split("[SQL:")[0].split("(Background on this error")[0].strip()
    line = _URL.sub("[url]", mask_credentials(line))
    for pattern, replacement in _VALUE_PATTERNS:
        line = pattern.sub(replacement, line)
    return line


__all__: list[str] = [
    "is_secret_name",
    "mask_connection_error",
    "mask_connection_string",
    "mask_credentials",
    "sanitize_error_message",
]
