"""Cadenas de texto hacia Oracle: ``VARCHAR2(n CHAR)`` (TY-04, 9.1.0), común a los transformers ``* → Oracle``.

``VARCHAR2(n)`` sin calificador usa ``NLS_LENGTH_SEMANTICS`` de la sesión, ``BYTE`` por defecto: con ``AL32UTF8`` un
texto de ``n`` caracteres con tildes o eñes ocupa más de ``n`` bytes y no cabe, aunque el origen (``VARCHAR(n)`` de
PostgreSQL, MariaDB o SQL Server) lo admita. ``n CHAR`` cuenta caracteres, como el origen.
"""

from __future__ import annotations

from typing import Literal, Self

OracleLengthSemantics = Literal["CHAR", "BYTE"]
OracleMaxStringSize = Literal[4000, 32767]

#: Bytes máximos de un ``VARCHAR2`` con ``MAX_STRING_SIZE=STANDARD`` (el límite que aplican los transformers).
ORACLE_VARCHAR2_MAX_BYTES: int = 4000
#: Bytes máximos de ``CHAR`` y ``NCHAR`` (no dependen de ``MAX_STRING_SIZE``): ``CHAR(2000)``, ``NCHAR(1000)``.
ORACLE_CHAR_MAX: int = 2000
#: Bytes de un carácter nacional (``AL16UTF16``, el juego nacional por defecto): ``NCHAR``/``NVARCHAR2`` cuentan doble.
_NATIONAL_BYTES_PER_CHAR: int = 2
#: Bytes máximos de ``RAW`` con ``MAX_STRING_SIZE=STANDARD`` (con ``EXTENDED``, :data:`ORACLE_EXTENDED_MAX_BYTES`).
ORACLE_RAW_MAX_BYTES: int = 2000
#: Bytes máximos de ``VARCHAR2``, ``NVARCHAR2`` y ``RAW`` con ``MAX_STRING_SIZE=EXTENDED`` (9.2.0).
ORACLE_EXTENDED_MAX_BYTES: int = 32767
#: Tipo de longitud de un aviso ``ORACLE_LENGTH_EXCEEDED``: decide el tipo de ``proposals`` (9.2.0).
OracleLengthKind = Literal["text", "national", "bits", "binary"]
#: Bytes máximos de un carácter en ``AL32UTF8``: por encima de ``4000 / 4`` caracteres un valor puede no caber.
_MAX_BYTES_PER_CHAR: int = 4


class OracleTextMixin:
    """Texto hacia Oracle según ``oracle_length_semantics`` y ``oracle_max_string_size`` (9.1.0, TY-13 B3).

    Lo usan los transformers ``* → Oracle``: guarda las dos opciones, que el planificador fija con
    :meth:`configure_oracle_text` y el escritor de tipos de Oracle aplica (desde 9.4.0, R-5 de TY-11, los tipos de texto
    ya no los decide el transformer). Por defecto ``CHAR`` y 4000 (``MAX_STRING_SIZE=STANDARD``).
    """

    _varchar2_max: int = ORACLE_VARCHAR2_MAX_BYTES
    _length_semantics: OracleLengthSemantics = "CHAR"

    def configure_oracle_text(
        self, *, length_semantics: OracleLengthSemantics = "CHAR", max_string_size: OracleMaxStringSize = 4000
    ) -> Self:
        """Fija la semántica de longitud y el límite de ``VARCHAR2`` (``32767`` con ``MAX_STRING_SIZE=EXTENDED``)."""
        self._length_semantics = length_semantics
        self._varchar2_max = max_string_size
        return self


__all__: list[str] = [
    "ORACLE_CHAR_MAX",
    "ORACLE_EXTENDED_MAX_BYTES",
    "ORACLE_RAW_MAX_BYTES",
    "ORACLE_VARCHAR2_MAX_BYTES",
    "OracleLengthKind",
    "OracleLengthSemantics",
    "OracleMaxStringSize",
    "OracleTextMixin",
]
