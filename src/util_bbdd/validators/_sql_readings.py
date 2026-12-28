"""Lecturas de un mismo texto SQL según la configuración del servidor (11.2.1).

Dónde acaba un texto entre comillas no depende solo del SQL. En MySQL y MariaDB la barra invertida escapa la comilla salvo
con ``NO_BACKSLASH_ESCAPES``, y con ``ANSI_QUOTES`` las comillas dobles delimitan nombres. En PostgreSQL la barra solo escapa
con ``standard_conforming_strings = off``. sqlglot lee el SQL con la configuración predeterminada, así que lo que para él es
parte de un texto puede ser una operación para el servidor. :func:`hidden_operation` lo lee de todas las formas.
"""

from __future__ import annotations

import re

from itertools import pairwise
from typing import Final

_NAME: Final[str] = r"(?P<word>[^\W\d][\w$]*)"
_NUMBER: Final[str] = r"(?P<number>(?:\d+\.?\d*|\.\d+)(?:e[+-]?\d+)?)"


def _delimited(quote: str, *, backslash: bool = False, prefix: str = "") -> str:
    """Texto entre ``quote`` (doble, es el carácter), donde la barra invertida escapa o no. Sin cerrar, llega al final."""
    unclosed = rf"(?P<open_{prefix}{ord(quote)}>\Z)"
    if backslash:
        return rf"{prefix}{quote}(?:[^{quote}\\]|\\(?:.|\Z)|{quote}{quote})*+(?:{quote}|{unclosed})"
    return rf"{prefix}{quote}(?:[^{quote}]|{quote}{quote})*+(?:{quote}|{unclosed})"


def _mysql(*, single: bool, double: bool) -> re.Pattern[str]:
    """Texto de MySQL y MariaDB; ``--`` solo abre un comentario ante un espacio o un carácter de control."""
    texts = "|".join((_delimited("'", backslash=single), _delimited('"', backslash=double), _delimited("`")))
    return re.compile(
        rf"""(?P<executable>/\*M?!)
        |(?P<skip>\s+|\#[^\n]*|--(?=[\x00-\x20\x7f]|\Z)[^\n]*|/\*(?:(?!\*/).)*+(?:\*/|\Z))
        |(?P<quoted>{texts})|{_NUMBER}|{_NAME}|.""",
        re.IGNORECASE | re.DOTALL | re.VERBOSE,
    )


def _postgresql(*, backslash: bool) -> re.Pattern[str]:
    """Texto de PostgreSQL. Un comentario que contiene otro no se sigue: cae en ``nested``."""
    texts = "|".join(
        (_delimited("'", backslash=True, prefix="e"), _delimited("'", backslash=backslash), _delimited('"'))
    )
    return re.compile(
        rf"""(?P<skip>\s+|--[^\r\n]*|/\*(?:(?!/\*|\*/).)*+(?:\*/|\Z))
        |(?P<nested>/\*)
        |(?P<quoted>{texts}|\$(?P<tag>(?:[^\W\d]\w*)?)\$.*?(?:\$(?P=tag)\$|(?P<open_dollar>\Z)))
        |{_NUMBER}|{_NAME}|.""",
        re.IGNORECASE | re.DOTALL | re.VERBOSE,
    )


#: Lecturas por dialecto de sqlglot; la primera es la predeterminada del servidor, la misma que hace sqlglot.
_READINGS: Final[dict[str, tuple[re.Pattern[str], ...]]] = {
    "mysql": (_mysql(single=True, double=True), _mysql(single=True, double=False), _mysql(single=False, double=False)),
    "postgres": (_postgresql(backslash=False), _postgresql(backslash=True)),
}
#: Pares de palabras que bloquean filas o escriben. ``INTO`` y ``UPDATE`` bastan solas.
_PAIRS: Final[frozenset[tuple[str, str]]] = frozenset(
    {("FOR", "SHARE"), ("FOR", "NO"), ("FOR", "KEY"), ("LOCK", "IN"), ("DELETE", "FROM")}
)
#: Palabras que empiezan una sentencia: tras un ``;`` cuentan aunque el resto del texto quede mal formado, porque el
#: servidor ya habría ejecutado las anteriores.
_STATEMENT_WORDS: Final[frozenset[str]] = frozenset(
    "ALTER ANALYZE BEGIN CALL COMMIT COPY CREATE DEALLOCATE DELETE DO DROP EXECUTE FLUSH GRANT HANDLER INSERT INSTALL KILL "
    "LOAD LOCK MERGE OPTIMIZE PREPARE PURGE RENAME REPAIR REPLACE RESET REVOKE ROLLBACK SELECT SET SHUTDOWN START TABLE "
    "TRUNCATE UNINSTALL UNLOCK UPDATE USE VACUUM WITH XA".split()
)


def _is_unclosed(tokens: list[re.Match[str]]) -> bool:
    """``True`` si el último texto o nombre no se cierra: el servidor lo rechaza sin ejecutarlo."""
    return bool(tokens) and any(
        text is not None for group, text in tokens[-1].groupdict().items() if group.startswith("open_")
    )


def _words(tokens: list[re.Match[str]]) -> list[str]:
    """Palabras en mayúsculas; vacío en lo demás y en ``t.palabra`` o ``@palabra``, que son nombres."""
    words = []
    previous: re.Match[str] | None = None
    for token in tokens:
        is_name = previous is not None and previous.group() in (".", "@") and previous.end() == token.start()
        words.append(token.group().upper() if token.lastgroup == "word" and not is_name else "")
        previous = token
    return words


def _second_statement(tokens: list[re.Match[str]], *, unclosed: bool) -> bool:
    return any(
        token.group() == ";" and (not unclosed or following.group().upper() in _STATEMENT_WORDS)
        for token, following in pairwise(tokens)
    )


def _forbidden_function(tokens: list[re.Match[str]], functions: re.Pattern[str]) -> str | None:
    for token, following in pairwise(tokens):
        if following.group() == "(" and token.lastgroup in ("word", "quoted"):
            name = token.group().strip("`\"'")
            if functions.fullmatch(name):
                return name
    return None


def _operation(tokens: list[re.Match[str]], functions: re.Pattern[str], *, default: bool) -> str | None:
    """Operación prohibida de una lectura. En la predeterminada, sqlglot ya ha mirado los bloqueos y las sentencias."""
    unclosed = _is_unclosed(tokens)
    if not default and _second_statement(tokens, unclosed=unclosed):
        return ";"
    if unclosed:
        return None
    for token in tokens:
        if token.lastgroup == "executable":
            return "ExecutableComment"
        if token.lastgroup == "nested" and not default:
            return "NestedComment"
    words = _words(tokens)
    if "INTO" in words:
        return "INTO"
    if not default:
        if "UPDATE" in words:
            return "UPDATE"
        for pair in pairwise(words):
            if pair in _PAIRS:
                return " ".join(pair)
    return _forbidden_function(tokens, functions)


def hidden_operation(sql: str, dialect: str, functions: re.Pattern[str]) -> str | None:
    """Operación que ``sql`` haría con alguna configuración del servidor, o ``None``.

    Args:
        sql: Texto que sqlglot ya ha dado por una consulta de lectura.
        dialect: Dialecto de sqlglot (``mysql`` o ``postgres``; con los demás no hay más que una lectura).
        functions: Nombres de función que no se admiten.
    """
    default_spans: list[tuple[int, int]] = []
    for index, pattern in enumerate(_READINGS.get(dialect, ())):
        tokens = [match for match in pattern.finditer(sql) if match.lastgroup != "skip"]
        spans = [token.span() for token in tokens]
        if index == 0:
            default_spans = spans
            if dialect == "postgres":  # sqlglot la lee bien
                continue
        elif spans == default_spans:
            continue
        if (operation := _operation(tokens, functions, default=index == 0)) is not None:
            return operation
    return None


__all__: list[str] = ["hidden_operation"]
