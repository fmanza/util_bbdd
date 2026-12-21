"""Límites de tamaño de fila de MariaDB/MySQL para el DDL de las migraciones (9.3.0).

Medidos contra MariaDB 11.4 y MySQL 8.4 en modo estricto, ``ROW_FORMAT=DYNAMIC`` y página de 16 KB
(``.ai/sessions/2026-12-21-limite-fila-mariadb/scripts/sonda_fila.py``). Hay dos límites; al pasarlos, ``CREATE TABLE``
falla con el error 1118:

- **A, 65535 bytes por fila**, de cualquier motor de almacenamiento e igual en MariaDB y MySQL:
  ``Σ coste_A + ceil(nulables / 8) ≤ 65535``. ``VARCHAR(n)`` cuenta ``L + 1`` (``L ≤ 255``) o ``L + 2`` bytes, con
  ``L = n × bytes por carácter``; ``TEXT``/``BLOB``, de 9 a 12.
- **B, la página de InnoDB**: ``Σ coste_B + ceil(nulables / 8) ≤ 8107`` (8101 sin PK, por el identificador de fila
  oculto). Los tipos fijos cuentan su tamaño. Las columnas variables (``VARCHAR``, ``VARBINARY``, ``TEXT``, ``BLOB`` y
  ``CHAR`` multibyte) cuentan distinto: en MariaDB, ``L + 1`` si ``L ≤ 255`` y 21 si no (salen de la página); en MySQL,
  ``min(L + 1, 41)``.

:func:`fit_row_size` comprueba cada tabla y, con ``policy="fit"``, pasa columnas a ``TEXT``/``BLOB`` hasta que quepa.
"""

from __future__ import annotations

import math
import re

from typing import Literal

from ..ir.models import CanonicalColumn, CanonicalTable, MigrationWarning
from ._mariadb_limits import _BYTES_PER_CHAR

#: Qué hacer con una tabla que no cabe: ``"fit"`` pasa columnas a ``TEXT``/``BLOB``; ``"warn"`` solo avisa.
MariaDBRowSize = Literal["fit", "warn"]
#: Valores admitidos de :data:`MariaDBRowSize`.
ROW_SIZE_POLICIES: tuple[str, ...] = ("fit", "warn")

#: Límite A: bytes por fila (servidor, cualquier motor de almacenamiento).
ROW_LIMIT: int = 65535
#: Límite B: bytes en línea de una fila de InnoDB con página de 16 KB, con PK y sin ella.
PAGE_LIMIT: int = 8107
PAGE_LIMIT_NO_PK: int = 8101

_TYPE = re.compile(
    r"^\s*(?P<base>[A-Za-z][A-Za-z0-9_ ]*?)\s*(?:\((?P<args>[^)]*)\))?(?P<rest>(?:\s+[A-Za-z0-9_]+)*)\s*$"
)
_CHARSET = re.compile(r"\bCHARACTER\s+SET\s+(\w+)", re.IGNORECASE)
_FIXED: dict[str, int] = {
    "TINYINT": 1, "BOOL": 1, "BOOLEAN": 1, "SMALLINT": 2, "MEDIUMINT": 3, "INT": 4, "INTEGER": 4, "BIGINT": 8,
    "DOUBLE": 8, "DOUBLE PRECISION": 8, "REAL": 8, "DATE": 3, "YEAR": 1, "UUID": 16, "INET6": 16, "INET4": 4,
}  # fmt: skip
#: Coste A de la familia ``TEXT``/``BLOB`` (puntero en la fila). ``JSON`` es ``LONGTEXT``.
_LOB_A: dict[str, int] = {
    "TINYTEXT": 9, "TINYBLOB": 9, "TEXT": 10, "BLOB": 10, "MEDIUMTEXT": 11, "MEDIUMBLOB": 11, "LONGTEXT": 12,
    "LONGBLOB": 12, "JSON": 12,
}  # fmt: skip
_TEXT = ("CHAR", "VARCHAR")
_BINARY = ("BINARY", "VARBINARY")
#: Dígitos sobrantes de un ``DECIMAL`` → bytes (los grupos de 9 dígitos ocupan 4).
_DECIMAL_REST = (0, 1, 1, 2, 2, 3, 3, 4, 4, 4)


class _Cost:
    """Coste de una columna en los dos límites."""

    __slots__ = ("row", "page")

    def __init__(self, row: int, page: int) -> None:
        self.row = row
        self.page = page


def _decimal_bytes(precision: int, scale: int) -> int:
    def part(digits: int) -> int:
        return digits // 9 * 4 + _DECIMAL_REST[digits % 9]

    return part(precision - scale) + part(scale)


def _ints(args: str | None) -> list[int]:
    return [int(a) for a in re.findall(r"\d+", args or "")]


def column_cost(target_type: str, *, charset: str, mysql: bool) -> _Cost:
    """Bytes que cuenta ``target_type`` en el límite A (``row``) y en el de página de InnoDB (``page``).

    Args:
        target_type: Tipo destino tal como va al DDL (``VARCHAR(50)``, ``CHAR(10) CHARACTER SET utf8mb4``...).
        charset: Charset de la tabla; el de la columna, si lo lleva, manda.
        mysql: ``True`` con destino MySQL; ``False`` con MariaDB (cuentan distinto las columnas variables en la página).
    """
    lob_page = 41 if mysql else 21
    match = _TYPE.match(target_type)
    if match is None:
        return _Cost(12, lob_page)  # tipo no reconocido: como un LONGBLOB (fuera de la página)
    base = match["base"].upper().strip()
    args = match["args"]
    if (cs := _CHARSET.search(target_type)) is not None:
        charset = cs.group(1)
    bpc = 1 if base in _BINARY else _BYTES_PER_CHAR.get(charset.lower(), 1)

    if base in _TEXT or base in _BINARY:
        length = (_ints(args) or [1])[0] * bpc
        if base in ("CHAR", "BINARY") and bpc == 1:
            return _Cost(length, length)  # fijo en la fila y en la página
        row = length if base in ("CHAR", "BINARY") else length + (1 if length <= 255 else 2)
        if mysql:
            return _Cost(row, min(length + 1, 41))
        return _Cost(row, length + 1 if length <= 255 else 21)
    if base in _LOB_A:
        return _Cost(_LOB_A[base], lob_page)
    if base in _FIXED:
        size = _FIXED[base]
        return _Cost(size, size)
    if base == "FLOAT":
        size = 8 if (_ints(args) or [0])[0] > 24 else 4
        return _Cost(size, size)
    if base in ("DECIMAL", "NUMERIC", "DEC", "FIXED"):
        values = _ints(args)
        precision = values[0] if values else 10
        scale = values[1] if len(values) > 1 else 0
        size = _decimal_bytes(precision, scale)
        return _Cost(size, size)
    if base in ("TIME", "DATETIME", "TIMESTAMP"):
        fsp = (_ints(args) or [0])[0]
        size = {"TIME": 3, "DATETIME": 5, "TIMESTAMP": 4}[base] + math.ceil(fsp / 2)
        return _Cost(size, size)
    if base == "BIT":
        size = math.ceil((_ints(args) or [1])[0] / 8)
        return _Cost(size, size)
    if base == "ENUM":
        size = 1 if (args or "").count("'") // 2 <= 255 else 2
        return _Cost(size, size)
    if base == "SET":
        members = max(1, (args or "").count("'") // 2)
        size = {1: 1, 2: 2, 3: 3, 4: 4}.get(math.ceil(members / 8), 8)
        return _Cost(size, size)
    return _Cost(12, lob_page)  # GEOMETRY, POINT y tipos sin tamaño conocido: como un LONGBLOB


def _base(target_type: str) -> str:
    match = _TYPE.match(target_type)
    return match["base"].upper().strip() if match else ""


def _lob_for(target_type: str) -> str:
    """``TEXT``/``BLOB`` que sustituye a ``target_type``, con su ``CHARACTER SET`` si lo lleva."""
    if _base(target_type) in _BINARY:
        return "BLOB"
    charset = _CHARSET.search(target_type)
    return f"TEXT CHARACTER SET {charset.group(1)}" if charset else "TEXT"


def fit_row_size(
    tables: list[CanonicalTable],
    *,
    charset: str,
    mysql: bool,
    storage_engine: str,
    policy: MariaDBRowSize = "fit",
) -> None:
    """Comprueba el tamaño de fila de cada tabla y, con ``policy="fit"``, lo ajusta (se modifican en el sitio).

    Con ``"fit"`` pasa columnas candidatas a ``TEXT``/``BLOB`` (aviso ``TYPE_ROW_SIZE_TEXT`` en la columna): primero
    hasta cumplir el límite A y luego, con ``storage_engine`` InnoDB, el de página. Candidatas: ``VARCHAR``, ``CHAR``,
    ``VARBINARY`` y ``BINARY`` fuera de la PK, de los índices y de las FK (propias o referenciadas), sin
    ``type_overrides``/``column_overrides`` y, hacia MySQL, sin ``DEFAULT`` (MySQL no lo admite en ``TEXT``). Va
    primero la que más bytes libera y, en empate, la de ordinal más alto.

    Si la tabla no cabe, aviso ``TABLE_ROW_TOO_LARGE`` en ``table.warnings``: ``ERROR`` con el límite A, y con el de
    página salvo con ``"warn"`` (``WARNING``: depende de la configuración del servidor). Con ``"warn"`` los
    ``proposals`` son las columnas que ``"fit"`` pasaría a ``TEXT``/``BLOB``.

    Args:
        tables: Tablas ya transformadas a MariaDB/MySQL, con los tipos destino finales.
        charset: Charset de las tablas (``charset`` del planificador).
        mysql: ``True`` con destino MySQL; ``False`` con MariaDB.
        storage_engine: ``ENGINE=`` de las tablas; el límite de página solo se comprueba con InnoDB.
        policy: ``"fit"`` (ajusta) o ``"warn"`` (solo avisa).
    """
    referenced = {
        (fk.ref_table.lower(), col.lower()) for t in tables for fk in t.foreign_keys for col in fk.ref_columns
    }
    innodb = storage_engine.strip().lower() == "innodb"
    for table in tables:
        _fit_table(table, referenced, charset=charset, mysql=mysql, innodb=innodb, policy=policy)


def _fit_table(
    table: CanonicalTable,
    referenced: set[tuple[str, str]],
    *,
    charset: str,
    mysql: bool,
    innodb: bool,
    policy: MariaDBRowSize,
) -> None:
    columns = [c for c in table.columns if not c.omit and c.target_type]
    if not columns:
        return
    bitmap = math.ceil(sum(1 for c in columns if c.nullable) / 8)
    cost = {id(c): column_cost(c.target_type, charset=charset, mysql=mysql) for c in columns}
    row = bitmap + sum(x.row for x in cost.values())
    page = bitmap + sum(x.page for x in cost.values())
    page_limit = PAGE_LIMIT if table.primary_key else PAGE_LIMIT_NO_PK

    candidates = _candidates(table, columns, referenced, mysql=mysql)
    new_cost = {id(c): column_cost(_lob_for(c.target_type), charset=charset, mysql=mysql) for c in candidates}
    chosen: list[CanonicalColumn] = []
    chosen_ids: set[int] = set()

    def pick(saving: str) -> CanonicalColumn | None:
        best = None
        best_key = (0, -1)
        for c in candidates:
            if id(c) in chosen_ids:
                continue
            gain = getattr(cost[id(c)], saving) - getattr(new_cost[id(c)], saving)
            if gain > 0 and (gain, c.ordinal) > best_key:
                best, best_key = c, (gain, c.ordinal)
        return best

    def take(column: CanonicalColumn) -> None:
        nonlocal row, page
        chosen.append(column)
        chosen_ids.add(id(column))
        row += new_cost[id(column)].row - cost[id(column)].row
        page += new_cost[id(column)].page - cost[id(column)].page

    while row > ROW_LIMIT and (column := pick("row")) is not None:
        take(column)
    while innodb and page > page_limit and (column := pick("page")) is not None:
        take(column)

    if policy == "fit":
        for column in chosen:
            _to_lob(table, column, mysql=mysql)
        final_row, final_page = row, page
        proposals: tuple[str, ...] = ()
    else:
        final_row = bitmap + sum(x.row for x in cost.values())
        final_page = bitmap + sum(x.page for x in cost.values())
        proposals = tuple(c.name for c in sorted(chosen, key=lambda c: c.ordinal))

    family = "MySQL" if mysql else "MariaDB"
    if final_row > ROW_LIMIT:
        table.warnings.append(
            _too_large(table, family, final_row, ROW_LIMIT, "por fila", severity="ERROR", proposals=proposals)
        )
    elif innodb and final_page > page_limit:
        severity: Literal["WARNING", "ERROR"] = "WARNING" if policy == "warn" else "ERROR"
        table.warnings.append(
            _too_large(
                table, family, final_page, page_limit, "de página de InnoDB", severity=severity, proposals=proposals
            )
        )


def _candidates(
    table: CanonicalTable, columns: list[CanonicalColumn], referenced: set[tuple[str, str]], *, mysql: bool
) -> list[CanonicalColumn]:
    keyed = {name.lower() for name in table.primary_key}
    keyed |= {name.lower() for index in table.indexes for name in index.columns}
    keyed |= {name.lower() for fk in table.foreign_keys for name in fk.columns}
    keyed |= {col for (tab, col) in referenced if tab in (table.name.lower(), table.original_name.lower())}
    result = []
    for column in columns:
        if _base(column.target_type) not in _TEXT + _BINARY:
            continue
        if column.name.lower() in keyed or column.original_name.lower() in keyed:
            continue
        if any(w.code == "TYPE_OVERRIDDEN" for w in column.warnings):
            continue
        if mysql and column.default is not None:
            continue
        result.append(column)
    return result


def _to_lob(table: CanonicalTable, column: CanonicalColumn, *, mysql: bool) -> None:
    old = column.target_type
    new = _lob_for(old)
    lost = "la longitud máxima" + (" y el relleno con espacios" if _base(old) == "CHAR" else "")
    column.target_type = new
    column.warnings.append(
        MigrationWarning(
            table=table.name,
            column=column.name,
            category="TYPE",
            source_type=column.source_type,
            target_type=new,
            code="TYPE_ROW_SIZE_TEXT",
            message=(
                f"{old} pasa a {new}: la fila de '{table.name}' no cabe en {'MySQL' if mysql else 'MariaDB'} "
                f"(65535 bytes por fila o la página de InnoDB, error 1118). Se pierde {lost}; los datos caben igual"
            ),
            severity="WARNING",
        )
    )


def _too_large(
    table: CanonicalTable,
    family: str,
    size: int,
    limit: int,
    which: str,
    *,
    severity: Literal["WARNING", "ERROR"],
    proposals: tuple[str, ...],
) -> MigrationWarning:
    hint = (
        f"mariadb_row_size='fit' pasaría a TEXT/BLOB: {', '.join(proposals)}"
        if proposals
        else "pasa columnas a TEXT/BLOB con column_overrides o quita columnas de índices y claves"
    )
    return MigrationWarning(
        table=table.name,
        column=None,
        category="TABLE",
        target_type="(fila demasiado grande)",
        code="TABLE_ROW_TOO_LARGE",
        message=(
            f"La fila de '{table.name}' ocupa {size} bytes y el límite {which} de {family} es {limit}: CREATE TABLE "
            f"fallará con el error 1118. {hint[0].upper()}{hint[1:]}"
        ),
        severity=severity,
        proposals=proposals,
    )
