"""Orquestador principal del módulo migrate.

MigrationPlanner coordina extractor → transformer → emitter para producir
un MigrationPlan ejecutable o exportable como script SQL.
"""

from __future__ import annotations

import logging
import os

from collections.abc import Mapping
from typing import Any, Literal

from util_bbdd._core.exceptions import InvalidArgumentError

from ..metadata.table_filter import TableFilter
from ._column_overrides import internal_fk_columns, parse_column_overrides, resolve_column_overrides
from ._compat.default_normalizer import normalize_default
from ._compat.identifier_rules import check_identifier, find_case_insensitive_collisions
from ._compat.type_choices import (
    ORACLE_EXTENDED_VARCHAR2,
    TypeChoice,
    choice_for,
    column_key,
    family,
    normalize_type,
    resolve_overrides,
    split_check,
    type_choices as _type_choices,
)
from ._losses import adapt_to_target
from ._types.engine import ENV_VAR as _TYPE_ENGINE_ENV, type_writer
from ._types.writers import WriterOptions
from .charset import (
    DEFAULT_CHARSET,
    charset_of_collation,
    validate_storage_engine,
    validate_text_name,
    validate_text_options,
)
from .emitters._index_names import unique_foreign_key_names
from .emitters.mariadb import MariaDBDDLEmitter
from .emitters.mysql import MySQLDDLEmitter
from .emitters.oracle import _VALID_ORACLE_IDENTITY_MODES, OracleDDLEmitter, OracleIdentityMode
from .emitters.postgresql import PostgreSQLDDLEmitter
from .emitters.sqlserver import SQLServerDDLEmitter
from .extractors.mariadb import MariaDBSchemaExtractor
from .extractors.mysql import MariaDBFullTypeSchemaExtractor, MySQLSchemaExtractor
from .extractors.oracle import OracleSchemaExtractor
from .extractors.postgresql import PostgreSQLSchemaExtractor
from .extractors.sqlserver import SQLServerSchemaExtractor
from .ir.models import CanonicalTable, CanonicalView, MigrationPlan, MigrationWarning
from .transformers._fk_types import align_fk_types, check_fk_targets
from .transformers._mariadb_row_size import ROW_SIZE_POLICIES, MariaDBRowSize, fit_row_size
from .transformers._oracle_strings import OracleLengthSemantics, OracleMaxStringSize, OracleTextMixin
from .transformers._sqlserver_cascades import drop_repeated_cascades
from .transformers.mariadb_to_mysql import MariaDBToMySQLTransformer
from .transformers.mariadb_to_oracle import MariaDBToOracleTransformer
from .transformers.mariadb_to_postgresql import MariaDBToPostgreSQLTransformer
from .transformers.mariadb_to_sqlserver import MariaDBToSQLServerTransformer
from .transformers.mysql_to_mariadb import MySQLToMariaDBTransformer
from .transformers.oracle_to_mariadb import OracleToMariaDBTransformer
from .transformers.oracle_to_postgresql import OracleToPostgreSQLTransformer
from .transformers.oracle_to_sqlserver import OracleToSQLServerTransformer
from .transformers.postgresql_to_mariadb import PostgreSQLToMariaDBTransformer
from .transformers.postgresql_to_oracle import PostgreSQLToOracleTransformer
from .transformers.postgresql_to_sqlserver import PostgreSQLToSQLServerTransformer
from .transformers.sqlserver_to_mariadb import SQLServerToMariaDBTransformer
from .transformers.sqlserver_to_oracle import SQLServerToOracleTransformer
from .transformers.sqlserver_to_postgresql import SQLServerToPostgreSQLTransformer
from .views import ViewStrategy, resolve_view_strategy

NumberFallback = Literal["DOUBLE", "DECIMAL(38,10)", "DECIMAL(18,4)", "NUMERIC"]
#: Tipo destino del ``NUMERIC``/``DECIMAL`` sin precisión de PostgreSQL (9.1.0, TY-06).
NumericFallback = Literal["DECIMAL(38,10)", "NUMERIC", "DOUBLE"]

_SUPPORTED_SOURCE: frozenset[str] = frozenset({"oracle", "mariadb", "mysql", "sqlserver", "postgresql"})
_SUPPORTED_TARGET: frozenset[str] = frozenset({"mariadb", "mysql", "sqlserver", "postgresql", "oracle"})
# Destinos de la familia MySQL/MariaDB: comparten los transformers X → MariaDB; cada uno con su emitter.
_MYSQL_FAMILY_TARGETS: frozenset[str] = frozenset({"mariadb", "mysql"})

# Tipo que emite cada destino para cada NumberFallback (NUMBER de Oracle sin precisión). "NUMERIC" (9.1.0, TY-02) es el
# tipo exacto más amplio del destino: NUMERIC sin límites en PostgreSQL; DECIMAL(65,30) en MariaDB/MySQL y
# NUMERIC(38,10) en SQL Server, que no tienen uno sin límites (redondean más allá de 30 o 10 decimales).
_NUMBER_FALLBACK_TYPES: dict[str, dict[str, str]] = {
    "mariadb": {"NUMERIC": "DECIMAL(65,30)"},
    "mysql": {"NUMERIC": "DECIMAL(65,30)"},
    "sqlserver": {"DOUBLE": "FLOAT", "NUMERIC": "NUMERIC(38,10)"},
    "postgresql": {"DOUBLE": "DOUBLE PRECISION"},
}
_NUMBER_FALLBACKS: tuple[str, ...] = ("DOUBLE", "DECIMAL(38,10)", "DECIMAL(18,4)", "NUMERIC")

# Tipo que emite cada destino para cada NumericFallback (NUMERIC sin precisión de PostgreSQL, 9.1.0, TY-06).
_NUMERIC_FALLBACK_TYPES: dict[str, dict[str, str]] = {
    "oracle": {"DECIMAL(38,10)": "NUMBER(38,10)", "NUMERIC": "NUMBER", "DOUBLE": "BINARY_DOUBLE"},
    "mariadb": {"DECIMAL(38,10)": "DECIMAL(38,10)", "NUMERIC": "DECIMAL(65,30)", "DOUBLE": "DOUBLE"},
    "mysql": {"DECIMAL(38,10)": "DECIMAL(38,10)", "NUMERIC": "DECIMAL(65,30)", "DOUBLE": "DOUBLE"},
    "sqlserver": {"DECIMAL(38,10)": "NUMERIC(38,10)", "NUMERIC": "NUMERIC(38,10)", "DOUBLE": "FLOAT"},
}
_NUMERIC_FALLBACKS: tuple[str, ...] = ("DECIMAL(38,10)", "NUMERIC", "DOUBLE")


class MigrationPlanner:
    """Orquestador de migración DDL entre motores.

    Args:
        source_engine: Motor origen ("oracle", "mariadb", "mysql", "sqlserver" o "postgresql").
        target_engine: Motor destino ("mariadb", "mysql", "sqlserver", "postgresql" o "oracle").
        charset: CHARACTER SET de las tablas (solo aplica cuando target_engine es "mariadb" o "mysql"). ``None``, por
            defecto desde 10.0.0 (antes, ``utf8mb4``): no se escribe; sale de ``collation`` o, si también es ``None``, es el de la base de datos. Los
            tamaños se calculan entonces con ``utf8mb4``, el que más ocupa, y ``NVARCHAR2``/``NCHAR``/``NCLOB`` no llevan
            un charset propio.
        collation: COLLATE (solo aplica cuando target_engine es "mariadb" o "mysql"). Con destino "mysql", una
            collation que MySQL no tenga (``uca1400_*``) lanza ``ValueError``. ``None``, por defecto desde 10.0.0: no se
            escribe; con ``charset``, es la que el servidor tiene por defecto para él, no la de la base de datos.
        number_fallback: Tipo destino para NUMBER Oracle sin precisión
            (solo cuando source_engine="oracle"). ``"NUMERIC"`` (9.1.0) es el tipo exacto más amplio del destino
            (``NUMERIC`` en PostgreSQL, ``DECIMAL(65,30)`` en MariaDB/MySQL, ``NUMERIC(38,10)`` en SQL Server); el
            tipo emitido por destino lo da :meth:`number_fallback_choices`.
        numeric_fallback: Tipo destino del ``NUMERIC``/``DECIMAL`` sin precisión de PostgreSQL (9.1.0; solo cuando
            source_engine="postgresql"). ``"DECIMAL(38,10)"`` (por defecto, como antes), ``"NUMERIC"`` (exacto:
            ``NUMBER`` en Oracle, ``DECIMAL(65,30)`` en MariaDB/MySQL, ``NUMERIC(38,10)`` en SQL Server) o
            ``"DOUBLE"``. Ver :meth:`numeric_fallback_choices`.
        oracle_length_semantics: Destino Oracle (9.1.0). ``"CHAR"`` (por defecto): ``VARCHAR2(n CHAR)``, que cuenta
            caracteres como el origen. ``"BYTE"``: ``VARCHAR2(n)`` como antes de 9.1.0 (rige ``NLS_LENGTH_SEMANTICS``,
            bytes por defecto).
        oracle_max_string_size: Destino Oracle (9.1.0). ``4000`` (``MAX_STRING_SIZE=STANDARD``, por defecto) o
            ``32767`` (``EXTENDED``): longitud a partir de la que el texto va a ``CLOB``. Con ``32767`` el catálogo
            de ``type_overrides`` admite ``VARCHAR2(32767 CHAR)`` para el texto largo.
        engine: Motor de almacenamiento (solo aplica cuando target_engine es "mariadb" o "mysql").
        int_display_width: Display width para INT en MariaDB (default: 11).
            Usar 0 para emitir solo ``INT`` sin paréntesis.
            Solo aplica cuando source_engine="oracle" y target_engine="mariadb" (con destino "mysql" el
            emitter quita el ancho de los enteros, obsoleto en MySQL 8, salvo ``TINYINT(1)``).
        pg_collation: COLLATE de las columnas de texto con destino PostgreSQL (``"es_ES.utf8"``, ``"C"``), como está en
            ``pg_collation``. ``None``: el de la base de datos, sin escribirlo (10.0.0).
        sql_server_collation: COLLATE a nivel columna para SQL Server (opcional).
            Si None, no se emite cláusula COLLATE (usa collation de la BD destino).
        pg_schema: Schema PostgreSQL (opcional). Si se indica, emite
            ``SET search_path = schema;`` al inicio del script DDL.
        view_strategy: Cómo se migra el SQL de las vistas. ``"auto"`` (por defecto) lo reescribe al dialecto destino
            con sqlglot si está instalado (extra ``util_bbdd[migrate]``) y, si no, lo copia sin reescribir;
            ``"transpile"`` exige sqlglot; ``"passthrough"`` lo copia sin reescribir (comportamiento hasta 0.19.0).
            Una vista que no se puede reescribir de forma fiable se copia sin reescribir, con aviso.
        type_overrides: Tipo destino elegido por tipo origen, p. ej. ``{"DATETIME": "TIMESTAMP"}`` (6.0.0). Solo los
            tipos y alternativas de :meth:`type_choices` para el par; una alternativa con precisión fraccionaria
            (``TIMESTAMP``, ``INTERVAL DAY TO SECOND``…) lleva la ``(n)`` de cada columna origen. Las columnas
            cambiadas llevan un aviso ``TYPE_OVERRIDDEN`` (INFO) en lugar del aviso del mapeo.
        target_version: Versión del motor destino (p. ej. ``"10.11"``, ``"23"``, ``"16.0"``; 9.1.0). Con ella,
            ``type_overrides`` rechaza una alternativa que exige una versión mayor (``TypeChoice.min_version``). Sin
            ella no se comprueba la versión, solo que el motor tenga el tipo (MySQL no tiene ``UUID``).
        column_overrides: Tipo destino elegido por columna (9.1.0), con claves ``"TABLA.COLUMNA"`` o
            ``"ESQUEMA.TABLA.COLUMNA"`` y los nombres del origen, p. ej. ``{"CLIENTES.ACTIVO": "BOOLEAN"}``. Gana a
            ``type_overrides``, con las mismas alternativas (las del tipo origen de la columna). La columna se busca al
            planificar: una que no existe, una FK hacia otra tabla del esquema (toma el tipo de la referenciada) o un
            tipo que no es una alternativa lanzan ``InvalidArgumentError`` en :meth:`plan`. Cada columna con
            alternativas lleva un aviso ``TYPE_CHOICE_AVAILABLE`` (INFO) con ellas en ``proposals``, haya o no
            ``column_overrides``; las cambiadas llevan además ``TYPE_OVERRIDDEN``.
        mariadb_row_size: Destino MariaDB/MySQL (9.3.0). Qué hacer con una tabla cuya fila no cabe: el límite de
            65535 bytes por fila o, con ``engine="InnoDB"``, el de la página (unos 8100 bytes en línea con página de
            16 KB y ``innodb_strict_mode``, los valores por defecto). ``"fit"`` (por defecto) pasa columnas de texto o
            binario a ``TEXT``/``BLOB`` hasta que quepa, con un aviso ``TYPE_ROW_SIZE_TEXT`` en cada una; ``"warn"``
            no cambia tipos. Si no cabe, aviso ``TABLE_ROW_TOO_LARGE`` (``ERROR``; ``WARNING`` con ``"warn"`` en el
            límite de página, que depende de la configuración del servidor).

    Raises:
        ValueError: Si source_engine o target_engine no están soportados,
                    si source_engine == target_engine, si charset/collation
                    no son válidos para MariaDB, si engine no es un nombre de motor de
                    almacenamiento válido (destino MariaDB/MySQL), si view_strategy no es válida o si
                    type_overrides tiene un tipo origen sin alternativas, una alternativa que no existe o una que
                    el motor destino (o su target_version) no tiene, si target_version no es una versión o si
                    mariadb_row_size no es ``"fit"`` ni ``"warn"`` (``MIGRATE_ROW_SIZE_POLICY_INVALID``).
        ImportError: Si view_strategy="transpile" y sqlglot no está instalado.
    """

    def __init__(
        self,
        source_engine: str = "oracle",
        target_engine: str = "mariadb",
        charset: str | None = None,
        collation: str | None = None,
        number_fallback: NumberFallback = "DOUBLE",
        engine: str = "InnoDB",
        int_display_width: int = 11,
        sql_server_collation: str | None = None,
        pg_schema: str | None = None,
        oracle_identity_mode: OracleIdentityMode = "sequence_trigger",
        view_strategy: ViewStrategy = "auto",
        type_overrides: Mapping[str, str] | None = None,
        target_version: str | None = None,
        numeric_fallback: NumericFallback = "DECIMAL(38,10)",
        oracle_length_semantics: OracleLengthSemantics = "CHAR",
        oracle_max_string_size: OracleMaxStringSize = 4000,
        column_overrides: Mapping[str, str] | None = None,
        mariadb_row_size: MariaDBRowSize = "fit",
        pg_collation: str | None = None,
    ) -> None:
        src = source_engine.strip().lower()
        tgt = target_engine.strip().lower()

        if src not in _SUPPORTED_SOURCE:
            raise InvalidArgumentError(
                f"Motor origen '{source_engine}' no soportado. Soportados: {sorted(_SUPPORTED_SOURCE)}",
                code="MIGRATE_SOURCE_ENGINE_UNSUPPORTED",
                params={"engine": source_engine, "supported": sorted(_SUPPORTED_SOURCE)},
            )
        if tgt not in _SUPPORTED_TARGET:
            raise InvalidArgumentError(
                f"Motor destino '{target_engine}' no soportado. Soportados: {sorted(_SUPPORTED_TARGET)}",
                code="MIGRATE_TARGET_ENGINE_UNSUPPORTED",
                params={"engine": target_engine, "supported": sorted(_SUPPORTED_TARGET)},
            )
        if src == tgt:
            raise InvalidArgumentError(
                f"Motor origen y destino son el mismo ('{src}'). La migración requiere motores distintos.",
                code="MIGRATE_SAME_ENGINE",
                params={"engine": src},
            )
        if oracle_identity_mode not in _VALID_ORACLE_IDENTITY_MODES:
            raise InvalidArgumentError(
                f"oracle_identity_mode '{oracle_identity_mode}' no es válido. "
                f"Valores aceptados: {sorted(_VALID_ORACLE_IDENTITY_MODES)}",
                code="MIGRATE_ORACLE_IDENTITY_MODE_INVALID",
                params={"mode": oracle_identity_mode, "supported": sorted(_VALID_ORACLE_IDENTITY_MODES)},
            )

        if number_fallback not in _NUMBER_FALLBACKS:
            raise InvalidArgumentError(
                f"number_fallback '{number_fallback}' no es válido. Valores aceptados: {list(_NUMBER_FALLBACKS)}",
                code="MIGRATE_NUMBER_FALLBACK_INVALID",
                params={"value": number_fallback, "supported": list(_NUMBER_FALLBACKS)},
            )
        if numeric_fallback not in _NUMERIC_FALLBACKS:
            raise InvalidArgumentError(
                f"numeric_fallback '{numeric_fallback}' no es válido. Valores aceptados: {list(_NUMERIC_FALLBACKS)}",
                code="MIGRATE_NUMERIC_FALLBACK_INVALID",
                params={"value": numeric_fallback, "supported": list(_NUMERIC_FALLBACKS)},
            )

        if oracle_length_semantics not in ("CHAR", "BYTE"):
            raise InvalidArgumentError(
                f"oracle_length_semantics '{oracle_length_semantics}' no es válido. Valores aceptados: CHAR, BYTE",
                code="MIGRATE_ORACLE_LENGTH_SEMANTICS_INVALID",
                params={"value": oracle_length_semantics, "supported": ["CHAR", "BYTE"]},
            )
        if oracle_max_string_size not in (4000, 32767):
            raise InvalidArgumentError(
                f"oracle_max_string_size {oracle_max_string_size!r} no es válido. Valores aceptados: 4000, 32767",
                code="MIGRATE_ORACLE_MAX_STRING_SIZE_INVALID",
                params={"value": oracle_max_string_size, "supported": [4000, 32767]},
            )

        if mariadb_row_size not in ROW_SIZE_POLICIES:
            raise InvalidArgumentError(
                f"mariadb_row_size {mariadb_row_size!r} no es válido. Valores aceptados: {', '.join(ROW_SIZE_POLICIES)}",
                code="MIGRATE_ROW_SIZE_POLICY_INVALID",
                params={"value": mariadb_row_size, "supported": list(ROW_SIZE_POLICIES)},
            )

        self._source_engine = src
        self._target_engine = tgt
        self._mariadb_row_size: MariaDBRowSize = mariadb_row_size
        self.logger: logging.Logger = logging.getLogger(__name__)
        # El motor de tipos v1 y su interruptor se retiraron en 9.4.0 (R-5 de TY-11): la variable ya no hace nada y,
        # si sigue definida, se avisa una vez por planificador, con cualquier valor (D-1)
        if os.environ.get(_TYPE_ENGINE_ENV, "").strip():
            self.logger.warning(
                f"{_TYPE_ENGINE_ENV} se ignora: el motor de tipos v1 se retiró en 9.4.0 y los planes usan siempre v2"
            )
        self._oracle_length_semantics: OracleLengthSemantics = oracle_length_semantics
        self._oracle_max_string_size: OracleMaxStringSize = oracle_max_string_size
        self._number_fallback = number_fallback
        self._numeric_fallback = numeric_fallback
        self._engine = validate_storage_engine(engine) if tgt in _MYSQL_FAMILY_TARGETS else engine
        self._int_display_width = int_display_width
        if tgt == "sqlserver" and sql_server_collation:
            validate_text_name(sql_server_collation)
        self._sql_server_collation = sql_server_collation
        self._pg_schema = pg_schema
        self._pg_collation = pg_collation
        self._oracle_identity_mode: OracleIdentityMode = oracle_identity_mode
        self._view_strategy = resolve_view_strategy(view_strategy)
        self._target_version = target_version
        self._type_overrides: dict[str, str] = resolve_overrides(
            src, tgt, type_overrides, target_version=target_version
        )
        self._column_overrides = parse_column_overrides(column_overrides)
        extended = [s for s, t in self._type_overrides.items() if normalize_type(t) == ORACLE_EXTENDED_VARCHAR2]
        extended += [o.key for o in self._column_overrides if normalize_type(o.target_type) == ORACLE_EXTENDED_VARCHAR2]
        if extended and oracle_max_string_size != 32767:
            raise InvalidArgumentError(
                f"type_overrides: {ORACLE_EXTENDED_VARCHAR2} para {', '.join(extended)} exige "
                "oracle_max_string_size=32767 (MAX_STRING_SIZE=EXTENDED en la base de datos Oracle)",
                code="MIGRATE_TYPE_OVERRIDE_NEEDS_EXTENDED",
                params={"source_types": extended, "target_type": ORACLE_EXTENDED_VARCHAR2},
            )

        self._charset: str | None = charset
        self._collation: str | None = collation
        if tgt in _MYSQL_FAMILY_TARGETS:
            self._charset, self._collation = validate_text_options(charset, collation, mysql=tgt == "mysql")
        # Para los tamaños (VARCHAR, fila): el charset elegido, el de la collation o, si lo pondrá la base de datos, el que
        # más ocupa. Con None no se marca el texto nacional de Oracle: también hereda.
        self._sizing_charset: str = self._charset or charset_of_collation(self._collation or "") or DEFAULT_CHARSET

    @staticmethod
    def supported_sources() -> tuple[str, ...]:
        """Motores que ``source_engine`` admite, en orden alfabético.

        Cualquier par de un origen y un destino distintos está soportado (el mismo motor en los dos lados lanza
        ``ValueError``).

        Returns:
            Nombres en minúsculas, como los acepta ``source_engine``.

        Example:
            >>> MigrationPlanner.supported_sources()
            ('mariadb', 'mysql', 'oracle', 'postgresql', 'sqlserver')
        """
        return tuple(sorted(_SUPPORTED_SOURCE))

    @staticmethod
    def supported_targets() -> tuple[str, ...]:
        """Motores que ``target_engine`` admite, en orden alfabético (ver :meth:`supported_sources`).

        Returns:
            Nombres en minúsculas, como los acepta ``target_engine``.

        Example:
            >>> MigrationPlanner.supported_targets()
            ('mariadb', 'mysql', 'oracle', 'postgresql', 'sqlserver')
        """
        return tuple(sorted(_SUPPORTED_TARGET))

    @staticmethod
    def type_choices(
        source_engine: str,
        target_engine: str,
        *,
        target_version: str | None = None,
        oracle_max_string_size: OracleMaxStringSize | None = None,
    ) -> tuple[TypeChoice, ...]:
        """Tipos origen del par con alternativas de tipo destino para ``type_overrides`` (6.0.0).

        Pensado para pintar un selector por tipo: cada :class:`TypeChoice` da el tipo origen, el destino por defecto,
        las alternativas, un código estable y el motivo.

        Args:
            source_engine: Motor origen (como en el constructor).
            target_engine: Motor destino.
            target_version: Versión del motor destino (9.1.0). Si se da, quita las alternativas que exigen una
                versión mayor. Las que el motor no tiene en ninguna versión se quitan siempre.
            oracle_max_string_size: Destino Oracle (9.2.0), como en el constructor. Con ``4000`` quita las alternativas
                que exigen ``MAX_STRING_SIZE=EXTENDED`` (``VARCHAR2(32767 CHAR)``); ``None`` (por defecto) o ``32767``,
                todas. Con otro destino no cambia nada.

        Returns:
            Elecciones ordenadas por tipo origen; vacío si el par no tiene ninguna (p. ej. MySQL ↔ MariaDB). Cada
            alternativa lleva su versión mínima en ``min_version``.

        Raises:
            ValueError: Un motor no soportado o el mismo en los dos lados, o un ``oracle_max_string_size`` que no es
                ``4000`` ni ``32767`` (``MIGRATE_ORACLE_MAX_STRING_SIZE_INVALID``).

        Example:
            >>> tuple(c.source_type for c in MigrationPlanner.type_choices("mariadb", "oracle"))
            ('DATETIME', 'JSON', 'TIME', 'TIMESTAMP')
            >>> MigrationPlanner.type_choices("mysql", "oracle") == MigrationPlanner.type_choices("mariadb", "oracle")
            True
        """
        src, tgt = source_engine.strip().lower(), target_engine.strip().lower()
        if src not in _SUPPORTED_SOURCE or tgt not in _SUPPORTED_TARGET or src == tgt:
            raise InvalidArgumentError(
                f"Par de motores no soportado: {source_engine!r} → {target_engine!r}. "
                f"Origen: {sorted(_SUPPORTED_SOURCE)}; destino: {sorted(_SUPPORTED_TARGET)}; distintos entre sí",
                code="MIGRATE_ENGINE_PAIR_UNSUPPORTED",
                params={"source_engine": source_engine, "target_engine": target_engine},
            )
        return _type_choices(src, tgt, target_version=target_version, oracle_max_string_size=oracle_max_string_size)

    def plan(self, connection: Any, schema: str, *, table_filter: TableFilter | None = None) -> MigrationPlan:
        """Extrae y transforma el esquema origen, produciendo un MigrationPlan.

        El catálogo se lee con la ``MetadataSource`` del origen (una consulta por tipo de objeto, ADR-003), descartando
        lo que tuviera en caché para ``schema``: el plan refleja siempre el catálogo actual.

        Con ``table_filter`` (5.9.0) el plan solo lleva las tablas y vistas que casan con sus patrones, como el filtro
        de la documentación; las rutinas no se filtran. Una FK de una tabla del plan hacia una que queda fuera se emite
        como ``ALTER TABLE`` al final del script con el aviso ``FK_OUTSIDE_FILTER`` (la tabla referenciada debe existir
        ya en el destino) y, si ``table_filter.frontier``, esas tablas vecinas quedan en ``MigrationPlan.frontier``.
        Una vista del plan que lea una tabla de fuera fallará en el destino si esa tabla no existe: lo detecta
        :meth:`MigrationPlan.validate_views` (modo seco).

        Args:
            connection: ``SyncDatabaseManager`` del motor origen (se usa su ``metadata_source``) o una
                ``MetadataSource`` (p. ej. ``CatalogSource.from_engine(engine)``).
            schema: Nombre del schema/owner/database a migrar.
                Para SQL Server corresponde a TABLE_SCHEMA (ej. ``'dbo'``).
            table_filter: Patrones de las tablas y vistas que se migran (``TableFilter.from_patterns``); ``None`` =
                todas.

        Returns:
            MigrationPlan listo para emit_ddl() o execute().

        Raises:
            ValueError: Ninguna tabla ni vista del schema casa con ``table_filter``.

        Example:
            >>> from util_bbdd.metadata import TableFilter
            >>> plan = planner.plan(manager, "VENTAS", table_filter=TableFilter.from_patterns(include="MVG_*"))  # doctest: +SKIP
        """
        if self._source_engine == "oracle":
            return self._plan_from_oracle(connection, schema, table_filter)
        elif self._source_engine == "mariadb":
            return self._plan_from_mariadb(connection, schema, table_filter)
        elif self._source_engine == "mysql":
            return self._plan_from_mysql(connection, schema, table_filter)
        elif self._source_engine == "sqlserver":
            return self._plan_from_sqlserver(connection, schema, table_filter)
        else:  # postgresql
            return self._plan_from_postgresql(connection, schema, table_filter)

    @staticmethod
    def number_fallback_choices(target_engine: str) -> dict[str, str]:
        """``{valor de number_fallback: tipo que emite target_engine}`` para el ``NUMBER`` de Oracle sin precisión.

        El primero es el valor por defecto (``"DOUBLE"``). Para mostrar las opciones con el tipo real del destino
        (9.1.0)::

            >>> MigrationPlanner.number_fallback_choices("postgresql")["NUMERIC"]
            'NUMERIC'
        """
        remap = _NUMBER_FALLBACK_TYPES.get(target_engine.strip().lower(), {})
        return {value: remap.get(value, value) for value in _NUMBER_FALLBACKS}

    @staticmethod
    def numeric_fallback_choices(target_engine: str) -> dict[str, str]:
        """``{valor de numeric_fallback: tipo que emite target_engine}`` para el ``NUMERIC`` sin precisión de PG.

        El primero es el valor por defecto (``"DECIMAL(38,10)"``, como antes de 9.1.0). Destino sin entrada (PostgreSQL
        no es destino de sí mismo): el valor tal cual.
        """
        remap = _NUMERIC_FALLBACK_TYPES.get(target_engine.strip().lower(), {})
        return {value: remap.get(value, value) for value in _NUMERIC_FALLBACKS}

    def _writer_options(self) -> WriterOptions:
        """Opciones de tipos para el escritor de v2, resueltas para el destino como las reciben los transformers."""
        return WriterOptions(
            number_fallback=self.number_fallback_choices(self._target_engine)[self._number_fallback],
            numeric_fallback=self.numeric_fallback_choices(self._target_engine)[self._numeric_fallback],
            int_display_width=self._int_display_width,
            charset=self._sizing_charset,
            oracle_length_semantics=self._oracle_length_semantics,
            oracle_max_string_size=self._oracle_max_string_size,
            target_version=self._target_version,
        )

    # ─── Pipelines por motor origen ───────────────────────────────────────────

    def _mysql_family_emitter(self) -> MariaDBDDLEmitter:
        """Emitter del destino de la familia MySQL/MariaDB (``MySQLDDLEmitter`` hereda de ``MariaDBDDLEmitter``)."""
        emitter_cls = MySQLDDLEmitter if self._target_engine == "mysql" else MariaDBDDLEmitter
        return emitter_cls(charset=self._charset, collation=self._collation, engine=self._engine)

    def _plan_from_oracle(self, connection: Any, schema: str, table_filter: TableFilter | None = None) -> MigrationPlan:
        """Pipeline Oracle → (MariaDB | MySQL | SQL Server | PostgreSQL)."""
        extractor = OracleSchemaExtractor(connection)
        raw_tables = extractor.extract(schema)
        raw_views = extractor.extract_views(schema)
        raw_routines = extractor.extract_routines(schema)

        if self._target_engine in _MYSQL_FAMILY_TARGETS:
            transformer: Any = OracleToMariaDBTransformer(
                number_fallback=self.number_fallback_choices(self._target_engine)[self._number_fallback],
                charset=self._sizing_charset,
                int_display_width=self._int_display_width,
            )
            emitter: Any = self._mysql_family_emitter()
        elif self._target_engine == "sqlserver":
            transformer = OracleToSQLServerTransformer(
                number_fallback=self.number_fallback_choices("sqlserver")[self._number_fallback]
            )
            emitter = SQLServerDDLEmitter(collation=self._sql_server_collation)
        else:  # postgresql
            transformer = OracleToPostgreSQLTransformer(
                number_fallback=self.number_fallback_choices("postgresql")[self._number_fallback]
            )
            emitter = PostgreSQLDDLEmitter(pg_schema=self._pg_schema, pg_collation=self._pg_collation)

        return self._build_plan(transformer, emitter, raw_tables, raw_views, raw_routines, schema, table_filter)

    def _plan_from_mariadb(
        self, connection: Any, schema: str, table_filter: TableFilter | None = None
    ) -> MigrationPlan:
        """Pipeline MariaDB → (Oracle | MySQL | SQL Server | PostgreSQL)."""
        extractor = (
            MariaDBFullTypeSchemaExtractor(connection)
            if self._target_engine == "mysql"
            else MariaDBSchemaExtractor(connection)
        )
        raw_tables = extractor.extract(schema)
        raw_views = extractor.extract_views(schema)
        raw_routines = extractor.extract_routines(schema)

        if self._target_engine == "oracle":
            transformer: Any = MariaDBToOracleTransformer()
            emitter: Any = OracleDDLEmitter(oracle_identity_mode=self._oracle_identity_mode)
        elif self._target_engine == "mysql":
            transformer = MariaDBToMySQLTransformer()
            emitter = self._mysql_family_emitter()
        elif self._target_engine == "sqlserver":
            transformer = MariaDBToSQLServerTransformer()
            emitter = SQLServerDDLEmitter(collation=self._sql_server_collation)
        else:  # postgresql
            transformer = MariaDBToPostgreSQLTransformer()
            emitter = PostgreSQLDDLEmitter(pg_schema=self._pg_schema, pg_collation=self._pg_collation)

        return self._build_plan(transformer, emitter, raw_tables, raw_views, raw_routines, schema, table_filter)

    def _plan_from_mysql(self, connection: Any, schema: str, table_filter: TableFilter | None = None) -> MigrationPlan:
        """Pipeline MySQL → (Oracle | MariaDB | SQL Server | PostgreSQL).

        MySQL comparte con MariaDB los ``DATA_TYPE`` que usan los mapas ``mariadb_to_*``: hacia Oracle, SQL Server y
        PostgreSQL se reutilizan los transformers de MariaDB. Hacia MariaDB se conserva el tipo completo
        (``COLUMN_TYPE``).
        """
        extractor = MySQLSchemaExtractor(connection, full_column_types=self._target_engine == "mariadb")
        raw_tables = extractor.extract(schema)
        raw_views = extractor.extract_views(schema)
        raw_routines = extractor.extract_routines(schema)

        if self._target_engine == "oracle":
            transformer: Any = MariaDBToOracleTransformer()
            emitter: Any = OracleDDLEmitter(oracle_identity_mode=self._oracle_identity_mode)
        elif self._target_engine == "mariadb":
            transformer = MySQLToMariaDBTransformer()
            emitter = self._mysql_family_emitter()
        elif self._target_engine == "sqlserver":
            transformer = MariaDBToSQLServerTransformer()
            emitter = SQLServerDDLEmitter(collation=self._sql_server_collation)
        else:  # postgresql
            transformer = MariaDBToPostgreSQLTransformer()
            emitter = PostgreSQLDDLEmitter(pg_schema=self._pg_schema, pg_collation=self._pg_collation)

        return self._build_plan(transformer, emitter, raw_tables, raw_views, raw_routines, schema, table_filter)

    def _plan_from_sqlserver(
        self, connection: Any, schema: str, table_filter: TableFilter | None = None
    ) -> MigrationPlan:
        """Pipeline SQL Server → (Oracle | MariaDB | MySQL | PostgreSQL)."""
        extractor = SQLServerSchemaExtractor(connection)
        raw_tables = extractor.extract(schema)
        raw_views = extractor.extract_views(schema)
        raw_routines = extractor.extract_routines(schema)

        if self._target_engine == "oracle":
            transformer: Any = SQLServerToOracleTransformer()
            emitter: Any = OracleDDLEmitter(oracle_identity_mode=self._oracle_identity_mode)
        elif self._target_engine in _MYSQL_FAMILY_TARGETS:
            transformer = SQLServerToMariaDBTransformer(charset=self._sizing_charset)
            emitter = self._mysql_family_emitter()
        else:  # postgresql
            transformer = SQLServerToPostgreSQLTransformer()
            emitter = PostgreSQLDDLEmitter(pg_schema=self._pg_schema, pg_collation=self._pg_collation)

        return self._build_plan(transformer, emitter, raw_tables, raw_views, raw_routines, schema, table_filter)

    def _plan_from_postgresql(
        self, connection: Any, schema: str, table_filter: TableFilter | None = None
    ) -> MigrationPlan:
        """Pipeline PostgreSQL → (Oracle | MariaDB | MySQL | SQL Server)."""
        extractor = PostgreSQLSchemaExtractor(connection)
        raw_tables = extractor.extract(schema)
        raw_views = extractor.extract_views(schema)
        raw_routines = extractor.extract_routines(schema)

        numeric = self.numeric_fallback_choices(self._target_engine)[self._numeric_fallback]
        if self._target_engine == "oracle":
            transformer: Any = PostgreSQLToOracleTransformer(numeric_fallback=numeric)
            emitter: Any = OracleDDLEmitter(oracle_identity_mode=self._oracle_identity_mode)
        elif self._target_engine in _MYSQL_FAMILY_TARGETS:
            transformer = PostgreSQLToMariaDBTransformer(numeric_fallback=numeric, charset=self._sizing_charset)
            emitter = self._mysql_family_emitter()
        else:  # sqlserver
            transformer = PostgreSQLToSQLServerTransformer(numeric_fallback=numeric)
            emitter = SQLServerDDLEmitter(collation=self._sql_server_collation)

        return self._build_plan(transformer, emitter, raw_tables, raw_views, raw_routines, schema, table_filter)

    # ─── Vistas ─────────────────────────────────────────────────────────────────

    def _transform_views(
        self,
        transformer: Any,
        raw_views: list[CanonicalView],
        raw_tables: list[CanonicalTable],
        transformed: list[CanonicalTable],
        schema: str,
        kept: list[bool] | None = None,
    ) -> list[CanonicalView]:
        """Vistas del destino: reescritas con sqlglot (``view_strategy``) o sin reescribir (transformer).

        ``kept`` dice, por vista, si el filtro la deja en el plan (``None``: todas); las demás no se reescriben.
        """
        kept = kept if kept is not None else [True] * len(raw_views)
        if self._view_strategy == "passthrough" or not raw_views:
            return list(transformer.transform_views([v for v, keep in zip(raw_views, kept, strict=True) if keep]))

        from .views._nodes import source_column_type
        from .views.transpiler import ViewTranspileContext, transpile_views

        max_length: int = getattr(transformer, "MAX_IDENTIFIER_LENGTH", 128)  # sin int(): conserva ByteLimit (A6)
        views: list[CanonicalView] = []
        object_names: dict[str, str] = {}
        for raw_table, new_table in zip(raw_tables, transformed, strict=True):
            object_names[raw_table.name.lower()] = new_table.name
        for view in raw_views:
            adapted, warning = check_identifier(view.name, max_length)
            renamed = CanonicalView(
                name=adapted,
                original_name=view.original_name,
                schema=view.schema,
                query=view.query,
                columns=list(view.columns),
                comment=view.comment,
                warnings=list(view.warnings),
            )
            if warning:
                renamed.warnings.append(
                    MigrationWarning(
                        table=view.name,
                        column=None,
                        category="IDENTIFIER",
                        target_type=adapted,
                        message=warning,
                        severity="WARNING",
                    )
                )
            object_names[view.name.lower()] = adapted
            views.append(renamed)

        # Columnas: nombre origen → destino solo si es el mismo en todas las tablas (si no, se deja sin tocar).
        column_names: dict[str, str] = {}
        ambiguous: set[str] = set()
        column_types: dict[str, dict[str, str]] = {}
        integer_columns: dict[str, frozenset[str]] = {}
        for raw_table, new_table in zip(raw_tables, transformed, strict=True):
            column_types[raw_table.name] = {
                col.name: source_column_type(col.source_type, col.char_length, col.precision)
                for col in raw_table.columns
                if col.source_type
            }
            integer_columns[raw_table.name] = frozenset(col.name for col in raw_table.columns if col.scale == 0)
            for raw_col, new_col in zip(raw_table.columns, new_table.columns, strict=True):
                key = raw_col.name.lower()
                if column_names.get(key, new_col.name) != new_col.name:
                    ambiguous.add(key)
                column_names[key] = new_col.name
        for key in ambiguous:
            column_names.pop(key, None)

        context = ViewTranspileContext(
            source_engine=self._source_engine,
            target_engine=self._target_engine,
            source_schema=schema,
            object_names=object_names,
            column_names=column_names,
            column_types=column_types,
            integer_columns=integer_columns,
        )
        return transpile_views([v for v, keep in zip(views, kept, strict=True) if keep], context)

    # ─── Construcción del plan ─────────────────────────────────────────────────

    def _build_plan(
        self,
        transformer: Any,
        emitter: Any,
        raw_tables: list[Any],
        raw_views: list[Any],
        raw_routines: list[Any],
        schema: str,
        table_filter: TableFilter | None = None,
    ) -> MigrationPlan:
        writer = type_writer(self._source_engine, self._target_engine, self._writer_options())
        if writer is not None:
            transformer.use_type_writer(writer)
        if isinstance(transformer, OracleTextMixin):
            transformer.configure_oracle_text(
                length_semantics=self._oracle_length_semantics, max_string_size=self._oracle_max_string_size
            )
        # H4: DEFAULT del origen en forma canónica (casts PG, paréntesis SQL Server, SYSDATE...) antes de transformar.
        for table in raw_tables:
            for column in table.columns:
                column.default = normalize_default(self._source_engine, column.default)

        selection = _FilterSelection.of(table_filter, raw_tables, raw_views, schema) if table_filter else None

        # Con filtro se transforman también las tablas que quedan fuera (y se descartan después): las vistas del plan se
        # reescriben con los nombres y tipos de todo el schema, como sin filtro. De las vistas que quedan fuera solo se
        # usa el nombre (M-1, 9.7.0).
        transformed = transformer.transform(raw_tables)
        planned = selection.tables(raw_tables, transformed) if selection is not None else transformed
        unique_foreign_key_names(planned, self._target_engine, getattr(transformer, "MAX_IDENTIFIER_LENGTH", 128))
        self._apply_type_overrides(raw_tables, transformed, schema)
        # G28 (util_bbdd_web): la FK con el tipo destino de la columna referenciada, o ERROR si no se puede.
        align_fk_types(transformed)
        # 9.3.0: la fila de MariaDB/MySQL cabe en 65535 bytes y en la página de InnoDB (error 1118), antes de las vistas.
        if self._target_engine in _MYSQL_FAMILY_TARGETS:
            fit_row_size(
                transformed,
                charset=self._sizing_charset,
                mysql=self._target_engine == "mysql",
                storage_engine=self._engine,
                policy=self._mariadb_row_size,
            )
        # 9.7.0: con los tipos ya definitivos, lo que el destino no puede llevar igual se adapta o se avisa.
        adapt_to_target(
            raw_tables,
            transformed,
            self._source_engine,
            self._target_engine,
            emitter,
            # PostgreSQL admite varias; con secuencias, el emitter de Oracle ya deja una y avisa
            one_auto_increment=self._target_engine in {"mysql", "mariadb", "sqlserver"}
            or (self._target_engine == "oracle" and self._oracle_identity_mode == "identity_by_default_on_null"),
        )
        check_fk_targets(transformed, self._source_engine, self._target_engine)
        kept_views = selection.kept_views if selection is not None else None
        transformed_views = self._transform_views(transformer, raw_views, raw_tables, transformed, schema, kept_views)
        transformed_routines = transformer.transform_routines(raw_routines)
        if selection is not None:
            transformed = selection.tables(raw_tables, transformed)
        if self._target_engine == "sqlserver":
            drop_repeated_cascades(transformed)

        all_warnings: list[MigrationWarning] = []
        for table in transformed:
            all_warnings.extend(table.warnings)
            for col in table.columns:
                all_warnings.extend(col.warnings)
        for view in transformed_views:
            all_warnings.extend(view.warnings)
        for routine in transformed_routines:
            all_warnings.extend(routine.warnings)

        # H2 (auditoría 0.21.0): una tabla sin columnas activas daría un CREATE TABLE inválido a mitad de execute().
        for table in transformed:
            if not any(not column.omit for column in table.columns):
                all_warnings.append(
                    MigrationWarning(
                        table=table.name,
                        column=None,
                        category="TABLE",
                        target_type="(sin columnas)",
                        code="TABLE_NO_COLUMNS",
                        message=(
                            f"Tabla '{table.name}' sin columnas activas: no se extrajo ninguna o todas se omitieron por "
                            "tipos sin equivalente; su CREATE TABLE no es válido. Revisar el origen o excluir la tabla."
                        ),
                        severity="ERROR",
                    )
                )

        # CMP-02 (AUDIT_CODE 2026-09-22) + A8 (2026-09-29): nombres que solo difieren en mayúsculas.
        all_warnings.extend(_case_collision_warnings(self._target_engine, transformed, transformed_views))

        return MigrationPlan(
            tables=transformed,
            warnings=all_warnings,
            source_schema=schema,
            source_engine=self._source_engine,
            target_engine=self._target_engine,
            emitter=emitter,
            views=transformed_views,
            routines=transformed_routines,
            table_filter=table_filter,
            frontier=selection.frontier if selection is not None else [],
            type_overrides=dict(self._type_overrides),
            column_overrides={o.key: o.target_type for o in self._column_overrides},
        )

    def _apply_type_overrides(
        self, raw_tables: list[CanonicalTable], transformed: list[CanonicalTable], schema: str
    ) -> None:
        """Aplica ``column_overrides`` y ``type_overrides`` (en ese orden de prioridad) y anota las elecciones posibles.

        Va antes de ``align_fk_types``: con ``type_overrides`` la FK y la columna referenciada (del mismo tipo origen)
        reciben el mismo tipo, y con ``column_overrides`` la FK toma el de la referenciada (por eso no se admite una
        FK interna como clave). El aviso ``TYPE`` del mapeo y su comentario DDL se sustituyen por ``TYPE_OVERRIDDEN``.
        Cada columna con alternativas que no es FK interna lleva ``TYPE_CHOICE_AVAILABLE`` (INFO, 9.1.0).
        """
        available = {
            choice.source_type: choice
            for choice in _type_choices(
                self._source_engine,
                self._target_engine,
                target_version=self._target_version,
                oracle_max_string_size=self._oracle_max_string_size,
            )
        }
        by_column = resolve_column_overrides(
            self._column_overrides,
            raw_tables,
            schema=schema,
            source_engine=self._source_engine,
            target_engine=self._target_engine,
            available=available,
            target_version=self._target_version,
            oracle_max_string_size=self._oracle_max_string_size,
        )
        if not available and not by_column:
            return
        target_family = family(self._target_engine)
        table_names = {table.name.casefold() for table in raw_tables}
        for t, (raw_table, table) in enumerate(zip(raw_tables, transformed, strict=True)):
            fk_columns = internal_fk_columns(raw_table, table_names)
            for c, (raw_column, column) in enumerate(zip(raw_table.columns, table.columns, strict=True)):
                choice = choice_for(
                    self._source_engine,
                    self._target_engine,
                    raw_column.source_type,
                    specific=column_key(
                        raw_column.source_type,
                        char_length=raw_column.char_length,
                        display_width=raw_column.display_width,
                        precision=raw_column.precision,
                    ),
                    char_length=raw_column.char_length,
                    oracle_max_string_size=self._oracle_max_string_size,
                )
                if choice is None:
                    continue
                chosen: str | None = None
                if (c_override := by_column.get((t, c))) is not None:
                    chosen, origin = c_override.override.target_type, f"column_overrides[{c_override.override.key!r}]"
                elif choice.source_type in self._type_overrides:
                    chosen, origin = self._type_overrides[choice.source_type], "type_overrides"
                if chosen is not None:
                    new_type, with_check = split_check(
                        choice.render(
                            chosen, raw_column.fractional_precision, target_family, char_length=raw_column.char_length
                        )
                    )
                    # 9.2.0: la alternativa «… CHECK» de un ENUM restringe la columna a sus valores.
                    column.check_values = list(raw_column.enum_values or []) if with_check else None
                    previous = column.target_type
                    column.target_type = new_type
                    column.ddl_comment = None
                    column.warnings = [w for w in column.warnings if w.category != "TYPE"]
                    column.warnings.append(
                        MigrationWarning(
                            table=raw_table.name,
                            column=raw_column.name,
                            category="TYPE",
                            source_type=raw_column.source_type,
                            target_type=new_type,
                            code="TYPE_OVERRIDDEN",
                            message=f"{raw_column.source_type} → {new_type} por {origin} (por defecto, {previous})",
                            severity="INFO",
                        )
                    )
                engine_choice = available.get(choice.source_type)
                if (
                    engine_choice is not None
                    and engine_choice.alternatives
                    and raw_column.name.casefold() not in fk_columns
                ):
                    column.warnings.append(
                        MigrationWarning(
                            table=raw_table.name,
                            column=raw_column.name,
                            category="TYPE",
                            source_type=raw_column.source_type,
                            target_type=column.target_type,
                            code="TYPE_CHOICE_AVAILABLE",
                            message=(
                                f"{raw_column.source_type} admite otro tipo destino con column_overrides "
                                f"({engine_choice.reason})"
                            ),
                            severity="INFO",
                            proposals=(engine_choice.default, *engine_choice.alternatives),
                        )
                    )


class _FilterSelection:
    """Tablas y vistas que ``table_filter`` deja en el plan (5.9.0).

    Al crearla marca con ``outside_filter`` las FK de las tablas del plan hacia tablas del schema que quedan fuera, para
    que el transformer las emita al final (``FK_OUTSIDE_FILTER``) y ``align_fk_types`` no las alinee.
    """

    def __init__(self, kept_tables: set[str], kept_views: list[bool], frontier: list[str]) -> None:
        self._kept_tables = kept_tables
        #: Por vista extraída, si queda en el plan.
        self.kept_views = kept_views
        self.frontier = frontier

    @classmethod
    def of(
        cls, table_filter: TableFilter, raw_tables: list[Any], raw_views: list[Any], schema: str
    ) -> _FilterSelection:
        """Aplica ``table_filter`` a las tablas y vistas extraídas.

        Raises:
            ValueError: No queda ninguna tabla ni vista.
        """
        kept_tables = {table.name.casefold() for table in raw_tables if table_filter.matches(table.name)}
        kept_views = [table_filter.matches(view.name) for view in raw_views]
        if not kept_tables and not any(kept_views):
            raise InvalidArgumentError(
                f"Ninguna tabla ni vista del schema {schema!r} casa con el filtro de tablas "
                f"(incluir={list(table_filter.include)}, excluir={list(table_filter.exclude)})",
                code="TABLE_FILTER_NO_MATCH",
                params={"schema": schema, "include": list(table_filter.include), "exclude": list(table_filter.exclude)},
            )
        edges: list[tuple[str, str]] = []
        for table in raw_tables:
            if table.name.casefold() not in kept_tables:
                continue
            for fk in table.foreign_keys:
                if not fk.is_external:
                    edges.append((table.name, fk.ref_table))
                    fk.outside_filter = fk.ref_table.casefold() not in kept_tables
        # Las FK que llegan a las tablas del plan desde fuera también cuentan para la frontera.
        edges.extend(
            (table.name, fk.ref_table)
            for table in raw_tables
            if table.name.casefold() not in kept_tables
            for fk in table.foreign_keys
            if not fk.is_external and fk.ref_table.casefold() in kept_tables
        )
        kept_names = [table.name for table in raw_tables if table.name.casefold() in kept_tables]
        frontier = table_filter.frontier_of(kept_names, edges) if table_filter.frontier else []
        return cls(kept_tables, kept_views, frontier)

    def tables(self, raw_tables: list[Any], transformed: list[CanonicalTable]) -> list[CanonicalTable]:
        """Tablas transformadas del plan (``transformed`` va en el orden de ``raw_tables``)."""
        return [
            new for raw, new in zip(raw_tables, transformed, strict=True) if raw.name.casefold() in self._kept_tables
        ]


#: Destinos en los que dos columnas de una tabla que solo difieren en mayúsculas chocan SIEMPRE (Oracle las emite en
#: mayúsculas; MySQL/MariaDB no distinguen mayúsculas en nombres de columna) → ERROR. SQL Server depende de la
#: collation (por defecto no distingue) → WARNING. PostgreSQL entrecomilla con el case exacto → sin aviso.
_COLUMN_CASE_COLLISION_SEVERITY: dict[str, str] = {
    "oracle": "ERROR",
    "mariadb": "ERROR",
    "mysql": "ERROR",
    "sqlserver": "WARNING",
}
#: Tablas y vistas: Oracle las emite en mayúsculas → ERROR; SQL Server (collation) y MySQL/MariaDB
#: (``lower_case_table_names``) dependen de la configuración → WARNING; PostgreSQL → WARNING solo por referencias
#: sin comillas (comportamiento de CMP-02).
_OBJECT_CASE_COLLISION_SEVERITY: dict[str, str] = {"oracle": "ERROR"}


def _case_collision_warnings(
    target_engine: str, tables: list[CanonicalTable], views: list[CanonicalView]
) -> list[MigrationWarning]:
    """Avisos de nombres que solo difieren en mayúsculas, con la severidad del destino (A8).

    Antes solo se avisaba de tablas/vistas, siempre como WARNING y afirmando que el DDL no colisionaba; hacia Oracle
    (ORA-00955, ORA-00957), MySQL/MariaDB (1060) y SQL Server (2705, 2714) el ``CREATE TABLE`` fallaba. Con ERROR,
    ``MigrationPlan.execute`` se niega a empezar.
    """
    warnings: list[MigrationWarning] = []
    object_severity = _OBJECT_CASE_COLLISION_SEVERITY.get(target_engine, "WARNING")
    names = [table.name for table in tables] + [view.name for view in views]
    for name_a, name_b in find_case_insensitive_collisions(names):
        if object_severity == "ERROR":
            detail = f"en {target_engine} ambos se crean con el mismo nombre y el segundo CREATE falla"
        elif target_engine == "postgresql":
            detail = "el DDL migrado los entrecomilla y no colisiona, pero una referencia sin comillas los confundiría"
        else:
            detail = f"en {target_engine} colisionan si el destino no distingue mayúsculas (collation o configuración)"
        warnings.append(
            MigrationWarning(
                table=name_a,
                column=None,
                category="IDENTIFIER_CASE_COLLISION",
                target_type=name_b,
                message=f"Identificadores '{name_a}' y '{name_b}' solo difieren en mayúsculas/minúsculas: {detail}.",
                severity=object_severity,  # type: ignore[arg-type]
            )
        )
    column_severity = _COLUMN_CASE_COLLISION_SEVERITY.get(target_engine)
    if column_severity is None:
        return warnings
    for table in tables:
        for name_a, name_b in find_case_insensitive_collisions(c.name for c in table.columns if not c.omit):
            warnings.append(
                MigrationWarning(
                    table=table.name,
                    column=name_b,
                    category="IDENTIFIER_CASE_COLLISION",
                    target_type=name_a,
                    message=(
                        f"Tabla '{table.name}': las columnas '{name_a}' y '{name_b}' solo difieren en "
                        f"mayúsculas/minúsculas; en {target_engine} "
                        + (
                            "son la misma columna y el CREATE TABLE falla. Renombrar una en el origen o en el DDL."
                            if column_severity == "ERROR"
                            else "chocan si la collation no distingue mayúsculas (la de por defecto no lo hace)."
                        )
                    ),
                    severity=column_severity,  # type: ignore[arg-type]
                )
            )
    return warnings


__all__: list[str] = [
    "MigrationPlanner",
    "NumberFallback",
    "NumericFallback",
]
