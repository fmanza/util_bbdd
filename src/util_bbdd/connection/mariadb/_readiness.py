"""Checks de condiciones de ejecución de MySQL/MariaDB para ``EngineReadinessAdvisor`` (interno).

T-06 (refactor 2026-10-16, sin cambios funcionales): esta lógica vivía dentro de ``EngineReadinessAdvisor``
(``_check_mysql*``); ahora es un validador con la misma interfaz que los del resto de motores (``check_static`` /
``check_dynamic``, Protocol ``ReadinessValidator``). Los dinámicos leen las variables con ``MySQLVariableValidator``.
No se exporta: el punto de entrada es ``EngineReadinessAdvisor``.
"""

from __future__ import annotations

import logging

from typing import Any, ClassVar

from sqlalchemy.exc import SQLAlchemyError

from .._advisory import AdvisoryFinding, advice
from ..config import _to_bool, _to_int
from ._config import MySQLOptimalConfig
from ._variables import MySQLVariableValidator

logger: logging.Logger = logging.getLogger(__name__)

#: Mínimos (segundos) de los límites de la sesión; por debajo, INFO (son los valores por defecto de MySQL).
_SESSION_MINIMUMS: tuple[tuple[str, int], ...] = (
    ("net_read_timeout", 30),
    ("net_write_timeout", 60),
    ("wait_timeout", 600),
    ("innodb_lock_wait_timeout", 50),
)
_MIB: int = 1_048_576


class MySQLReadinessValidator:
    """Checks estáticos (``conn_params``) y dinámicos (``SHOW VARIABLES``) de MySQL y MariaDB.

    Un ``autocommit`` o ``pool_timeout`` inválido da su CRITICAL y el resto de checks, también los dinámicos, sigue
    (T-07, 2026-10-16; antes cortaba los checks).
    """

    #: Checks estáticos con mínimo: (parámetro, mínimo, unidad, clave de la recomendación si queda por debajo).
    MINIMUMS: ClassVar[tuple[tuple[str, int, str, str], ...]] = (
        ("pool_size", 5, "", "mysql_pool_size_min"),
        # T-03: el texto decía «≥60 s» con mínimo 30 (45 s salía OK); se ajusta el texto, no el umbral del WARNING.
        ("write_timeout", 30, "s", "mysql_write_timeout_min"),
        ("read_timeout", 30, "s", "mysql_read_timeout_min"),
    )

    def check_static(self, conn_params: dict[str, Any]) -> list[AdvisoryFinding]:
        """Checks de pool/config: solo los parámetros presentes.

        ``report_once()`` no conoce autocommit ni los timeouts del driver (no están en ``engine.url``) y un valor por
        defecto no debe presentarse como leído.
        """
        findings: list[AdvisoryFinding] = []

        if "autocommit" in conn_params:
            ac_findings = self._check_autocommit(conn_params["autocommit"])
            if ac_findings is None:
                findings.append(
                    AdvisoryFinding(
                        level="CRITICAL",
                        param="autocommit",
                        current=str(conn_params["autocommit"]),
                        **advice("mysql_autocommit_critical"),
                    )
                )
            else:
                findings.extend(ac_findings)

        for param, minimum, unit, code in self.MINIMUMS:
            if param in conn_params:
                try:
                    value = _to_int(conn_params[param], param, "mysql")
                    findings.append(self._minimum_finding(param, value, minimum, unit, code))
                except ValueError:
                    findings.append(
                        AdvisoryFinding(
                            level="CRITICAL",
                            param=param,
                            current=str(conn_params[param]),
                            **advice("mysql_param_not_integer", param=param),
                        )
                    )

        pt_findings = self._check_pool_timeout(conn_params.get("pool_timeout", 30))
        if pt_findings is None:
            findings.append(
                AdvisoryFinding(
                    level="CRITICAL",
                    param="pool_timeout",
                    current=str(conn_params.get("pool_timeout")),
                    **advice("mysql_pool_timeout_critical"),
                )
            )
        else:
            findings.extend(pt_findings)
        return findings

    def check_dynamic(self, connection: Any, conn_params: dict[str, Any]) -> list[AdvisoryFinding]:
        """Variables del servidor con ``MySQLVariableValidator``; un fallo deja los hallazgos ya obtenidos."""
        findings: list[AdvisoryFinding] = []
        try:
            validator = MySQLVariableValidator(connection)
            current = validator.read_variables()
            if not current:
                return findings

            recommended = MySQLOptimalConfig.production()
            thresholds = {"innodb_buffer_pool_size": recommended.innodb_buffer_pool_size}
            findings.extend(self._check_thresholds(validator, current, thresholds))
            packet = self._check_max_allowed_packet(validator, current.get("max_allowed_packet"))
            if packet is not None:
                findings.append(packet)

            checks = (
                self._check_flush_log_at_trx_commit(current.get("innodb_flush_log_at_trx_commit")),
                self._check_redo_log(validator, current),
                self._check_write_io_threads(current.get("innodb_write_io_threads")),
            )
            findings.extend(check for check in checks if check is not None)
            findings.extend(self._write_findings(validator.read_text_variables(), conn_params))
        except SQLAlchemyError as exc:
            # T-08: solo errores del servidor o del driver; un error de programación sube a EngineReadinessAdvisor,
            # que lo registra en WARNING con traza (antes, DEBUG).
            logger.debug(f"MySQLReadinessValidator.check_dynamic: {type(exc).__name__}: {exc}")
        return findings

    @staticmethod
    def _check_max_allowed_packet(validator: MySQLVariableValidator, value: int | None) -> AdvisoryFinding | None:
        """8.0.0: < 16 MiB WARNING (fallan los INSERT multi-fila); < 64 MiB INFO para carga masiva."""
        if value is None:
            return None
        current = validator.format_bytes(value)
        if value < 16 * _MIB:
            return AdvisoryFinding(
                level="WARNING",
                param="max_allowed_packet",
                current=current,
                **advice("mysql_max_allowed_packet_warning"),
            )
        if value < 64 * _MIB:
            return AdvisoryFinding(
                level="INFO", param="max_allowed_packet", current=current, **advice("mysql_max_allowed_packet_info")
            )
        return AdvisoryFinding(level="OK", param="max_allowed_packet", current=current, recommendation="")

    @staticmethod
    def _write_findings(values: dict[str, str], conn_params: dict[str, Any] | None = None) -> list[AdvisoryFinding]:
        """Escritura y carga (8.0.0): solo lectura, sql_mode, juego de caracteres, límites de la sesión y binlog.

        Con ``lock_timeout`` en ``conn_params`` (8.1.0), ``innodb_lock_wait_timeout`` es el de la conexión: el aviso lo
        dice y no recomienda subirlo en el servidor.
        """
        lock_timeout: Any = (conn_params or {}).get("lock_timeout")
        findings: list[AdvisoryFinding] = []
        on = {name for name in ("read_only", "super_read_only") if values.get(name, "").upper() in ("ON", "1")}
        if "read_only" in values:
            current = ", ".join(sorted(on)) if on else "OFF"
            findings.append(
                AdvisoryFinding(
                    level="CRITICAL" if on else "OK",
                    param="read_only",
                    current=current,
                    **advice("mysql_read_only_critical" if on else ""),
                )
            )
        if "sql_mode" in values:
            modes = {mode.strip().upper() for mode in values["sql_mode"].split(",")}
            strict = bool(modes & {"STRICT_TRANS_TABLES", "STRICT_ALL_TABLES"})
            findings.append(
                AdvisoryFinding(
                    level="OK" if strict else "WARNING",
                    param="sql_mode",
                    current=values["sql_mode"],
                    **advice("" if strict else "mysql_sql_mode_warning"),
                )
            )
        if "character_set_server" in values:
            utf8mb4 = values["character_set_server"].lower() == "utf8mb4"
            findings.append(
                AdvisoryFinding(
                    level="OK" if utf8mb4 else "INFO",
                    param="character_set_server",
                    current=values["character_set_server"],
                    **advice("" if utf8mb4 else "mysql_character_set_server_info"),
                )
            )
        for name, minimum in _SESSION_MINIMUMS:
            raw = values.get(name)
            if raw is None or not raw.strip().isdigit():
                continue
            low = int(raw) < minimum
            code = "mysql_session_timeout_info"
            if name == "innodb_lock_wait_timeout" and lock_timeout not in (None, 0, "0", ""):
                code = "mysql_session_lock_timeout_info"
            findings.append(
                AdvisoryFinding(
                    level="INFO" if low else "OK",
                    param=name,
                    current=f"{raw}s",
                    **(advice(code, param=name, minimum=minimum) if low else advice("")),
                )
            )
        if "log_bin" in values:
            binlog = values["log_bin"].upper() in ("ON", "1")
            findings.append(
                AdvisoryFinding(
                    level="INFO" if binlog else "OK",
                    param="log_bin",
                    current=values["log_bin"],
                    **advice("mysql_log_bin_info" if binlog else ""),
                )
            )
        return findings

    @staticmethod
    def _check_autocommit(value: Any) -> list[AdvisoryFinding] | None:
        """Valida y reporta autocommit. Retorna None si hay error crítico (para interrumpir checks)."""
        try:
            autocommit: bool = _to_bool(value, "autocommit", "mysql")
        except ValueError:
            return None
        findings: list[AdvisoryFinding] = [
            AdvisoryFinding(
                level="WARNING" if autocommit else "OK",
                param="autocommit",
                current=str(autocommit),
                **advice("mysql_autocommit_warning" if autocommit else ""),
            )
        ]
        return findings

    @staticmethod
    def _check_pool_timeout(value: Any) -> list[AdvisoryFinding] | None:
        """Valida y reporta pool_timeout. Retorna None si hay error crítico (para interrumpir checks)."""
        try:
            pool_timeout: int = _to_int(value, "pool_timeout", "mysql")
        except ValueError:
            return None  # Señal de error crítico al llamador
        findings: list[AdvisoryFinding] = []
        if pool_timeout < 10:
            findings.append(
                AdvisoryFinding(
                    level="WARNING",
                    param="pool_timeout",
                    current=f"{pool_timeout}s",
                    **advice("mysql_pool_timeout_warning"),
                )
            )
        return findings

    @staticmethod
    def _minimum_finding(param: str, value: int, minimum: int, unit: str, code: str) -> AdvisoryFinding:
        """WARNING con la recomendación ``code`` si ``value`` queda por debajo de ``minimum``; OK en otro caso."""
        if value < minimum:
            return AdvisoryFinding(level="WARNING", param=param, current=f"{value}{unit}", **advice(code))
        return AdvisoryFinding(level="OK", param=param, current=f"{value}{unit}", recommendation="")

    @staticmethod
    def _check_thresholds(
        validator: MySQLVariableValidator, current: dict[str, int], thresholds: dict[str, int]
    ) -> list[AdvisoryFinding]:
        """Evalúa variables con umbral mínimo y devuelve hallazgos ordenados."""
        findings: list[AdvisoryFinding] = []
        for var, min_val in thresholds.items():
            actual = current.get(var)
            if actual is None:
                continue
            actual_fmt = validator.format_bytes(actual)
            rec_fmt = validator.format_bytes(min_val)
            if actual < min_val:
                findings.append(
                    AdvisoryFinding(
                        level="WARNING",
                        param=var,
                        current=actual_fmt,
                        **advice("mysql_threshold_warning", rec_fmt=rec_fmt, var=var, min_val=min_val),
                    )
                )
            else:
                findings.append(AdvisoryFinding(level="OK", param=var, current=actual_fmt, recommendation=""))
        return findings

    @staticmethod
    def _check_flush_log_at_trx_commit(value: int | None) -> AdvisoryFinding | None:
        """Evalúa innodb_flush_log_at_trx_commit: durabilidad primero (decisión A-05, 2026-10-16).

        Es una variable global: el advisor no recomienda rebajar la durabilidad de todo el servidor. 1 (por defecto, el
        único valor ACID) es OK; 2 se informa (pierde hasta ~1 s de commits si cae el SO) y 0 se avisa (también si cae
        mysqld). Hasta v2.1.0, 1 era WARNING («cambiar a 2»), 2 OK y 0 CRITICAL.
        """
        if value is None:
            return None
        if value == 1:
            return AdvisoryFinding(level="OK", param="innodb_flush_log_at_trx_commit", current="1", recommendation="")
        if value == 2:
            return AdvisoryFinding(
                level="INFO",
                param="innodb_flush_log_at_trx_commit",
                current="2",
                **advice("mysql_innodb_flush_log_at_trx_commit_info"),
            )
        return AdvisoryFinding(
            level="WARNING",
            param="innodb_flush_log_at_trx_commit",
            current=str(value),
            **advice("mysql_innodb_flush_log_at_trx_commit_warning"),
        )

    @classmethod
    def _check_redo_log(cls, validator: MySQLVariableValidator, current: dict[str, int]) -> AdvisoryFinding | None:
        """Tamaño del redo log con la variable que manda en el servidor (2.2.1, R-2).

        MySQL 8.0.30+ tiene ``innodb_redo_log_capacity`` e ignora ``innodb_log_file_size`` (obsoleta): antes se informaba
        esta última (48 MB en un MySQL 8.4 con 100 MB de capacidad real). MariaDB y MySQL < 8.0.30 no la tienen y siguen
        con ``innodb_log_file_size``.
        """
        capacity = current.get("innodb_redo_log_capacity")
        if capacity is None:
            return cls._check_log_file_size(validator, current.get("innodb_log_file_size"))
        capacity_fmt = validator.format_bytes(capacity)
        if capacity < 512 * 1_048_576:
            return AdvisoryFinding(
                level="INFO",
                param="innodb_redo_log_capacity",
                current=capacity_fmt,
                **advice("mysql_innodb_redo_log_capacity_info", capacity_fmt=capacity_fmt),
            )
        return AdvisoryFinding(level="OK", param="innodb_redo_log_capacity", current=capacity_fmt, recommendation="")

    @staticmethod
    def _check_log_file_size(validator: MySQLVariableValidator, value: int | None) -> AdvisoryFinding | None:
        """Evalúa innodb_log_file_size (MariaDB y MySQL < 8.0.30; en 8.0.30+ ver :meth:`_check_redo_log`)."""
        if value is None:
            return None
        log_file_fmt = validator.format_bytes(value)
        warn_threshold = 512 * 1_048_576
        if value < warn_threshold:
            return AdvisoryFinding(
                level="INFO",
                param="innodb_log_file_size",
                current=log_file_fmt,
                **advice("mysql_innodb_log_file_size_info", log_file_fmt=log_file_fmt),
            )
        return AdvisoryFinding(level="OK", param="innodb_log_file_size", current=log_file_fmt, recommendation="")

    @staticmethod
    def _check_write_io_threads(value: int | None) -> AdvisoryFinding | None:
        """Evalúa innodb_write_io_threads."""
        if value is None:
            return None
        if value < 4:
            return AdvisoryFinding(
                level="INFO",
                param="innodb_write_io_threads",
                current=str(value),
                **advice("mysql_innodb_write_io_threads_info"),
            )
        return AdvisoryFinding(level="OK", param="innodb_write_io_threads", current=str(value), recommendation="")


__all__: list[str] = ["MySQLReadinessValidator"]
