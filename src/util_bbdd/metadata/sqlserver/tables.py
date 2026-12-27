"""Introspección de schemas y tablas en SQL Server."""

from __future__ import annotations

from ._definitions import filter_or_null

# ---------------------------------------------------------------------------
# SQL para migrate/extractors — queries de extracción de esquema SQL Server
# Parámetros estilo %(name)s (DB-API 2.0 / pymssql).
# ---------------------------------------------------------------------------


# ─── migrate/extractors: una consulta por schema y tipo de objeto (D1, 0.21.0) ─────────────
# La primera columna es siempre el nombre de la tabla, vista o rutina; el resto, en el mismo orden que leen los
# extractores. 200 tablas: 823 consultas (20 s en el banco, ~24 ms cada una) → 8 (0,26 s).


def fetch_pk_details_for_schema_sql() -> str:
    """SQL de las PK de todas las tablas de un schema SQL Server, una fila por columna (uso: comparar).

    Lo mismo que ``MSDialect.get_pk_constraint`` tabla a tabla (columnas en el orden de la clave, nombre y si es
    clustered), en una consulta.

    Parámetro: ``:schema`` (estilo de ``sqlalchemy.text``).

    Returns:
        str: SQL query para (TABLE_NAME, PK_NAME, COLUMN_NAME, IS_CLUSTERED), ordenado por tabla y posición en la clave.
    """
    return (
        "SELECT t.name AS TABLE_NAME, kc.name AS PK_NAME, c.name AS COLUMN_NAME, "
        "CASE WHEN i.type = 1 THEN 1 ELSE 0 END AS IS_CLUSTERED "
        "FROM sys.key_constraints kc "
        "JOIN sys.tables t ON t.object_id = kc.parent_object_id "
        "JOIN sys.indexes i ON i.object_id = kc.parent_object_id AND i.index_id = kc.unique_index_id "
        "JOIN sys.index_columns ic ON ic.object_id = i.object_id AND ic.index_id = i.index_id "
        "JOIN sys.columns c ON c.object_id = ic.object_id AND c.column_id = ic.column_id "
        "WHERE kc.type = 'PK' AND t.schema_id = SCHEMA_ID(:schema) "
        "ORDER BY t.name, ic.key_ordinal"
    )


def fetch_index_details_for_schema_sql() -> str:
    """SQL de los índices no PK de todas las tablas de un schema SQL Server (uso: comparar).

    Mismos índices que ``MSDialect.get_indexes`` (sin la PK ni el heap); sus columnas, con
    :func:`fetch_index_columns_for_schema_sql`.

    Parámetro: ``:schema`` (estilo de ``sqlalchemy.text``).

    Returns:
        str: SQL query para (TABLE_NAME, INDEX_ID, INDEX_NAME, IS_UNIQUE, INDEX_TYPE, FILTER_DEFINITION), ordenado por
        tabla y nombre de índice.
    """
    return (
        "SELECT tab.name AS TABLE_NAME, ind.index_id AS INDEX_ID, ind.name AS INDEX_NAME, "
        f"ind.is_unique AS IS_UNIQUE, ind.type AS INDEX_TYPE, {filter_or_null('ind')} AS FILTER_DEFINITION "
        "FROM sys.indexes ind "
        "JOIN sys.tables tab ON tab.object_id = ind.object_id "
        "WHERE tab.schema_id = SCHEMA_ID(:schema) AND ind.is_primary_key = 0 AND ind.type != 0 "
        "ORDER BY tab.name, ind.name"
    )


def fetch_index_columns_for_schema_sql() -> str:
    """SQL de las columnas de los índices de todas las tablas de un schema SQL Server (uso: comparar).

    Parámetro: ``:schema`` (estilo de ``sqlalchemy.text``).

    Returns:
        str: SQL query para (TABLE_NAME, INDEX_ID, COLUMN_NAME, IS_INCLUDED_COLUMN), ordenado por tabla, índice y
        posición en la clave.
    """
    return (
        "SELECT tab.name AS TABLE_NAME, ic.index_id AS INDEX_ID, col.name AS COLUMN_NAME, "
        "ic.is_included_column AS IS_INCLUDED_COLUMN "
        "FROM sys.index_columns ic "
        "JOIN sys.tables tab ON tab.object_id = ic.object_id "
        "JOIN sys.columns col ON col.object_id = ic.object_id AND col.column_id = ic.column_id "
        "JOIN sys.indexes ind ON ind.object_id = ic.object_id AND ind.index_id = ic.index_id "
        # La columna de partición que añade el motor no es clave ni INCLUDE; las de un columnstore son INCLUDE (10.8.0).
        # La de un índice XML (3) o espacial (4) tampoco tiene posición
        "WHERE tab.schema_id = SCHEMA_ID(:schema) "
        "AND (ic.key_ordinal > 0 OR ic.is_included_column = 1 OR ind.type IN (3, 4)) "
        "ORDER BY tab.name, ic.index_id, ic.key_ordinal"
    )


def fetch_constraint_states_sql() -> str:
    """SQL con las FK y CHECK de una tabla, si están desactivadas y si están sin validar (9.5.0; validación, 9.6.0).

    Parámetro: ``:tbl``, como lo admite ``OBJECT_ID`` (con esquema).

    Returns:
        str: SQL para (nombre, desactivada 0/1, sin validar 0/1).
    """
    return (
        "SELECT name, CAST(is_disabled AS int), CAST(is_not_trusted AS int) "
        "FROM sys.foreign_keys WHERE parent_object_id = OBJECT_ID(:tbl) "
        "UNION ALL "
        "SELECT name, CAST(is_disabled AS int), CAST(is_not_trusted AS int) "
        "FROM sys.check_constraints WHERE parent_object_id = OBJECT_ID(:tbl) "
        "ORDER BY 1"
    )


def fetch_schema_fk_edges_sql() -> str:
    """SQL con las tablas que referencian por FK a las de un schema, desde cualquier schema (9.6.0).

    Parámetro: ``:schema`` (``None`` = ``SCHEMA_NAME()``), el de las tablas referenciadas.

    Returns:
        str: SQL para (child_schema, child_table, parent_table).
    """
    return (
        "SELECT DISTINCT OBJECT_SCHEMA_NAME(fk.parent_object_id), OBJECT_NAME(fk.parent_object_id), pt.name "
        "FROM sys.foreign_keys fk JOIN sys.tables pt ON pt.object_id = fk.referenced_object_id "
        "WHERE fk.is_disabled = 0 AND pt.schema_id = SCHEMA_ID(COALESCE(:schema, SCHEMA_NAME()))"
    )


def fetch_fk_delete_rules_sql() -> str:
    """SQL con lo que hace cada FK hacia las tablas de un schema cuando se borra la fila referenciada (10.1.0).

    Parámetro: ``:schema`` (``None`` = ``SCHEMA_NAME()``), el de las tablas referenciadas.

    Returns:
        str: SQL para (child_schema, child_table, parent_table, regla, activa 0/1, mismo schema 0/1).
    """
    return (
        "SELECT DISTINCT OBJECT_SCHEMA_NAME(fk.parent_object_id), OBJECT_NAME(fk.parent_object_id), pt.name, "
        "REPLACE(fk.delete_referential_action_desc, '_', ' '), 1 - CAST(fk.is_disabled AS int), "
        "CASE WHEN fk.schema_id = pt.schema_id THEN 1 ELSE 0 END "
        "FROM sys.foreign_keys fk JOIN sys.tables pt ON pt.object_id = fk.referenced_object_id "
        "WHERE pt.schema_id = SCHEMA_ID(COALESCE(:schema, SCHEMA_NAME()))"
    )


def fetch_table_comments_for_schema_sql() -> str:
    """SQL de los comentarios (``MS_Description``) de las tablas de un schema SQL Server (uso: comparar).

    Parámetro: ``:schema`` (estilo de ``sqlalchemy.text``).

    Returns:
        str: SQL query para (TABLE_NAME, TABLE_COMMENT); solo las tablas con comentario.
    """
    return (
        "SELECT t.name AS TABLE_NAME, CAST(ep.value AS NVARCHAR(MAX)) AS TABLE_COMMENT "
        "FROM sys.tables t "
        "JOIN sys.extended_properties ep "
        "  ON ep.class = 1 AND ep.major_id = t.object_id AND ep.minor_id = 0 AND ep.name = 'MS_Description' "
        "WHERE t.schema_id = SCHEMA_ID(:schema)"
    )
