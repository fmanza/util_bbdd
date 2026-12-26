"""Normalización de DDL de vistas y rutinas: comparación entre motores y presentación en los reporters.

La usan ``SchemaComparator`` (``normalize_for_comparison``) y los reporters (``normalize_view_ddl``,
``normalize_routine_ddl``, ``extract_view_body``). Vive en ``comparar/`` y no en ``reporters/`` para que el núcleo no
dependa de los reporters; ``reporters/_base.py`` la reexporta por compatibilidad.
"""

from __future__ import annotations

import re

from typing import TYPE_CHECKING, ClassVar

if TYPE_CHECKING:
    from collections.abc import Callable

#: Motores en los que la barra invertida escapa dentro de un literal y ``"…"`` es otro literal.
MYSQL_ENGINES: frozenset[str] = frozenset({"mariadb", "mysql"})


class DdlNormalizer:
    """Normaliza DDL de vistas y rutinas eliminando artefactos dialect-específicos.

    Los motores como MariaDB/MySQL incluyen metadatos en el DDL almacenado
    (``DEFINER``, ``ALGORITHM``, ``SQL SECURITY``) que no forman parte de la
    definición semántica del objeto y deben eliminarse antes de mostrar o
    exportar el DDL para aplicar en el motor destino.

    Uso::

        from util_bbdd.comparar._ddl import DdlNormalizer

        clean = DdlNormalizer.normalize_view_ddl(raw_ddl)
        body  = DdlNormalizer.extract_view_body(raw_ddl)

    Todos los métodos son ``@staticmethod`` puro (sin estado de instancia).
    Los patrones son ``ClassVar`` para permitir extensión sin modificar la lógica.
    """

    #: Patrones de artefactos a eliminar de DDL de vistas (MariaDB/MySQL/Oracle).
    #: Orden significativo: ALGORITHM antes de DEFINER; SQL SECURITY al final.
    _VIEW_STRIP_PATTERNS: ClassVar[list[tuple[str, str]]] = [
        (r"ALGORITHM\s*=\s*\w+", ""),  # MariaDB/MySQL ALGORITHM=UNDEFINED etc.
        (r"DEFINER\s*=\s*`[^`]+`@`[^`]+`", ""),  # DEFINER con backticks
        (r"DEFINER\s*=\s*'[^']*'@'[^']*'", ""),  # DEFINER con comillas simples
        (r"DEFINER\s*=\s*\S+@\S+", ""),  # DEFINER sin comillas
        (r"SQL\s+SECURITY\s+(?:DEFINER|INVOKER)", ""),  # SQL SECURITY
        (r"\bFORCE\s+(?=VIEW\b)", ""),  # Oracle FORCE VIEW (elimina solo "FORCE ", preserva "VIEW")
    ]

    #: Patrones a eliminar de DDL de rutinas.
    #: No se elimina LANGUAGE ya que es parte semántica de la rutina PostgreSQL.
    _ROUTINE_STRIP_PATTERNS: ClassVar[list[tuple[str, str]]] = [
        (r"DEFINER\s*=\s*`[^`]+`@`[^`]+`", ""),
        (r"DEFINER\s*=\s*'[^']*'@'[^']*'", ""),
        (r"DEFINER\s*=\s*\S+@\S+", ""),
    ]

    #: Patrones adicionales para normalización orientada a comparación semántica.
    #: Complementa ``_VIEW_STRIP_PATTERNS`` con artefactos de SQL Server y PostgreSQL
    #: que solo tienen sentido al comparar DDLs entre motores (no para display).
    _COMPARISON_EXTRA_PATTERNS: ClassVar[list[tuple[str, str]]] = [
        # Oracle: elimina FORCE de "CREATE OR REPLACE FORCE VIEW …" — preserva header estándar
        (r"CREATE\s+OR\s+REPLACE\s+FORCE\b", "CREATE OR REPLACE"),
        # SQL Server: escaping de identificadores con corchetes [name] → name
        (r"\[([^\]]+)\]", r"\1"),
        # SQL Server: WITH storage hints (FILLFACTOR, PAD_INDEX, etc.)
        (r"\s+WITH\s*\([^)]*\)(?=\s|$)", ""),
        # PostgreSQL: LANGUAGE clause (no semántica cross-motor)
        (r"\s+LANGUAGE\s+\w+", ""),
        # PostgreSQL: SECURITY clauses
        (r"\s+SECURITY\s+(?:DEFINER|INVOKER)", ""),
        # PostgreSQL: NULL handling modifiers
        (r"\s+(STRICT|RETURNS\s+NULL\s+ON\s+NULL\s+INPUT)", ""),
    ]

    #: Patrones de comparación que quitan algo con significado y solo valen entre motores distintos (9.8.0): dentro del
    #: mismo motor, ``SECURITY``, ``LANGUAGE``, ``STRICT``, ``WITH (…)`` y ``ALGORITHM`` son diferencias reales.
    _CROSS_ENGINE_ONLY: ClassVar[frozenset[str]] = frozenset(
        {
            r"ALGORITHM\s*=\s*\w+",
            r"SQL\s+SECURITY\s+(?:DEFINER|INVOKER)",
            r"\s+WITH\s*\([^)]*\)(?=\s|$)",
            r"\s+LANGUAGE\s+\w+",
            r"\s+SECURITY\s+(?:DEFINER|INVOKER)",
            r"\s+(STRICT|RETURNS\s+NULL\s+ON\s+NULL\s+INPUT)",
        }
    )

    #: Literales (con ``''`` y ``\\'`` dentro) y comentarios: lo que la normalización no puede tocar. Los comentarios van
    #: aquí para que un apóstrofo dentro de uno no abra un literal. Los nombres citados se reconocen por lo mismo (MySQL
    #: puede llamar ``a -- b`` a una columna), pero siguen siendo código.
    _OPAQUE: ClassVar[re.Pattern[str]] = re.compile(
        r"`[^`]*`|\"[^\"]*\"|--[^\n]*|/\*.*?\*/|'(?:[^'\\]|''|\\.)*'|'(?:[^']|'')*'", re.DOTALL
    )

    #: Lo mismo donde la barra invertida es un carácter más: todos menos MySQL y MariaDB, salvo ``E'…'`` de PostgreSQL.
    _STANDARD: ClassVar[str] = r"`[^`]*`|\"[^\"]*\"|--[^\n]*|/\*.*?\*/|\b[eE]'(?:[^'\\]|''|\\.)*'|'(?:[^']|'')*'"
    #: SQL Server y PostgreSQL admiten un comentario dentro de otro (aquí, un nivel).
    _NESTED_COMMENT: ClassVar[str] = r"/\*(?:[^*/]|\*(?!/)|/(?!\*)|/\*(?:[^*]|\*(?!/))*+\*/)*+\*/"
    #: SQL Server y SQLite citan también con corchetes: un ``'`` dentro de ``[it's]`` no abre un literal.
    _BRACKETS: ClassVar[str] = r"\[(?:[^\]]|\]\])*\]"
    #: ``q'[it's]'`` de Oracle: el delimitador lo elige quien escribe.
    _ORACLE_QUOTE: ClassVar[str] = r"\b[nN]?[qQ]'(?:\[.*?\]|\{.*?\}|\(.*?\)|<.*?>|(?P<q>[^\s\[{(<]).*?(?P=q))'"
    _OPAQUE_BY_ENGINE: ClassVar[dict[str, re.Pattern[str]]] = {
        "oracle": re.compile(f"{_ORACLE_QUOTE}|{_STANDARD}", re.DOTALL),
        "postgresql": re.compile(f"{_NESTED_COMMENT}|{_STANDARD}", re.DOTALL),
        "sqlite": re.compile(f"{_BRACKETS}|{_STANDARD}", re.DOTALL),
        "sqlserver": re.compile(f"{_BRACKETS}|{_NESTED_COMMENT}|{_STANDARD}", re.DOTALL),
    }
    _OPAQUE_STANDARD: ClassVar[re.Pattern[str]] = re.compile(_STANDARD, re.DOTALL)

    #: Lo mismo en MySQL y MariaDB: ``"…"`` es un literal, ``#`` abre un comentario y ``--`` solo si le sigue un espacio.
    _OPAQUE_MYSQL: ClassVar[re.Pattern[str]] = re.compile(
        r"`[^`]*`|\"(?:[^\"\\]|\"\"|\\.)*\"|--(?=\s|$)[^\n]*|#[^\n]*|/\*.*?\*/|'(?:[^'\\]|''|\\.)*'|'(?:[^']|'')*'",
        re.DOTALL,
    )

    @staticmethod
    def opaque(engine: str = "") -> re.Pattern[str]:
        """Patrón de los literales, comentarios y nombres citados de ``engine``; sin motor, el que vale para varios."""
        if not engine:
            return DdlNormalizer._OPAQUE
        if engine in MYSQL_ENGINES:
            return DdlNormalizer._OPAQUE_MYSQL
        return DdlNormalizer._OPAQUE_BY_ENGINE.get(engine, DdlNormalizer._OPAQUE_STANDARD)

    @staticmethod
    def _is_name(token: str, engine: str) -> bool:
        """Si lo reconocido por :meth:`opaque` es un nombre citado: sigue siendo código."""
        return token[0] in "`[" or (token[0] == '"' and engine not in MYSQL_ENGINES)

    @staticmethod
    def map_code(sql: str, transform: Callable[[str], str], engine: str = "") -> str:
        """Aplica ``transform`` a ``sql`` con los literales y comentarios apartados (9.8.0).

        Se sustituyen por marcas ``\\x00N\\x00`` durante la transformación, de modo que los patrones ven el código entero y
        un literal no cambia de mayúsculas, espacios ni contenido. ``engine`` decide qué es un literal (10.7.0).
        """
        kept: list[str] = []

        def hide(match: re.Match[str]) -> str:
            if DdlNormalizer._is_name(match.group(0), engine):
                return match.group(0)
            kept.append(match.group(0))
            return f"\x00{len(kept) - 1}\x00"

        result = transform(DdlNormalizer.opaque(engine).sub(hide, sql))
        return re.sub(r"\x00(\d+)\x00", lambda m: kept[int(m.group(1))], result)

    @staticmethod
    def blank(sql: str, engine: str = "") -> str:
        """``sql`` con los literales y comentarios en blanco y cada carácter en su sitio (10.7.0).

        Lo encontrado aquí vale como posición en ``sql``: sirve para buscar una palabra clave que un comentario puede repetir.
        """
        return DdlNormalizer.opaque(engine).sub(
            lambda m: m[0] if DdlNormalizer._is_name(m[0], engine) else re.sub(r"[^\n]", " ", m[0]), sql
        )

    @staticmethod
    def terminated(sql: str, engine: str = "") -> str:
        """``sql`` con su ``;`` final, en otra línea si acaba en un comentario ``--``: dentro de él no se vería (10.7.0)."""
        comments = (m for m in DdlNormalizer.opaque(engine).finditer(sql) if m[0].startswith(("--", "#")))
        return f"{sql}\n;" if any(m.end() == len(sql) for m in comments) else f"{sql};"

    @staticmethod
    def strip_definer(raw_ddl: str, engine: str = "") -> str:
        """El DDL sin ``DEFINER=…`` y sin tocar nada más: para el script SQL (9.8.0).

        El usuario ``DEFINER`` puede no existir en el destino; ``SQL SECURITY``, los literales y el formato se conservan.
        """

        def strip(code: str) -> str:
            for pattern, replacement in DdlNormalizer._ROUTINE_STRIP_PATTERNS:
                code = re.sub(pattern + r"[ \t]*", replacement, code, flags=re.IGNORECASE)
            return code

        return DdlNormalizer.map_code(raw_ddl, strip, engine).strip()

    @staticmethod
    def normalize_view_ddl(raw_ddl: str) -> str:
        """Elimina artefactos dialect-específicos de un DDL de vista.

        Strips: ``ALGORITHM=…``, ``DEFINER=…``, ``SQL SECURITY …``, Oracle ``FORCE``.
        Preserva: header ``CREATE [OR REPLACE] VIEW``, cuerpo SELECT, cualquier
        cláusula semántica propia de la vista.

        Args:
            raw_ddl: DDL crudo tal como lo devuelve el Inspector o el comparador.

        Returns:
            DDL limpio sin metadatos de motor; puede seguir incluyendo el header
            ``CREATE VIEW …``.
        """
        return DdlNormalizer._clean(raw_ddl, DdlNormalizer._VIEW_STRIP_PATTERNS)

    @staticmethod
    def normalize_routine_ddl(raw_ddl: str) -> str:
        """Elimina ``DEFINER=…`` de un DDL de rutina (procedure/function).

        Preserva ``LANGUAGE``, ``SECURITY DEFINER/INVOKER`` y cualquier otra
        cláusula semántica del cuerpo de la rutina.

        Args:
            raw_ddl: DDL crudo de la rutina.

        Returns:
            DDL limpio sin el bloque ``DEFINER=…``.
        """
        return DdlNormalizer._clean(raw_ddl, DdlNormalizer._ROUTINE_STRIP_PATTERNS)

    @staticmethod
    def _clean(raw_ddl: str, patterns: list[tuple[str, str]]) -> str:
        """Aplica ``patterns`` y colapsa espacios fuera de los literales y comentarios."""

        def clean(code: str) -> str:
            for pattern, replacement in patterns:
                code = re.sub(pattern, replacement, code, flags=re.IGNORECASE)
            return re.sub(r"[ \t]{2,}", " ", code)

        return DdlNormalizer.map_code(raw_ddl, clean).strip()

    @staticmethod
    def strip_dialect_artifacts(raw_ddl: str) -> str:
        """Elimina artefactos dialect-específicos sin normalizar espacios ni cambiar case.

        Aplica ``_VIEW_STRIP_PATTERNS`` + ``_COMPARISON_EXTRA_PATTERNS`` sobre el DDL
        crudo.  No colapsa espacios ni convierte a minúsculas — útil cuando el resultado
        se mostrará al usuario o cuando el código llamador necesita control del case.

        Args:
            raw_ddl: DDL crudo de vista o rutina.

        Returns:
            DDL con artefactos eliminados pero con case y espacios originales.

        Examples:
            >>> DdlNormalizer.strip_dialect_artifacts("CREATE OR REPLACE FORCE VIEW v AS SELECT 1")
            'CREATE OR REPLACE  VIEW v AS SELECT 1'

            Note: double space after REPLACE is intentional — spaces are not collapsed
            in this method. Use ``normalize_for_comparison`` if collapsed output is needed.
        """
        result = raw_ddl
        for pattern, replacement in DdlNormalizer._VIEW_STRIP_PATTERNS:
            result = re.sub(pattern, replacement, result, flags=re.IGNORECASE)
        for pattern, replacement in DdlNormalizer._COMPARISON_EXTRA_PATTERNS:
            result = re.sub(pattern, replacement, result, flags=re.IGNORECASE)
        return result

    @staticmethod
    def normalize_for_comparison(raw_ddl: str, *, same_engine: bool = False, engine: str = "") -> str:
        """Normalización completa para comparación semántica de DDL.

        Aplica ``_VIEW_STRIP_PATTERNS`` + ``_COMPARISON_EXTRA_PATTERNS`` y colapsa
        espacios en blanco para obtener un DDL canónico independiente del motor.
        Más agresiva que ``normalize_view_ddl`` (que solo limpia para display).

        Args:
            raw_ddl: DDL crudo de vista o rutina, tal como lo retorna el Inspector.
            same_engine: Los dos lados son del mismo motor (9.8.0): se conserva lo que tiene significado en él
                (``SECURITY``, ``LANGUAGE``, ``STRICT``, ``WITH (…)``…; ver ``_CROSS_ENGINE_ONLY``).
            engine: Motor de ``raw_ddl``: decide dónde acaba un literal con una barra invertida (10.7.0).

        Returns:
            DDL normalizado con espacios colapsados y el código en minúsculas; los literales, tal cual (9.8.0).

        Examples:
            >>> DdlNormalizer.normalize_for_comparison("CREATE OR REPLACE FORCE VIEW v AS SELECT 1")
            'create or replace view v as select 1'
        """
        if not raw_ddl:
            return ""

        def normalize(code: str) -> str:
            for pattern, replacement in [
                *DdlNormalizer._VIEW_STRIP_PATTERNS,
                *DdlNormalizer._COMPARISON_EXTRA_PATTERNS,
            ]:
                if not (same_engine and pattern in DdlNormalizer._CROSS_ENGINE_ONLY):
                    code = re.sub(pattern, replacement, code, flags=re.IGNORECASE)
            return re.sub(r"\s+", " ", code).lower()

        return DdlNormalizer.map_code(raw_ddl, normalize, engine).strip().rstrip("; ")

    #: Nombre citado, con su cierre doblado dentro.
    _QUOTED_NAME: ClassVar[str] = r"""`(?:[^`]|``)++`|"(?:[^"]|"")++"|\[(?:[^\]]|\]\])++\]"""
    #: Cabecera ``CREATE … VIEW nombre [(columnas)] [WITH opción] AS`` con el nombre citado de cualquier forma. El nombre
    #: puede faltar: SQLite admite ``'v'``, que :meth:`blank` deja en blanco.
    _VIEW_HEADER: ClassVar[re.Pattern[str]] = re.compile(
        rf"""\s*+CREATE\b[^()]*?\bVIEW\b\s*+
            (?:(?!AS\b)(?:{_QUOTED_NAME}|[\w$\#]++)(?:\s*+\.\s*+(?:{_QUOTED_NAME}|[\w$\#]++))*+)?+
            \s*+(\((?:{_QUOTED_NAME}|[^()"`\[])*+\))?+
            \s*+(?:WITH\s++\w++(?:\s*+,\s*+\w++)*+\s++)?+AS\b""",
        re.IGNORECASE | re.VERBOSE,
    )
    _CREATE: ClassVar[re.Pattern[str]] = re.compile(r"\s*CREATE\b", re.IGNORECASE)

    @staticmethod
    def is_statement(sql: str, engine: str = "") -> bool:
        """Si ``sql`` es una sentencia ``CREATE …`` entera, también con comentarios delante (10.7.0)."""
        return DdlNormalizer._CREATE.match(DdlNormalizer.blank(sql, engine)) is not None

    @staticmethod
    def split_view(raw_ddl: str, engine: str = "") -> tuple[str, str]:
        """``(lista de columnas de la cabecera, cuerpo)`` de una vista, sin cambiar el cuerpo (9.8.0).

        La lista va con sus paréntesis o vacía. Sin cabecera ``CREATE … VIEW``, todo es cuerpo. La cabecera puede llevar
        comentarios, también antes de ``CREATE`` (10.7.0).
        """
        match = DdlNormalizer._VIEW_HEADER.match(DdlNormalizer.blank(raw_ddl, engine))
        if match is None:
            return "", raw_ddl.strip().rstrip(";").rstrip()
        columns = raw_ddl[match.start(1) : match.end(1)] if match.group(1) else ""
        return columns, raw_ddl[match.end() :].strip().rstrip(";").rstrip()

    @staticmethod
    def extract_view_body(raw_ddl: str) -> str:
        """Extrae el cuerpo SELECT de un DDL de vista, eliminando el header CREATE VIEW.

        Reconoce nombres de vista con backticks, comillas dobles o sin comillas::

            CREATE [OR REPLACE] [...] VIEW `my_view` AS SELECT ...
            CREATE VIEW "my_view" AS SELECT ...
            CREATE VIEW my_view AS SELECT ...

        Args:
            raw_ddl: DDL completo (posiblemente con artefactos) o solo el cuerpo SELECT.

        Returns:
            El cuerpo SELECT/WITH de la vista, sin el header.
            Si no se detecta un header ``VIEW … AS``, devuelve el input sin cambios
            (asume que ya es solo el cuerpo).
        """
        match = re.search(
            r"(?i)\bVIEW\b\s+(?:`[^`]+`|\"[^\"]+\"|[^\s(]+)\s+AS\b",
            raw_ddl,
        )
        if match:
            return raw_ddl[match.end() :].strip()
        return raw_ddl.strip()
