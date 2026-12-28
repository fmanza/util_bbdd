"""Validador read-only de parámetros Oracle para optimización de bulk operations."""

from __future__ import annotations

from typing import Any, Literal

from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from .._advisory import AdvisoryFinding, ConnParamReader, advice, fmt_bytes as _fmt_bytes

# Mínimos recomendados para carga masiva
_WARN_PGA_BYTES: int = 256 * 1_048_576  # 256 MB
_WARN_SGA_BYTES: int = 512 * 1_048_576  # 512 MB


class OracleVariableValidator:
    """Validador de parámetros Oracle (read-only).

    Los checks estáticos evalúan conn_params sin conexión.
    Los checks dinámicos consultan ``v$parameter`` (requiere SELECT ANY DICTIONARY
    o SELECT_CATALOG_ROLE); si los permisos faltan se emite un hallazgo INFO.
    """

    def check_static(self, conn_params: dict[str, Any]) -> list[AdvisoryFinding]:
        """Evalúa conn_params y pool config sin conexión."""
        # T-07: tipo validado; un valor inválido da su CRITICAL y solo se omite su check (antes se perdía todo).
        reader = ConnParamReader(conn_params, "oracle")
        pool_size = reader.as_int("pool_size", 5)
        max_lifetime = reader.as_int("pool_recycle", 3600)
        findings: list[AdvisoryFinding] = reader.invalid

        if pool_size is not None:
            if pool_size < 5:
                findings.append(
                    AdvisoryFinding(
                        level="WARNING",
                        param="pool_size",
                        current=str(pool_size),
                        **advice("oracle_pool_size_warning"),
                    )
                )
            else:
                findings.append(
                    AdvisoryFinding(level="OK", param="pool_size", current=str(pool_size), recommendation="")
                )

        if max_lifetime is not None:
            if 0 <= max_lifetime < 600:  # -1: sin límite
                findings.append(
                    AdvisoryFinding(
                        level="WARNING",
                        param="pool_recycle",
                        current=f"{max_lifetime}s",
                        **advice("oracle_pool_recycle_warning"),
                    )
                )
            else:
                findings.append(
                    AdvisoryFinding(
                        level="OK",
                        param="pool_recycle",
                        current=f"{max_lifetime}s",
                        recommendation="",
                    )
                )

        return findings

    def check_dynamic(self, connection: Any, conn_params: dict[str, Any]) -> list[AdvisoryFinding]:
        """Checks dinámicos vía v$parameter; requiere SELECT ANY DICTIONARY."""
        _ = conn_params  # Se acepta por compatibilidad con la API; no se usa en el chequeo dinámico.
        # 8.0.0: NLS de la sesión y de la base de datos (vistas sin privilegios), antes del corte por v$parameter.
        findings: list[AdvisoryFinding] = self._nls_findings(connection)

        # Verificar si hay acceso a v$parameter
        if not self._can_read_v_parameter(connection):
            findings.append(
                AdvisoryFinding(
                    level="INFO",
                    param="v$parameter",
                    current="",
                    **advice("oracle_v_parameter_info"),
                )
            )
            return findings

        pga = self._read_bytes_param(connection, "pga_aggregate_target")
        if pga is not None and pga > 0:
            findings.append(
                self._threshold_finding(
                    "pga_aggregate_target",
                    pga,
                    _WARN_PGA_BYTES,
                    _fmt_bytes(pga),
                    "oracle_pga_aggregate_target_warning",
                )
            )

        sga = self._read_bytes_param(connection, "sga_target")
        if sga is not None and sga > 0:
            findings.append(
                self._threshold_finding(
                    "sga_target",
                    sga,
                    _WARN_SGA_BYTES,
                    _fmt_bytes(sga),
                    "oracle_sga_target_warning",
                )
            )

        cursor_sharing = self._read_str_param(connection, "cursor_sharing")
        if cursor_sharing is not None and cursor_sharing.upper() == "FORCE":
            findings.append(
                AdvisoryFinding(
                    level="WARNING",
                    param="cursor_sharing",
                    current=cursor_sharing,
                    **advice("oracle_cursor_sharing_warning"),
                )
            )

        db_writers = self._read_int_param(connection, "db_writer_processes")
        if db_writers is not None and db_writers == 1:
            findings.append(
                AdvisoryFinding(
                    level="INFO",
                    param="db_writer_processes",
                    current="1",
                    **advice("oracle_db_writer_processes_info"),
                )
            )

        undo_retention = self._read_int_param(connection, "undo_retention")
        if undo_retention is not None:
            findings.append(
                self._threshold_finding(
                    "undo_retention",
                    undo_retention,
                    900,
                    f"{undo_retention}s",
                    "oracle_undo_retention_info",
                    below_level="INFO",
                )
            )

        findings.extend(self._privileged_write_findings(connection))
        return findings

    def _nls_findings(self, connection: Any) -> list[AdvisoryFinding]:
        """Formatos de fecha y número de la sesión y juego de caracteres de la base de datos (8.0.0)."""
        findings: list[AdvisoryFinding] = []
        rows = self._rows(
            connection,
            "SELECT parameter, value FROM nls_session_parameters "
            "WHERE parameter IN ('NLS_DATE_FORMAT', 'NLS_TIMESTAMP_FORMAT', 'NLS_NUMERIC_CHARACTERS')",
        )
        session = {str(name).upper(): str(value or "") for name, value in rows}
        for name in ("NLS_DATE_FORMAT", "NLS_TIMESTAMP_FORMAT"):
            if name not in session:
                continue
            fmt = session[name]
            four_digits = any(token in fmt.upper() for token in ("YYYY", "RRRR", "SYYYY"))
            param = name.lower()
            findings.append(
                AdvisoryFinding(
                    level="OK" if four_digits else "WARNING",
                    param=param,
                    current=fmt,
                    **(advice("") if four_digits else advice("oracle_nls_date_format_warning", param=param)),
                )
            )
        if "NLS_NUMERIC_CHARACTERS" in session:
            chars = session["NLS_NUMERIC_CHARACTERS"]
            dot = chars.startswith(".")
            findings.append(
                AdvisoryFinding(
                    level="OK" if dot else "INFO",
                    param="nls_numeric_characters",
                    current=chars,
                    **advice("" if dot else "oracle_nls_numeric_characters_info"),
                )
            )
        charset_rows = self._rows(
            connection, "SELECT value FROM nls_database_parameters WHERE parameter = 'NLS_CHARACTERSET'"
        )
        if charset_rows:
            charset = str(charset_rows[0][0] or "")
            utf8 = charset.upper() == "AL32UTF8"
            findings.append(
                AdvisoryFinding(
                    level="OK" if utf8 else "INFO",
                    param="nls_characterset",
                    current=charset,
                    **advice("" if utf8 else "oracle_nls_characterset_info"),
                )
            )
        return findings

    def _privileged_write_findings(self, connection: Any) -> list[AdvisoryFinding]:
        """``open_mode`` (``v$database``) y ``max_string_size`` (``v$parameter``); necesitan SELECT_CATALOG_ROLE."""
        findings: list[AdvisoryFinding] = []
        rows = self._rows(connection, "SELECT open_mode FROM v$database")
        if rows:
            mode = str(rows[0][0] or "")
            read_only = "READ ONLY" in mode.upper()
            findings.append(
                AdvisoryFinding(
                    level="CRITICAL" if read_only else "OK",
                    param="open_mode",
                    current=mode,
                    **advice("oracle_open_mode_critical" if read_only else ""),
                )
            )
        size = self._read_str_param(connection, "max_string_size")
        if size is not None:
            standard = size.upper() == "STANDARD"
            findings.append(
                AdvisoryFinding(
                    level="INFO" if standard else "OK",
                    param="max_string_size",
                    current=size.upper(),
                    **advice("oracle_max_string_size_info" if standard else ""),
                )
            )
        return findings

    @staticmethod
    def _rows(connection: Any, sql: str) -> list[Any]:
        """Filas de ``sql`` (constante de este módulo); ``[]`` si falla."""
        try:
            return list(connection.execute(text(sql)).fetchall())
        except SQLAlchemyError:
            return []

    @staticmethod
    def _threshold_finding(
        param: str,
        value: int,
        minimum: int,
        current: str,
        code: str,
        below_level: Literal["WARNING", "INFO"] = "WARNING",
    ) -> AdvisoryFinding:
        """``below_level`` con la recomendación ``code`` si ``value < minimum``; si no, OK sin recomendación."""
        if value < minimum:
            return AdvisoryFinding(level=below_level, param=param, current=current, **advice(code))
        return AdvisoryFinding(level="OK", param=param, current=current, recommendation="")

    def _can_read_v_parameter(self, connection: Any) -> bool:
        try:
            connection.execute(text("SELECT 1 FROM v$parameter WHERE ROWNUM = 1"))
            return True
        except SQLAlchemyError:
            return False

    def _read_bytes_param(self, connection: Any, name: str) -> int | None:
        try:
            sql = text("SELECT value FROM v$parameter WHERE name = :n")
            row = connection.execute(sql, {"n": name}).fetchone()
            if row and row[0] is not None:
                return int(row[0])
        except SQLAlchemyError, ValueError, TypeError:
            pass
        return None

    def _read_str_param(self, connection: Any, name: str) -> str | None:
        try:
            sql = text("SELECT value FROM v$parameter WHERE name = :n")
            row = connection.execute(sql, {"n": name}).fetchone()
            if row and row[0] is not None:
                return str(row[0]).strip()
        except SQLAlchemyError, ValueError, TypeError:
            pass
        return None

    def _read_int_param(self, connection: Any, name: str) -> int | None:
        val = self._read_str_param(connection, name)
        if val is not None:
            try:
                return int(val)
            except ValueError, TypeError:
                pass
        return None


__all__: list[str] = ["OracleVariableValidator"]
