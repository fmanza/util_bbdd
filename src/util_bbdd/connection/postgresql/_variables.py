"""Validador read-only de parámetros PostgreSQL para optimización de bulk operations."""

from __future__ import annotations

from typing import Any, Literal

from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from .._advisory import AdvisoryFinding, ConnParamReader, advice, fmt_bytes as _fmt_bytes

# Umbrales de memoria para checks dinámicos
_WARN_WORK_MEM: int = 16 * 1_048_576  # 16 MB
_INFO_WORK_MEM: int = 64 * 1_048_576  # 64 MB
_WARN_MAINT_MEM: int = 64 * 1_048_576  # 64 MB
_INFO_MAINT_MEM: int = 256 * 1_048_576  # 256 MB
_WARN_SHARED_BUFFERS: int = 256 * 1_048_576  # 256 MB (mínimo)
_INFO_SHARED_BUFFERS: int = 1 * 1_073_741_824  # 1 GB (óptimo)
_WARN_EFFECTIVE_CACHE: int = 512 * 1_048_576  # 512 MB (mínimo)
_INFO_EFFECTIVE_CACHE: int = 4 * 1_073_741_824  # 4 GB (óptimo)

# Whitelist de parámetros válidos para SHOW (F-01: prevenir inyección SQL)
_VALID_SHOW_PARAMS: frozenset[str] = frozenset(
    {
        "work_mem",
        "maintenance_work_mem",
        "synchronous_commit",
        "max_connections",
        "wal_level",
        "shared_buffers",
        "effective_cache_size",
        "random_page_cost",
        "transaction_read_only",
        "max_wal_size",
        "statement_timeout",
        "lock_timeout",
        "idle_in_transaction_session_timeout",
        "server_encoding",
        "DateStyle",
        "TimeZone",
    }
)
#: Por debajo de este ``max_wal_size`` una carga grande fuerza checkpoints (por defecto, 1 GB).
_INFO_MAX_WAL_SIZE: int = 4 * 1_073_741_824
#: Límites de la sesión que cortan una carga larga (``0`` = sin límite).
_SESSION_TIMEOUTS: tuple[str, ...] = ("statement_timeout", "lock_timeout", "idle_in_transaction_session_timeout")


def _parse_pg_memory(value: str) -> int:
    """Convierte valor de memoria PostgreSQL ('4MB', '1GB', '8192kB', '1TB', '512B') a bytes."""
    v = value.strip()
    if v.endswith("TB"):
        return int(float(v[:-2]) * 1_099_511_627_776)
    if v.endswith("GB"):
        return int(float(v[:-2]) * 1_073_741_824)
    if v.endswith("MB"):
        return int(float(v[:-2]) * 1_048_576)
    if v.endswith("kB"):
        return int(float(v[:-2]) * 1024)
    try:
        return int(v.removesuffix("B"))
    except ValueError:
        return 0


class PostgreSQLVariableValidator:
    """Validador de parámetros PostgreSQL (read-only).

    Los checks estáticos evalúan conn_params sin conexión al servidor.
    Los checks dinámicos ejecutan ``SHOW <param>`` (disponible sin permisos especiales).
    """

    def check_static(self, conn_params: dict[str, Any]) -> list[AdvisoryFinding]:
        """Evalúa conn_params y pool config sin conexión."""
        # T-07: tipo validado; un valor inválido da su CRITICAL y solo se omite su check (antes se perdía todo).
        reader = ConnParamReader(conn_params, "postgresql")
        pool_size = reader.as_int("pool_size", 5)
        max_overflow = reader.as_int("max_overflow", 10)  # sin check propio: se valida y se cita en el de pool_size
        pool_timeout = reader.as_int("pool_timeout", 30)
        keepalives = reader.as_bool("keepalives", True)
        sslmode: str | None = conn_params.get("tls_mode")
        findings: list[AdvisoryFinding] = reader.invalid

        if pool_size is not None:
            if pool_size < 5:
                findings.append(
                    AdvisoryFinding(
                        level="WARNING",
                        param="pool_size",
                        current=str(pool_size),
                        **advice("postgresql_pool_size_warning"),
                    )
                )
            elif pool_size > 20:
                findings.append(
                    AdvisoryFinding(
                        level="INFO",
                        param="pool_size",
                        current=str(pool_size),
                        **advice("postgresql_pool_size_info", pool_size=pool_size, max_overflow=max_overflow),
                    )
                )
            else:
                findings.append(
                    AdvisoryFinding(level="OK", param="pool_size", current=str(pool_size), recommendation="")
                )

        if keepalives is not None:
            if not keepalives:
                findings.append(
                    AdvisoryFinding(
                        level="WARNING",
                        param="keepalives",
                        current="False",
                        **advice("postgresql_keepalives_warning"),
                    )
                )
            else:
                findings.append(AdvisoryFinding(level="OK", param="keepalives", current="True", recommendation=""))

        if sslmode is None or sslmode == "disable":
            findings.append(
                AdvisoryFinding(
                    level="INFO",
                    param="tls_mode",
                    current=str(sslmode),
                    **advice("postgresql_tls_mode_info"),
                )
            )
        else:
            findings.append(AdvisoryFinding(level="OK", param="tls_mode", current=sslmode, recommendation=""))

        if pool_timeout is not None and pool_timeout < 10:
            findings.append(
                AdvisoryFinding(
                    level="WARNING",
                    param="pool_timeout",
                    current=f"{pool_timeout}s",
                    **advice("postgresql_pool_timeout_warning"),
                )
            )

        return findings

    def check_dynamic(self, connection: Any, conn_params: dict[str, Any]) -> list[AdvisoryFinding]:
        """Checks dinámicos vía SHOW <param>; requiere conexión activa."""
        findings: list[AdvisoryFinding] = []

        self._add_memory_finding(
            findings,
            connection,
            param="work_mem",
            warn_threshold=_WARN_WORK_MEM,
            info_threshold=_INFO_WORK_MEM,
            warn_code="postgresql_work_mem_warning",
            info_code="postgresql_work_mem_info",
        )

        self._add_memory_finding(
            findings,
            connection,
            param="maintenance_work_mem",
            warn_threshold=_WARN_MAINT_MEM,
            info_threshold=_INFO_MAINT_MEM,
            warn_code="postgresql_maintenance_work_mem_warning",
            info_code="postgresql_maintenance_work_mem_info",
        )

        sync = self._show_str(connection, "synchronous_commit")
        if sync == "off":
            findings.append(
                AdvisoryFinding(
                    level="INFO",
                    param="synchronous_commit",
                    current="off",
                    **advice("postgresql_synchronous_commit_info"),
                )
            )

        self._add_max_connections_finding(findings, connection, conn_params)

        self._add_memory_finding(
            findings,
            connection,
            param="shared_buffers",
            warn_threshold=_WARN_SHARED_BUFFERS,
            info_threshold=_INFO_SHARED_BUFFERS,
            warn_code="postgresql_shared_buffers_warning",
            info_code="postgresql_shared_buffers_info",
        )

        self._add_memory_finding(
            findings,
            connection,
            param="effective_cache_size",
            warn_threshold=_WARN_EFFECTIVE_CACHE,
            info_threshold=_INFO_EFFECTIVE_CACHE,
            warn_code="postgresql_effective_cache_size_warning",
            info_code="postgresql_effective_cache_size_info",
        )

        random_page_cost_str = self._show_str(connection, "random_page_cost")
        if random_page_cost_str is not None:
            try:
                random_page_cost = float(random_page_cost_str)
                level: Literal["OK", "INFO", "WARNING", "CRITICAL"] = "INFO" if random_page_cost > 3.0 else "OK"
                rec = "postgresql_random_page_cost_info" if level == "INFO" else ""
                findings.append(
                    AdvisoryFinding(
                        level=level,
                        param="random_page_cost",
                        current=str(random_page_cost),
                        **advice(rec),
                    )
                )
            except ValueError, TypeError:
                pass

        findings.extend(self._write_findings(connection))
        return findings

    def _write_findings(self, connection: Any) -> list[AdvisoryFinding]:
        """Escritura y carga (8.0.0): solo lectura, WAL, límites de la sesión, codificación y formato de fecha."""
        findings: list[AdvisoryFinding] = []
        read_only = self._show_str(connection, "transaction_read_only")
        in_recovery = self._scalar(connection, "SELECT pg_is_in_recovery()")
        if read_only is not None or in_recovery is not None:
            blocked = read_only == "on" or bool(in_recovery)
            current = "recovery" if in_recovery else (read_only or "off")
            findings.append(
                AdvisoryFinding(
                    level="CRITICAL" if blocked else "OK",
                    param="transaction_read_only",
                    current=current,
                    **advice("postgresql_transaction_read_only_critical" if blocked else ""),
                )
            )
        wal = self._show_memory(connection, "max_wal_size")
        if wal is not None:
            low = wal < _INFO_MAX_WAL_SIZE
            findings.append(
                AdvisoryFinding(
                    level="INFO" if low else "OK",
                    param="max_wal_size",
                    current=_fmt_bytes(wal),
                    **advice("postgresql_max_wal_size_info" if low else ""),
                )
            )
        for param in _SESSION_TIMEOUTS:
            value = self._show_str(connection, param)
            if value is None:
                continue
            limited = value not in ("0", "0ms")
            findings.append(
                AdvisoryFinding(
                    level="WARNING" if limited else "OK",
                    param=param,
                    current=value,
                    **(advice("postgresql_session_timeout_warning", param=param) if limited else advice("")),
                )
            )
        encoding = self._show_str(connection, "server_encoding")
        if encoding is not None:
            utf8 = encoding.upper() in ("UTF8", "UTF-8")
            findings.append(
                AdvisoryFinding(
                    level="OK" if utf8 else "WARNING",
                    param="server_encoding",
                    current=encoding,
                    **advice("" if utf8 else "postgresql_server_encoding_warning"),
                )
            )
        datestyle = self._show_str(connection, "DateStyle")
        if datestyle is not None:
            iso = datestyle.upper().startswith("ISO")
            findings.append(
                AdvisoryFinding(
                    level="OK" if iso else "INFO",
                    param="DateStyle",
                    current=datestyle,
                    **advice("" if iso else "postgresql_datestyle_info"),
                )
            )
        timezone = self._show_str(connection, "TimeZone")
        if timezone is not None:
            findings.append(AdvisoryFinding(level="OK", param="TimeZone", current=timezone, recommendation=""))
        return findings

    @staticmethod
    def _scalar(connection: Any, sql: str) -> Any:
        """Primera columna de ``sql`` (constante de este módulo); ``None`` si falla."""
        try:
            row = connection.execute(text(sql)).fetchone()
        except SQLAlchemyError:
            return None
        return None if row is None else row[0]

    def _add_memory_finding(
        self,
        findings: list[AdvisoryFinding],
        connection: Any,
        *,
        param: str,
        warn_threshold: int,
        info_threshold: int,
        warn_code: str,
        info_code: str,
    ) -> None:
        value = self._show_memory(connection, param)
        if value is None:
            return

        level: Literal["OK", "INFO", "WARNING", "CRITICAL"]
        if value < warn_threshold:
            level = "WARNING"
            code = warn_code
        elif value < info_threshold:
            level = "INFO"
            code = info_code
        else:
            level = "OK"
            code = ""

        findings.append(AdvisoryFinding(level=level, param=param, current=_fmt_bytes(value), **advice(code)))

    def _add_max_connections_finding(
        self,
        findings: list[AdvisoryFinding],
        connection: Any,
        conn_params: dict[str, Any],
    ) -> None:
        max_conn_str = self._show_str(connection, "max_connections")
        if max_conn_str is None:
            return

        try:
            max_conn = int(max_conn_str)
            pool_size = int(conn_params.get("pool_size", 5))
            max_overflow = int(conn_params.get("max_overflow", 10))
        except ValueError, TypeError:
            return

        total = pool_size + max_overflow
        current = f"servidor={max_conn}, pool({pool_size})+overflow({max_overflow})={total}"
        if total >= max_conn:
            findings.append(
                AdvisoryFinding(
                    level="CRITICAL",
                    param="max_connections",
                    current=current,
                    **advice("postgresql_max_connections_critical"),
                )
            )
        elif total > int(max_conn * 0.8):
            findings.append(
                AdvisoryFinding(
                    level="WARNING",
                    param="max_connections",
                    current=current,
                    **advice("postgresql_max_connections_warning"),
                )
            )
        else:
            findings.append(
                AdvisoryFinding(
                    level="OK",
                    param="max_connections",
                    current=f"servidor={max_conn}, pool_total={total}",
                    recommendation="",
                )
            )

    def _show_memory(self, connection: Any, param: str) -> int | None:
        if param not in _VALID_SHOW_PARAMS:
            return None
        try:
            row = connection.execute(text(f"SHOW {param}")).fetchone()
            if row:
                return _parse_pg_memory(str(row[0]))
        except SQLAlchemyError:
            pass
        return None

    def _show_str(self, connection: Any, param: str) -> str | None:
        if param not in _VALID_SHOW_PARAMS:
            return None
        try:
            row = connection.execute(text(f"SHOW {param}")).fetchone()
            if row:
                return str(row[0]).strip()
        except SQLAlchemyError:
            pass
        return None


__all__: list[str] = ["PostgreSQLVariableValidator"]
