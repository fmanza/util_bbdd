"""Cadenas de texto hacia Oracle: ``VARCHAR2(n CHAR)`` (TY-04, 9.1.0), común a los transformers ``* → Oracle``.

``VARCHAR2(n)`` sin calificador usa ``NLS_LENGTH_SEMANTICS`` de la sesión, ``BYTE`` por defecto: con ``AL32UTF8`` un
texto de ``n`` caracteres con tildes o eñes ocupa más de ``n`` bytes y no cabe, aunque el origen (``VARCHAR(n)`` de
PostgreSQL, MariaDB o SQL Server) lo admita. ``n CHAR`` cuenta caracteres, como el origen.
"""

from __future__ import annotations

from typing import Literal, Self

from ..ir.models import CanonicalColumn, MigrationWarning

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


def varchar2_char(
    table_name: str, col: CanonicalColumn, length: int, *, max_bytes: int = ORACLE_VARCHAR2_MAX_BYTES
) -> str:
    """``VARCHAR2(length CHAR)``; con un aviso ``INFO`` si ``length`` caracteres pueden superar 4000 bytes.

    Args:
        table_name: Tabla de la columna (para el aviso).
        col: Columna transformada; recibe el aviso en ``warnings``.
        length: Longitud en caracteres, ya acotada al límite por el transformer.
        max_bytes: Bytes máximos de un ``VARCHAR2``: 4000 (``MAX_STRING_SIZE=STANDARD``) o 32767 (``EXTENDED``).
    """
    target = f"VARCHAR2({length} CHAR)"
    if length * _MAX_BYTES_PER_CHAR > max_bytes:
        size = "STANDARD" if max_bytes <= ORACLE_VARCHAR2_MAX_BYTES else "EXTENDED"
        col.warnings.append(
            MigrationWarning(
                table=table_name,
                column=col.original_name,
                category="TYPE",
                source_type=col.source_type,
                target_type=target,
                message=(
                    f"{target}: con MAX_STRING_SIZE={size} un valor no puede pasar de "
                    f"{max_bytes} bytes; con texto multibyte caben menos de {length} caracteres"
                ),
                severity="INFO",
            )
        )
    return target


class OracleTextMixin:
    """Texto hacia Oracle según ``oracle_length_semantics`` y ``oracle_max_string_size`` (9.1.0, TY-13 B3).

    Lo usan los transformers ``* → Oracle``: :attr:`_varchar2_max` es la longitud a partir de la que el texto va a
    ``CLOB`` y :meth:`_varchar2` emite el ``VARCHAR2``. Por defecto ``CHAR`` y 4000 (``MAX_STRING_SIZE=STANDARD``).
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

    @property
    def _raw_max(self) -> int:
        """Bytes máximos de ``RAW``: 2000 con ``MAX_STRING_SIZE=STANDARD`` y 32767 con ``EXTENDED`` (9.2.0)."""
        return ORACLE_RAW_MAX_BYTES if self._varchar2_max == ORACLE_VARCHAR2_MAX_BYTES else ORACLE_EXTENDED_MAX_BYTES

    def _raw(self, table_name: str, col: CanonicalColumn, length: int, source: str) -> str:
        """``RAW(n)`` o, por encima de :attr:`_raw_max`, ``BLOB`` con aviso ``ORACLE_LENGTH_EXCEEDED`` (9.2.0)."""
        if length <= self._raw_max:
            return f"RAW({length})"
        return self._overflow(
            table_name,
            col,
            source,
            "BLOB",
            f"supera el límite de RAW en Oracle ({self._raw_max})",
            kind="binary",
            length=length,
        )

    def _varchar2(self, table_name: str, col: CanonicalColumn, length: int) -> str:
        """``VARCHAR2(n CHAR)`` (aviso si puede pasar del límite en bytes) o, con ``BYTE``, ``VARCHAR2(n)`` como antes."""
        if self._length_semantics == "BYTE":
            return f"VARCHAR2({length})"
        return varchar2_char(table_name, col, length, max_bytes=self._varchar2_max)

    def _nvarchar2(self, table_name: str, col: CanonicalColumn, length: int, source: str) -> str:
        """``NVARCHAR2(n)`` o, por encima de su límite en caracteres, ``NCLOB`` con aviso ``WARNING`` (9.1.1).

        ``NVARCHAR2`` cuenta caracteres del juego nacional (``AL16UTF16``, 2 bytes): admite 2000 con
        ``MAX_STRING_SIZE=STANDARD`` y 16383 con ``EXTENDED``. Antes se emitía ``NVARCHAR2(n)`` hasta 4000 y Oracle
        rechazaba el DDL (ORA-00910) entre 2001 y 4000.
        """
        limit = self._varchar2_max // _NATIONAL_BYTES_PER_CHAR
        if length <= limit:
            return f"NVARCHAR2({length})"
        return self._overflow(
            table_name,
            col,
            source,
            "NCLOB",
            f"supera el límite de NVARCHAR2 en Oracle ({limit})",
            kind="national",
            length=length,
        )

    def _fixed_char(self, table_name: str, col: CanonicalColumn, length: int, source: str, *, national: bool) -> str:
        """``CHAR(n)``/``NCHAR(n)`` o, por encima de su límite (2000 bytes), el tipo variable que cabe (9.1.1).

        ``CHAR`` admite 2000 y ``NCHAR`` 1000 caracteres, con cualquier ``MAX_STRING_SIZE``. Por encima: ``VARCHAR2``
        o ``NVARCHAR2`` si caben (se pierde el relleno con espacios) y, si no, ``CLOB``/``NCLOB``; siempre con aviso.
        """
        limit = ORACLE_CHAR_MAX // _NATIONAL_BYTES_PER_CHAR if national else ORACLE_CHAR_MAX
        base = "NCHAR" if national else "CHAR"
        if length <= limit:
            return f"{base}({length})"
        reason = f"supera el límite de {base} en Oracle ({limit}); sin relleno con espacios"
        kind: OracleLengthKind = "national" if national else "text"
        if national:
            if length <= self._varchar2_max // _NATIONAL_BYTES_PER_CHAR:
                target = f"NVARCHAR2({length})"
            else:
                target = "NCLOB"
        elif length <= self._varchar2_max:
            target = f"VARCHAR2({length})" if self._length_semantics == "BYTE" else f"VARCHAR2({length} CHAR)"
        else:
            target = "CLOB"
        return self._overflow(table_name, col, source, target, reason, kind=kind, length=length)

    def _extended_proposals(self, kind: OracleLengthKind, length: int, emitted: str) -> tuple[str, ...]:
        """Tipo que tendría la columna con ``oracle_max_string_size=32767``, para ``proposals`` (9.2.0).

        Solo si el plan usa ``MAX_STRING_SIZE=STANDARD`` (4000), el tipo cabe con ``EXTENDED`` y es distinto de
        ``emitted``; si no, ``()``. ``kind``: ``text`` (``VARCHAR2``), ``national`` (``NVARCHAR2``), ``bits``
        (``VARCHAR2`` sin ``CHAR``, cadena de bits) o ``binary`` (``RAW``).
        """
        if self._varchar2_max != ORACLE_VARCHAR2_MAX_BYTES:
            return ()
        if kind == "national":
            limit = ORACLE_EXTENDED_MAX_BYTES // _NATIONAL_BYTES_PER_CHAR
            target = f"NVARCHAR2({length})"
        else:
            limit = ORACLE_EXTENDED_MAX_BYTES
            if kind == "binary":
                target = f"RAW({length})"
            elif kind == "bits" or self._length_semantics == "BYTE":
                target = f"VARCHAR2({length})"
            else:
                target = f"VARCHAR2({length} CHAR)"
        return (target,) if length <= limit and target != emitted else ()

    def _overflow(
        self,
        table_name: str,
        col: CanonicalColumn,
        source: str,
        target: str,
        reason: str,
        *,
        kind: OracleLengthKind,
        length: int,
    ) -> str:
        """Devuelve ``target`` dejando el comentario DDL y el aviso de un tipo que no cabe en Oracle.

        El aviso (``WARNING``, código ``ORACLE_LENGTH_EXCEEDED`` desde 9.2.0) lleva en ``proposals`` el tipo que tendría
        la columna con ``MAX_STRING_SIZE=EXTENDED`` (:meth:`_extended_proposals`).
        """
        col.ddl_comment = f"-- AVISO: {source} → {target} ({reason})"
        col.warnings.append(
            MigrationWarning(
                table=table_name,
                column=col.original_name,
                category="TYPE",
                source_type=source,
                target_type=target,
                message=f"{source} {reason}; mapeado a {target}",
                severity="WARNING",
                code="ORACLE_LENGTH_EXCEEDED",
                proposals=self._extended_proposals(kind, length, target),
            )
        )
        return target


__all__: list[str] = [
    "ORACLE_CHAR_MAX",
    "ORACLE_EXTENDED_MAX_BYTES",
    "ORACLE_RAW_MAX_BYTES",
    "ORACLE_VARCHAR2_MAX_BYTES",
    "OracleLengthKind",
    "OracleLengthSemantics",
    "OracleMaxStringSize",
    "OracleTextMixin",
    "varchar2_char",
]
