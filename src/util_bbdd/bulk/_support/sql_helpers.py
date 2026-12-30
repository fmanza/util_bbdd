"""Helpers internos para serialización y compilación SQL en bulk_crud."""

from __future__ import annotations

import re

from collections.abc import Callable, Collection, Iterable, Iterator, KeysView, Sequence
from dataclasses import dataclass
from datetime import date, datetime, time
from decimal import Decimal, InvalidOperation
from math import isfinite
from pathlib import Path
from typing import Any, overload

from sqlalchemy import (
    JSON,
    BindParameter,
    Date,
    DateTime,
    Delete,
    Insert,
    String,
    Table,
    TableClause,
    Time,
    Update,
    and_,
    bindparam,
    delete,
    literal,
    literal_column,
    text,
    update,
)
from sqlalchemy.dialects.mysql import BIT as _MySQLBit
from sqlalchemy.engine import Dialect, make_url
from sqlalchemy.sql import operators, sqltypes
from sqlalchemy.sql.compiler import SQLCompiler
from sqlalchemy.sql.sqltypes import _Binary
from sqlalchemy.types import TypeDecorator, TypeEngine

from util_bbdd._core.exceptions import InvalidArgumentError

from ..normalize import ColumnTarget
from .dialect import MYSQL_FAMILY
from .key_values import as_stored_text, is_text_key, pyodbc_float_text
from .sql_quoting import escape_colons

SqlRecord = dict[str, Any]


class SqlColumns(Sequence[SqlRecord]):
    """Bloque de registros guardado por columnas (P-34, performance-audit de serialización SQL 2026-09-25).

    La plantilla de literales lee cada columna directamente. Como secuencia de registros, ``bloque[i]`` construye
    el diccionario de la fila ``i`` solo cuando se pide (filas que van por el camino anterior). Equivale a
    ``[dict(zip(claves, fila)) for fila in zip(*columnas)]``: con claves repetidas gana la última columna.
    """

    def __init__(self, keys: Sequence[str], columns: Sequence[list[Any]]) -> None:
        self._columns: dict[str, list[Any]] = dict(zip(keys, columns, strict=True))
        # Sin columnas no hay filas, igual que zip(*columnas).
        self._length: int = len(columns[0]) if columns else 0

    def __len__(self) -> int:
        return self._length

    @overload
    def __getitem__(self, index: int) -> SqlRecord: ...

    @overload
    def __getitem__(self, index: slice) -> list[SqlRecord]: ...

    def __getitem__(self, index: int | slice) -> SqlRecord | list[SqlRecord]:
        if isinstance(index, slice):
            return [self[row] for row in range(*index.indices(self._length))]
        if not -self._length <= index < self._length:
            raise IndexError(index)
        return {key: column[index] for key, column in self._columns.items()}

    def keys(self) -> KeysView[str]:
        """Claves de todas las filas, en orden."""
        return self._columns.keys()

    def column(self, key: str) -> list[Any] | None:
        """Valores de ``key`` en cada fila (la lista interna, sin copiar), o ``None`` si el bloque no la tiene."""
        return self._columns.get(key)

    def add_alias(self, alias: str, key: str) -> None:
        """Añade ``alias`` al final con los mismos valores que ``key`` (``registro[alias] = registro[key]``)."""
        self._columns[alias] = self._columns[key]


class PreSerializedJSON(TypeDecorator[Any]):
    """Tipo de parámetro para columnas JSON cuyo valor ya llega serializado por ``normalize_sql_literal``.

    P-19 (performance-audit de bulk, 2026-09-24): con el tipo ``JSON`` reflejado, SQLAlchemy volvía a serializar el
    texto (se guardaba un *string* JSON) y convertía ``None`` en el literal JSON ``null`` en lugar de ``NULL`` SQL.
    Este tipo no procesa el valor, pero conserva el tipo de la columna para el dialecto, de modo que PostgreSQL sigue
    recibiendo el cast (``::JSONB`` / ``::JSON``).
    """

    impl = JSON
    cache_ok = True

    def __init__(self, target: TypeEngine[Any]) -> None:
        super().__init__()
        self.target = target

    def load_dialect_impl(self, dialect: Dialect) -> TypeEngine[Any]:
        return dialect.type_descriptor(self.target)

    def bind_processor(self, dialect: Dialect) -> None:
        return None


def column_targets(table: Table, keys: Iterable[str]) -> dict[str, ColumnTarget]:
    """Familia del tipo de destino de cada columna de ``keys`` que necesita adaptar sus valores (L1.2, D-01).

    Binarios → ``"binary"``; ``UUID``/``UNIQUEIDENTIFIER`` → ``"uuid"``; cadenas (``CHAR``, ``VARCHAR``, ``NVARCHAR``,
    ``CLOB``, ``TEXT``…) → ``"text"`` (``"char1"`` las de longitud 1); enteros → ``"integer"``; ``BIT(n)`` de MariaDB/MySQL → ``"bits"``. Las columnas que no están en ``table`` o de otro tipo no llevan entrada.
    """
    targets: dict[str, ColumnTarget] = {}
    for name in keys:
        if name not in table.c:
            continue
        column_type = table.c[name].type
        if isinstance(column_type, _Binary):
            targets[name] = "binary"
        elif isinstance(column_type, _MySQLBit):
            targets[name] = "bits"  # 9.3.0: cadena de bits de PostgreSQL → entero
        elif isinstance(column_type, sqltypes.Uuid):
            targets[name] = "uuid"  # 9.1.0, TY-13 C: RAW(16)/BINARY(16) → UUID
        elif isinstance(column_type, sqltypes.String):
            targets[name] = "char1" if getattr(column_type, "length", None) == 1 else "text"
        elif isinstance(column_type, sqltypes.Integer):
            targets[name] = "integer"
    return targets


def exact_numeric_binds(table: Table) -> None:
    """Envía como ``Decimal`` exacto los valores de las columnas numéricas sin escala fija (L1.2, D-01).

    Oracle refleja ``NUMBER`` sin precisión (y otros motores, algunos ``NUMERIC`` sin escala) con ``asdecimal=False``:
    su procesador de parámetros convertía el ``Decimal`` a ``float`` y ``1.23456789012345678901`` llegaba como
    ``1.2345678901234567``. Cambia el tipo de esas columnas por una copia con ``asdecimal=True``; los ``FLOAT`` y
    ``BINARY_DOUBLE`` no cambian, y tampoco las de escala 0, que ya se envían sin conversión. Modifica ``table``.
    """
    for column in table.columns:
        column_type = column.type
        if (
            isinstance(column_type, sqltypes.Numeric)
            and not isinstance(column_type, sqltypes.Float)
            and not column_type.asdecimal
            and column_type.scale != 0
        ):
            exact = column_type.copy()
            exact.asdecimal = True
            column.type = exact


def restore_binary_values(records: Sequence[SqlRecord], table: Table) -> None:
    """Devuelve a ``bytes`` los valores de columnas binarias que ``normalize_sql_literal`` decodificó a ``str``.

    P-21 (performance-audit de bulk, 2026-09-24): ``normalize_sql_literal`` decodifica los ``bytes`` que son UTF-8 válido
    (``b"q"`` → ``"q"``). En columnas binarias, los parámetros tipados rechazaban ese ``str`` (``TypeError``) y Oracle lo
    guardaba como NULL. Codificar de nuevo en UTF-8 recupera exactamente los bytes originales. Modifica ``records``.
    """
    if not records:
        return
    keys = records.keys() if isinstance(records, SqlColumns) else records[0]  # SqlColumns[0] construiría un dict
    binary_cols = [name for name in keys if name in table.c and isinstance(table.c[name].type, _Binary)]
    if isinstance(records, SqlColumns):  # P-34: se modifica la columna; records[i] es una copia
        _restore_binary_columns(records, binary_cols)
        return
    for record in records:
        for name in binary_cols:
            value = record[name]
            if isinstance(value, str):
                record[name] = value.encode("utf-8")


def _restore_binary_columns(block: SqlColumns, binary_cols: Sequence[str]) -> None:
    """:func:`restore_binary_values` sobre un bloque por columnas: modifica las listas del bloque."""
    for name in binary_cols:
        column = block.column(name)
        if column is not None:
            column[:] = [value.encode("utf-8") if isinstance(value, str) else value for value in column]


def case_repeated_params(names: Iterable[str], dialect_name: str) -> frozenset[str]:
    """Parámetros de ``names`` que en Oracle son el mismo que otro: sin comillas, no distingue mayúsculas (10.7.0).

    Se enlazan con ``bindparam(..., quote=True)`` (``:"Foo"``). Vacío en los demás motores.
    """
    if dialect_name != "oracle":
        return frozenset()
    groups: dict[str, set[str]] = {}
    for name in names:
        groups.setdefault(name.upper(), set()).add(name)
    return frozenset(name for group in groups.values() if len(group) > 1 for name in group)


def value_binds(table: Table, columns: Sequence[str], repeated: Collection[str]) -> dict[str, BindParameter[Any]]:
    """:func:`json_passthrough_binds` más las columnas de ``repeated`` (:func:`case_repeated_params`), entre comillas."""
    binds = {
        name: bindparam(name, type_=table.c[name].type, quote=True)
        for name in columns
        if name in repeated and name in table.c
    }
    for name, bind in json_passthrough_binds(table, columns).items():
        binds[name] = bindparam(name, type_=bind.type, quote=True) if name in repeated else bind
    return binds


def json_passthrough_binds(table: Table, columns: Sequence[str]) -> dict[str, BindParameter[Any]]:
    """Devuelve ``{columna: bindparam}`` con :class:`PreSerializedJSON` para las columnas JSON de ``columns``.

    Pensado para ``insert(tabla).values(...)`` / ``update(tabla).values(...)``: las demás columnas se enlazan como
    siempre. Vacío si ninguna columna es de tipo JSON.
    """
    return {
        name: bindparam(name, type_=PreSerializedJSON(table.c[name].type))
        for name in columns
        if name in table.c and isinstance(table.c[name].type, JSON)
    }


def generate_sql_filename(*, engine_url: str, table: str, operation: str) -> Path:
    """Genera un nombre de fichero SQL a partir de la URL del engine.

    El prefijo es la base de datos de la URL; si no la hay, ``service_name`` o ``sid`` (Oracle) y, en último caso, el
    nombre del motor. P-24 (performance-audit de bulk, 2026-09-24): antes lanzaba ``ValueError`` sin base de datos (p.ej.
    Oracle por ``?service_name=``), y como ``generar_sql=True`` es el valor por defecto rompía ``bulk_insert_from_df``.
    Se usa solo el último componente de la ruta, con los caracteres no válidos en nombres de fichero sustituidos: en
    SQLite una ruta absoluta sustituía a ``path_sql`` al unirlas y ``:memory:`` no era válido en Windows.

    El nombre de la tabla se sanea igual (auditoría de bulk 2026-09-24, hallazgo 6): con ``/`` o ``\\`` el fichero se
    creaba en otra carpeta (``..`` incluido) y con ``:`` u otros caracteres no válidos fallaba en Windows.
    """
    try:
        url = make_url(engine_url)
    except Exception as error:
        raise InvalidArgumentError(
            f"No se pudo extraer nombre de BD de engine.url: {engine_url}", code="BULK_DATABASE_NAME_UNKNOWN", params={}
        ) from error
    raw_name = url.database or url.query.get("service_name") or url.query.get("sid") or url.get_backend_name()
    if isinstance(raw_name, tuple):  # parámetros de query repetidos
        raw_name = raw_name[0]
    db_name: str = _safe_filename_part(Path(str(raw_name)).name) or url.get_backend_name()
    table_part: str = _safe_filename_part(table) or "tabla"

    timestamp: str = datetime.now().strftime("%Y%m%d_%H%M%S")
    return Path(f"{db_name}-{table_part}-{operation.lower()}_{timestamp}.sql")


def _safe_filename_part(value: str) -> str:
    """Sustituye por ``_`` los caracteres no válidos en nombres de fichero, incluidos los separadores de ruta."""
    return re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", value)


_TEMPORAL_TYPES = (Date, DateTime, Time)  # sin anotar: mypy acota el tipo en isinstance


# Sin anotar: mypy acota el tipo en isinstance. En SQLAlchemy 2.1, Float no deriva de Numeric.
_NUMBER_TYPES = (sqltypes.Numeric, sqltypes.Float, sqltypes.Integer, sqltypes.Boolean)


def _is_foreign_text(column_type: TypeEngine[Any], value: Any) -> bool:
    """Si ``value`` es un texto que no se puede escribir como literal de una columna numérica o lógica (``"uno"``)."""
    if not isinstance(value, str) or not isinstance(column_type, _NUMBER_TYPES):
        return False
    if isinstance(column_type, sqltypes.Boolean):
        return True
    try:
        if isinstance(column_type, sqltypes.Integer):
            int(value)
        else:
            Decimal(value)
    except ValueError, InvalidOperation:
        return True
    return False


def _json_as_string_literals(table: TableClause, values: SqlRecord) -> SqlRecord:
    """Valores de columnas JSON, y textos de columnas temporales, como literal de cadena para la generación de SQL.

    P-20: ``literal_binds`` necesita un ``literal_processor`` y el tipo ``JSON`` de SQLAlchemy no tiene. El valor ya
    viene serializado por ``normalize_sql_literal``, así que se escribe como cadena, sin volver a serializar (coherente
    con P-19). ``None`` se mantiene para que se genere ``NULL``.

    G48 de util_bbdd_web (U-10.1): un ``str`` en una columna ``Date``/``DateTime``/``Time`` (fechas de un CSV) daba
    ``CompileError`` en todos los dialectos; se escribe tal cual, como cadena, sin convertir ni interpretar el formato.
    Se decide por valor: los objetos fecha siguen el literal de su tipo. Desde 9.5.0, igual con un texto que no es un
    número en una columna numérica o lógica: el SQL lo muestra y es el motor quien lo rechaza.
    """
    return {
        name: literal(value, String())
        if value is not None
        and name in table.c
        and (
            isinstance(table.c[name].type, JSON)
            or (isinstance(value, str) and isinstance(table.c[name].type, _TEMPORAL_TYPES))
            or _is_foreign_text(table.c[name].type, value)
        )
        else value
        for name, value in values.items()
    }


# C-1 / P-30 (hotfix 2026-09-25): literal hexadecimal de los valores binarios, por dialecto. SQLAlchemy los renderiza
# como cadena ('abc'): SQLite la guarda como TEXT, SQL Server la rechaza (Msg 257) y Oracle la interpreta como hex
# (b"abc" → 0x0ABC, sin error); con bytes no UTF-8 falla y la fila caía a format_sql_param_value, cuyo 0x... solo
# aceptan SQL Server y MySQL. decode(..., 'hex') no depende de standard_conforming_strings en PostgreSQL.
# Un dialecto que no está aquí conserva el comportamiento anterior.
_HEX_STRING_LITERAL: str = "X'{}'"  # SQL estándar
_BINARY_LITERAL_FORMATS: dict[str, str] = {
    "sqlite": _HEX_STRING_LITERAL,
    "postgresql": "decode('{}', 'hex')",
    "mysql": _HEX_STRING_LITERAL,
    "mariadb": _HEX_STRING_LITERAL,
    "mssql": "0x{}",
    "oracle": "HEXTORAW('{}')",
}
_BYTES_TYPES = (bytes, bytearray, memoryview)  # sin anotar: mypy acota el tipo en isinstance


def _text_literal_value(value: Any, dialect: Any) -> Any:
    """Un número, un lógico o una fecha hacia una columna de texto, como lo guardaría la carga (G104, 11.2.0).

    Con el tipo ``String`` de la columna no hay literal (``CompileError``). Van como texto, salvo un número
    cuyo texto depende del motor (``1e16``) y las fechas de Oracle (dependen de la sesión): literal de su propio tipo.
    """
    text = as_stored_text(value, dialect.name, dialect.driver, native_boolean=dialect.supports_native_boolean)
    if isinstance(text, str):
        return text
    if isinstance(value, bool):
        if dialect.name != "postgresql":
            return str(int(value))
        # psycopg 3 envía ``t``; psycopg2, el literal ``true``, que el servidor convierte a ese texto.
        return ("false", "true")[value] if dialect.driver == "psycopg2" else ("f", "t")[value]
    if isinstance(value, float) and dialect.driver == "pyodbc" and isfinite(value):
        # Con el literal del número lo convertiría el servidor, que deja seis cifras (11.2.7).
        return pyodbc_float_text(value)
    if isinstance(value, (int, float, Decimal)):
        return literal(value)
    if isinstance(value, (date, datetime, time)):
        return literal(value) if dialect.name == "oracle" else str(value)
    return value


def _binary_or_value(column_type: TypeEngine[Any], value: Any, dialect: Any) -> Any:
    """En el camino por fila: el valor binario como ``literal_column`` con su literal del dialecto (C-1), o el valor."""
    literal_format: str | None = _BINARY_LITERAL_FORMATS.get(dialect.name)
    if literal_format is None or not isinstance(column_type, _Binary) or not isinstance(value, _BYTES_TYPES):
        return value
    return literal_column(literal_format.format(value.hex().upper()))


def _fraction_literal(value: Any, dialect: Any) -> str | None:
    """Literal de un número con decimales hacia una columna entera; ``None`` si no los tiene (11.2.6).

    El literal de ``Integer`` los quitaba (``int(value)``), mientras que en la carga decide el motor: redondea o, en
    SQLite, los guarda. MySQL y MariaDB redondean ``2.5`` a ``3`` si es un decimal y a ``2`` si es un ``float``, que
    para ellos es el literal con exponente.
    """
    if not isinstance(value, (float, Decimal)):
        return None
    number = Decimal(repr(float(value))) if isinstance(value, float) else value
    if not number.is_finite() or number == number.to_integral_value():
        return None
    if isinstance(value, float) and dialect.name in MYSQL_FAMILY:
        text = repr(float(value))
        return text if "e" in text else f"{text}e0"
    return format(number, "f")


def _row_value(column_type: TypeEngine[Any], value: Any, dialect: Any) -> Any:
    """Valor de VALUES o SET en el camino por fila, si su columna no tiene literal para él."""
    if is_text_key(column_type):
        return _text_literal_value(value, dialect)
    if isinstance(column_type, sqltypes.Integer) and (fraction := _fraction_literal(value, dialect)) is not None:
        return literal_column(fraction)
    return _binary_or_value(column_type, value, dialect)


_MARKER: str = "__util_bbdd_literal_{}__"
_MISSING: Any = object()  # clave ausente en un registro (esa fila va por el camino anterior)


@dataclass(frozen=True)
class _Slot:
    """Hueco de la plantilla: clave del registro, tipo de la columna y si está en el WHERE."""

    key: str
    type: TypeEngine[Any]
    json: bool = False
    where: bool = False


class _LiteralTemplate:
    """Sentencia compilada una vez con marcadores; cada fila solo renderiza sus literales (P-06).

    Antes se construía y compilaba una sentencia por fila con ``literal_binds`` (~165 µs/fila). Los literales se
    renderizan con ``render_literal_value`` del compilador del dialecto, la misma función que usa ``literal_binds``
    (o con el ``literal_processor`` al que esta se reduce, P-32), con el mismo tipo de parámetro que SQLAlchemy: el de
    la columna en VALUES/SET (``String`` para JSON, P-20) y ``coerce_compared_value`` en el WHERE. Como los valores no
    pasan por el compilador, SQLAlchemy ya no convierte en ``?`` un texto con forma ``%(nombre)s`` en dialectos
    posicionales (SQLite, SQL Server + pyodbc).

    ``render_block`` renderiza el bloque por columnas (P-31, performance-audit de serialización SQL 2026-09-25): un
    bucle por hueco con el renderizador ya resuelto, y cada línea se ensambla con una cadena de formato precalculada.
    Las filas que no se pueden renderizar igual que antes (``None`` en el WHERE, que SQLAlchemy convierte en
    ``IS NULL``; tipos sin renderizador de literales, como algunos binarios; en el INSERT, claves distintas de las de la
    plantilla) se generan, en su orden, por el camino anterior, que da el mismo resultado o el mismo error.
    """

    def __init__(
        self, stmt: Any, slots: Sequence[_Slot], dialect: Any, *, postprocess: Any = None, exact_keys: bool = False
    ) -> None:
        self._undouble: bool = bool(getattr(dialect.identifier_preparer, "_double_percents", False))
        sql: str = self._undo_percents(str(stmt.compile(dialect=dialect, compile_kwargs={"literal_binds": True})))
        if postprocess is not None:
            sql = postprocess(sql)
        self._parts, self._order, self._tail = self._split(sql, slots)
        self._keys: frozenset[str] | None = frozenset(slot.key for slot in slots) if exact_keys else None
        self._compiler: Any = dialect.statement_compiler(dialect, None)
        # Las partes fijas pueden llevar '%' (identificadores, OVERRIDING...): se escapan para el operador '%'.
        self._format: str = "".join(part.replace("%", "%%") + "%s" for part in self._parts) + self._tail.replace(
            "%", "%%"
        )
        # Tipo de render de VALUES/SET resuelto una vez: el de la columna, o ``String`` para JSON (P-20). En el WHERE
        # (``None``) depende del valor: ``coerce_compared_value``, como SQLAlchemy.
        self._types: list[TypeEngine[Any] | None] = [
            None if slot.where else String() if slot.json else slot.type for slot in self._order
        ]
        direct: bool = type(self._compiler).render_literal_value is SQLCompiler.render_literal_value
        self._processors: list[Callable[[Any], str] | None] = [
            self._processor(slot, type_, dialect, direct=direct)
            for slot, type_ in zip(self._order, self._types, strict=True)
        ]

    def _processor(
        self, slot: _Slot, type_: TypeEngine[Any] | None, dialect: Any, *, direct: bool
    ) -> Callable[[Any], str] | None:
        """Función valor no nulo → literal del hueco, o ``None`` para usar ``render_literal_value(valor, type_)``.

        - WHERE: el tipo depende del valor (``coerce_compared_value``, como SQLAlchemy).
        - P-32 (performance-audit de serialización SQL 2026-09-25): si el compilador no redefine
          ``render_literal_value`` (SQLite, SQL Server y Oracle en SQLAlchemy 2.0.50), para un valor no nulo esta se
          reduce a llamar al ``literal_processor`` del tipo, que se resuelve aquí una vez. PostgreSQL y MySQL/MariaDB la
          redefinen (escape de ``\\``) y siguen por ``render_literal_value``.
        - C-1 / P-30 (hotfix 2026-09-25): en columnas binarias, los ``bytes`` se escriben con el literal hexadecimal del
          dialecto (``_BINARY_LITERAL_FORMATS``); cualquier otro valor sigue el camino de su tipo.
        - G48 de util_bbdd_web (U-10.1): en VALUES/SET de columnas temporales, un ``str`` se escribe como cadena
          (:meth:`_temporal_processor`). En el WHERE no hace falta: ``coerce_compared_value`` ya da ``String``.
        """
        literal_format: str | None = _BINARY_LITERAL_FORMATS.get(dialect.name)
        if literal_format is not None and isinstance(slot.type, _Binary):
            return self._binary_processor(slot, type_, literal_format)
        if type_ is not None and is_text_key(slot.type):
            return self._text_processor(type_, dialect, direct=direct)
        if type_ is not None and isinstance(slot.type, _TEMPORAL_TYPES):
            return self._temporal_processor(type_, dialect, direct=direct)
        if type_ is not None and isinstance(slot.type, sqltypes.Integer):
            return self._integer_processor(type_, dialect, direct=direct)
        if type_ is None:
            render: Callable[[Any, TypeEngine[Any]], str] = self._compiler.render_literal_value
            column_type: TypeEngine[Any] = slot.type

            def where_literal(value: Any) -> str:
                return render(value, column_type.coerce_compared_value(operators.eq, value))

            return where_literal
        if direct:
            processor: Callable[[Any], str] | None = type_.dialect_impl(dialect).literal_processor(dialect)
            return processor
        return None

    def _binary_processor(
        self, slot: _Slot, type_: TypeEngine[Any] | None, literal_format: str
    ) -> Callable[[Any], str]:
        """Literal de un hueco binario: ``bytes`` en hexadecimal según el dialecto; el resto, como SQLAlchemy."""
        render: Callable[[Any, TypeEngine[Any]], str] = self._compiler.render_literal_value
        column_type: TypeEngine[Any] = slot.type

        def binary_literal(value: Any) -> str:
            if isinstance(value, _BYTES_TYPES):
                return literal_format.format(value.hex().upper())
            return render(value, type_ if type_ is not None else column_type.coerce_compared_value(operators.eq, value))

        return binary_literal

    def _text_processor(self, type_: TypeEngine[Any], dialect: Any, *, direct: bool) -> Callable[[Any], str]:
        """Literal de un hueco de texto en VALUES/SET: lo que no es texto, como en :func:`_text_literal_value`."""
        render: Callable[[Any, TypeEngine[Any]], str] = self._compiler.render_literal_value
        processor: Callable[[Any], str] | None = (
            type_.dialect_impl(dialect).literal_processor(dialect) if direct else None
        )

        def text_literal(value: Any) -> str:
            if not isinstance(value, str):
                value = _text_literal_value(value, dialect)
                if isinstance(value, BindParameter):
                    return render(value.value, value.type)
            return processor(value) if processor is not None else render(value, type_)

        return text_literal

    def _temporal_processor(self, type_: TypeEngine[Any], dialect: Any, *, direct: bool) -> Callable[[Any], str]:
        """Literal de un hueco temporal en VALUES/SET: un ``str`` como cadena, sin interpretarlo; el resto, por su tipo."""
        render: Callable[[Any, TypeEngine[Any]], str] = self._compiler.render_literal_value
        text_type: TypeEngine[Any] = String()
        processor: Callable[[Any], str] | None = (
            type_.dialect_impl(dialect).literal_processor(dialect) if direct else None
        )

        def temporal_literal(value: Any) -> str:
            if isinstance(value, str):
                return render(value, text_type)
            return processor(value) if processor is not None else render(value, type_)

        return temporal_literal

    def _integer_processor(self, type_: TypeEngine[Any], dialect: Any, *, direct: bool) -> Callable[[Any], str]:
        """Literal de un hueco entero en VALUES/SET: con sus decimales si los tiene (:func:`_fraction_literal`)."""
        render: Callable[[Any, TypeEngine[Any]], str] = self._compiler.render_literal_value
        processor: Callable[[Any], str] | None = (
            type_.dialect_impl(dialect).literal_processor(dialect) if direct else None
        )

        def integer_literal(value: Any) -> str:
            if type(value) is not int and (fraction := _fraction_literal(value, dialect)) is not None:
                return fraction
            return processor(value) if processor is not None else render(value, type_)

        return integer_literal

    def _undo_percents(self, sql: str) -> str:
        return sql.replace("%%", "%") if self._undouble else sql  # P-23

    @staticmethod
    def _split(sql: str, slots: Sequence[_Slot]) -> tuple[list[str], list[_Slot], str]:
        """Trocea la plantilla por sus marcadores, en el orden en que aparecen."""
        found: list[tuple[int, int]] = []
        for index in range(len(slots)):
            marker = _MARKER.format(index)
            if sql.count(marker) != 1:
                raise ValueError(f"marcador {marker} no encontrado una sola vez en la plantilla")
            found.append((sql.index(marker), index))
        parts: list[str] = []
        order: list[_Slot] = []
        previous = 0
        for position, index in sorted(found):
            parts.append(sql[previous:position])
            order.append(slots[index])
            previous = position + len(_MARKER.format(index))
        return parts, order, sql[previous:] + ";"

    def _slot_values(self, records: Sequence[SqlRecord], fallback: bytearray) -> list[Sequence[Any]]:
        """Valores de cada hueco, por columna; marca en ``fallback`` las filas a las que les falta alguna clave.

        Con :class:`SqlColumns` son las listas del bloque, sin copiar (P-34).
        """
        if isinstance(records, SqlColumns):
            return self._block_values(records, fallback)
        if self._keys is not None:
            for row, record in enumerate(records):
                if record.keys() != self._keys:
                    fallback[row] = 1
        values: list[Sequence[Any]] = [[record.get(slot.key, _MISSING) for record in records] for slot in self._order]
        if self._keys is None:  # con exact_keys, una fila sin alguna clave ya está marcada
            _mark_missing(values, fallback)
        return values

    def _block_values(self, block: SqlColumns, fallback: bytearray) -> list[Sequence[Any]]:
        """:meth:`_slot_values` de un bloque por columnas: todas sus filas tienen las mismas claves."""
        columns = [block.column(slot.key) for slot in self._order]
        present: list[Sequence[Any]] = [column for column in columns if column is not None]
        if len(present) == len(columns) and (self._keys is None or block.keys() == self._keys):
            return present
        fallback[:] = b"\x01" * len(block)  # a todas las filas les faltan claves (o sobran, en el INSERT)
        return [[None] * len(block) for _ in self._order]

    def _render_column(self, index: int, values: Sequence[Any], fallback: bytearray) -> list[str | None]:
        """Literales del hueco ``index`` en cada fila; marca en ``fallback`` las filas que no se pueden renderizar."""
        slot: _Slot = self._order[index]
        fixed_type: TypeEngine[Any] | None = self._types[index]  # None solo en el WHERE, que siempre tiene processor
        processor: Callable[[Any], str] | None = self._processors[index]
        render: Callable[[Any, TypeEngine[Any] | None], str] = self._compiler.render_literal_value
        undouble = self._undouble
        # NULL en VALUES/SET; en el WHERE SQLAlchemy genera IS NULL, que la plantilla no tiene: camino anterior.
        null_literal: str | None = None if slot.where else "NULL"
        column: list[str | None] = [None] * len(values)
        for row in [row for row, done in enumerate(fallback) if not done]:
            value = values[row]
            try:
                if value is None:
                    column[row] = null_literal
                    fallback[row] = null_literal is None
                    continue
                literal_sql: str = processor(value) if processor is not None else render(value, fixed_type)
            except Exception:  # sin renderizador para el tipo o valor no admitido: camino anterior
                fallback[row] = 1
                continue
            column[row] = literal_sql.replace("%%", "%") if undouble else literal_sql  # P-23
        return column

    def render_block(self, records: Sequence[SqlRecord], per_row: Callable[[SqlRecord], str]) -> list[str]:
        """Una línea por registro, en orden; ``per_row`` genera las filas que la plantilla no puede renderizar."""
        fallback = bytearray(len(records))
        values = self._slot_values(records, fallback)
        columns = [self._render_column(index, values[index], fallback) for index in range(len(self._order))]
        rows: Iterable[tuple[str | None, ...]] = zip(*columns, strict=True) if columns else [()] * len(records)
        template: str = self._format
        return [per_row(records[row]) if fallback[row] else template % literals for row, literals in enumerate(rows)]


def _mark_missing(values: Sequence[Sequence[Any]], fallback: bytearray) -> None:
    """Marca en ``fallback`` las filas con alguna clave ausente (``_MISSING``)."""
    for column in values:
        for row, value in enumerate(column):
            if value is _MISSING:
                fallback[row] = 1


def _markers(count: int, start: int = 0) -> list[Any]:
    return [literal_column(_MARKER.format(index)) for index in range(start, start + count)]


def _template_or_none(stmt: Any, slots: Sequence[_Slot], dialect: Any, **kwargs: Any) -> _LiteralTemplate | None:
    """Plantilla, o ``None`` si no se puede construir (se usa entonces el camino anterior para todas las filas)."""
    try:
        return _LiteralTemplate(stmt, slots, dialect, **kwargs)
    except Exception:
        return None


def _render_lines(template: _LiteralTemplate | None, records: Sequence[SqlRecord], per_row: Any) -> list[str]:
    if template is None:
        return [per_row(record) for record in records]
    return template.render_block(records, per_row)


def _generate_insert_lines(stmt: Insert, records: Sequence[SqlRecord], dialect: Any, postprocess: Any) -> list[str]:
    """INSERT literales; ``inline()`` evita el RETURNING/OUTPUT de la PK cuando el registro no la trae (P-29)."""
    table = stmt.table
    inline_stmt: Insert = stmt.inline()

    def per_row(record: SqlRecord) -> str:
        values: SqlRecord = {
            name: _row_value(table.c[name].type, value, dialect) if name in table.c else value
            for name, value in _json_as_string_literals(table, record).items()
        }
        sql = compile_stmt_with_binary_support(inline_stmt.values(values), dialect)
        return postprocess(sql) if postprocess is not None else sql

    if not records:
        return []
    keys: list[str] = list(records[0])
    template: _LiteralTemplate | None = None
    if all(key in table.c for key in keys):
        slots = [_Slot(key, table.c[key].type, json=isinstance(table.c[key].type, JSON)) for key in keys]
        template_stmt = inline_stmt.values(dict(zip(keys, _markers(len(keys)), strict=True)))
        template = _template_or_none(template_stmt, slots, dialect, postprocess=postprocess, exact_keys=True)
    return _render_lines(template, records, per_row)


def _override_system_value(sql: str) -> str:
    return re.sub(r"\)\s+VALUES\b", ") OVERRIDING SYSTEM VALUE VALUES", sql, count=1, flags=re.IGNORECASE)


def generate_insert_sql(stmt: Insert, records: Sequence[SqlRecord], dialect: Any) -> list[str]:
    """Genera SQL INSERT literal para una secuencia de registros."""
    return _generate_insert_lines(stmt, records, dialect, None)


def generate_insert_sql_override_identity(stmt: Insert, records: Sequence[SqlRecord], dialect: Any) -> list[str]:
    """Genera SQL INSERT PostgreSQL con OVERRIDING SYSTEM VALUE para columnas identity always."""
    return _generate_insert_lines(stmt, records, dialect, _override_system_value)


def build_override_identity_text_stmt(table: Table, columns: Sequence[str], dialect: Any) -> Any:
    """Construye un text() INSERT con OVERRIDING SYSTEM VALUE para ejecución en PostgreSQL."""
    preparer = dialect.identifier_preparer
    quoted_table: str = preparer.format_table(table)
    quoted_cols: list[str] = [preparer.quote(col) for col in columns]
    # text() solo admite letras, cifras y _ en el nombre de un parámetro: los demás van numerados (11.2.0)
    numbered = {f"p{i}": col for i, col in enumerate(columns)} if any(re.search(r"\W", c) for c in columns) else {}
    params: list[str] = [f":{name}" for name in numbered or columns]
    target = escape_colons(f"{quoted_table} ({', '.join(quoted_cols)})")
    stmt = text(f"INSERT INTO {target} OVERRIDING SYSTEM VALUE VALUES ({', '.join(params)})")
    if not numbered:
        return stmt
    stmt._bindparams = {name: bindparam(col) for name, col in numbered.items()}  # cada uno toma el valor de su columna
    return stmt


def should_wrap_identity_insert(table: Table, insert_cols: Sequence[str], dialect: Any) -> bool:
    """Devuelve True si hay que envolver los INSERT con SET IDENTITY_INSERT ON/OFF.

    Solo aplica en MSSQL cuando alguna columna de insert_cols tiene IDENTITY definida
    en la tabla (getattr(col, 'identity', None) is not None).
    """
    if dialect.name != "mssql":
        return False
    col_set: set[str] = set(insert_cols)
    return any(col.name in col_set and getattr(col, "identity", None) is not None for col in table.columns)


def iter_identity_insert_sql(sql_lines: Iterable[str], table: Table, dialect: Any) -> Iterator[str]:
    """Como :func:`wrap_identity_insert_sql`, sin materializar las líneas (generación por bloques, P-07)."""
    quoted_table: str = dialect.identifier_preparer.format_table(table)
    yield f"SET IDENTITY_INSERT {quoted_table} ON;"
    yield from sql_lines
    yield f"SET IDENTITY_INSERT {quoted_table} OFF;"


def wrap_identity_insert_sql(sql_lines: list[str], table: Table, dialect: Any) -> list[str]:
    """Envuelve una lista de INSERT con SET IDENTITY_INSERT <tabla> ON/OFF para SQL Server."""
    return list(iter_identity_insert_sql(sql_lines, table, dialect))


def generate_update_sql(
    *,
    table: Table,
    records: Sequence[SqlRecord],
    update_cols: Sequence[str],
    pk_param_map: dict[str, str],
    pk_cols: Sequence[str],
    dialect: Any,
) -> list[str]:
    """Genera SQL UPDATE literal para una secuencia de registros."""

    def per_row(record: SqlRecord) -> str:
        update_values: dict[str, Any] = {
            column: _row_value(table.c[column].type, value, dialect)
            for column, value in _json_as_string_literals(
                table, {column: record[column] for column in update_cols}
            ).items()
        }
        pk_conditions: dict[str, Any] = {
            pk_param_map[column]: _binary_or_value(table.c[column].type, record[pk_param_map[column]], dialect)
            for column in pk_cols
        }
        stmt: Update = (
            update(table)
            .where(and_(*(table.c[column] == pk_conditions[pk_param_map[column]] for column in pk_cols)))
            .values(update_values)
        )
        return compile_stmt_with_binary_support(stmt, dialect)

    set_markers = _markers(len(update_cols))
    where_markers = _markers(len(pk_cols), start=len(update_cols))
    template_stmt: Update = (
        update(table)
        .where(and_(*(table.c[column] == marker for column, marker in zip(pk_cols, where_markers, strict=True))))
        .values(dict(zip(update_cols, set_markers, strict=True)))
    )
    slots: list[_Slot] = [
        *(_Slot(c, table.c[c].type, json=isinstance(table.c[c].type, JSON)) for c in update_cols),
        *(_Slot(pk_param_map[c], table.c[c].type, where=True) for c in pk_cols),
    ]
    # El registro lleva además las columnas PK originales junto a sus alias: solo se leen las claves de los huecos.
    return _render_lines(_template_or_none(template_stmt, slots, dialect), records, per_row)


def generate_delete_sql(
    *,
    records: Sequence[SqlRecord],
    table: Table,
    pk_cols: Sequence[str],
    dialect: Any,
) -> list[str]:
    """Genera SQL DELETE literal para una secuencia de claves primarias."""

    def per_row(record: SqlRecord) -> str:
        conditions = [
            table.c[column] == _binary_or_value(table.c[column].type, record[column], dialect) for column in pk_cols
        ]
        stmt: Delete = delete(table).where(and_(*conditions))
        return compile_stmt_with_binary_support(stmt, dialect)

    where_markers = _markers(len(pk_cols))
    template_stmt: Delete = delete(table).where(
        and_(*(table.c[column] == marker for column, marker in zip(pk_cols, where_markers, strict=True)))
    )
    slots = [_Slot(column, table.c[column].type, where=True) for column in pk_cols]
    return _render_lines(_template_or_none(template_stmt, slots, dialect), records, per_row)


def _substitute_ordered_params(sql_text: str, ordered_params: list[Any]) -> str:
    """Sustituye parámetros ordenados usando placeholders %s o ?.

    BLK-05 (AUDIT_CODE 2026-09-22): localiza las posiciones de los placeholders
    en el ``sql_text`` original antes de sustituir, en vez de encadenar
    ``str.replace(..., 1)`` sobre el resultado parcial. Un valor de parámetro
    que contenga literalmente "%s" o "?" (p.ej. un BLOB/texto de usuario)
    podía ser reescaneado por la sustitución del siguiente parámetro y
    corromper el SQL generado.
    """
    if "%s" in sql_text:
        placeholder = "%s"
    elif "?" in sql_text:
        placeholder = "?"
    else:
        return sql_text

    positions: list[int] = [match.start() for match in re.finditer(re.escape(placeholder), sql_text)]
    if not positions:
        return sql_text

    placeholder_len = len(placeholder)
    result_parts: list[str] = []
    previous_end = 0
    for position, param_value in zip(positions, ordered_params, strict=False):
        result_parts.append(sql_text[previous_end:position])
        result_parts.append(format_sql_param_value(param_value))
        previous_end = position + placeholder_len
    result_parts.append(sql_text[previous_end:])
    return "".join(result_parts)


def _substitute_named_params(sql_text: str, params: dict[str, Any]) -> str:
    """Sustituye parámetros nombrados usando formatos %(name)s o :name.

    BLK-05 (AUDIT_CODE 2026-09-22): localiza todas las posiciones de
    placeholders en el ``sql_text`` original antes de sustituir, en vez de
    aplicar ``re.sub`` de forma incremental sobre el resultado parcial. Un
    valor ya sustituido que contuviera literalmente ":otro_param" o
    "%(otro_param)s" podía ser reescaneado y corromper sustituciones
    posteriores.
    """
    if not params:
        return sql_text

    matches: list[tuple[int, int, str]] = []
    for param_name in params:
        pattern = re.compile(rf"%\({re.escape(param_name)}\)s|:{re.escape(param_name)}\b")
        matches.extend((match.start(), match.end(), param_name) for match in pattern.finditer(sql_text))
    matches.sort(key=lambda item: item[0])

    result_parts: list[str] = []
    previous_end = 0
    for start, end, param_name in matches:
        if start < previous_end:
            continue
        result_parts.append(sql_text[previous_end:start])
        result_parts.append(format_sql_param_value(params[param_name]))
        previous_end = end
    result_parts.append(sql_text[previous_end:])
    return "".join(result_parts)


def _get_ordered_params(compiled: Any, params: dict[str, Any]) -> list[Any]:
    """Obtiene parámetros en orden desde positiontup o como lista de valores."""
    positiontup = getattr(compiled, "positiontup", None)
    if positiontup:
        return [params[name] for name in positiontup if name in params]
    return list(params.values())


def compile_stmt_with_binary_support(stmt: Any, dialect: Any) -> str:
    """Compila un statement con fallback para binarios no renderizables."""
    try:
        compiled = stmt.compile(dialect=dialect, compile_kwargs={"literal_binds": True})
        sql = str(compiled)
        # P-23 (performance-audit de bulk): con paramstyle format/pyformat (psycopg, PyMySQL...) SQLAlchemy duplica cada
        # '%' del texto (literales, identificadores) pensando en el driver; el fichero se ejecuta sin parámetros, así
        # que 'a%b' se guardaba como 'a%%b'. Con literal_binds no quedan placeholders: deshacer la duplicación es exacto.
        if getattr(dialect.identifier_preparer, "_double_percents", False):
            sql = sql.replace("%%", "%")
        return f"{sql};"
    except Exception as error:
        if "BLOB" not in str(error) and "binary" not in str(error).lower():
            raise

        compiled = stmt.compile(dialect=dialect)
        sql_text = str(compiled)
        params = compiled.params or {}
        if not params:
            return f"{sql_text};"

        ordered_params = _get_ordered_params(compiled, params)
        sql_text = _substitute_ordered_params(sql_text, ordered_params)
        if sql_text != str(compiled):
            return f"{sql_text};"

        sql_result = _substitute_named_params(sql_text, params)
        return f"{sql_result};"


def format_sql_param_value(value: Any) -> str:
    """Convierte un valor Python a su literal SQL."""
    if value is None:
        return "NULL"
    if isinstance(value, bytes):
        return f"0x{value.hex().upper()}"
    if isinstance(value, bool):
        return "1" if value else "0"
    if isinstance(value, (datetime, date, time)):
        return f"'{str(value)}'"
    if isinstance(value, str):
        escaped_value: str = value.replace("'", "''")
        return f"'{escaped_value}'"
    if isinstance(value, (int, float)):
        return str(value)

    string_value: str = str(value)
    escaped_string: str = string_value.replace("'", "''")
    return f"'{escaped_string}'"


__all__: list[str] = [
    "PreSerializedJSON",
    "SqlColumns",
    "SqlRecord",
    "build_override_identity_text_stmt",
    "case_repeated_params",
    "column_targets",
    "compile_stmt_with_binary_support",
    "format_sql_param_value",
    "generate_delete_sql",
    "generate_insert_sql",
    "generate_insert_sql_override_identity",
    "generate_sql_filename",
    "generate_update_sql",
    "exact_numeric_binds",
    "iter_identity_insert_sql",
    "json_passthrough_binds",
    "restore_binary_values",
    "should_wrap_identity_insert",
    "value_binds",
    "wrap_identity_insert_sql",
]
