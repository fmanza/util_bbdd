"""Lo que el origen declara y el destino no puede llevar igual: adaptarlo o avisar (9.7.0; M-3 a M-7 y M-10).

:func:`adapt_to_target` se aplica a las tablas ya transformadas, con las del origen al lado. Traduce lo que tiene
equivalente (condición de un índice parcial, orden, ``INCLUDE``, inicio de un autoincremental) y añade a la tabla **un
aviso por código** con todos los elementos afectados, para no llenar el plan. Todos son ``WARNING``: no impiden
``MigrationPlan.execute`` (decisión M-D3).
"""

from __future__ import annotations

import re

from collections.abc import Iterable
from typing import Protocol

from ._compat.identifier_rules import (
    MAX_ORACLE_IDENTIFIER_LENGTH,
    MAX_POSTGRESQL_IDENTIFIER_LENGTH,
    check_identifier,
)
from ._compat.source_types import source_base_type
from ._compat.type_choices import family
from ._predicates import is_numeric, translate_expression
from .ir.models import (
    CanonicalCheck,
    CanonicalColumn,
    CanonicalFK,
    CanonicalIndex,
    CanonicalTable,
    MigrationWarning,
    WarningCategory,
    WarningCode,
    WarningSeverity,
)

#: Destinos con índices parciales (``WHERE``) y columnas ``INCLUDE``.
_PARTIAL_INDEX_ENGINES = frozenset({"postgresql", "sqlserver"})
#: Métodos de índice que el ``CREATE INDEX`` normal del destino conserva.
_PLAIN_METHODS = frozenset({"BTREE", "CLUSTERED", "NONCLUSTERED", "NORMAL", "FUNCTION-BASED NORMAL", "IOT - TOP"})
#: El menor límite de los destinos (PostgreSQL, 63 bytes): un nombre más largo lo pone el motor. Hacia Oracle se acorta
#: a 30 bytes, como los demás nombres.
_CONSTRAINT_NAME_LENGTH = MAX_POSTGRESQL_IDENTIFIER_LENGTH
#: Elementos que se citan en el mensaje; el resto se cuenta (la lista entera va en ``proposals``).
_SHOWN = 10
#: Tipos del destino que no admiten clave ni índice normal.
_UNINDEXABLE: dict[str, re.Pattern[str]] = {
    "mariadb": re.compile(r"(TINY|MEDIUM|LONG)?(TEXT|BLOB)\b|JSON\b", re.IGNORECASE),
    "sqlserver": re.compile(r".*\(\s*MAX\s*\)|(N?TEXT|IMAGE|XML|JSON|GEOMETRY|GEOGRAPHY)\b", re.IGNORECASE),
    "oracle": re.compile(r"(N?CLOB|BLOB|BFILE|LONG|XMLTYPE|JSON|SDO_GEOMETRY)\b", re.IGNORECASE),
}


class DefaultFormatter(Protocol):
    """Lo que se necesita del emitter: decir si reconoce un DEFAULT."""

    def known_default(self, value: str, target_type: str) -> str | None: ...


def _table_warning(
    table: CanonicalTable,
    raw: CanonicalTable,
    category: WarningCategory,
    items: Iterable[str],
    target_type: str,
    message: str,
    *,
    code: WarningCode,
    severity: WarningSeverity = "WARNING",
) -> None:
    """Un aviso de la tabla con ``items``; nada si no hay ninguno."""
    names = tuple(items)
    if not names:
        return
    shown = ", ".join(names[:_SHOWN]) + (f" y {len(names) - _SHOWN} más" if len(names) > _SHOWN else "")
    table.warnings.append(
        MigrationWarning(
            table=raw.name,
            column=None,
            category=category,
            target_type=target_type,
            message=f"{message}: {shown}",
            severity=severity,
            proposals=names,
            code=code,
        )
    )


# ── autoincrementales ────────────────────────────────────────────────────────


def _keep_one_auto_increment(raw: CanonicalTable, table: CanonicalTable) -> None:
    """Deja un autoincremental, el de la clave primaria si lo hay: el motor rechaza la tabla con dos (11.2.0)."""
    columns = [column for column in table.columns if column.auto_increment and not column.omit]
    if len(columns) < 2:
        return
    kept = next((column for column in columns if column.name in table.primary_key), columns[0])
    lost = [column for column in columns if column is not kept]
    for column in lost:
        column.auto_increment, column.default = False, None
    _table_warning(
        table,
        raw,
        "AUTO_INCREMENT",
        (column.original_name for column in lost),
        "(columna normal)",
        "Columnas autoincrementales que pasan a columnas normales, porque el destino solo admite una por tabla; los "
        "INSERT tendrán que darles valor",
        code="AUTO_INCREMENT_LOST",
    )


# ── CHECK y columnas calculadas ──────────────────────────────────────────────

#: Nombres que pone el motor (Oracle): el destino pone el suyo.
_SYSTEM_NAME = re.compile(r"SYS_C\d+")


def _translate_expressions(
    raw: CanonicalTable, table: CanonicalTable, source_engine: str, target_engine: str, taken: set[str]
) -> None:
    """Traduce los ``CHECK`` y las fórmulas sencillas; ``taken`` son los nombres de restricción ya usados en el plan."""
    columns = {old.name: new for old, new in zip(raw.columns, table.columns, strict=True)}
    for check in table.checks:
        check.target_expression = translate_expression(check.expression, source_engine, target_engine, columns, "check")
        name, too_long = check_identifier(check.name, _CONSTRAINT_NAME_LENGTH)
        shortened = None
        if family(target_engine) == "oracle":
            too_long, (name, shortened) = None, check_identifier(check.name, MAX_ORACLE_IDENTIFIER_LENGTH)
        if too_long is None and not _SYSTEM_NAME.fullmatch(name) and name.casefold() not in taken:
            check.target_name = name
            taken.add(name.casefold())
            if shortened is not None and check.target_expression is not None:
                table.warnings.append(
                    MigrationWarning(
                        table=raw.name, column=None, category="IDENTIFIER", target_type=name, message=shortened
                    )
                )
    # Una columna calculada no puede usar otra calculada ni un autoincremental, ni ser clave en todos los destinos
    keys = set(table.primary_key) | {name for fk in table.foreign_keys for name in fk.columns}
    plain = {name: c for name, c in columns.items() if not c.generated and not c.auto_increment}
    for column in table.columns:
        if column.generated and not column.omit and column.name not in keys and is_numeric(column.target_type):
            column.target_generated = translate_expression(
                column.generated, source_engine, target_engine, plain, "generated"
            )


# ── columnas ─────────────────────────────────────────────────────────────────


def _unchecked(constraint: CanonicalCheck | CanonicalFK) -> bool:
    """El origen puede tener filas que no cumplen la restricción."""
    return constraint.disabled or not constraint.validated


def _column_losses(raw: CanonicalTable, table: CanonicalTable, source: str, target: str) -> None:
    active = [column for column in table.columns if not column.omit]
    same_family = source == target
    _table_warning(
        table,
        raw,
        "TABLE",
        (f"{c.name} ({c.expression})" for c in table.checks if c.target_expression is None),
        "(no migrado)",
        "Restricciones CHECK sin traducción; el destino admitirá valores que el origen rechaza",
        code="CHECK_SKIPPED",
    )
    _table_warning(
        table,
        raw,
        "TABLE",
        [
            *(["PRIMARY KEY"] if raw.primary_key_disabled or not raw.primary_key_validated else []),
            *(f"UNIQUE {i.original_name}" for i in raw.indexes if not i.validated),
            *(f"CHECK {c.name}" for c in table.checks if _unchecked(c) and c.target_expression is not None),
            *(f"FK {fk.original_name}" for fk in table.foreign_keys if _unchecked(fk)),
        ],
        "(activa)",
        "Restricciones desactivadas o sin validar en el origen que se crean activas en el destino; la carga falla con los datos que no "
        "las cumplen",
        code="CONSTRAINT_DISABLED_IN_SOURCE",
    )
    _table_warning(
        table,
        raw,
        "TABLE",
        (f"{c.original_name} = {c.generated}" for c in active if c.generated and c.target_generated is None),
        "(columna normal)",
        "Columnas calculadas que pasan a columnas normales: el destino no recalcula su valor",
        code="GENERATED_COLUMN_FLATTENED",
    )
    _table_warning(
        table,
        raw,
        "TABLE",
        (f"{c.original_name} ({c.collation})" for c in active if c.collation),
        "(intercalación del destino)",
        "Columnas con intercalación propia, que toman la del destino: pueden cambiar el orden, las comparaciones y los "
        "valores únicos",
        code="COLLATION_LOST",
    )
    if not same_family:
        _table_warning(
            table,
            raw,
            "DEFAULT",
            (f"{c.original_name} (ON UPDATE {c.on_update})" for c in active if c.on_update),
            "(no migrado)",
            "Columnas que el origen actualiza sola al modificar la fila; en el destino hace falta un trigger",
            code="ON_UPDATE_LOST",
        )
        _table_warning(
            table,
            raw,
            "TYPE",
            (c.original_name for c in active if source == "mariadb" and _is_time(c)),
            "TIME",
            "TIME de MySQL/MariaDB va de -838:59:59 a 838:59:59 y el destino solo guarda una hora del día (0 a 24 h); "
            "la carga falla con los valores que no caben",
            code="TIME_RANGE_REDUCED",
        )
        _table_warning(
            table,
            raw,
            "TYPE",
            (c.original_name for c in active if source == "mariadb" and _is_time_in_short_text(c)),
            "VARCHAR2",
            "TIME de MySQL/MariaDB con fracciones de segundo en un texto de Oracle donde no caben las horas negativas o de "
            "100 en adelante (-10:00:00.000000). La carga falla con ellas; INTERVAL DAY TO SECOND las guarda",
            code="TIME_RANGE_REDUCED",
        )
        _table_warning(
            table,
            raw,
            "TYPE",
            _reduced_precision(raw, table, source, target),
            "(menos precisión)",
            "Columnas que guardan menos cifras en el destino: los valores que no caben se redondean o se recortan",
            code="PRECISION_REDUCED",
        )
    if target == "mariadb":
        _table_warning(
            table,
            raw,
            "AUTO_INCREMENT",
            (
                f"{c.original_name} (inicio {c.identity_start}, incremento {c.identity_increment})"
                for c in active
                if c.auto_increment and ((c.identity_start or 1) < 1 or (c.identity_increment or 1) != 1)
            ),
            "AUTO_INCREMENT",
            "MySQL/MariaDB no admiten por tabla un incremento distinto de 1 ni un inicio menor que 1",
            code="IDENTITY_SEED_LOST",
        )


#: ``-838:59:58.999999``: el valor más largo de un ``TIME`` con fracciones, como lo escribe el volcado.
_LONGEST_TIME_TEXT = 17
_VARCHAR2 = re.compile(r"VARCHAR2\s*\(\s*(\d+)", re.IGNORECASE)


def _is_time_in_short_text(column: CanonicalColumn) -> bool:
    match = _VARCHAR2.match(column.target_type)
    fractions = source_base_type(column.source_type) == "TIME" and column.fractional_precision
    return bool(fractions and match and int(match[1]) < _LONGEST_TIME_TEXT)


def _is_time(column: CanonicalColumn) -> bool:
    return column.source_type.split("(")[0].strip().upper() == "TIME" and column.target_type.upper().startswith("TIME")


#: Tipo de fecha y hora del destino, con su precisión fraccionaria si la lleva escrita.
_TEMPORAL_TARGET = re.compile(
    r"(?:DATETIME2?|DATETIMEOFFSET|TIMESTAMP(?:TZ)?|TIME(?:TZ)?)(?:\s*\(\s*(\d+)\s*\))?(?:\s+WITH.*)?", re.IGNORECASE
)
#: La que tiene sin escribirla.
_DEFAULT_FRACTIONS = {"mariadb": 0, "postgresql": 6, "oracle": 6, "sqlserver": 7}
#: Coma flotante del destino con 53 bits, unas 15 cifras. ``FLOAT`` a secas lo es en SQL Server.
_DOUBLE_TARGET = re.compile(r"DOUBLE(?:\s+PRECISION)?|FLOAT(?:\s*\(\s*53\s*\))?", re.IGNORECASE)
_DOUBLE_BITS = 53


def _reduced_precision(raw: CanonicalTable, table: CanonicalTable, source: str, target: str) -> Iterable[str]:
    """``"c (TIMESTAMP(9) → DATETIME(6))"`` de cada columna que pierde cifras (11.1.0).

    Fracciones de segundo por encima de las del destino, y ``FLOAT`` de Oracle (hasta 126 bits, 38 cifras) hacia uno de
    53. ``DATETIME2`` no: su aviso de tipo ya lo dice. Un destino que no es de fecha y hora (texto, ``DATE``) tampoco.
    """
    for old, new in zip(raw.columns, table.columns, strict=True):
        if new.omit:
            continue
        base = source_base_type(old.source_type)
        kind = new.target_type.strip()
        if source == "oracle" and base == "FLOAT" and _DOUBLE_TARGET.fullmatch(kind):
            bits = 126 if old.precision is None else old.precision
            if bits > _DOUBLE_BITS:
                yield f"{new.original_name} (FLOAT({bits}) → {kind})"
        elif old.fractional_precision and "TIME" in base and base != "DATETIME2":
            match = _TEMPORAL_TARGET.fullmatch(kind)
            if match is None:
                continue
            kept = int(match[1]) if match[1] else _DEFAULT_FRACTIONS[target]
            if old.fractional_precision > kept:
                name, *rest = base.split(" ", 1)
                label = " ".join([f"{name}({old.fractional_precision})", *rest])
                yield f"{new.original_name} ({label} → {kind})"


def _defaults(raw: CanonicalTable, table: CanonicalTable, emitter: DefaultFormatter) -> None:
    """Quita los DEFAULT que el emitter escribiría como un texto con la expresión dentro (M-4, decisión M-D2)."""
    skipped: list[str] = []
    for column in table.columns:
        if column.omit or column.auto_increment or column.default is None or column.target_generated:
            continue
        if emitter.known_default(column.default, column.target_type) is None:
            required = "; NOT NULL: los INSERT que no la incluyan fallarán" if not column.nullable else ""
            skipped.append(f"{column.original_name} (DEFAULT {column.default}{required})")
            column.default = None
    _table_warning(
        table,
        raw,
        "DEFAULT",
        skipped,
        "(sin DEFAULT)",
        "Valores por defecto sin equivalente en el destino, omitidos",
        code="DEFAULT_EXPRESSION_SKIPPED",
    )


# ── índices ──────────────────────────────────────────────────────────────────


def emitted_indexes(table: CanonicalTable) -> list[CanonicalIndex]:
    """Índices que llegan al DDL: sin el de la PK ni los que usan columnas omitidas (como en los emitters)."""
    primary = {name.upper() for name in table.primary_key}
    omitted = {column.name.upper() for column in table.columns if column.omit}
    return [
        index
        for index in table.indexes
        if not (index.unique and {c.upper() for c in index.columns} == primary)
        and not {c.upper() for c in index.columns} & omitted
    ]


def _indexes(raw: CanonicalTable, table: CanonicalTable, source: str, target: str) -> None:
    columns = {old.name: new for old, new in zip(raw.columns, table.columns, strict=True)}
    omitted = {column.name for column in table.columns if column.omit}
    translated: list[str] = []
    lost: list[str] = []
    include_lost: list[str] = []
    indexes = emitted_indexes(table)
    for index in indexes:
        if index.include and target not in _PARTIAL_INDEX_ENGINES:
            include_lost.append(f"{index.original_name} ({', '.join(index.include)})")
            index.include = []
        index.include = [name for name in index.include if name not in omitted]
        if index.predicate is None:
            continue
        original = index.predicate
        predicate = (
            translate_expression(original, source, target, columns, "index")
            if {source, target} <= _PARTIAL_INDEX_ENGINES
            else None
        )
        if predicate is not None:
            index.predicate = predicate
            translated.append(f"{index.original_name} ({original} → {predicate})")
        elif index.unique:
            index.skipped = True
            lost.append(f"{index.original_name} (único, no se crea; WHERE {original})")
        else:
            index.predicate = None
            lost.append(f"{index.original_name} (se crea sobre toda la tabla; WHERE {original})")
    _table_warning(
        table,
        raw,
        "INDEX",
        translated,
        "(índice parcial)",
        "Índices parciales con la condición reescrita para el destino; revisar mayúsculas y acentos si compara textos",
        severity="INFO",
        code="INDEX_PREDICATE_TRANSLATED",
    )
    _table_warning(
        table,
        raw,
        "INDEX",
        lost,
        "(sin condición)",
        "Índices parciales cuya condición no tiene equivalente en el destino",
        code="INDEX_PREDICATE_LOST",
    )
    _table_warning(
        table,
        raw,
        "INDEX",
        include_lost,
        "(sin INCLUDE)",
        "Índices que pierden sus columnas INCLUDE",
        code="INDEX_INCLUDE_LOST",
    )
    _table_warning(
        table,
        raw,
        "INDEX",
        (f"{i.original_name} ({i.method})" for i in indexes if i.method and i.method.upper() not in _PLAIN_METHODS),
        "(índice normal)",
        "Índices de un tipo especial que pasan a un índice normal",
        code="INDEX_METHOD_LOST",
    )
    _table_warning(
        table,
        raw,
        "INDEX",
        (f"{i.original_name} ({_prefixes(i)})" for i in indexes if any(i.prefix_lengths)),
        "(columna entera)",
        "Índices sobre los primeros caracteres de una columna, que pasan a la columna entera",
        code="INDEX_PREFIX_LOST",
    )


def _prefixes(index: CanonicalIndex) -> str:
    return ", ".join(
        f"{column}({length})" if length else column
        for column, length in zip(index.columns, index.prefix_lengths, strict=True)
    )


def unindexable_keys(table: CanonicalTable, target_engine: str) -> list[str]:
    """Claves e índices de ``table`` sobre un tipo que el destino no admite en ellos: ``"índice ix (c LONGTEXT)"``."""
    pattern = _UNINDEXABLE.get(family(target_engine))
    if pattern is None:
        return []
    types = {
        column.name: column.target_type
        for column in table.columns
        if not column.omit and pattern.match(column.target_type.strip())
    }
    keys = [("clave primaria", table.primary_key)]
    # MariaDB los admite en índices y en UNIQUE (10.4+); en claves primarias y foráneas, no.
    if target_engine != "mariadb":
        keys += [(f"índice {index.name}", index.columns) for index in emitted_indexes(table) if not index.skipped]
    keys += [(f"clave foránea {fk.name}", fk.columns) for fk in table.foreign_keys]
    return [
        f"{label} ({', '.join(f'{name} {types[name]}' for name in names if name in types)})"
        for label, names in keys
        if any(name in types for name in names)
    ]


def adapt_to_target(
    raw_tables: list[CanonicalTable],
    transformed: list[CanonicalTable],
    source_engine: str,
    target_engine: str,
    emitter: DefaultFormatter,
    *,
    one_auto_increment: bool = False,
) -> None:
    """Adapta ``transformed`` (en el orden de ``raw_tables``) y añade los avisos de lo que se pierde.

    ``one_auto_increment``: el destino solo admite una columna autoincremental por tabla.

    Va cuando los tipos del destino ya son definitivos: de ellos dependen los DEFAULT, las condiciones y las claves.
    """
    source, target = family(source_engine), family(target_engine)
    taken = {fk.name.casefold() for table in transformed for fk in table.foreign_keys}
    taken |= {f"pk_{table.name}".casefold() for table in transformed} | {t.name.casefold() for t in transformed}
    for raw, table in zip(raw_tables, transformed, strict=True):
        if one_auto_increment:
            _keep_one_auto_increment(raw, table)
        _translate_expressions(raw, table, source_engine, target_engine, taken)
        _column_losses(raw, table, source, target)
        _defaults(raw, table, emitter)
        _indexes(raw, table, source, target)
        _table_warning(
            table,
            raw,
            "TYPE",
            unindexable_keys(table, target_engine),
            "(no indexable)",
            "Claves o índices sobre un tipo que el destino no admite en ellos: esas sentencias fallarán. Elige un tipo "
            "con longitud con column_overrides o quita el índice",
            code="TEXT_KEY_UNSUPPORTED",
        )


__all__: list[str] = ["DefaultFormatter", "adapt_to_target", "emitted_indexes", "unindexable_keys"]
