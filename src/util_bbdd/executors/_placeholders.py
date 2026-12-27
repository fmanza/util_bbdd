"""Marcadores con nombre del SQL de los ejecutores: cuáles hay y cómo se escriben para cada driver (10.8.0).

Un ``:nombre`` dentro de un literal, un identificador entre comillas o un comentario no es un marcador (``'HH24:MI'``).
"""

from __future__ import annotations

import re

from collections.abc import Mapping
from typing import Any, Final

from ._transaction import driver_root

#: Lo que no puede tener marcadores: textos (``'…'``, ``E'…'``, ``q'[…]'``, ``$$…$$``), nombres entre comillas y comentarios.
_SKIP: Final[str] = (
    r"(?P<skip>(?<!\w)[eE]'(?:[^'\\]|\\.|'')*'"
    r"|(?<!\w)[nN]?[qQ]'(?:\[.*?\]|\{.*?\}|\(.*?\)|<.*?>|(?P<mark>[^\s\[{(<]).*?(?P=mark))'"
    r"|(?<![\w$])(?P<tag>\$(?:[A-Za-z_]\w*)?\$).*?(?P=tag)"
    r"""|'(?:[^']|'')*'|"(?:[^"]|"")*"|`[^`]*`|--[^\n]*|/\*.*?\*/)"""
)
#: En MySQL y MariaDB la barra invertida escapa dentro de un texto, ``#`` abre un comentario y ``--`` solo si le sigue un
#: espacio.
_SKIP_MYSQL: Final[str] = (
    r"""(?P<skip>'(?:[^'\\]|\\.|'')*'|"(?:[^"\\]|\\.|"")*"|`[^`]*`|--(?=\s|\Z)[^\n]*|\#[^\n]*|/\*.*?\*/)"""
)
_PYFORMAT: Final[str] = r"|%\((?P<pyformat>[A-Za-z_]\w*)\)s"
#: Para traducir: ``::tipo``, ``:=`` y el corte de un array de PostgreSQL (``a[1:n]``) no son marcadores.
_TRANSLATE: Final[str] = _PYFORMAT + r"|(?<![:\w]):(?P<named>[A-Za-z_]\w*)"
#: Para saber qué se usa: también ``LIMIT:n``, que SQLite y Oracle admiten.
_USED: Final[str] = _PYFORMAT + r"|(?<!:):(?P<named>[A-Za-z_]\w*)"
#: Otras formas de nombrar un parámetro (``@n`` y ``$n`` en SQLite, ``:"n"`` en Oracle): se conserva su valor.
_OTHER_NAMES: Final[re.Pattern[str]] = re.compile(r"""(?<!\w)[@$]([A-Za-z_]\w*)|:"([^"]+)\"""")

_MYSQL_ROOTS: Final[frozenset[str]] = frozenset({"mariadb", "pymysql", "aiomysql"})
#: Drivers de PostgreSQL, MySQL y MariaDB que solo entienden ``%(nombre)s``.
_PYFORMAT_ROOTS: Final[frozenset[str]] = _MYSQL_ROOTS | {"psycopg", "psycopg2"}

_TRANSLATE_RE: Final[re.Pattern[str]] = re.compile(_SKIP + _TRANSLATE, re.DOTALL)
_TRANSLATE_MYSQL_RE: Final[re.Pattern[str]] = re.compile(_SKIP_MYSQL + _TRANSLATE, re.DOTALL)
_USED_RE: Final[re.Pattern[str]] = re.compile(_SKIP + _USED, re.DOTALL)
_USED_MYSQL_RE: Final[re.Pattern[str]] = re.compile(_SKIP_MYSQL + _USED, re.DOTALL)
#: PyMySQL, psycopg2 y pymssql ponen el valor también dentro de un texto (``INTERVAL '%(n)s' DAY``) o de un comentario.
_PYFORMAT_ANYWHERE: Final[re.Pattern[str]] = re.compile(r"(?<!%)(?:%%)*%\(([A-Za-z_]\w*)\)s")
_NO_PYFORMAT: Final[frozenset[str]] = frozenset({"oracle", "sqlite"})
_POSITIONAL: Final[re.Pattern[str]] = re.compile(r"%s|\?")

#: ``%`` literales en SQL para los drivers que formatean con ``%`` (psycopg, PyMySQL, aiomysql): todo ``%`` que no sea
#: marcador (``%(nombre)s``) ni esté ya escapado (``%%``) se duplica. ``%s`` no es marcador: los parámetros van por nombre
#: (``DATE_FORMAT(d, '%H:%i:%s')``).
PYFORMAT_LITERAL_PERCENT: Final[re.Pattern[str]] = re.compile(r"%%|%(?!\([A-Za-z_]\w*\)s)")


def _marker(match: re.Match[str]) -> str | None:
    name: str | None = match["pyformat"] or match["named"]
    return name


def _without_skipped(pattern: re.Pattern[str], sql: str) -> str:
    return pattern.sub(lambda match: " " if match["skip"] is not None else match[0], sql)


def used_params(sql: str, params: Mapping[str, Any], db_type: str = "") -> dict[str, Any]:
    """Los ``params`` que hay que enviar con ``sql``: los que tienen marcador; vacío si no tiene ninguno.

    Oracle rechaza la consulta si recibe un parámetro que no usa. Se envían todos si hay marcadores sin nombre (``%s``,
    ``?``) o si ninguno está en ``params``: el error del driver dice entonces cuál falta.
    """
    if not params:
        return {}
    pattern = _USED_MYSQL_RE if db_type in ("mysql", "mariadb") else _USED_RE
    names = {name.lower() for match in pattern.finditer(sql) if (name := _marker(match)) is not None}
    if db_type not in _NO_PYFORMAT:
        names |= {name.lower() for name in _PYFORMAT_ANYWHERE.findall(sql)}
    if _POSITIONAL.search(_without_skipped(pattern, sql)):
        return dict(params)
    if not names:
        return {}
    names |= {(match[1] or match[2]).lower() for match in _OTHER_NAMES.finditer(sql)}
    # Sin distinguir mayúsculas: Oracle no lo hace en los nombres de los parámetros.
    return {name: value for name, value in params.items() if str(name).lower() in names} or dict(params)


def to_asyncpg(sql: str, params: Mapping[str, Any] | None) -> tuple[str, list[Any]]:
    """``sql`` con ``%(nombre)s``/``:nombre`` como ``$n`` (en orden de primera aparición) y sus valores."""
    if not params:
        return sql, []
    names: list[str] = []
    pyformat: bool = False

    def replace(match: re.Match[str]) -> str:
        nonlocal pyformat
        name = _marker(match)
        if name is None or name not in params:
            return match[0]
        pyformat = pyformat or match["pyformat"] is not None
        if name not in names:
            names.append(name)
        return f"${names.index(name) + 1}"

    translated: str = _TRANSLATE_RE.sub(replace, sql)
    if pyformat:
        translated = translated.replace("%%", "%")  # escape de psycopg; con ``$n`` el ``%`` es literal
    return translated, [params[name] for name in names]


def to_pyformat(connection: Any, sql: str, params: Mapping[str, Any] | None) -> str:
    """``sql`` con cada ``:nombre`` de ``params`` como ``%(nombre)s`` si el driver de ``connection`` solo entiende ese estilo.

    Los ``%`` literales se escapan, salvo con el driver ``mariadb``, que no formatea. Si el texto ya tiene algún
    ``%(nombre)s``, sus ``%%`` ya están escapados. Sin ningún ``:nombre``, devuelve el mismo ``sql``.
    """
    if not params:
        return sql
    root = driver_root(connection)
    if root not in _PYFORMAT_ROOTS:
        return sql
    pattern = _TRANSLATE_MYSQL_RE if root in _MYSQL_ROOTS else _TRANSLATE_RE
    markers = [match for match in pattern.finditer(sql) if _marker(match) is not None]
    named = [match for match in markers if match["named"] in params]
    if not named:
        return sql
    mixed = len(named) < len(markers) and any(match["pyformat"] is not None for match in markers)

    def literal(text: str) -> str:
        if root == "mariadb":
            return text
        return PYFORMAT_LITERAL_PERCENT.sub("%%", text) if mixed else text.replace("%", "%%")

    pieces: list[str] = []
    end = 0
    for match in named:
        pieces += (literal(sql[end : match.start()]), f"%({match['named']})s")
        end = match.end()
    return "".join([*pieces, literal(sql[end:])])


__all__: list[str] = ["PYFORMAT_LITERAL_PERCENT", "to_asyncpg", "to_pyformat", "used_params"]
