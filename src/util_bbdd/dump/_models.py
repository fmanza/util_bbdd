"""Tipos de datos públicos del módulo dump.

Separados en un módulo propio para romper la dependencia circular entre
``orchestrator`` y ``reporters``.
"""

from __future__ import annotations

import hashlib
import json

from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

from sqlalchemy import Engine

from util_bbdd._core.exceptions import InvalidArgumentError
from util_bbdd._core.i18n import Locale, Translator, validate_locale
from util_bbdd._core.validation import OptionalPathField, PathField, validate_batch_config
from util_bbdd.audit.contracts import AuditSink
from util_bbdd.bulk._models import IndexActionResult, PKSyncResult
from util_bbdd.bulk._support.rejects import validate_isolation
from util_bbdd.bulk._support.secondary_indexes import IndexMode, resolve_index_mode
from util_bbdd.metadata.table_filter import TableFilter

# IndexActionResult vive en bulk desde 3.2.0 (lo devuelven también maintenance_scope y ParallelBulkLoader); se reexporta.
__all__: list[str] = ["IndexActionResult", "PKSyncResult"]


@dataclass
class ConstraintResult:
    """Resultado de rehabilitar una constraint individual en el destino.

    ``error_msg``: primera línea del error, sin la sentencia ni sus parámetros y con los valores enmascarados (4.4.0).
    """

    table_name: str
    constraint_name: str
    dialect: str
    status: Literal["enabled", "failed", "unverified"]
    error_msg: str = ""


@dataclass
class DumpConfig:
    """Configuración de un volcado de datos de esquema/BD origen a destino.

    Args:
        source_engine: Engine SQLAlchemy del esquema origen (lectura).
        target_engine: Engine SQLAlchemy del esquema destino (escritura).
            **Recomendación para MariaDB/MySQL:** crear con ``pool_pre_ping=True`` y
            ``pool_recycle=3600`` para evitar ``InterfaceError: Server has gone away``
            cuando el pool reutiliza conexiones ociosas entre tablas::

                target_engine = create_engine(url, pool_pre_ping=True, pool_recycle=3600)

        source_schema: Nombre del schema origen; ``None`` usa el default del engine.
        target_schema: Nombre del schema destino; ``None`` usa el default del engine.
        tables: Tablas a volcar. ``None`` = todas las tablas del origen (o las de ``table_filter``).
        chunk_size: Filas por chunk de lectura del origen. También es el lote de escritura
            salvo que ``write_batch_size`` indique otro (ver abajo).
            **Tablas con columnas TEXT/BLOB/JSON extensas:** el tamaño del paquete INSERT
            puede superar ``max_allowed_packet`` del servidor MariaDB/MySQL (16 MB por
            defecto), produciendo ``Lost connection to server during query``. Reduce el
            valor (p.ej. ``chunk_size=500`` o ``chunk_size=100``) o aumenta
            ``max_allowed_packet`` en el servidor (``SET GLOBAL max_allowed_packet=67108864``).
        output_dir: Directorio donde guardar el informe Excel (``str`` o ``Path``; se guarda como ``Path``).
        truncate_target: ``True`` = limpiar tablas destino antes de cargar; recomendado para volcados completos.
            ``False`` (default desde 5.0.0; antes ``True``, G30) = modo append: no se borra nada del destino.
        bulk_audit_path: Ruta (``str`` o ``Path``) del CSV de auditoría para los inserts en destino.
            ``None`` (default) = los inserts no se registran en auditoría.
        collect_row_counts: Si ``True`` (default), se ejecutan ``COUNT(*)`` sobre origen
            y destino por tabla para obtener la volumetría real. ``False`` los omite y
            usa ``-1`` como sentinel; útil en volcados de alto volumen donde el conteo
            es costoso (Oracle sin estadísticas actualizadas, tablas muy grandes).
        type_check: Avisos de tipos de :meth:`DumpOrchestrator.plan` (9.1.0): ``"warn"`` (default) los añade a
            ``DumpPlan.warnings`` (``TYPE_NARROWING``, ``TYPE_LOB_TO_VARCHAR``, ``TYPE_TZ_LOSS``,
            ``TYPE_UNSUPPORTED_SOURCE``, ``ORACLE_EMPTY_STRING``); ``"strict"`` además hace que ``run()`` falle con
            ``DUMP_TYPE_CHECK_FAILED`` antes de escribir si hay alguno; ``"off"`` no los calcula. Son avisos: la huella
            del plan no cambia.
        profile_data: Con ``True`` (9.1.0), un ``TYPE_NARROWING`` de texto solo se avisa si el dato más largo del
            origen no cabe en el destino (``MAX(LENGTH(...))``: recorre la columna). Default ``False``.
        timezone_policy: Fechas con zona del origen (9.1.0). ``"naive"`` (default): como antes (Oracle entrega la
            hora local sin zona). ``"utc"``: el instante en UTC (con zona si el destino la guarda; sin ella, la hora
            UTC). ``"offset_text"``: texto ISO 8601 con el desfase (``2026-01-01T10:00:00+02:00``), para destinos de
            texto.
        empty_string_policy: Cadenas vacías hacia Oracle, que las guarda como NULL (9.1.0). ``"null"`` (default): como
            antes. ``"space"``: un espacio. ``"error"``: la tabla falla con ``DUMP_EMPTY_STRING_TO_ORACLE``.
        nan_policy: ``NaN`` en columnas numéricas (9.1.0). ``"null"`` (default): NULL, como antes. ``"error"``: la
            tabla falla con ``DUMP_NAN_VALUE``. ``"keep"``: se escribe ``NaN`` (destinos que lo admiten: PostgreSQL,
            ``BINARY_DOUBLE`` de Oracle; en el resto el motor dará error).
        zero_date_policy: Fechas cero de MariaDB/MySQL (``0000-00-00``, 9.1.0). ``"error"`` (default): como antes, el
            destino las rechaza. ``"null"``: NULL.
        unsupported_columns: Columnas de un tipo que el volcado no sabe leer (``NullType`` sin proyección, 9.1.0).
            ``"error"`` (default): se leen tal cual, como antes. ``"skip"``: no se leen ni se escriben. ``"as_text"``:
            se leen convertidas a texto en el origen.
        bfile_mode: Columnas ``BFILE`` de Oracle (9.1.0). ``"path"`` (default): ``DIRECTORIO/fichero`` como texto, el
            tipo que da ``MigrationPlanner`` (``VARCHAR(512)``/``TEXT``). ``"content"``: los bytes del fichero (el
            directorio tiene que existir y ser legible por el usuario del origen; destino binario). ``"skip"``: no se
            copian. Antes la tabla fallaba.
        max_chunk_bytes: Tope aproximado de bytes por lote de lectura (9.1.0; ``None``, default: lotes de
            ``chunk_size`` filas). Con LOB grandes, cada tabla se lee en lotes de ``max_chunk_bytes // bytes por fila``
            filas (estimados con una muestra de 32 filas), como mucho ``chunk_size``. Reduce la memoria pico y evita
            paquetes demasiado grandes hacia MySQL/MariaDB (sustituye al aviso de ``max_allowed_packet``). Medido con
            BLOB de 4 KB–1 MB y lotes de ~16 MB: memoria pico −37 % hacia MariaDB y −25 % hacia PostgreSQL.
        server_side_copy: ``"off"`` (default) o ``"auto"`` (9.1.0). Con ``"auto"``, el mismo motor en los dos lados y
            ``on_error="raise"``, cada tabla se copia dentro del servidor con un ``INSERT … SELECT`` si la conexión del
            destino ve la tabla del origen (sonda ``WHERE 1=0``): las filas no pasan por Python. Si la sonda o el
            ``INSERT`` fallan, la tabla va por la vía normal. Los valores los convierte el motor (un ``NaN`` se copia
            como ``NaN``; la vía normal lo escribe como ``NULL``) y la tabla no tiene registro en la auditoría de
            ``bulk``; el progreso da una sola actualización por tabla.
        row_count_mode: ``"exact"`` (default) o ``"estimate"`` (9.1.0). Con ``"estimate"`` y ``collect_row_counts``, las
            filas del **origen** (``source_rows``: total del progreso y cota de ``parallel_pk_ranges="auto"``) salen de
            las estadísticas del catálogo (:func:`util_bbdd.metadata.estimate_row_counts`) sin ``COUNT(*)``; una tabla
            sin estadísticas se cuenta. Los recuentos del destino siguen siendo exactos, así que las filas cargadas
            (``target_rows_after - target_rows_before``) no cambian. Útil con orígenes enormes y estadísticas al día.
        read_consistency: ``"off"`` (default) o ``"snapshot"`` (9.10.0, ADR-007). Con ``"off"`` cada tabla se lee en su
            momento: si el origen recibe escrituras durante el volcado, el destino puede mezclar instantes distintos (una
            línea sin su pedido). Con ``"snapshot"`` todas las lecturas ven el origen en el mismo instante, o el volcado
            falla antes de tocar el destino (``DUMP_CONSISTENT_READ_UNAVAILABLE``). PostgreSQL conserva el paralelo;
            MySQL, MariaDB (solo tablas InnoDB), SQL Server (con ``ALLOW_SNAPSHOT_ISOLATION``), Oracle y SQLite leen las
            tablas de una en una. Mantiene una transacción abierta en el origen mientras dura la carga y no usa
            ``server_side_copy``.
        sync_pk_sequences: Si ``True`` (default), ejecuta la Fase 6a tras la carga:
            resincroniza los contadores PK (sequence / IDENTITY / AUTO_INCREMENT) en el
            destino para que coincidan con el ``MAX`` real de cada columna. Desactivar
            con ``False`` si se gestiona la resincronización manualmente o si el motor
            destino no soporta la operación con los permisos disponibles.
        commit_every_n_chunks: Si se indica (entero ≥ 1), la carga de cada tabla commitea
            cada N lotes de ``chunk_size`` filas en lugar de en una única transacción por
            tabla, acotando el tamaño de la transacción (undo/redo log) en tablas muy
            grandes. ``None`` (default) = una transacción por tabla (atómico por tabla).
            **Advertencia:** con la cadencia activa la carga de una tabla deja de ser
            atómica; un fallo a mitad deja committeados los lotes anteriores de esa tabla
            (coherente con la semántica best-effort del volcado).
        manage_indexes: ``True`` o ``"secondary"`` (3.2.0, equivalentes): deshabilita los índices secundarios
            **no únicos** del destino antes de la carga y los reconstruye al final, acelerando los INSERT en
            tablas con muchos índices. ``False`` (default) = no se tocan los índices. Misma estrategia que
            ``BulkCrud.maintenance_scope(disable_indexes=...)`` (``bulk/_support/secondary_indexes.py``):
            mssql ``ALTER INDEX DISABLE``→``REBUILD`` (solo NONCLUSTERED), oracle ``UNUSABLE``→``REBUILD``,
            postgresql ``DROP``+recreate desde ``pg_get_indexdef``, mariadb/mysql (desde 3.2.0) InnoDB ``DROP
            INDEX`` + un ``ALTER TABLE … ADD INDEX`` por tabla y MyISAM/Aria ``DISABLE KEYS`` (el DDL de lo que se
            borra se loguea antes). Nunca toca índices que respaldan PK/UNIQUE ni, en InnoDB, los que necesita una
            FK. Efecto medido a 3,5M filas con 2 índices secundarios (tras solapar lectura y escritura): Oracle
            −14 % (reconstrucción 2,7 s), SQL Server −8 %, PostgreSQL sin ganancia; en una carga directa con
            ``bulk`` la ganancia es mayor (sesión 2026-10-18b, G0). Compensa más cuantos más índices secundarios
            tenga el destino; no se activa automáticamente.
            ``"all"`` (3.3.0): además, índices únicos y PK/UNIQUE (nunca el índice clustered ni la PK de InnoDB o de
            una IOT), con las FK que los referencian (SQL Server y Oracle las reactivan; PostgreSQL las borra y
            recrea ``NOT VALID`` + ``VALIDATE``). La unicidad **no se comprueba** durante la carga: solo para datos
            ya validados (p. ej. la carga final de un proceso con iteraciones de calidad). Exige
            ``truncate_target=True`` y no admite ``on_error="isolate"`` (los duplicados no darían error que apartar).
            Si un único no se puede reconstruir (duplicados), el resultado del índice es ``"failed"`` con las claves
            repetidas en ``error_msg``.
        validate_fks_after: MariaDB/MySQL (3.3.0; por defecto desde 3.4.0): tras reactivar ``FOREIGN_KEY_CHECKS``,
            comprueba con un ``NOT EXISTS`` por FK que no se cargaron filas huérfanas (``constraint_results`` pasa de
            ``"unverified"`` a ``"enabled"``/``"failed"``). En el resto de motores la validación ya se hace al
            reactivar (en SQLite, siempre). ``True`` (default desde 3.4.0); ``False`` deja la fila única ``"unverified"``.
        table_filter: Patrones de las tablas del origen que se vuelcan (5.9.0; ``TableFilter.from_patterns`` de
            :mod:`util_bbdd.metadata`), con la semántica del filtro de la documentación: *glob* sin distinguir
            mayúsculas, ``exclude`` gana a ``include``. Incompatible con ``tables``. Se resuelve contra el catálogo en
            cada :meth:`DumpOrchestrator.plan` y :meth:`~DumpOrchestrator.run`; las FK hacia tablas que quedan fuera
            dan el aviso ``OUTSIDE_REFERENCES`` del plan. Si no casa ninguna tabla, ``plan()``/``run()`` lanzan
            ``DumpError``.
        locale: Idioma del informe Excel (5.10.0): ``"es"`` (default) o ``"en"``. Traduce nombres de hoja, cabeceras
            y textos fijos; los nombres de tablas, columnas y los mensajes de error del motor no cambian.
        max_parallel_tables: Número máximo de tablas a cargar concurrentemente dentro de
            un mismo nivel topológico FK (tablas mutuamente independientes). ``1`` (default)
            = carga secuencial. Valores > 1 usan un ``ThreadPoolExecutor`` con una instancia
            ``BulkCrud`` por hilo. Las tablas en ciclos FK se cargan siempre secuencialmente.
            Se degrada automáticamente (con warning) a la capacidad real del pool de
            conexiones (``pool_size + max_overflow``) de origen/destino. La auditoría sigue
            activa bajo paralelismo: las escrituras de los hilos al mismo CSV se serializan
            con un lock por ruta.
        parallel_pk_ranges: Número de rangos contiguos de PK en que particionar la carga de
            **cada** tabla con PK de una sola columna entera (``WHERE pk >= lo AND pk < hi``),
            cargados en paralelo con su propia ``BulkCrud``. ``1`` (default) = sin
            particionado. Solo aplica a tablas cuya PK es una única columna entera presente
            en las columnas comunes; el resto se cargan completas. La concurrencia total
            (``max_parallel_tables * parallel_pk_ranges``) se degrada con warning a la
            capacidad real del pool. **Requiere** que el destino no tenga triggers per-fila
            dependientes del orden de inserción. Efecto medido con 4 rangos a 3,5M filas (frente a la
            carga secuencial, que ya solapa lectura y escritura): SQL Server −37 % (recomendado);
            PostgreSQL −9 % y Oracle −2 % (poca ganancia); MySQL y MariaDB casi el doble de tiempo
            (no recomendado; se avisa en el log); SQLite se fuerza a 1 (un solo escritor).
            ``"auto"`` (v3.0.0): el número de rangos de cada tabla lo decide ``ParallelPlanner`` con el motor de
            destino y las filas del origen (el ``COUNT(*)`` de ``collect_row_counts``; sin él, la cota
            ``MAX(pk) − MIN(pk) + 1``, que sobrestima si la PK tiene huecos), con las mediciones de arriba: hoy solo
            particiona con destino SQL Server y tablas de 3,5M filas o más (4 rangos, o menos si el pool no da para
            ``max_parallel_tables`` × 4); el resto se carga entera. El motivo de cada tabla queda en el log (INFO).
        write_batch_size: Filas por lote de escritura en el destino (una sentencia ``COPY`` o
            ``executemany`` por lote). ``None`` (default): 20 000 con destino PostgreSQL (``COPY``,
            −31 % a 3,5M filas frente a 5 000) y ``chunk_size`` en el resto de motores (en SQL Server
            un lote de 20 000 fue un 81 % más lento). Con ``commit_every_n_chunks`` el default es
            siempre ``chunk_size``, para no cambiar cada cuántas filas se confirma. Un entero fija el
            lote en todos los motores. La lectura sigue siendo por ``chunk_size``; los chunks leídos
            se agrupan hasta completar el lote (+1 lote en memoria).
        on_error: Como ``RejectOptions(on_error=...)`` de ``BulkCrud``: con ``"isolate"`` las filas que el destino no admite (PK duplicada,
            NOT NULL, valor demasiado largo o fuera de precisión) se apartan a ``rejects_csv_path`` y el resto de la
            tabla se copia; la tabla queda ``success`` con ``TableDumpResult.rows_rejected``. Durante la carga las
            constraints del destino están desactivadas: las FK y los CHECK no fallan aquí (una fila huérfana se copia y
            falla al rehabilitar la constraint, como sin aislamiento). La posición (``fila``) es la de la lectura del
            origen (``SELECT`` sin ``ORDER BY``: no se repite entre volcados); con ``parallel_pk_ranges`` es la del
            rango, que va en la columna ``particion``. Fase 4, sesión 2026-10-01u.
        rejects_csv_path: CSV de rechazos común a todas las tablas (ver ``BulkCrud``). Obligatorio con
            ``on_error="isolate"``.
        max_rejects: Filas que cada tabla (o cada rango, con ``parallel_pk_ranges``) puede rechazar; la siguiente deja
            esa tabla en error y el volcado sigue. ``None`` (default): sin límite.
        bulk_audit_strict: Se pasa como ``audit_strict`` a cada ``BulkCrud`` y ``ParallelBulkLoader`` del volcado.
            ``False`` (default): un fallo al escribir el CSV de auditoría no interrumpe la carga; se registra como
            ERROR y se cuenta en ``DumpResult.audit_summary.audit_failures``. ``True``: el fallo deshace la carga de
            esa tabla (o partición) y queda como error de la tabla.
        audit_sink: Destino opcional de eventos de auditoría (:mod:`util_bbdd.audit`, p. ej. ``JsonLinesAuditSink``).
            Recibe los eventos ``operation`` de las ``BulkCrud`` del volcado y los ``partition``/``run`` de las cargas
            por rangos (con ``bulk_audit_strict`` como política de fallo de los ``operation``), el evento ``table`` de
            cada tabla al terminar su carga (4.4.0; antes, al final) y, al terminar, uno por tabla sin destino,
            constraint, índice y contador PK, y un ``run`` de cierre. Todos llevan el mismo ``run_id``
            (``DumpResult.audit_run_id``). Se puede usar sin ``bulk_audit_path``. Un fallo al escribir estos eventos se
            registra como ERROR y no cambia el resultado (el evento de una tabla que falla se reintenta al final).
            ``None`` (default): sin eventos.

    Raises:
        ValueError: Si ``chunk_size`` no es un entero ≥ 1, o si ``commit_every_n_chunks`` o ``write_batch_size`` no son
            ``None`` ni un entero ≥ 1, o si ``on_error``, ``rejects_csv_path`` y ``max_rejects`` no son una
            combinación válida (las reglas de ``BulkCrud``), o si ``output_dir``, ``bulk_audit_path`` o
            ``rejects_csv_path`` no son ``str`` ni ``Path``, o ``parallel_pk_ranges`` no es un entero ni ``"auto"``, o
            ``locale`` no es un idioma soportado. Se valida al construir, antes de tocar el destino.
    """

    source_engine: Engine
    target_engine: Engine
    source_schema: str | None = None
    target_schema: str | None = None
    tables: list[str] | None = None
    chunk_size: int = 5000
    # Rutas: aceptan str o Path (v1.1.0) y se leen siempre como Path (T-09: descriptores, antes anotadas StrPath).
    output_dir: PathField = PathField(Path())
    truncate_target: bool = False
    bulk_audit_path: OptionalPathField = OptionalPathField()
    collect_row_counts: bool = True
    row_count_mode: Literal["exact", "estimate"] = "exact"
    server_side_copy: Literal["off", "auto"] = "off"
    max_chunk_bytes: int | None = None
    type_check: Literal["warn", "strict", "off"] = "warn"
    profile_data: bool = False
    timezone_policy: Literal["naive", "utc", "offset_text"] = "naive"
    empty_string_policy: Literal["null", "space", "error"] = "null"
    nan_policy: Literal["null", "error", "keep"] = "null"
    zero_date_policy: Literal["error", "null"] = "error"
    unsupported_columns: Literal["error", "skip", "as_text"] = "error"
    bfile_mode: Literal["path", "content", "skip"] = "path"
    read_consistency: Literal["off", "snapshot"] = "off"
    sync_pk_sequences: bool = True
    commit_every_n_chunks: int | None = None
    manage_indexes: bool | IndexMode = False
    max_parallel_tables: int = 1
    parallel_pk_ranges: int | Literal["auto"] = 1
    bulk_audit_strict: bool = False
    write_batch_size: int | None = None
    on_error: Literal["raise", "isolate"] = "raise"
    rejects_csv_path: OptionalPathField = OptionalPathField()
    max_rejects: int | None = None
    audit_sink: AuditSink | None = None
    validate_fks_after: bool = True
    table_filter: TableFilter | None = None
    locale: Locale = "es"

    def __post_init__(self) -> None:
        validate_locale(self.locale)
        if self.row_count_mode not in ("exact", "estimate"):
            raise InvalidArgumentError(
                f"row_count_mode debe ser 'exact' o 'estimate', recibido: {self.row_count_mode!r}",
                code="DUMP_ROW_COUNT_MODE_INVALID",
                params={"value": self.row_count_mode},
            )
        if self.read_consistency not in ("off", "snapshot"):
            raise InvalidArgumentError(
                f"read_consistency debe ser 'off' o 'snapshot', recibido: {self.read_consistency!r}",
                code="DUMP_READ_CONSISTENCY_INVALID",
                params={"value": self.read_consistency},
            )
        if self.max_chunk_bytes is not None and (
            isinstance(self.max_chunk_bytes, bool)
            or not isinstance(self.max_chunk_bytes, int)
            or self.max_chunk_bytes < 1
        ):
            raise InvalidArgumentError(
                f"max_chunk_bytes debe ser un entero positivo o None, recibido: {self.max_chunk_bytes!r}",
                code="DUMP_MAX_CHUNK_BYTES_INVALID",
                params={"value": self.max_chunk_bytes},
            )
        if self.type_check not in ("warn", "strict", "off"):
            raise InvalidArgumentError(
                f"type_check debe ser uno de warn, strict, off; recibido: {self.type_check!r}",
                code="DUMP_TYPE_CHECK_INVALID",
                params={"value": self.type_check},
            )
        if self.timezone_policy not in ("naive", "utc", "offset_text"):
            raise InvalidArgumentError(
                f"timezone_policy debe ser uno de naive, utc, offset_text; recibido: {self.timezone_policy!r}",
                code="DUMP_TIMEZONE_POLICY_INVALID",
                params={"value": self.timezone_policy},
            )
        if self.empty_string_policy not in ("null", "space", "error"):
            raise InvalidArgumentError(
                f"empty_string_policy debe ser uno de null, space, error; recibido: {self.empty_string_policy!r}",
                code="DUMP_EMPTY_STRING_POLICY_INVALID",
                params={"value": self.empty_string_policy},
            )
        if self.nan_policy not in ("null", "error", "keep"):
            raise InvalidArgumentError(
                f"nan_policy debe ser uno de null, error, keep; recibido: {self.nan_policy!r}",
                code="DUMP_NAN_POLICY_INVALID",
                params={"value": self.nan_policy},
            )
        if self.zero_date_policy not in ("error", "null"):
            raise InvalidArgumentError(
                f"zero_date_policy debe ser uno de error, null; recibido: {self.zero_date_policy!r}",
                code="DUMP_ZERO_DATE_POLICY_INVALID",
                params={"value": self.zero_date_policy},
            )
        if self.unsupported_columns not in ("error", "skip", "as_text"):
            raise InvalidArgumentError(
                f"unsupported_columns debe ser uno de error, skip, as_text; recibido: {self.unsupported_columns!r}",
                code="DUMP_UNSUPPORTED_COLUMNS_INVALID",
                params={"value": self.unsupported_columns},
            )
        if self.bfile_mode not in ("path", "content", "skip"):
            raise InvalidArgumentError(
                f"bfile_mode debe ser uno de path, content, skip; recibido: {self.bfile_mode!r}",
                code="DUMP_BFILE_MODE_INVALID",
                params={"value": self.bfile_mode},
            )
        if self.server_side_copy not in ("off", "auto"):
            raise InvalidArgumentError(
                f"server_side_copy debe ser 'off' o 'auto', recibido: {self.server_side_copy!r}",
                code="DUMP_SERVER_SIDE_COPY_INVALID",
                params={"value": self.server_side_copy},
            )
        if self.table_filter is not None:
            if not isinstance(self.table_filter, TableFilter):
                raise InvalidArgumentError(
                    f"table_filter debe ser un TableFilter (TableFilter.from_patterns), recibido: {self.table_filter!r}",
                    code="DUMP_TABLE_FILTER_INVALID",
                    params={"value": repr(self.table_filter)},
                )
            if self.tables is not None:
                raise InvalidArgumentError(
                    "Indica tables o table_filter, no los dos: tables es la lista exacta de tablas.",
                    code="DUMP_TABLES_AND_TABLE_FILTER",
                    params={},
                )
        # Validar aquí y no en la primera BulkCrud: run() la crea después de vaciar el destino (truncate_target), así que
        # un chunk_size o commit_every_n_chunks inválido vaciaba las tablas y luego fallaba; con chunk_size=0 y
        # write_batch_size no se leía nada y la tabla quedaba vacía con estado "success".
        # Refactor v0.30.1: usa validador centralizado validate_batch_config().
        validate_batch_config(self.chunk_size, self.commit_every_n_chunks, self.write_batch_size)
        # v1.1.0: con output_dir como str, run() cargaba los datos y fallaba al escribir el informe sin devolver el
        # DumpResult; bulk_audit_path como str fallaba antes de cargar. Las rutas ya llegan aquí como Path: las
        # normalizan y validan sus descriptores (PathField/OptionalPathField) al asignarse en __init__.
        validate_isolation(self.on_error, self.rejects_csv_path, self.max_rejects)
        if resolve_index_mode(self.manage_indexes, "manage_indexes") == "all":
            # AUDIT_PLAN F2/F3 (sesión 2026-10-18b): sin unicidad durante la carga, los duplicados contra filas ya
            # existentes o los que "isolate" debería apartar solo aparecerían al reconstruir.
            if not self.truncate_target:
                raise InvalidArgumentError(
                    "manage_indexes='all' exige truncate_target=True (el destino debe empezar vacío).",
                    code="DUMP_MANAGE_INDEXES_ALL_NEEDS_TRUNCATE",
                    params={},
                )
            if self.on_error == "isolate":
                raise InvalidArgumentError(
                    "manage_indexes='all' no admite on_error='isolate': los duplicados no darían error.",
                    code="DUMP_MANAGE_INDEXES_ALL_WITH_ISOLATE",
                    params={},
                )
        ranges = self.parallel_pk_ranges
        if ranges != "auto" and (isinstance(ranges, bool) or not isinstance(ranges, int)):
            raise InvalidArgumentError(
                f"parallel_pk_ranges debe ser un entero o 'auto', recibido: {ranges!r}",
                code="DUMP_PARALLEL_PK_RANGES_INVALID",
                params={"value": repr(ranges)},
            )


#: Qué pasó con la copia dentro del servidor de una tabla (``TableDumpResult.server_copy``, 9.6.0).
ServerCopyStatus = Literal[
    "applied",
    "different_engine",
    "different_server",
    "isolate",
    "value_conversion",
    "rejected_by_engine",
    "consistent_read",
]

#: Cómo se leyó el origen con ``read_consistency="snapshot"``: ``"shared"`` (varias conexiones con la misma foto) o
#: ``"single"`` (una sola conexión, una tabla tras otra).
ConsistentReadMode = Literal["shared", "single"]


@dataclass
class TableDumpResult:
    """Resultado del volcado de una tabla individual.

    ``rows_rejected``: filas apartadas al CSV de rechazos con ``DumpConfig(on_error="isolate")``; la tabla puede ser
    ``success`` con filas rechazadas. Con estado ``error`` (p. ej. ``max_rejects`` superado) la carga de la tabla se
    deshizo y no se copió nada, pero los rechazos escritos siguen en el CSV y aquí (B-1, audit-code 2026-10-01).

    ``error_msg`` (G34, 4.4.0): primera línea de cada error, sin la sentencia ni sus parámetros (filas del origen) y con
    los valores que MySQL/MariaDB, SQL Server y PostgreSQL ponen en ella enmascarados (``…``); varios errores, con
    ``"; "``. El CSV de rechazos sí lleva las filas: es su función.

    ``server_copy`` (9.6.0): con ``DumpConfig(server_side_copy="auto")``, ``"applied"`` si la tabla se copió dentro del
    servidor o por qué fue por la vía normal: ``"different_engine"``, ``"different_server"`` (no se pudo demostrar que
    los dos lados son el mismo), ``"isolate"`` (``on_error="isolate"``), ``"value_conversion"`` (la tabla necesita
    convertir valores) o ``"rejected_by_engine"``. ``None`` si no se pidió o la tabla no se cargó.

    ``source_rows_estimated`` (9.6.0): ``source_rows`` sale de las estadísticas (``row_count_mode="estimate"``).

    ``skipped_columns``: columnas del origen que no se copiaron: las que el destino no tiene y, desde 10.8.0, las que
    omiten ``unsupported_columns="skip"`` y ``bfile_mode="skip"``.
    """

    table_name: str
    source_rows: int
    target_rows_before: int
    target_rows_after: int
    status: Literal["success", "missing_target", "skipped", "error"]
    skipped_columns: list[str]
    load_order_position: int
    in_cycle: bool = False
    error_msg: str = ""
    rows_rejected: int = 0
    server_copy: ServerCopyStatus | None = None
    source_rows_estimated: bool = False

    @property
    def row_difference(self) -> int | None:
        """Filas de más (positivo) o de menos (negativo) en el destino al terminar (D-2, 9.6.0).

        Lo esperado son las que había más las del origen menos las apartadas. Distinto de ``0`` no es un error: otra
        aplicación pudo escribir en cualquiera de los dos lados durante el volcado. ``None`` si no se puede saber: la
        tabla no terminó en ``success``, no se contaron las filas o las del origen son estimadas.
        """
        counts = (self.source_rows, self.target_rows_before, self.target_rows_after)
        if self.status != "success" or self.source_rows_estimated or min(counts) < 0:
            return None
        return self.target_rows_after - (self.target_rows_before + self.source_rows - self.rows_rejected)


@dataclass
class DumpAuditSummary:
    """Métricas de auditoría de inserts extraídas del CSV de ``bulk.audit`` al finalizar el volcado.

    Solo se popula cuando ``DumpConfig.bulk_audit_path`` está configurado y el CSV
    contiene entradas del rango temporal del volcado, o cuando hubo fallos al escribirlo
    (``audit_failures > 0``; entonces las métricas del CSV pueden ser 0).

    Attributes:
        total_operaciones: Número de lotes INSERT registrados en auditoría.
        total_filas: Suma de filas insertadas según el CSV de auditoría.
        tiempo_total_seg: Tiempo total de inserción (segundos) según auditoría.
        tiempo_promedio_seg: Tiempo medio por lote INSERT.
        tablas_auditadas: Número de tablas distintas con al menos un INSERT registrado.
        tabla_mas_activa: Tabla con mayor número de lotes INSERT (``None`` si no hay datos).
        audit_path: Ruta del CSV de auditoría consultado.
        audit_failures: Registros de auditoría que no se pudieron escribir en el CSV durante el volcado (con
            ``DumpConfig.bulk_audit_strict=False``). Si es mayor que 0, las métricas anteriores están incompletas.
        audited_rows: Filas que **este volcado** escribió en el CSV, contadas por las ``BulkCrud`` y no leídas del
            fichero. Puede diferir de ``total_filas``, que sale del CSV filtrado por hora e incluye lo que otros procesos
            escriban en el mismo fichero durante el volcado (en ese caso se registra un WARNING).
        unaudited_committed_rows: Filas confirmadas en destino por commits periódicos (``commit_every_n_chunks``) que
            no constan en el CSV porque la carga de su tabla falló a mitad de una operación.
        audit_uncommitted_records: Registros escritos en el CSV antes de un commit que falló (con
            ``bulk_audit_strict=True``): el CSV los tiene y el destino no. ``total_filas`` los incluye.

    Si alguno de ``audit_failures``, ``unaudited_committed_rows`` o ``audit_uncommitted_records`` es mayor que 0, el
    resumen se devuelve aunque el CSV no tenga entradas del volcado.
    """

    total_operaciones: int
    total_filas: int
    tiempo_total_seg: float
    tiempo_promedio_seg: float
    tablas_auditadas: int
    tabla_mas_activa: str | None
    audit_path: Path
    audit_failures: int = 0
    audited_rows: int = 0
    unaudited_committed_rows: int = 0
    audit_uncommitted_records: int = 0


DumpWarningCode = Literal[
    "MISSING_TARGET",
    "NO_COMMON_COLUMNS",
    "SKIPPED_COLUMNS",
    "REQUIRED_TARGET_COLUMNS",
    "GENERATED_TARGET_COLUMNS",
    "OUTSIDE_REFERENCES",
    "FK_CYCLE",
    "CONSTRAINTS_NOT_MANAGED",
    "SQLITE_SOURCE",
    "TYPE_NARROWING",
    "TYPE_LOB_TO_VARCHAR",
    "TYPE_TZ_LOSS",
    "TYPE_UNSUPPORTED_SOURCE",
    "ORACLE_EMPTY_STRING",
    "TRUNCATE_OUTSIDE_CHILDREN",
    "TRUNCATE_CHILDREN_UNKNOWN",
    "CONSISTENT_READ_SERIALIZED",
    "CONSISTENT_READ_NON_TRANSACTIONAL",
]
"""Códigos estables de :class:`DumpPlanWarning` (4.4.0):

- ``MISSING_TARGET``: la tabla no existe en el destino; no se carga (``status="missing_target"`` en ``run()``).
- ``NO_COMMON_COLUMNS``: ninguna columna del origen existe en el destino; no se carga (``status="skipped"``).
- ``SKIPPED_COLUMNS``: columnas del origen que el destino no tiene; no se copian.
- ``REQUIRED_TARGET_COLUMNS``: columnas del destino sin nulos ni valor por defecto que el origen no tiene; la carga de
  la tabla fallará.
- ``GENERATED_TARGET_COLUMNS`` (9.1.0): columnas del origen cuyo destino calcula el motor (calculadas o ``rowversion``
  de SQL Server); no se copian y no cuentan en ``skipped_columns``.
- ``OUTSIDE_REFERENCES``: la tabla tiene FK hacia tablas que no se vuelcan; sus filas deben existir ya en el destino.
- ``FK_CYCLE``: tablas con FK circular; se cargan al final, en el orden del origen.
- ``CONSTRAINTS_NOT_MANAGED``: el destino no admite desactivar constraints; se carga con ellas activas.
- ``SQLITE_SOURCE``: origen SQLite (sin tipos de columna); ver ``DumpOrchestrator``.
- ``TYPE_NARROWING`` (9.1.0): texto más corto o numérico con menos dígitos en el destino; puede truncar o fallar.
- ``TYPE_LOB_TO_VARCHAR`` (9.1.0): un LOB del origen va a una columna de longitud fija.
- ``TYPE_TZ_LOSS`` (9.1.0): una fecha con zona va a una columna sin zona (ver ``timezone_policy``).
- ``TYPE_UNSUPPORTED_SOURCE`` (9.1.0): columna de un tipo que el volcado no sabe leer (ver ``unsupported_columns``).
- ``ORACLE_EMPTY_STRING`` (9.1.0): hacia Oracle, una cadena vacía se guarda como NULL y la columna es NOT NULL (ver
  ``empty_string_policy``).
- ``TRUNCATE_OUTSIDE_CHILDREN`` (9.6.0): con ``truncate_target``, una tabla que se vacía tiene hijas por FK fuera del
  volcado. En MariaDB/MySQL (y SQLite) sus filas quedan huérfanas; en los demás motores el vaciado puede fallar y dejar la
  tabla en ``error``.
- ``TRUNCATE_CHILDREN_UNKNOWN`` (11.1.0): con ``truncate_target`` en MariaDB/MySQL, el usuario no ve todas las tablas de la
  base de destino, así que ``TRUNCATE_OUTSIDE_CHILDREN`` puede faltar. Las hijas de otras bases que no ve no se avisan.
- ``CONSISTENT_READ_SERIALIZED`` (9.10.0): con ``read_consistency="snapshot"``, este motor lee las tablas de una en una:
  ``max_parallel_tables`` y ``parallel_pk_ranges`` no se aplican.
- ``CONSISTENT_READ_NON_TRANSACTIONAL`` (9.10.0): la tabla no es InnoDB; queda fuera de la lectura consistente.

Los avisos de tipos (``TYPE_*`` y ``ORACLE_EMPTY_STRING``) dependen de ``type_check`` y no entran en la huella.
"""


@dataclass(frozen=True)
class DumpPlanWarning:
    """Aviso de :meth:`DumpOrchestrator.plan` (4.4.0).

    Attributes:
        code: Código estable (:data:`DumpWarningCode`), para que quien lo muestre no dependa del texto.
        message: Explicación en español.
        table: Tabla de origen a la que se refiere, o ``None`` si es general.
        key: Clave del texto en los catálogos de idioma (10.0.0), o ``None`` en un aviso construido solo con ``message``.
        params: Datos del texto (columnas, tipos, motor), ya como texto (10.0.0).
    """

    code: DumpWarningCode
    message: str
    table: str | None = None
    key: str | None = None
    params: Mapping[str, str] = field(default_factory=dict, hash=False)

    @classmethod
    def from_catalog(
        cls, code: DumpWarningCode, key: str, table: str | None = None, **params: object
    ) -> DumpPlanWarning:
        """Aviso con el texto ``dump.warning.<key>`` del catálogo; ``message`` queda en español."""
        full_key, values = f"dump.warning.{key}", {name: str(value) for name, value in params.items()}
        return cls(code, Translator("es").t(full_key, **values), table, full_key, values)

    def localized(self, locale: Locale = "es") -> str:
        """Texto del aviso en ``locale`` (10.0.0); sin ``key``, el ``message`` tal cual.

        Raises:
            ValueError: ``locale`` no soportado.

        Example:
            >>> DumpPlanWarning.from_catalog("MISSING_TARGET", "missing_target", "t").localized("en")
            'The table does not exist in the target: it is not loaded.'
        """
        translator = Translator(locale)
        return self.message if self.key is None or locale == "es" else translator.t(self.key, **self.params)


@dataclass(frozen=True)
class DumpPlanTable:
    """Una tabla de :class:`DumpPlan`, en el orden de carga (4.4.0).

    Attributes:
        table_name: Nombre en el origen (``TableDumpResult.table_name``).
        target_table: Nombre en el destino (puede diferir en mayúsculas), o ``None`` si no existe allí.
        load_order_position: Posición de carga, como ``TableDumpResult.load_order_position`` (``-1`` sin destino).
        in_cycle: ``True`` si está en un ciclo de FK.
        skipped_columns: Columnas del origen que el destino no tiene (no se copian).
        required_target_columns: Columnas del destino sin nulos ni valor por defecto que el origen no tiene.
        outside_references: Tablas que no se vuelcan y a las que apunta por FK; con su schema si es otro (10.8.0).
        columns: Parejas ``(columna del origen, columna del destino)`` que se copian, en el orden del origen (10.8.0).
            Entran en :meth:`DumpPlan.fingerprint` (11.0.0).
    """

    table_name: str
    target_table: str | None
    load_order_position: int
    in_cycle: bool = False
    skipped_columns: tuple[str, ...] = ()
    required_target_columns: tuple[str, ...] = ()
    outside_references: tuple[str, ...] = ()
    columns: tuple[tuple[str, str], ...] = ()


@dataclass(frozen=True)
class DumpPlan:
    """Vista previa de un volcado: lo que haría ``run()`` sin escribir nada (``DumpOrchestrator.plan()``, 4.4.0).

    Attributes:
        load_order: Orden de carga, el mismo que daría ``DumpResult.load_order`` con el mismo catálogo.
        cycles: Grupos de tablas con FK circular (``DumpResult.cycles_detected``).
        missing_target: Tablas del origen que no existen en el destino.
        tables: Una entrada por tabla, en el orden de ``load_order``.
        warnings: Avisos por tabla y generales.
        constraints_managed: ``True`` si ``run()`` desactiva las constraints del destino durante la carga (en SQLite, solo
            si el Engine las comprueba).
    """

    load_order: list[str]
    cycles: list[list[str]]
    missing_target: list[str]
    tables: tuple[DumpPlanTable, ...]
    warnings: tuple[DumpPlanWarning, ...]
    constraints_managed: bool

    def fingerprint(self) -> str:
        """Huella (SHA-256 hex) de lo que cargaría el volcado (7.1.0, util_bbdd_web G66).

        Cubre, por tabla, origen, destino, posición de carga, ciclo, columnas omitidas, obligatorias sin valor,
        referencias fuera del volcado y las columnas que se copian, cada una con la del destino a la que va (11.0.0; su
        orden no cuenta); los ciclos (ordenados), las tablas sin destino y ``constraints_managed``. No cubre los avisos
        (su texto puede cambiar), los tipos de las columnas ni las filas. Sirve para comprobar, antes de escribir, que el
        catálogo no cambió desde la vista previa: compara la huella de un ``plan()`` nuevo con la guardada.

        La fórmula es estable entre versiones menores. La huella solo cambia en una de ellas si se corrige algo del propio
        plan, y el CHANGELOG lo dice. Una huella guardada con 10.x no coincide con la de 11.0: repite la vista previa.

        Example:
            >>> plan = orchestrator.plan()  # doctest: +SKIP
            >>> orchestrator.plan().fingerprint() == plan.fingerprint()  # doctest: +SKIP
            True
        """
        shape = {
            "tables": [
                [t.table_name, t.target_table, t.load_order_position, t.in_cycle, list(t.skipped_columns),
                 list(t.required_target_columns), list(t.outside_references), sorted(map(list, t.columns))]
                for t in self.tables
            ],
            "cycles": sorted(sorted(group) for group in self.cycles),
            "missing_target": sorted(self.missing_target),
            "constraints_managed": self.constraints_managed,
        }  # fmt: skip
        payload = json.dumps(shape, ensure_ascii=False, separators=(",", ":"), sort_keys=True)
        return hashlib.sha256(payload.encode("utf-8")).hexdigest()


@dataclass
class DumpResult:
    """Resultado completo de un volcado.

    Attributes:
        table_results: Resultado por tabla volcada (o intentada).
        constraint_results: Resultado por constraint al rehabilitar (per-tabla/constraint).
        load_order: Orden topológico de carga aplicado.
        cycles_detected: Grupos de tablas con FK circular (cargadas al final).
        report: Ruta del informe Excel generado (3 hojas fijas y hasta 5 opcionales; ver ``DumpReporter``).
        audit_summary: Métricas de auditoría extraídas de ``bulk.audit`` al finalizar.
            ``None`` cuando ``DumpConfig.bulk_audit_path`` no está configurado o el CSV
            no contiene entradas del volcado actual.
        pk_sync_results: Resultado por columna PK sincronizada en la Fase 6a.
            ``None`` cuando ``DumpConfig.sync_pk_sequences=False`` o el motor destino
            no tiene tablas con contadores PK.
        index_results: Resultado por índice gestionado (deshabilitado y reconstruido).
            ``None`` cuando ``DumpConfig.manage_indexes=False``.
        audit_run_id: ``run_id`` de todos los eventos del volcado en ``DumpConfig.audit_sink``; ``None`` sin destino.
        constraint_reactivation_error: Mensaje de error si la reactivación general de constraints falló
            (fallo no recuperable en ``ConstraintManager.enable_all()``). Distinto de ``constraint_results``,
            que reporta fallos por-constraint/tabla. ``None`` si la reactivación fue exitosa.
            Si presente, aparece en la hoja "Errores de Reactivación" del informe Excel (con fondo rojo).
            Desde 4.4.0, primera línea saneada como ``TableDumpResult.error_msg``.
        constraints_journal: Ruta del diario de constraints si sigue en ``output_dir`` al terminar (4.4.0): alguna
            constraint no se pudo reactivar (SQL Server, PostgreSQL u Oracle). Reintentar con
            ``restore_constraints(target_engine, ruta)`` tras corregir la causa. También si PostgreSQL no dejó leer las FK
            para validarlas (11.1.0). ``None`` si todo se reactivó o el
            destino no lleva diario.
        consistent_read: Cómo se leyó el origen con ``DumpConfig(read_consistency="snapshot")`` (9.10.0): ``"shared"``
            (varias conexiones con la misma foto) o ``"single"`` (una sola conexión). ``None`` con ``"off"``.
    """

    table_results: list[TableDumpResult]
    constraint_results: list[ConstraintResult]
    load_order: list[str]
    cycles_detected: list[list[str]]
    report: Path
    audit_summary: DumpAuditSummary | None = None
    pk_sync_results: list[PKSyncResult] | None = None
    index_results: list[IndexActionResult] | None = None
    audit_run_id: str | None = None
    constraint_reactivation_error: str | None = None
    constraints_journal: Path | None = None
    consistent_read: ConsistentReadMode | None = None

    @property
    def rows_rejected(self) -> int:
        """Filas apartadas al CSV de rechazos en todo el volcado (``DumpConfig(on_error="isolate")``)."""
        return sum(result.rows_rejected for result in self.table_results)

    @property
    def row_differences(self) -> dict[str, int]:
        """Tablas cuyo recuento final no cuadra y cuánto (:attr:`TableDumpResult.row_difference`, 9.6.0)."""
        return {r.table_name: r.row_difference for r in self.table_results if r.row_difference}
