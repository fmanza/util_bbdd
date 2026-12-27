"""Definición completa de una columna y comparación de tipos (9.8.0).

``column_definition`` une lo que da el ``Inspector`` y lo que da el catálogo; ``render_definition`` la escribe con la
sintaxis de cada motor. La usan el comparador (columnas del destino con diferencias) y ``SqlDiffReporter``.
"""

from __future__ import annotations

import re

from typing import TYPE_CHECKING, Any

from sqlalchemy import types as sqltypes
from sqlalchemy.dialects import mysql, oracle

from ..metadata.model import UNKNOWN_EXPRESSION
from ._ddl import MYSQL_ENGINES, DdlNormalizer
from .models import ColumnDefinition

if TYPE_CHECKING:
    from collections.abc import Mapping

    from ..metadata.model import ColumnMeta

#: Nombre del dialect de SQLAlchemy → motor de la librería.
_ENGINE_OF_DIALECT: dict[str, str] = {"mssql": "sqlserver"}

_ON_UPDATE = re.compile(r"\s+ON\s+UPDATE\s+.*$", re.IGNORECASE | re.DOTALL)
_SERIAL: dict[str, str] = {"integer": "serial", "bigint": "bigserial", "smallint": "smallserial"}

#: Motores en los que ``..`` es un rango (``1..n``). En SQL Server, ``otra..t`` es una tabla de otra base.
_RANGE_ENGINES = frozenset({"postgresql", "oracle"})

#: Tras un literal de PostgreSQL: ``::regclass`` (o ``::text)::regclass``) dice que contiene el nombre de un objeto.
_NAMES_OBJECT = re.compile(r"(?:::text\))?::reg\w+")


def engine_name(inspector: object) -> str:
    """Motor de un ``Inspector`` (``sqlserver``, ``postgresql``…); ``""`` si no se sabe."""
    name: Any = getattr(getattr(inspector, "dialect", None), "name", None)
    if not isinstance(name, str):
        return ""
    if name == "mysql" and getattr(getattr(inspector, "dialect", None), "is_mariadb", False) is True:
        return "mariadb"
    return _ENGINE_OF_DIALECT.get(name, name)


def _hangs(code: str, start: int, engine: str) -> bool:
    """Si lo que empieza en ``start`` cuelga de otro nombre: lleva un punto delante que no es el final de un rango."""
    end = start
    while end and code[end - 1].isspace():
        end -= 1
    before = code[max(0, end - 2) : end]
    return before.endswith(".") and not (before == ".." and engine in _RANGE_ENGINES)


def unqualify(definition: str, schema: str | None, engine: str, to: str = "") -> str:
    """Quita el prefijo del propio schema (``s.``, ``"s".``, ``[s].``, `` `s`. ``).

    ``pg_get_functiondef``, ``OBJECT_DEFINITION`` y otros guardan el nombre calificado del objeto: sin esto, la misma
    vista o routine en dos schemas distintos salía como modificada (H-30).

    Los literales y los comentarios no cambian, salvo el nombre de ``nextval('s.seq'::regclass)`` de PostgreSQL. Tras un
    punto no es un schema propio (``otra_base.s.t``, ``t.s.campo``) y tampoco se toca, salvo en un rango: ``1..s.f()``
    (10.7.0).

    Args:
        definition: Definición, expresión o tipo tal como lo da el catálogo.
        schema: Schema propio; sin él no se cambia nada.
        engine: Motor de ``definition``.
        to: Schema que se escribe en lugar del propio, con la sintaxis de SQL Server; vacío, se quita.
    """
    if not schema or not definition:
        return definition
    name = re.escape(schema)
    double, bracket = re.escape(schema.replace('"', '""')), re.escape(schema.replace("]", "]]"))
    own = rf'(?:"{double}"|\[{bracket}\]|`{name}`|{name})'
    prefix = re.compile(rf'(?<![\w$#@"\]`]){own}\s*\.\s*(?=["\[`\w])', re.IGNORECASE)
    written = f"[{to.replace(']', ']]')}]." if to else ""

    def strip(code: str) -> str:
        return prefix.sub(lambda m: m[0] if _hangs(code, m.start(), engine) else written, code)

    def strip_object_name(token: re.Match[str]) -> str:
        if token[0].startswith("'") and _NAMES_OBJECT.match(token.string, token.end()):
            return f"'{strip(token[0][1:])}"
        return token[0]

    if engine == "postgresql":
        definition = DdlNormalizer.opaque(engine).sub(strip_object_name, definition)
    return DdlNormalizer.map_code(definition, strip, engine)


#: Literales y nombres entre comillas: estos se reconocen para que un ``'`` en un nombre no pase por el de un literal.
#: ``['`` empieza una lista de PostgreSQL (``ARRAY['a']``), no un nombre de SQL Server.
_QUOTED: re.Pattern[str] = re.compile(r"""\[(?!')[^\]]*\]|"[^"]*"|`[^`]*`|'(?:[^']|'')*'""")


def is_unread(text: str) -> bool:
    """Si ``text`` lleva la marca de una expresión que existe pero que el catálogo no deja leer (10.4.0).

    SQL Server la oculta sin permiso ``VIEW DEFINITION``. Dentro de un literal (``'sin <expresión>'``) es texto del usuario.
    """
    return UNKNOWN_EXPRESSION in _QUOTED.sub(lambda m: "" if m[0].startswith("'") else m[0], text)


def _collation(col: Mapping[str, Any], meta: ColumnMeta | None, engine: str) -> str:
    """`` COLLATE x`` con la sintaxis del motor; vacío si es la heredada."""
    collation = getattr(col.get("type"), "collation", None) or (meta.collation if meta else None)
    if not collation:
        return ""
    # SQL Server y MySQL no admiten el nombre entre comillas (error 102); PostgreSQL lo necesita ("C", "es_ES")
    return f' COLLATE "{collation}"' if engine in ("postgresql", "sqlite") else f" COLLATE {collation}"


def type_text(col: Mapping[str, Any], meta: ColumnMeta | None, engine: str, schema: str | None = None) -> str:
    """Tipo nativo de la columna con su intercalación; sin datos del catálogo, el de SQLAlchemy.

    El texto de SQLAlchemy pierde parte del tipo (``ENUM`` sin valores, ``INTEGER`` sin ``UNSIGNED``).
    """
    if meta is None:
        return str(col.get("type", "TEXT"))
    return unqualify(meta.data_type, schema, engine) + _collation(col, meta, engine)


def generated_text(col: Mapping[str, Any], schema: str | None, engine: str, to: str = "") -> str | None:
    """``(expresión) STORED|VIRTUAL|PERSISTED`` de una columna calculada; ``None`` si no lo es."""
    computed = col.get("computed")
    if not isinstance(computed, dict):
        return None
    expression = unqualify(str(computed.get("sqltext", "")), schema, engine, to)
    return f"({expression}) {'STORED' if computed.get('persisted') else 'VIRTUAL'}"


def default_text(col: Mapping[str, Any], engine: str, *, split_on_update: bool = False) -> str:
    """``DEFAULT`` de la columna; ``""`` si no tiene. SQLAlchemy le añade el ``ON UPDATE`` de MySQL/MariaDB."""
    raw = col.get("default")
    if raw is None:
        return ""
    text = str(raw)
    if split_on_update and engine in MYSQL_ENGINES:
        text = DdlNormalizer.map_code(text, lambda code: _ON_UPDATE.sub("", code), engine)
    text = text.strip()
    return "" if text.upper() == "NULL" else text  # Oracle: DEFAULT NULL es la forma de quitarlo


def column_definition(
    col: Mapping[str, Any],
    meta: ColumnMeta | None,
    engine: str,
    *,
    schema: str | None = None,
    check: str | None = None,
    to: str = "",
) -> ColumnDefinition:
    """Definición completa de una columna leída con el ``Inspector`` (``col``) y el catálogo (``meta``).

    ``to``: ver :func:`unqualify`.
    """
    identity: Any = col.get("identity")
    identity = identity if isinstance(identity, dict) else None
    default = unqualify(default_text(col, engine, split_on_update=meta is not None), schema, engine, to).strip()
    column_type = type_text(col, meta, engine, schema)
    kind = meta.identity if meta else None
    if engine == "postgresql" and default.lower().startswith("nextval(") and column_type in _SERIAL:
        # serial: la secuencia se crea con la columna; el DEFAULT a secas nombraría una que no existe en el destino
        column_type, default, kind = _SERIAL[column_type], "", "by default"
    if identity is not None and kind is None:
        kind = "always" if identity.get("always") else "by default"
    return ColumnDefinition(
        column_name=str(col["name"]),
        type=column_type,
        nullable=bool(col.get("nullable", True)),
        default=default if default.upper() not in ("", "NONE") else None,
        identity=kind,
        identity_start=_int(identity, "start"),
        identity_increment=_int(identity, "increment"),
        generated=generated_text(col, schema, engine, to),
        on_update=meta.on_update if meta else None,
        extra=meta.extra if meta else None,
        check=check,
        comment=str(col["comment"]) if isinstance(col.get("comment"), str) and col["comment"] else None,
    )


def _int(identity: Mapping[str, Any] | None, key: str) -> int | None:
    value = (identity or {}).get(key)
    return int(value) if isinstance(value, int) else None


def _identity_sql(d: ColumnDefinition, engine: str) -> str:
    start, step = d.identity_start, d.identity_increment
    if engine in MYSQL_ENGINES:
        return "AUTO_INCREMENT"
    if engine == "sqlserver":
        return f"IDENTITY({1 if start is None else start},{1 if step is None else step})"
    if engine not in ("postgresql", "oracle") or d.type in _SERIAL.values():
        return ""
    options = "" if start is None else f" (START WITH {start} INCREMENT BY {1 if step is None else step})"
    return f"GENERATED {(d.identity or 'by default').upper()} AS IDENTITY{options}"


def render_definition(d: ColumnDefinition, engine: str, *, explicit_null: bool = False) -> str:
    """Tipo y atributos de ``d`` con la sintaxis de ``engine`` (sin el nombre de la columna).

    Args:
        d: Definición de la columna.
        engine: Motor en el que se va a ejecutar.
        explicit_null: Escribir ``NULL`` en las columnas que lo admiten (``MODIFY COLUMN``/``ALTER COLUMN``: sin él,
            el resultado depende de la configuración del servidor).
    """
    null = "NOT NULL" if not d.nullable else ("NULL" if explicit_null else "")
    if d.generated:
        parts = _generated_parts(d, engine, null)
    else:
        default = f"DEFAULT {d.default}" if d.default is not None else ""
        identity = _identity_sql(d, engine) if d.identity else ""
        if engine == "oracle":  # DEFAULT va antes de NOT NULL
            parts = [d.type, identity or default, null]
        elif engine in MYSQL_ENGINES:
            on_update = f"ON UPDATE {d.on_update}" if d.on_update else ""
            # Un TIMESTAMP sin NULL explícito es NOT NULL con explicit_defaults_for_timestamp=OFF
            null = null or ("NULL" if d.type.lower().startswith("timestamp") else "")
            parts = [d.type, null, default, on_update, identity]
        else:
            parts = [d.type, identity, null, "" if identity else default]
    if engine in MYSQL_ENGINES:
        parts += [d.extra or "", f"CHECK {d.check}" if d.check else "", mysql_comment(d.comment)]
    return " ".join(p for p in parts if p)


def _generated_parts(d: ColumnDefinition, engine: str, null: str) -> list[str]:
    generated = d.generated or ""
    if engine == "sqlserver":
        persisted = generated.endswith(" STORED")
        expression = generated.rpartition(" ")[0]
        return ["AS", expression, "PERSISTED" if persisted else "", "NOT NULL" if persisted and not d.nullable else ""]
    # MariaDB no admite NULL/NOT NULL en una columna calculada
    return [d.type, "GENERATED ALWAYS AS", generated, "" if engine == "mariadb" or null == "NULL" else null]


def mysql_comment(comment: str | None) -> str:
    """``COMMENT '…'`` de MySQL/MariaDB, donde la barra invertida también escapa; vacío sin comentario."""
    if not comment:
        return ""
    escaped = comment.replace("\\", "\\\\").replace("'", "''")
    return f"COMMENT '{escaped}'"


# ─── Tipos de motores distintos ───────────────────────────────────────────────

#: Bytes de los enteros de ancho conocido; ``Integer`` a secas son 4.
_INTEGER_WIDTH: tuple[tuple[type[Any], int], ...] = (
    (mysql.TINYINT, 1),
    (mysql.MEDIUMINT, 3),
    (sqltypes.SmallInteger, 2),
    (sqltypes.BigInteger, 8),
)


def _integer_family(t: Any) -> tuple[str, Any, Any]:
    if isinstance(t, mysql.TINYINT) and t.display_width == 1:
        return "boolean", None, None
    width = next((bytes_ for cls, bytes_ in _INTEGER_WIDTH if isinstance(t, cls)), 4)
    return "integer", width, None


def _string_family(t: Any) -> tuple[str, Any, Any]:
    length = getattr(t, "length", None)
    if isinstance(t, sqltypes.Enum):
        return "string", None, None
    return ("text", None, None) if length is None or isinstance(t, sqltypes.Text) else ("string", length, None)


def _numeric_family(t: Any, engine: str) -> tuple[str, Any, Any]:
    precision, scale = t.precision, t.scale
    if engine == "oracle" and scale == 0:  # NUMBER(p,0) es el entero de Oracle
        return "integer", None, None
    return "decimal", precision, (scale or 0) if precision is not None else None


def type_family(t: Any, engine: str) -> tuple[str, Any, Any] | None:
    """Familia, longitud o precisión y escala de un tipo de SQLAlchemy; ``None`` si no se reconoce."""
    if isinstance(t, sqltypes.Boolean):
        return "boolean", None, None
    if isinstance(t, sqltypes.Float):
        return "float", None, None
    if isinstance(t, sqltypes.Numeric):  # antes que Integer: el NUMBER de Oracle es de las dos clases
        return _numeric_family(t, engine)
    if isinstance(t, sqltypes.Integer):
        return ("integer", None, None) if engine == "oracle" else _integer_family(t)
    if isinstance(t, sqltypes.String):
        return _string_family(t)
    simple: tuple[tuple[Any, str], ...] = (
        (sqltypes.Uuid, "uuid"),
        (sqltypes.JSON, "json"),
        (sqltypes.Interval, "interval"),
        (oracle.DATE, "date"),
        (sqltypes.DateTime, "datetime"),
        (sqltypes.Date, "date"),
        (sqltypes.Time, "time"),
    )
    for cls, family in simple:
        if isinstance(t, cls):
            return family, None, None
    if isinstance(t, sqltypes._Binary):  # noqa: SLF001 - base común de BINARY, VARBINARY y LargeBinary
        return "binary", getattr(t, "length", None), None
    return None


def _same_as_oracle_integer(precision: int | None, other: tuple[str, Any, Any]) -> bool | None:
    """Si ``NUMBER(precision,0)`` equivale a un decimal o a un booleano de otro motor; ``None`` si no es ninguno.

    Es a la vez el entero de Oracle, un decimal sin decimales y, con un dígito, su booleano.
    """
    family, other_precision, scale = other
    if family == "decimal":
        return scale in (None, 0) and (None in (precision, other_precision) or precision == other_precision)
    return precision == 1 if family == "boolean" else None


def same_type(source: Any, target: Any, source_engine: str, target_engine: str) -> bool | None:
    """Si dos tipos de motores distintos son equivalentes; ``None`` si alguno no se reconoce.

    Compara familia, longitud y precisión: cada motor escribe el mismo tipo de otra forma (``VARCHAR2(50 CHAR)`` y
    ``character varying(50)``). Lo que un lado no declara no cuenta como diferencia.
    """
    if isinstance(source, str) or isinstance(target, str):  # Inspector simulado
        return str(source) == str(target)
    a, b = type_family(source, source_engine), type_family(target, target_engine)
    if a is None or b is None:
        return None
    for number, family, engine, other in ((source, a[0], source_engine, b), (target, b[0], target_engine, a)):
        if engine == "oracle" and family == "integer":
            same = _same_as_oracle_integer(getattr(number, "precision", None), other)
            if same is not None:
                return same
    if a[0] != b[0]:
        # La DATE de Oracle lleva hora: equivale a un DATE o a un DATETIME del otro lado
        return "oracle" in (source_engine, target_engine) and {a[0], b[0]} == {"date", "datetime"}
    return all(x is None or y is None or x == y for x, y in zip(a[1:], b[1:], strict=True))
