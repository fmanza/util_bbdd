"""Modelos IR (Intermediate Representation) para migración DDL entre motores."""

from __future__ import annotations

from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field, replace
from typing import TYPE_CHECKING, Any, ClassVar, Literal, Self

from ..._core.i18n import Locale, validate_locale
from ...progress import ProgressReporter
from .._warning_texts import translate, translate_items
from .results import (
    ExecutionResult,
    KeptObject,
    LongKey,
    MissingReference,
    ReferenceReason,
    SkippedStatement,
    StatementFailure,
    TargetCheck,
    TargetConflict,
    TextOrigin,
    TextSettings,
    UndoneObject,
    UndoReason,
    UndoResult,
)

if TYPE_CHECKING:
    from ...audit.contracts import AuditSink
    from ...audit.events import AuditEvent
    from ...metadata.table_filter import TableFilter
    from ...progress import CancellationToken, ProgressCallback
    from ..emitters.base import DDLEmitter

WarningSeverity = Literal["INFO", "WARNING", "ERROR"]
WarningCategory = Literal[
    "TYPE",
    "DEFAULT",
    "IDENTIFIER",
    "IDENTIFIER_CASE_COLLISION",
    "AUTO_INCREMENT",
    "FOREIGN_KEY",
    "INDEX",
    "VIEW",
    "ROUTINE",
    "COMMENT",
    "TABLE",
]
"""Qué clase de aviso es (0.21.0; antes iba mezclado con el tipo en ``oracle_type``).

- ``TYPE``: conversión del tipo de una columna (``source_type`` = tipo en el origen).
- ``DEFAULT``: valor por defecto sin traducción fiable (``source_type`` = tipo de la columna).
- ``IDENTIFIER``: nombre truncado al límite del destino.
- ``IDENTIFIER_CASE_COLLISION``: nombres que solo difieren en mayúsculas.
- ``AUTO_INCREMENT``: autoincrementales, secuencias e identidades (``source_type`` = tipo de la PK si aplica).
- ``FOREIGN_KEY``: claves foráneas (acciones no soportadas, FK aplazadas).
- ``INDEX``: índices (p. ej. renombrados por colisión de nombre en el schema).
- ``VIEW``: vistas (reescritura, construcciones sin traducción, definición no disponible).
- ``ROUTINE``: procedimientos, funciones y packages.
- ``COMMENT``: comentario de tabla o columna recortado al límite del destino, o de vista que el destino no admite.
- ``TABLE``: problemas de la tabla en conjunto (p. ej. sin columnas activas).
"""

WarningCode = Literal[
    "COLUMN_OMITTED",
    "AUTO_INCREMENT_NO_SEQUENCE",
    "FK_DEFERRED",
    "FK_OUTSIDE_FILTER",
    "FK_RENAMED",
    "FK_ON_UPDATE_IGNORED",
    "FK_ON_DELETE_IGNORED",
    "FK_TYPE_ALIGNED",
    "FK_TYPE_UNRESOLVED",
    "FK_TARGET_NOT_UNIQUE",
    "VIEW_PASSTHROUGH",
    "VIEW_NOT_REWRITTEN",
    "VIEW_REWRITTEN",
    "VIEW_ORACLE_SEMANTICS",
    "VIEW_HIERARCHY",
    "VIEW_EXTERNAL_REFERENCE",
    "VIEW_HEADER_COLUMNS",
    "VIEW_DEFINITION_UNAVAILABLE",
    "VIEW_MANUAL_REVIEW",
    "VIEW_LEXICAL_REWRITE",
    "VIEW_USER_PSEUDOCOLUMN",
    "ROUTINE_PASSTHROUGH",
    "ROUTINE_NO_BODY",
    "ROUTINE_PACKAGE_MEMBER",
    "COMMENT_TRUNCATED",
    "VIEW_COMMENT_UNSUPPORTED",
    "TABLE_NO_COLUMNS",
    "INDEX_EXPRESSION_SKIPPED",
    "TYPE_OVERRIDDEN",
    "TYPE_CHOICE_AVAILABLE",
    "ORACLE_LENGTH_EXCEEDED",
    "TYPE_ROW_SIZE_TEXT",
    "TABLE_ROW_TOO_LARGE",
    "CHECK_SKIPPED",
    "GENERATED_COLUMN_FLATTENED",
    "COLLATION_LOST",
    "IDENTITY_SEED_LOST",
    "ON_UPDATE_LOST",
    "DEFAULT_EXPRESSION_SKIPPED",
    "INDEX_PREDICATE_TRANSLATED",
    "INDEX_PREDICATE_LOST",
    "INDEX_METHOD_LOST",
    "INDEX_PREFIX_LOST",
    "INDEX_INCLUDE_LOST",
    "TEXT_KEY_UNSUPPORTED",
    "TIME_RANGE_REDUCED",
    "PRECISION_REDUCED",
    "AUTO_INCREMENT_LOST",
    "CONSTRAINT_DISABLED_IN_SOURCE",
]
"""Subtipo estable de un aviso dentro de su categoría (0.22.0, E1).

Para filtrar avisos en código: ``target_type`` guarda un tipo, un nombre **o** una etiqueta legible según el caso
(``"VIEW (reescrita)"``, ``"(no body)"``…), y esas etiquetas pueden cambiar de texto. Todos los avisos llevan código
salvo los de las categorías ``TYPE``, ``DEFAULT``, ``IDENTIFIER``, ``IDENTIFIER_CASE_COLLISION``, ``INDEX`` y
``AUTO_INCREMENT`` cuyo ``target_type`` es el tipo o el nombre en el destino (``tests/unit/migrate/test_warning_codes.py``).

- ``COLUMN_OMITTED`` (``TYPE``): columna sin equivalente en el destino (``ROWID``), omitida.
- ``AUTO_INCREMENT_NO_SEQUENCE`` (``AUTO_INCREMENT``): Oracle destino sin ``SEQUENCE``/``TRIGGER`` para el autoincremental.
- ``FK_DEFERRED`` (``FOREIGN_KEY``): FK de un ciclo, añadida con ``ALTER TABLE`` al final.
- ``FK_OUTSIDE_FILTER`` (``FOREIGN_KEY``): FK hacia una tabla que ``table_filter`` deja fuera del plan, añadida con
  ``ALTER TABLE`` al final; la tabla referenciada debe existir ya en el destino (``target_type`` = esa tabla; 5.9.0).
- ``FK_RENAMED`` (``FOREIGN_KEY``): FK con otro nombre, porque en el destino ya lo usa otra restricción (10.8.0).
- ``FK_ON_UPDATE_IGNORED`` (``FOREIGN_KEY``): ``ON UPDATE`` sin equivalente en Oracle o, en SQL Server, que cerraría un
  ciclo o repetiría una tabla en la cascada (error 1785; 11.2.0).
- ``FK_ON_DELETE_IGNORED`` (``FOREIGN_KEY``): ``ON DELETE SET DEFAULT`` sin equivalente en Oracle (11.1.0) o, en SQL
  Server, ``ON DELETE`` que cerraría un ciclo o repetiría una tabla en la cascada (error 1785; 11.2.0).
- ``FK_TYPE_ALIGNED`` (``FOREIGN_KEY``, ``INFO``): la columna FK toma el tipo destino de la columna que referencia
  (``target_type`` = ese tipo; 4.3.0).
- ``FK_TYPE_UNRESOLVED`` (``FOREIGN_KEY``, ``ERROR``): la columna FK no puede tomar el tipo de la referenciada
  (inexistente, omitida o dos referencias de tipos distintos; 4.3.0).
- ``FK_TARGET_NOT_UNIQUE`` (``FOREIGN_KEY``, ``ERROR``): la FK apunta a columnas que no son clave primaria ni única. Solo
  lo admiten MariaDB y MySQL hasta la 8.0; el destino rechazaría la tabla (10.7.0).
- ``VIEW_PASSTHROUGH``: vista copiada sin reescribir por la estrategia ``"passthrough"`` (o sin sqlglot).
- ``VIEW_NOT_REWRITTEN``: vista sin traducción fiable, copiada sin reescribir (el motivo va en ``message``).
- ``VIEW_REWRITTEN``: vista reescrita con sqlglot (``INFO``, revisar la semántica).
- ``VIEW_ORACLE_SEMANTICS``: cadena vacía y ``NULL`` en Oracle.
- ``VIEW_HIERARCHY``: ``CONNECT BY`` convertido en CTE recursiva.
- ``VIEW_EXTERNAL_REFERENCE``: la vista usa objetos fuera del schema migrado.
- ``VIEW_HEADER_COLUMNS``: vista de SQL Server con columnas en la cabecera.
- ``VIEW_DEFINITION_UNAVAILABLE``: definición no disponible (``WITH ENCRYPTION`` o sin permiso).
- ``VIEW_MANUAL_REVIEW``: construcción de Oracle que la reescritura léxica no traduce.
- ``VIEW_LEXICAL_REWRITE``: sustitución léxica de una función de Oracle (``target_type`` = sustituta).
- ``VIEW_USER_PSEUDOCOLUMN``: pseudocolumna ``USER`` sustituida (``target_type`` = función destino).
- ``ROUTINE_PASSTHROUGH``: rutina copiada sin reescribir su cuerpo (``target_type`` = tipo de rutina).
- ``ROUTINE_NO_BODY``: rutina sin cuerpo disponible.
- ``ROUTINE_PACKAGE_MEMBER``: miembro de un PACKAGE de Oracle.
- ``COMMENT_TRUNCATED`` (``COMMENT``): comentario recortado al límite del destino.
- ``VIEW_COMMENT_UNSUPPORTED`` (``COMMENT``): comentario de vista que MySQL/MariaDB no guardan.
- ``TABLE_NO_COLUMNS`` (``TABLE``, ``ERROR``): tabla sin columnas activas.
- ``INDEX_EXPRESSION_SKIPPED`` (``INDEX``): índice sobre expresiones que no se migra (crearlo a mano).
- ``TYPE_OVERRIDDEN`` (``TYPE``, ``INFO``): tipo destino elegido con ``type_overrides`` o ``column_overrides``.
- ``TYPE_CHOICE_AVAILABLE`` (``TYPE``, ``INFO``): columna con alternativas para ``column_overrides`` en ``proposals``.
- ``ORACLE_LENGTH_EXCEEDED`` (``TYPE``, ``WARNING``; 9.2.0): longitud de texto o binario que no cabe en el tipo en línea
  de Oracle (``VARCHAR2``, ``NVARCHAR2``, ``CHAR``, ``NCHAR``, ``RAW``); ``target_type`` es el tipo que cabe (otro en
  línea o un LOB) y ``proposals`` el que tendría con ``oracle_max_string_size=32767`` si así no fuera LOB.
- ``TYPE_ROW_SIZE_TEXT`` (``TYPE``, ``WARNING``; 9.3.0): columna de texto o binario de MariaDB/MySQL pasada a
  ``TEXT``/``BLOB`` porque la fila no cabía (65535 bytes o la página de InnoDB; ``mariadb_row_size="fit"``).
- ``TABLE_ROW_TOO_LARGE`` (``TABLE``; 9.3.0): fila de MariaDB/MySQL que no cabe; ``CREATE TABLE`` fallará con el error
  1118. ``ERROR``, salvo el límite de página con ``mariadb_row_size="warn"`` (``WARNING``); con ``"warn"``,
  ``proposals`` son las columnas que ``"fit"`` pasaría a ``TEXT``/``BLOB``.

Lo que el plan no lleva al destino (9.7.0). Un aviso ``WARNING`` por tabla y código, con ``column=None``; los elementos
afectados van en ``proposals``:

- ``CHECK_SKIPPED`` (``TABLE``): restricciones ``CHECK`` cuya expresión no se traduce.
- ``GENERATED_COLUMN_FLATTENED`` (``TABLE``): columnas calculadas cuya fórmula no se traduce y que pasan a columnas
  normales.
- ``COLLATION_LOST`` (``TABLE``): intercalación propia de una columna; toma la del destino.
- ``AUTO_INCREMENT_LOST`` (``AUTO_INCREMENT``): autoincremental que pasa a columna normal porque el destino solo admite uno
  por tabla (11.2.0).
- ``CONSTRAINT_DISABLED_IN_SOURCE`` (``TABLE``): claves primarias, ``CHECK`` y FK desactivadas
  o sin validar en el origen que se crean activas (11.2.0).
- ``IDENTITY_SEED_LOST`` (``AUTO_INCREMENT``): inicio o incremento que MySQL/MariaDB no admiten.
- ``ON_UPDATE_LOST`` (``DEFAULT``): ``ON UPDATE CURRENT_TIMESTAMP`` de MySQL/MariaDB.
- ``PRECISION_REDUCED`` (``TYPE``): columnas con menos fracciones de segundo o menos cifras en el destino (11.1.0).
- ``DEFAULT_EXPRESSION_SKIPPED`` (``DEFAULT``): valor por defecto sin equivalente, omitido.
- ``INDEX_PREDICATE_TRANSLATED`` (``INDEX``, ``INFO``): condición de un índice parcial reescrita para el destino.
- ``INDEX_PREDICATE_LOST`` (``INDEX``): condición sin equivalente. El índice único no se crea (queda comentado) y el no
  único se crea sobre toda la tabla.
- ``INDEX_METHOD_LOST`` (``INDEX``): índice ``FULLTEXT``, ``GIN``, ``BITMAP``… que pasa a un índice normal.
- ``INDEX_PREFIX_LOST`` (``INDEX``): prefijo de MySQL/MariaDB (``c(10)``); se indexa la columna entera.
- ``INDEX_INCLUDE_LOST`` (``INDEX``): columnas ``INCLUDE`` en un destino que no las tiene.
- ``TEXT_KEY_UNSUPPORTED`` (``TYPE``): texto largo, binario largo, JSON o XML en una clave o un índice, que el destino
  no admite: esa sentencia fallará.
- ``TIME_RANGE_REDUCED`` (``TYPE``): ``TIME`` de MySQL/MariaDB (de -838 a 838 horas) hacia una hora del día o, con
  fracciones de segundo, hacia un texto de Oracle donde no caben todos los valores (11.2.0).
"""


@dataclass(frozen=True, slots=True)
class MigrationWarning:
    """Aviso generado durante la planificación o la emisión del DDL.

    Attributes:
        table: Tabla, vista o rutina afectada.
        column: Columna afectada, si la hay.
        category: Clase de aviso (:data:`WarningCategory`).
        target_type: Tipo, nombre o etiqueta en el destino (depende de la categoría): el tipo destino en ``TYPE``, el
            nombre nuevo en ``IDENTIFIER``, una etiqueta legible en el resto. Para filtrar, usar ``category`` y ``code``.
        message: Explicación legible.
        severity: ``INFO``, ``WARNING`` o ``ERROR`` (un ``ERROR`` impide ``MigrationPlan.execute``).
        source_type: Tipo de datos en el origen, cuando el aviso trata de uno (``TYPE``, ``DEFAULT``, ``AUTO_INCREMENT``).
        proposals: Alternativas propuestas.
        code: Subtipo estable del aviso (:data:`WarningCode`, 0.22.0); ``None`` en los de tipos e identificadores,
            salvo ``TYPE_OVERRIDDEN`` (tipo destino elegido con ``type_overrides`` o ``column_overrides``, 6.0.0),
            ``TYPE_CHOICE_AVAILABLE`` (columna con alternativas para ``column_overrides`` en ``proposals``, 9.1.0) y
            ``ORACLE_LENGTH_EXCEEDED`` (longitud que no cabe en el tipo en línea de Oracle, 9.2.0).
    """

    table: str
    column: str | None
    category: WarningCategory
    target_type: str
    message: str
    severity: WarningSeverity = "WARNING"
    source_type: str | None = None
    proposals: tuple[str, ...] = ()
    code: WarningCode | None = None

    def localized(self, locale: Locale = "es") -> str:
        """``message`` en ``locale`` (10.0.0). Sirve también para los avisos de un plan guardado.

        Los datos del origen (nombres, tipos, SQL) y los errores de otros programas no se traducen. Un ``message`` que no
        escribió la librería se devuelve tal cual.

        Raises:
            ValueError: ``locale`` no soportado.

        Example:
            >>> warning = MigrationWarning("t", "c", "TYPE", "BIGINT", "BIT mapeado a BIGINT")
            >>> warning.localized("en")
            'BIT mapped to BIGINT'
        """
        return translate(self.message, validate_locale(locale))

    def translated(self, locale: Locale) -> MigrationWarning:
        """Copia del aviso con ``message``, ``target_type`` y ``proposals`` en ``locale`` (10.0.0).

        Raises:
            ValueError: ``locale`` no soportado.
        """
        if validate_locale(locale) == "es":
            return self
        # En un aviso IDENTIFIER, target_type es el nombre nuevo del objeto, no una etiqueta.
        target = self.target_type if self.category == "IDENTIFIER" else translate(self.target_type, locale)
        proposals = tuple(translate_items(proposal, locale) for proposal in self.proposals)
        return replace(self, message=translate(self.message, locale), target_type=target, proposals=proposals)


@dataclass(slots=True)
class CanonicalColumn:
    """Representación canónica de una columna durante la migración.

    ``source_type`` es el tipo de la columna en el motor origen (hasta 0.20.0 se llamaba ``oracle_type``).
    """

    name: str
    original_name: str
    source_type: str
    target_type: str
    nullable: bool
    default: str | None
    comment: str
    ordinal: int
    auto_increment: bool = False
    is_primary_key: bool = False
    char_length: int | None = None
    precision: int | None = None
    scale: int | None = None
    warnings: list[MigrationWarning] = field(default_factory=list)
    ddl_comment: str | None = None
    omit: bool = False
    #: Decimales de segundo de las columnas de fecha y hora del origen (``DATETIME(3)`` → 3); ``None`` en el resto.
    #: Lo usan ``MigrationPlanner(type_overrides=...)`` y el ``TIMESTAMP(n)`` de MariaDB/MySQL → Oracle (6.0.0).
    fractional_precision: int | None = None
    #: Entero ``UNSIGNED`` de MariaDB/MySQL (9.1.0, TY-05): los destinos sin enteros sin signo toman un tipo mayor.
    unsigned: bool = False
    #: Ancho de visualización de un entero de MariaDB/MySQL (``tinyint(1)`` → 1; 9.1.0, TY-13 B1). Elige las
    #: alternativas de ``TINYINT(1)`` en lugar de las de ``TINYINT``.
    display_width: int | None = None
    #: Valores de un ``ENUM``/``SET`` de MariaDB/MySQL, en el orden declarado (9.2.0, TY-13 B6); ``None`` en el resto.
    enum_values: list[str] | None = None
    #: Valores que admite la columna en el destino: el emitter añade ``CHECK (columna IN (...))`` (9.2.0). Lo fija la
    #: alternativa ``... CHECK`` de un ``ENUM`` (``type_overrides``/``column_overrides``); ``None``: sin ``CHECK``.
    check_values: list[str] | None = None
    #: Primer valor e incremento de un autoincremental, si el catálogo los da; ``None``: 1 (9.7.0).
    identity_start: int | None = None
    identity_increment: int | None = None
    #: Lo que el origen declara en la columna y el tipo no recoge (9.7.0): fórmula de una columna calculada, expresión
    #: ``ON UPDATE`` (MySQL/MariaDB) e intercalación distinta de la del schema.
    generated: str | None = None
    #: Fórmula de la columna calculada en el dialecto destino; ``None``: pasa a columna normal, con aviso (9.7.0).
    target_generated: str | None = None
    on_update: str | None = None
    collation: str | None = None


@dataclass(slots=True)
class CanonicalCheck:
    """Restricción ``CHECK`` (9.7.0). Solo se emite si el planificador ha traducido su expresión."""

    name: str
    expression: str
    #: Expresión en el dialecto destino; ``None``: sin equivalente (aviso ``CHECK_SKIPPED``).
    target_expression: str | None = None
    #: Nombre en el destino; ``None``: lo pone el motor (el del origen se repite en el plan o es automático).
    target_name: str | None = None
    #: Desactivada o sin validar en el origen (:class:`~util_bbdd.metadata.model.CheckMeta`): en el destino se crea
    #: activa, con aviso (11.2.0).
    disabled: bool = False
    validated: bool = True


@dataclass(slots=True)
class CanonicalIndex:
    """Representación canónica de un índice."""

    name: str
    original_name: str
    columns: list[str]
    unique: bool
    #: Columnas ``INCLUDE``; por columna de ``columns``, si es descendente (vacío: ninguna) (9.7.0).
    include: list[str] = field(default_factory=list)
    descending: list[bool] = field(default_factory=list)
    #: Condición de un índice parcial: del origen al extraerlo y del destino en el plan (9.7.0).
    predicate: str | None = None
    #: Método del origen (``btree``, ``FULLTEXT``…) y longitud de prefijo por columna (vacío: sin prefijos) (9.7.0).
    method: str | None = None
    prefix_lengths: list[int] = field(default_factory=list)
    #: No se crea: el índice único parcial sin condición equivalente sale comentado en el script (9.7.0).
    skipped: bool = False
    #: ``False``: lo mantiene una ``UNIQUE`` de Oracle que no ha comprobado las filas que ya había (11.2.0).
    validated: bool = True


@dataclass(slots=True)
class CanonicalFK:
    """Representación canónica de una foreign key."""

    name: str
    original_name: str
    columns: list[str]
    ref_table: str
    ref_columns: list[str]
    on_delete: str
    on_update: str
    #: Se emite con ``ALTER TABLE`` al final del script: la tabla referenciada está fuera del schema migrado o (5.9.0,
    #: con ``outside_filter``) fuera del filtro de tablas del plan.
    is_external: bool = False
    #: La tabla referenciada es del schema pero ``table_filter`` la deja fuera del plan (5.9.0).
    outside_filter: bool = False
    #: Schema de la tabla referenciada en el origen; no va en el SQL. ``None`` en planes anteriores a 10.0.0.
    ref_schema: str | None = None
    #: Desactivada o sin validar en el origen (:class:`~util_bbdd.metadata.model.CheckMeta`): en el destino se crea
    #: activa, con aviso (11.2.0).
    disabled: bool = False
    validated: bool = True


@dataclass(slots=True)
class CanonicalTable:
    """Representación canónica de una tabla durante la migración."""

    name: str
    original_name: str
    schema: str
    columns: list[CanonicalColumn]
    primary_key: list[str]
    indexes: list[CanonicalIndex]
    foreign_keys: list[CanonicalFK]
    comment: str
    warnings: list[MigrationWarning]
    #: Restricciones ``CHECK`` del origen (9.7.0).
    checks: list[CanonicalCheck] = field(default_factory=list)
    #: Como :attr:`CanonicalCheck.disabled` y ``validated``; solo Oracle (11.2.0).
    primary_key_disabled: bool = False
    primary_key_validated: bool = True


@dataclass(slots=True)
class CanonicalView:
    """Representación canónica de una vista durante la migración.

    El campo ``query`` contiene el SELECT reescrito con sustituciones
    best-effort (SYSDATE, NVL, hints Oracle, FROM DUAL, prefijos de schema).
    Constructs que requieren revisión manual generan MigrationWarning con
    severity="WARNING" y se dejan sin modificar en el SQL.
    """

    name: str
    original_name: str
    schema: str
    query: str
    columns: list[str]
    comment: str
    warnings: list[MigrationWarning]


@dataclass(slots=True)
class CanonicalRoutine:
    """Representación canónica de una rutina (PROCEDURE/FUNCTION) durante la migración.

    El campo ``body`` contiene el cuerpo DDL verbatim del motor origen.
    Constructs que requieren revisión manual generan MigrationWarning con
    severity="WARNING". Si body no está disponible se emite un stub.
    Los miembros de PACKAGE Oracle se marcan con ``is_package_member=True``;
    sólo se emite un comentario DDL para ellos.
    """

    name: str
    original_name: str
    schema: str
    routine_type: str
    body: str
    return_type: str
    comment: str
    warnings: list[MigrationWarning]
    is_package_member: bool = False
    package_name: str | None = None


@dataclass
class MigrationPlan:
    """Plan de migración ejecutable: contiene tablas transformadas, warnings y configuración."""

    tables: list[CanonicalTable]
    warnings: list[MigrationWarning]
    source_schema: str
    source_engine: str
    target_engine: str
    emitter: DDLEmitter = field(repr=False)
    views: list[CanonicalView] = field(default_factory=list)
    routines: list[CanonicalRoutine] = field(default_factory=list)
    #: Filtro de tablas y vistas con el que se planificó (``MigrationPlanner.plan(table_filter=...)``, 5.9.0).
    table_filter: TableFilter | None = None
    #: Tablas que el filtro deja fuera unidas por FK a alguna del plan, sin excluir expresamente (5.9.0).
    frontier: list[str] = field(default_factory=list)
    #: Tipos destino elegidos por tipo origen (``MigrationPlanner(type_overrides=...)``, 6.0.0), ya validados.
    type_overrides: dict[str, str] = field(default_factory=dict)
    #: Tipos destino elegidos por columna (``MigrationPlanner(column_overrides=...)``, 9.1.0), ya validados.
    column_overrides: dict[str, str] = field(default_factory=dict)

    #: Identificador y versión del formato de :meth:`to_dict`. La versión sube solo si un lector de la anterior dejaría
    #: de entenderlo (campo renombrado o quitado, valor con otro significado); añadir un campo opcional no la sube.
    FORMAT: ClassVar[str] = "util_bbdd.migration_plan"
    FORMAT_VERSION: ClassVar[int] = 1

    def to_dict(self) -> dict[str, Any]:
        """Serializa el plan a tipos JSON para guardarlo, revisarlo y ejecutarlo después sin volver a planificar.

        Guarda ``format``, ``format_version``, los motores y el schema, las opciones del emitter, las tablas, vistas,
        rutinas y avisos (también los que descubre la emisión, porque emite antes de leerlos) y ``statements_sha256``,
        el SHA-256 de :meth:`emit_statements` (ver :meth:`statements_sha256`).

        Returns:
            Diccionario serializable con ``json.dumps``.

        Raises:
            TypeError: El emitter no es el de util_bbdd para ``target_engine`` (un plan construido a mano con otro).

        Example:
            >>> import json
            >>> data = json.loads(json.dumps(plan.to_dict()))  # doctest: +SKIP
            >>> MigrationPlan.from_dict(data).emit_statements() == plan.emit_statements()  # doctest: +SKIP
            True
        """
        from ._serialization import dump_plan

        return dump_plan(self, self.FORMAT, self.FORMAT_VERSION)

    @classmethod
    def from_dict(cls, data: Any) -> Self:
        """Reconstruye un plan escrito por :meth:`to_dict`, listo para :meth:`execute`.

        Vuelve a emitir las sentencias y comprueba que su SHA-256 es el ``statements_sha256`` guardado: el plan
        reconstruido ejecuta exactamente lo que se revisó. Un plan guardado con otra versión de util_bbdd que emita
        otro DDL no se acepta (hay que volver a planificar). Se ignoran las claves que no son campos.

        ``statements_sha256`` viaja con los datos: detecta un cambio de versión o un error de copia, no una
        manipulación (quien edite el fichero puede recalcularlo). Si el fichero no es de confianza, guarda el hash
        aparte y compáralo con el de :meth:`statements_sha256` del plan reconstruido antes de ejecutar.

        Args:
            data: Diccionario de :meth:`to_dict` (p. ej. leído con ``json.load``).

        Returns:
            El plan reconstruido.

        Raises:
            MigrationPlanValidationError: ``format`` o ``format_version`` desconocidos, un campo ausente o de otro tipo
                (con su ruta: ``tables[2].columns[0].nullable``), opciones del emitter inválidas o
                ``statements_sha256`` distinto.
        """
        from ._serialization import load_plan

        return load_plan(cls, data, cls.FORMAT, cls.FORMAT_VERSION)

    def statements_sha256(self) -> str:
        """SHA-256 (hex) de :meth:`emit_statements`, con las sentencias separadas por un carácter NUL.

        Identifica el DDL que ejecutaría :meth:`execute`: dos planes con el mismo hash envían las mismas sentencias.
        """
        from ._serialization import statements_sha256

        return statements_sha256(self.emit_statements())

    def fingerprint(self) -> str:
        """Huella del plan (7.1.0, util_bbdd_web G66): la de :meth:`statements_sha256`, el DDL que se ejecutaría.

        Mismo nombre que :meth:`util_bbdd.dump.DumpPlan.fingerprint` para tratar todos los planes igual. Estable
        entre versiones menores mientras el DDL emitido no cambie (un cambio del emitter sí la cambia, como a
        ``statements_sha256``).
        """
        return self.statements_sha256()

    def emit_ddl(self) -> str:
        """Genera el script DDL completo para el motor destino.

        Incluye tablas (con índices y FKs), vistas y rutinas. Algunos emisores
        descubren warnings solo durante la emisión (p.ej. un DEFAULT con forma de
        función no reconocida, MIG-03); ``self.warnings`` se actualiza con ellos
        tras generar el DDL.
        """
        ddl = self.emitter.emit(self.tables, self.views, self.routines)
        self._sync_warnings_from_tables()
        return ddl

    def emit_statements(self) -> list[str]:
        """Genera la lista de sentencias DDL individuales (sin ';').

        Incluye tablas (con índices y FKs), vistas y rutinas. Algunos emisores
        descubren warnings solo durante la emisión (p.ej. un DEFAULT con forma de
        función no reconocida, MIG-03); ``self.warnings`` se actualiza con ellos
        tras generar las sentencias.
        """
        statements = self.emitter.emit_statements(self.tables, self.views, self.routines)
        self._sync_warnings_from_tables()
        return statements

    def _sync_warnings_from_tables(self) -> None:
        """Incorpora a ``self.warnings`` los warnings nuevos que la emisión haya
        añadido a ``col.warnings``/``table.warnings`` (generados en fase de
        emisión, no de transformación, por lo que no estaban en el plan original).
        También los de ``view.warnings`` (comentarios de vistas, E2 0.22.0).
        Idempotente: no duplica warnings ya presentes.
        """
        seen = {repr(warning) for warning in self.warnings}  # ``proposals`` puede ser una lista: no vale como clave
        for warning in self._emitted_warnings():
            key = repr(warning)
            if key not in seen:
                seen.add(key)
                self.warnings.append(warning)

    def _emitted_warnings(self) -> Iterator[MigrationWarning]:
        """Warnings de vistas, tablas y columnas, en ese orden (cada tabla seguida de sus columnas)."""
        for view in self.views:
            yield from view.warnings
        for table in self.tables:
            yield from table.warnings
            for col in table.columns:
                yield from col.warnings

    def execute(
        self,
        target_connection: Any,
        *,
        audit_sink: AuditSink | None = None,
        dry_run: bool = False,
        stop_on_error: bool = True,
        skip_missing_references: bool = False,
        on_progress: ProgressCallback | None = None,
        cancel_token: CancellationToken | None = None,
    ) -> ExecutionResult:
        """Ejecuta el DDL generado contra el motor destino.

        Las sentencias se aplican una a una, con ``commit`` tras cada una, por **una sola** conexión (el
        ``SET search_path`` de ``pg_schema`` afecta a las siguientes). Las sentencias que solo contienen comentarios
        (rutinas sin cuerpo, miembros de PACKAGE) no se envían.

        **No es atómico**: en MySQL, MariaDB y Oracle cada sentencia DDL confirma por sí misma (no hay forma de
        deshacerla), y en PostgreSQL y SQL Server se confirma tras cada una para que el comportamiento sea el mismo.
        Si una falla, las anteriores quedan aplicadas. Antes de ejecutar, :meth:`check_target` detecta los objetos que
        ya existen en el destino y ``dry_run=True`` comprueba todo lo demás sin enviar nada.

        Args:
            target_connection: ``SyncDatabaseManager`` del motor destino (o un ``Engine`` de SQLAlchemy). Un objeto
                que solo ofrezca ``execute_custom_one(sql, params)`` se usa sentencia a sentencia con ese método. No se
                usa con ``dry_run=True``.
            audit_sink: Destino opcional del rastro de auditoría (:mod:`util_bbdd.audit`): los avisos del plan, un
                evento ``statement`` por sentencia (posición, primera línea, duración, error) y un evento ``run`` de
                cierre, todos con el mismo ``run_id``. Si el plan está bloqueado por avisos ``ERROR`` se registran los
                avisos y el ``run`` fallido. Un fallo al escribir en el destino no interrumpe la ejecución (se
                registra como ERROR). ``None`` (por defecto): sin rastro, como siempre.
            dry_run: ``True``: comprueba el plan (avisos ``ERROR``) y emite las sentencias sin conectar con el destino;
                el resultado las lista con ``applied=0`` y el ``run`` de auditoría lleva ``operation="DRY_RUN"`` (4.3.0).
            stop_on_error: ``True`` (por defecto): la primera sentencia que falla detiene la ejecución y lanza la
                excepción. ``False``: se registra en ``ExecutionResult.failures`` y se sigue con la siguiente (4.3.0).
            skip_missing_references: ``True``: comprueba antes de empezar las claves foráneas a tablas que el plan no
                crea y no envía las que el destino no puede crear (las de ``TargetCheck.missing_references``); quedan
                en ``ExecutionResult.skipped`` y ``pending_sql``. Con ``dry_run`` no se comprueba nada (10.0.0).
            on_progress: Recibe los ``ProgressEvent`` de la operación ``"migrate"``, fase ``"statements"``: ``0`` de N
                al empezar y uno por sentencia (aplicada, fallida u omitida), con su primera línea (4.3.0). Con
                ``dry_run`` solo el ``0`` de N.
            cancel_token: Parada cooperativa entre sentencias (4.3.0): se comprueba antes de enviar cada una y lanza
                ``OperationCancelledError``, con el ``ExecutionResult`` hasta entonces en ``result`` (10.0.0). Las
                sentencias anteriores **quedan aplicadas** (el DDL no se deshace); el ``run`` de auditoría queda ``failed`` con ``error_type="OperationCancelledError"``.

        Returns:
            ``ExecutionResult`` con las sentencias, las aplicadas y las que fallaron (4.3.0; antes ``None``).

        Raises:
            ValueError: Si el plan tiene uno o más warnings de severidad ``ERROR``
                (``self.error_count > 0``). No hay flag de override: resuelve los
                errores del plan (revisa ``self.warnings``) antes de ejecutar, o usa
                ``emit_ddl()``/``emit_statements()`` para inspeccionar el DDL sin ejecutarlo.
            OperationCancelledError: ``cancel_token`` cancelado antes de una sentencia.
            MigrationStatementError: Si una sentencia falla con ``stop_on_error=True`` (subclase de
                ``DatabaseOperationError``, la que se lanzaba hasta 4.2.0): ``position``, ``statement`` y ``result``.
                Las anteriores quedan aplicadas. Con un objeto de ``execute_custom_one`` se relanza el error original
                con una nota (``add_note``) que dice qué sentencia falló.

        Examples:
            >>> from util_bbdd.audit import MemoryAuditSink
            >>> sink = MemoryAuditSink()
            >>> plan.execute(target_manager, audit_sink=sink)  # doctest: +SKIP
            >>> [e.status for e in sink.events() if e.kind == "run"]  # doctest: +SKIP
            ['ok']
            >>> plan.execute(None, dry_run=True).total  # doctest: +SKIP
            42
        """
        recorder = None
        if audit_sink is not None:
            from .._audit_events import MigrationAuditRecorder

            recorder = MigrationAuditRecorder(audit_sink, self)
        if self.error_count > 0:
            error_messages = "; ".join(w.message for w in self.warnings if w.severity == "ERROR")
            blocked = ValueError(
                f"No se puede ejecutar el plan de migración: {self.error_count} warning(s) de "
                f"severidad ERROR sin resolver ({error_messages}). Revisa `plan.warnings` antes de "
                "ejecutar, o usa `emit_ddl()`/`emit_statements()` para inspeccionar el DDL generado "
                "sin ejecutarlo."
            )
            if recorder is not None:
                recorder.warnings()
                recorder.finish(total=0, error=blocked, dry_run=dry_run)
            raise blocked
        from .._execution import StatementRunner, skipped_positions
        from .._statements import first_sql_line, has_sql

        progress = ProgressReporter("migrate", on_progress, cancel_token)

        def on_statement(
            position: int, total: int, statement: str, elapsed_s: float, error: BaseException | None
        ) -> None:
            if recorder is not None:
                recorder.statement(position, total, statement, elapsed_s, error)
            progress.emit("statements", position, total, first_sql_line(statement))

        def on_skipped(position: int, total: int, statement: str) -> None:
            if recorder is not None:
                recorder.skipped(position, total, statement)
            progress.emit("statements", position, total, first_sql_line(statement))

        statements: list[str] = []
        failed = 0
        # La emisión va dentro del try: si un emisor falla, también queda el run de cierre (audit-code 2026-10-02c, 2).
        try:
            statements = [stmt.strip() for stmt in self.emit_statements() if has_sql(stmt)]
            if recorder is not None:
                recorder.warnings()  # después de emitir: incluye los avisos que descubre la emisión
            if dry_run:
                progress.emit("statements", 0, len(statements))
                result = ExecutionResult(tuple(statements), dry_run=True)
            else:
                missing = self._missing_references(target_connection) if skip_missing_references else ()
                runner = StatementRunner(
                    self,
                    statements,
                    skip=skipped_positions(self, statements, missing),
                    stop_on_error=stop_on_error,
                    progress=progress,
                    on_statement=on_statement,
                    on_skipped=on_skipped,
                )
                progress.emit("statements", 0, len(statements))
                runner.run(target_connection)
                result, failed = runner.result(), runner.failed
        except Exception as error:
            if recorder is not None:
                recorder.finish(total=len(statements), error=error, dry_run=dry_run)
            raise
        if recorder is not None:
            recorder.finish(total=len(statements), error=None, failed=failed, dry_run=dry_run)
        return result

    def undo(
        self,
        target_connection: Any,
        positions: Iterable[int],
        *,
        dry_run: bool = False,
        audit_sink: AuditSink | None = None,
        on_progress: ProgressCallback | None = None,
        cancel_token: CancellationToken | None = None,
    ) -> UndoResult:
        """Borra del destino lo que creó una ejecución de este plan (10.0.0).

        Solo borra tablas, vistas y secuencias cuya sentencia de creación está en ``positions``. Una tabla se queda si
        tiene filas, si sus columnas ya no son las del plan o si la referencia otra que se queda. Nunca usa ``CASCADE``,
        no desactiva la comprobación de claves y no borra la base de datos. Las filas se vuelven a mirar justo antes de
        cada borrado, con la tabla bloqueada salvo en Oracle, donde la tabla va a la papelera.

        Una vista se crea con ``CREATE OR REPLACE``: si ya había una con ese nombre (``check_target`` la da como
        conflicto), la ejecución la sustituyó y aquí se borra la nueva; la anterior no se recupera.

        Args:
            target_connection: ``SyncDatabaseManager`` del destino o un ``Engine`` de SQLAlchemy; el mismo destino en
                el que se ejecutó el plan.
            positions: ``ExecutionResult.applied_positions`` de esa ejecución (también está en el ``result`` de
                ``MigrationStatementError`` y ``OperationCancelledError``).
            dry_run: ``True``: comprueba y devuelve lo que se borraría, sin borrar nada.
            audit_sink: Destino de auditoría: un evento ``statement`` por objeto y un ``run`` de cierre.
            on_progress: Recibe los ``ProgressEvent`` de la operación ``"migrate"``, fase ``"undo"``.
            cancel_token: Se consulta entre objetos; al cancelar se lanza ``OperationCancelledError`` con el
                ``UndoResult`` hasta entonces en ``result``.

        Returns:
            ``UndoResult`` con ``undone`` y ``kept`` (cada uno con su motivo).

        Raises:
            InvalidArgumentError: Alguna posición no es del plan.
            InvalidArgumentTypeError: El destino no da una conexión.
            OperationCancelledError: Cancelado con ``cancel_token``.

        Example:
            >>> result = plan.execute(target_manager, stop_on_error=False)  # doctest: +SKIP
            >>> preview = plan.undo(target_manager, result.applied_positions, dry_run=True)  # doctest: +SKIP
            >>> [(k.name, k.reason) for k in preview.kept]  # doctest: +SKIP
            [('CLIENTES', 'has_rows')]
        """
        from .._audit_events import MigrationAuditRecorder
        from .._undo import PlanUndoer

        undoer = PlanUndoer(
            self,
            positions,
            target_connection,
            progress=ProgressReporter("migrate", on_progress, cancel_token),
            recorder=None if audit_sink is None else MigrationAuditRecorder(audit_sink, self),
            dry_run=dry_run,
        )
        return undoer.run()

    def _target_source(self, target_connection: Any, schema: str | None) -> tuple[Any, str | None]:
        """``MetadataSource`` del destino y schema donde se ejecuta el plan (``None``: el de la conexión)."""
        from .._target import target_source

        source = target_source(target_connection)
        if schema is None and self.target_engine == "postgresql":
            schema = getattr(self.emitter, "_pg_schema", None)
        return source, schema

    def _missing_references(self, target_connection: Any) -> tuple[MissingReference, ...]:
        """Claves externas que el destino no puede crear; sin claves externas no lee nada."""
        from ...metadata.model import Kind
        from .._references import ReferenceChecker
        from .._statements import external_foreign_keys

        if not external_foreign_keys(self):
            return ()
        source, schema = self._target_source(target_connection, None)
        source.invalidate(schema, kinds=(Kind.TABLES, Kind.COLUMNS, Kind.DATABASE))
        snapshot = source.snapshot(schema, kinds=(Kind.TABLES,))
        return ReferenceChecker(self, source, snapshot.schema, [t.name for t in snapshot.tables()]).missing()

    def check_target(
        self,
        target_connection: Any,
        *,
        schema: str | None = None,
        validate_views: bool = False,
        validate_objects: bool = False,
    ) -> TargetCheck:
        """Comprueba el destino antes de :meth:`execute`, sin cambiarlo (4.3.0).

        Lee las tablas y vistas del destino (una consulta por tipo, con la ``MetadataSource`` del manager, ADR-003) y
        devuelve las tablas y vistas del plan cuyo nombre ya existe: ``CREATE TABLE`` fallaría a mitad de
        :meth:`execute`, y ``CREATE OR REPLACE VIEW`` sustituiría la vista existente. Los nombres se
        comparan sin distinguir mayúsculas (en PostgreSQL, con identificadores entrecomillados, puede avisar de un
        conflicto que no lo es).

        Si el plan tiene claves foráneas a tablas que no crea (de otro schema del origen o fuera del filtro), comprueba
        también que esas tablas existan y que la clave sea posible (``missing_references``, 10.0.0). Son, como mucho,
        dos lecturas más del catálogo: las columnas de las tablas referenciadas y, si hay textos que comparar, la
        intercalación de la base. Sin claves externas no se lee nada más.

        Args:
            target_connection: ``SyncDatabaseManager`` del destino, una ``MetadataSource`` o un ``Engine`` de
                SQLAlchemy.
            schema: Schema del destino donde se crearán los objetos. ``None``: el ``pg_schema`` del plan con destino
                PostgreSQL y, si no hay, el schema por defecto de la conexión.
            validate_views: ``True``: también valida las vistas del plan con :meth:`validate_views`
                (``include_tables=True``; transacción deshecha en PostgreSQL y SQL Server, solo sintaxis en el resto).
            validate_objects: ``True``: también valida tablas, índices, claves y comentarios (9.7.0). En PostgreSQL y
                SQL Server los crea todos en una transacción que se deshace, salvo los de las tablas que ya existen, y
                espera como mucho 5 segundos por un bloqueo. En MySQL, MariaDB y Oracle el DDL no se puede deshacer:
                no crea nada y solo comprueba las reglas conocidas (``TargetCheck.partial``). Desde 10.0.0 también dice
                en qué base se ha comprobado (``database``), con qué charset y collation quedarán las tablas (``text``)
                y, en MariaDB y MySQL, qué claves pasan del límite de InnoDB (``long_keys``).

        Returns:
            ``TargetCheck`` con ``conflicts``, ``views``, ``invalid_views``, ``objects`` y ``missing_references``; ``ok``
            si no hay ninguno, el servidor tiene la collation y ninguna clave larga se rechaza.

        Example:
            >>> check = plan.check_target(target_manager)  # doctest: +SKIP
            >>> [c.name for c in check.conflicts]  # doctest: +SKIP
            ['CLIENTES']
        """
        from ...metadata.model import Kind
        from .._references import ReferenceChecker

        source, schema = self._target_source(target_connection, schema)
        kinds = (Kind.TABLES, Kind.VIEWS)
        # el destino actual, no lo que hubiera en caché (columnas y base: solo se leen si hay claves externas)
        source.invalidate(schema, kinds=(*kinds, Kind.COLUMNS, Kind.DATABASE))
        snapshot = source.snapshot(schema, kinds=kinds)
        existing: dict[str, tuple[str, Literal["table", "view"]]] = {}
        for meta in snapshot.tables():
            existing.setdefault(meta.name.casefold(), (meta.name, "table"))
        for meta in snapshot.views():
            existing.setdefault(meta.name.casefold(), (meta.name, "view"))
        planned: list[tuple[str, Literal["table", "view"]]] = [(table.name, "table") for table in self.tables]
        planned += [(view.name, "view") for view in self.views]
        conflicts = tuple(
            TargetConflict(name, kind, *existing[name.casefold()])
            for name, kind in planned
            if name.casefold() in existing
        )
        missing = ReferenceChecker(self, source, snapshot.schema, [t.name for t in snapshot.tables()]).missing()
        if not validate_objects:
            views = tuple(self.validate_views(target_connection, include_tables=True)) if validate_views else ()
            return TargetCheck(snapshot.schema, conflicts, views, missing_references=missing)
        from ...metadata.name_resolution import current_database
        from .._text_settings import long_keys, resolve_text_settings

        text = resolve_text_settings(self, source, snapshot.schema)
        check = self._check_objects(target_connection, snapshot.schema, conflicts, missing, validate_views)
        return replace(
            check,
            database=current_database(source, self.target_engine),
            text=text,
            long_keys=tuple(long_keys(self, text.charset)),
        )

    def _check_objects(
        self,
        target_connection: Any,
        schema: str,
        conflicts: tuple[TargetConflict, ...],
        missing: tuple[MissingReference, ...],
        validate_views: bool,
    ) -> TargetCheck:
        """:meth:`check_target` con ``validate_objects``: con DDL transaccional, objetos y vistas en una sola pasada."""
        from ..views.validation import TRANSACTIONAL_DDL_ENGINES, validate_in_transaction, validate_with_rules

        if self.target_engine not in TRANSACTIONAL_DDL_ENGINES:
            views = tuple(self.validate_views(target_connection)) if validate_views else ()
            return TargetCheck(schema, conflicts, views, tuple(validate_with_rules(self)), "rules", False, missing)
        validation = validate_in_transaction(
            self,
            target_connection,
            include_views=validate_views,
            existing=frozenset(c.name.casefold() for c in conflicts if c.kind == "table"),
            limit_locks=True,
            skip=frozenset((m.table, m.constraint) for m in missing),
        )
        return TargetCheck(
            schema,
            conflicts,
            tuple(validation.views),
            tuple(validation.objects),
            "transaction",
            validation.complete,
            missing,
        )

    def audit_events(self) -> list[AuditEvent]:
        """Los avisos del plan como eventos de auditoría (``plan_warning``), para escribirlos en un ``AuditSink``.

        Examples:
            >>> sink.write(plan.audit_events())  # doctest: +SKIP
        """
        from .._audit_events import MigrationAuditEvents

        return MigrationAuditEvents.plan_warnings(self)

    def validate_views(
        self, target_connection: Any = None, *, include_tables: bool = True, audit_sink: AuditSink | None = None
    ) -> list[Any]:
        """Valida las vistas del plan en el destino sin dejar cambios.

        En PostgreSQL y SQL Server (DDL transaccional) crea las tablas del plan (si ``include_tables``) y cada vista en
        una transacción que se deshace. En MySQL, MariaDB y Oracle (el DDL hace commit implícito) solo comprueba la
        sintaxis con sqlglot; sin sqlglot no valida.

        Args:
            target_connection: ``SyncDatabaseManager`` (o Engine de SQLAlchemy) del destino; obligatorio con destino
                PostgreSQL o SQL Server.
            include_tables: Crear también las tablas del plan en la transacción (validar antes de ``execute``).
            audit_sink: Destino opcional de auditoría: un evento ``view_validation`` por vista (``ok``, ``failed`` o
                ``skipped``). Un fallo al escribir en el destino se registra como ERROR y no cambia el resultado.

        Returns:
            list[ViewValidationResult]: Una entrada por vista con SQL (``view``, ``valid``, ``method``, ``error``).
        """
        from ..views.validation import validate_plan_views

        results = list(validate_plan_views(self, target_connection, include_tables=include_tables))
        if audit_sink is not None:
            from .._audit_events import MigrationAuditEvents, MigrationAuditRecorder

            recorder = MigrationAuditRecorder(audit_sink, self)
            recorder.write(
                lambda: MigrationAuditEvents.view_validation(results, engine=self.target_engine, run_id=recorder.run_id)
            )
        return results

    def suggested_filename(self, suffix: str = "", ext: str = "sql") -> str:
        """Nombre de fichero canónico que incorpora schema, motor origen y motor destino.

        Args:
            suffix: Sufijo adicional antes de la extensión (p.ej. ``"report"``).
            ext: Extensión del fichero sin punto (p.ej. ``"sql"``, ``"md"``).

        Returns:
            Nombre de fichero normalizado, p.ej. ``ventas_oracle_to_mariadb.sql``
            o ``ventas_oracle_to_mariadb_report.md``.
        """
        base = f"{self.source_schema.lower()}_{self.source_engine}_to_{self.target_engine}"
        if suffix:
            base = f"{base}_{suffix}"
        return f"{base}.{ext}"

    @property
    def error_count(self) -> int:
        """Número de warnings con severidad ERROR."""
        return sum(1 for w in self.warnings if w.severity == "ERROR")

    @property
    def warning_count(self) -> int:
        """Número de warnings con severidad WARNING."""
        return sum(1 for w in self.warnings if w.severity == "WARNING")

    @property
    def info_count(self) -> int:
        """Número de warnings con severidad INFO."""
        return sum(1 for w in self.warnings if w.severity == "INFO")


__all__: list[str] = [
    "WarningSeverity",
    "WarningCategory",
    "WarningCode",
    "MigrationWarning",
    "CanonicalCheck",
    "CanonicalColumn",
    "CanonicalIndex",
    "CanonicalFK",
    "CanonicalTable",
    "CanonicalView",
    "MigrationPlan",
    "ExecutionResult",
    "KeptObject",
    "LongKey",
    "MissingReference",
    "ReferenceReason",
    "SkippedStatement",
    "StatementFailure",
    "TargetCheck",
    "TargetConflict",
    "TextOrigin",
    "TextSettings",
    "UndoReason",
    "UndoResult",
    "UndoneObject",
]
