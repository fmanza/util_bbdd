"""Comprobaciones del readiness que leen :class:`ReadinessFacts` (8.0.0, U-14.4).

Los validadores por motor leen variables del servidor con SQL de lista blanca; los privilegios y los hechos de
catálogo (tablas temporales, nivel de compatibilidad, log, cuota) los da ``metadata`` a través de
:class:`ReadinessFacts`, que inyecta quien está por encima de ``connection`` (Regla #6). Sin ellos, cada comprobación
sale como INFO ``readiness_check_skipped``.
"""

from __future__ import annotations

import logging

from collections.abc import Callable

from ._advisory import AdvisoryFinding, ReadinessFacts, advice, fmt_bytes
from ._readiness_checks import FAMILIES, skipped

logger: logging.Logger = logging.getLogger(__name__)

#: SQL Server: uso del log a partir del cual se avisa.
LOG_USED_WARNING_PERCENT: float = 80.0
#: Oracle: uso de la cuota a partir del cual se avisa.
QUOTA_USED_WARNING_PERCENT: float = 90.0
#: SQL Server: nivel desde el que hay ``OPENJSON`` (2016).
MIN_COMPATIBILITY_LEVEL: int = 130


def _temp_tables(facts: ReadinessFacts) -> list[AdvisoryFinding]:
    allowed = facts.temp_tables_privilege()
    if allowed is True:
        return [AdvisoryFinding(level="OK", param="temp_tables_privilege", current="True", recommendation="")]
    if allowed is False:
        return [
            AdvisoryFinding(
                level="WARNING",
                param="temp_tables_privilege",
                current="False",
                **advice("temp_tables_privilege_missing"),
            )
        ]
    return [
        AdvisoryFinding(
            level="INFO", param="temp_tables_privilege", current="", **advice("temp_tables_privilege_unknown")
        )
    ]


def _sqlserver(facts: ReadinessFacts) -> list[AdvisoryFinding]:
    findings: list[AdvisoryFinding] = []
    level = facts.compatibility_level()
    if level is not None:
        if level < MIN_COMPATIBILITY_LEVEL:
            findings.append(
                AdvisoryFinding(
                    level="WARNING",
                    param="compatibility_level",
                    current=str(level),
                    **advice("sqlserver_compatibility_level_warning"),
                )
            )
        else:
            findings.append(
                AdvisoryFinding(level="OK", param="compatibility_level", current=str(level), recommendation="")
            )
    log = facts.log_space()
    if log is None:
        findings.append(
            AdvisoryFinding(level="INFO", param="log_space", current="", **advice("sqlserver_log_space_no_permission"))
        )
        return findings
    used = f"{log.used_percent:.0f}"
    if log.used_percent >= LOG_USED_WARNING_PERCENT:
        findings.append(
            AdvisoryFinding(
                level="WARNING",
                param="log_space",
                current=f"{used}%",
                **advice("sqlserver_log_space_warning", used=used),
            )
        )
    elif log.percent_growth:
        findings.append(
            AdvisoryFinding(level="INFO", param="log_space", current=f"{used}%", **advice("sqlserver_log_growth_info"))
        )
    else:
        findings.append(AdvisoryFinding(level="OK", param="log_space", current=f"{used}%", recommendation=""))
    return findings


def _oracle(facts: ReadinessFacts) -> list[AdvisoryFinding]:
    quota = facts.tablespace_quota()
    if quota is None:
        return []
    if quota.unlimited:
        return [AdvisoryFinding(level="OK", param="tablespace_quota", current="UNLIMITED", recommendation="")]
    if not quota.max_bytes:
        return [
            AdvisoryFinding(
                level="WARNING",
                param="tablespace_quota",
                current="0",
                **advice("oracle_tablespace_quota_warning", tablespace=quota.tablespace),
            )
        ]
    used_percent = 100.0 * quota.used_bytes / quota.max_bytes
    current = f"{fmt_bytes(quota.used_bytes)} / {fmt_bytes(quota.max_bytes)}"
    if used_percent >= QUOTA_USED_WARNING_PERCENT:
        return [
            AdvisoryFinding(
                level="WARNING",
                param="tablespace_quota",
                current=current,
                **advice(
                    "oracle_tablespace_quota_full_warning", tablespace=quota.tablespace, used=f"{used_percent:.0f}"
                ),
            )
        ]
    return [AdvisoryFinding(level="OK", param="tablespace_quota", current=current, recommendation="")]


_BY_FAMILY: dict[str, tuple[tuple[str, ...], Callable[[ReadinessFacts], list[AdvisoryFinding]]]] = {
    "postgresql": (("postgresql.temp_tables_privilege",), _temp_tables),
    "mysql": (("mysql.temp_tables_privilege",), _temp_tables),
    "sqlserver": (("sqlserver.compatibility_level", "sqlserver.log_space"), _sqlserver),
    "oracle": (("oracle.tablespace_quota",), _oracle),
}


def facts_findings(db_type: str, facts: ReadinessFacts | None) -> list[AdvisoryFinding]:
    """Hallazgos de los hechos de ``db_type``; sin ``facts``, un INFO ``readiness_check_skipped`` por comprobación.

    Un error al leer los hechos se registra y deja las comprobaciones como no verificadas (nunca lanza).
    """
    entry = _BY_FAMILY.get(FAMILIES.get(db_type, ""))
    if entry is None:
        return []
    check_ids, evaluate = entry
    if facts is None:
        return [skipped(check_id) for check_id in check_ids]
    try:
        return evaluate(facts)
    except Exception as exc:  # los hechos son opcionales: el resto del informe sigue
        logger.warning(
            f"Readiness: no se pudieron leer los hechos de '{db_type}' ({type(exc).__name__})", exc_info=True
        )
        return [skipped(check_id) for check_id in check_ids]


__all__: list[str] = ["facts_findings"]
