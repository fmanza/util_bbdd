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
    }
)


def _parse_pg_memory(value: str) -> int:
    """Convierte valor de memoria PostgreSQL ('4MB', '1GB', '8192kB') a bytes."""
    v = value.strip()
    if v.endswith("GB"):
        return int(float(v[:-2]) * 1_073_741_824)
    if v.endswith("MB"):
        return int(float(v[:-2]) * 1_048_576)
    if v.endswith("kB"):
        return int(float(v[:-2]) * 1024)
    try:
        return int(v)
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
        sslmode: str | None = conn_params.get("sslmode")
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
                    param="sslmode",
                    current=str(sslmode),
                    **advice("postgresql_sslmode_info"),
                )
            )
        else:
            findings.append(AdvisoryFinding(level="OK", param="sslmode", current=sslmode, recommendation=""))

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
            except (ValueError, TypeError):
                pass

        return findings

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
        except (ValueError, TypeError):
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
