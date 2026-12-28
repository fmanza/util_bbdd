"""Helpers puros para metadata y DDL de tablas Oracle."""

from __future__ import annotations


#: Tipos Oracle sin mapeo genérico fiable (deprecados por Oracle desde 9i en favor de
#: CLOB/BLOB). MEO-05 (AUDIT_CODE 2026-09-22): antes se descartaban en silencio (la
#: columna desaparecía del resultado sin ningún indicio); ahora se conservan con un
#: marcador explícito en el comentario en vez de desaparecer sin avisar.
def fetch_identity_generation_sql(*, with_owner: bool) -> str:
    """SQL con el tipo de generación de una columna identity (``ALWAYS`` / ``BY DEFAULT``) y su ``DEFAULT_ON_NULL``.

    Lo usa ``PKSequenceSyncer`` para repetir el mismo tipo al modificar la identity (``ALTER TABLE … MODIFY … GENERATED
    … AS IDENTITY (START WITH n)``); la secuencia de una identity no admite ``ALTER SEQUENCE`` (ORA-32793).

    Args:
        with_owner: ``True`` consulta ``ALL_TAB_IDENTITY_COLS`` filtrando por ``:owner``; ``False``, las vistas
            ``USER_*``.

    Parámetros: ``:tbl``, ``:col`` y, con ``with_owner``, ``:owner``, con los nombres como en el catálogo.

    Returns:
        str: SQL para (generation_type, default_on_null).
    """
    if with_owner:
        return (
            "SELECT i.generation_type, c.default_on_null FROM all_tab_identity_cols i "
            "JOIN all_tab_columns c ON c.owner = i.owner AND c.table_name = i.table_name "
            "AND c.column_name = i.column_name "
            "WHERE i.owner = :owner AND i.table_name = :tbl AND i.column_name = :col"
        )
    return (
        "SELECT i.generation_type, c.default_on_null FROM user_tab_identity_cols i "
        "JOIN user_tab_columns c ON c.table_name = i.table_name AND c.column_name = i.column_name "
        "WHERE i.table_name = :tbl AND i.column_name = :col"
    )


# ─── migrate/extractors: una consulta por schema y tipo de objeto (D1, 0.21.0) ─────────────
# Mismo SQL que las consultas por tabla de arriba (que siguen usando los adaptadores de metadatos), sin el filtro de
# tabla y con ``table_name`` como primera columna; filas ordenadas por tabla y después por el orden propio del objeto.
# 200 tablas: 823 consultas (7,3 s en el banco) → 8 (0,18 s). Sesión 2026-09-30-migrate-d1-extract-batching.


def fetch_identity_sequence_bound_sql(*, with_owner: bool) -> str:
    """SQL con el ``LAST_NUMBER`` de la secuencia de una columna identity (9.5.0).

    Args:
        with_owner: Como en :func:`fetch_identity_generation_sql`; mismos parámetros.

    Returns:
        str: SQL para (last_number).
    """
    if with_owner:
        return (
            "SELECT s.last_number FROM all_tab_identity_cols i JOIN all_sequences s "
            "ON s.sequence_owner = i.owner AND s.sequence_name = i.sequence_name "
            "WHERE i.owner = :owner AND i.table_name = :tbl AND i.column_name = :col"
        )
    return (
        "SELECT s.last_number FROM user_tab_identity_cols i JOIN user_sequences s "
        "ON s.sequence_name = i.sequence_name WHERE i.table_name = :tbl AND i.column_name = :col"
    )


def fetch_disabled_constraints_sql() -> str:
    """SQL con las constraints desactivadas de una tabla (9.5.0).

    Parámetros: ``:owner`` (``None`` = el esquema actual) y ``:tbl``, como los guarda Oracle.

    Returns:
        str: SQL para (nombre).
    """
    return (
        "SELECT constraint_name FROM all_constraints WHERE status = 'DISABLED' AND table_name = :tbl "
        "AND owner = COALESCE(:owner, SYS_CONTEXT('USERENV', 'CURRENT_SCHEMA')) ORDER BY constraint_name"
    )


def fetch_unvalidated_constraints_sql() -> str:
    """SQL con las constraints activas pero sin validar (``ENABLE NOVALIDATE``) de una tabla (9.6.0).

    Parámetros: ``:owner`` (``None`` = el esquema actual) y ``:tbl``, como los guarda Oracle.

    Returns:
        str: SQL para (nombre).
    """
    return (
        "SELECT constraint_name FROM all_constraints WHERE status = 'ENABLED' AND validated = 'NOT VALIDATED' "
        "AND table_name = :tbl AND owner = COALESCE(:owner, SYS_CONTEXT('USERENV', 'CURRENT_SCHEMA')) "
        "ORDER BY constraint_name"
    )


def fetch_schema_fk_edges_sql() -> str:
    """SQL con las tablas que referencian por FK activa a las de un schema, desde cualquier schema visible (9.6.0).

    Parámetro: ``:schema`` (``None`` = el esquema actual), el de las tablas referenciadas.

    Returns:
        str: SQL para (owner de la hija, tabla hija, tabla referenciada).
    """
    return (
        "SELECT DISTINCT c.owner, c.table_name, p.table_name FROM all_constraints c "
        "JOIN all_constraints p ON p.owner = c.r_owner AND p.constraint_name = c.r_constraint_name "
        "WHERE c.constraint_type = 'R' AND c.status = 'ENABLED' "
        "AND p.owner = COALESCE(UPPER(:schema), SYS_CONTEXT('USERENV', 'CURRENT_SCHEMA'))"
    )


def fetch_fk_delete_rules_sql() -> str:
    """SQL con lo que hace cada FK hacia las tablas de un schema cuando se borra la fila referenciada (10.1.0).

    Parámetro: ``:schema`` (``None`` = el esquema actual), el de las tablas referenciadas.

    Returns:
        str: SQL para (owner de la hija, tabla hija, tabla referenciada, regla, activa 0/1, mismo owner 0/1).
    """
    return (
        "SELECT DISTINCT c.owner, c.table_name, p.table_name, c.delete_rule, "
        "CASE c.status WHEN 'ENABLED' THEN 1 ELSE 0 END, CASE c.owner WHEN p.owner THEN 1 ELSE 0 END "
        "FROM all_constraints c "
        "JOIN all_constraints p ON p.owner = c.r_owner AND p.constraint_name = c.r_constraint_name "
        "WHERE c.constraint_type = 'R' "
        "AND p.owner = COALESCE(UPPER(:schema), SYS_CONTEXT('USERENV', 'CURRENT_SCHEMA'))"
    )


def fetch_unique_name_sql(*, container: bool) -> str:
    """SQL con ``(DB_UNIQUE_NAME, contenedor)`` de la conexión; el contenedor, ``NULL`` si no se pide (< 12c)."""
    name = "SYS_CONTEXT('USERENV', 'CON_NAME')" if container else "NULL"
    return f"SELECT SYS_CONTEXT('USERENV', 'DB_UNIQUE_NAME'), {name} FROM DUAL"


__all__: list[str] = [
    "fetch_unique_name_sql",
    "fetch_disabled_constraints_sql",
    "fetch_identity_generation_sql",
    "fetch_identity_sequence_bound_sql",
]


def fetch_default_tablespace_quota_sql() -> str:
    """SQL de la cuota del usuario en su tablespace por defecto (8.0.0, readiness); sin privilegios especiales.

    Returns:
        str: SQL con una fila ``(tablespace, unlimited_privilege, max_bytes, bytes)``; ``max_bytes``/``bytes`` son
        ``NULL`` si no hay cuota en ese tablespace y ``max_bytes = -1`` si es ilimitada.
    """
    return (
        "SELECT u.default_tablespace, "
        "(SELECT COUNT(*) FROM session_privs WHERE privilege = 'UNLIMITED TABLESPACE'), q.max_bytes, q.bytes "
        "FROM user_users u LEFT JOIN user_ts_quotas q ON q.tablespace_name = u.default_tablespace"
    )
