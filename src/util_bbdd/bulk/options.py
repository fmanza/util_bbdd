"""Paquetes de opciones de ``BulkCrud`` y ``ParallelBulkLoader`` (v3.0.0).

Hasta v2.x ``BulkCrud`` recibía 16 parámetros sueltos y ``ParallelBulkLoader`` 17, y quien creaba ``BulkCrud`` por su
cuenta (los workers del loader, ``dump``) copiaba la lista a mano: los workers no recibían ``insert_resolver`` ni
``update_via_staging``. Desde 3.0.0 los dos reciben los mismos paquetes inmutables, validados al construirse, y los
workers se crean con :meth:`BulkOptions.for_worker`. Equivalencias 2.x → 3.0: ``docs/guides/api_3_0_migration.md``.

Examples:
    >>> from util_bbdd.bulk.options import AuditOptions, BatchOptions, ParallelOptions
    >>> crud = BulkCrud(  # doctest: +SKIP
    ...     engine,
    ...     batch=BatchOptions(commit_every_n_chunks=20),
    ...     audit=AuditOptions(csv_path="audit.csv"),
    ...     parallel=ParallelOptions(mode="auto"),
    ... )
"""

from __future__ import annotations

import math

from collections.abc import Callable
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any, Literal

from util_bbdd._core.exceptions import InvalidArgumentError

from .._core.validation import OptionalPathField
from ..audit.contracts import AuditSink
from ._execution.batch import InsertStrategyResolver, validate_chunk_size
from ._support.coerce import TimezonePolicy
from ._support.rejects import optional_non_negative_int, validate_isolation
from ._support.retry import is_retriable
from ._support.secondary_indexes import IndexMode, resolve_index_mode

#: Modo de ejecución paralela: ``"off"`` en serie, ``"manual"`` los hilos pedidos (solo con los límites de seguridad),
#: ``"auto"`` los que decide :class:`~util_bbdd.bulk.ParallelPlanner` con las mediciones del banco.
ParallelMode = Literal["off", "manual", "auto"]

_PARALLEL_MODES: tuple[str, ...] = ("off", "manual", "auto")


def _positive_int(value: Any, name: str) -> int:
    """``value`` si es un entero ≥ 1 (no ``bool``); si no, ``ValueError``."""
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise InvalidArgumentError(
            f"{name} debe ser un entero ≥ 1, recibido: {value!r}",
            code="OPTION_NOT_POSITIVE_INT",
            params={"option": name, "value": repr(value)},
        )
    return int(value)


@dataclass(frozen=True, kw_only=True)
class BatchOptions:
    """Tamaño de lote, cadencia de commits y preparación anticipada de lotes.

    Attributes:
        chunk_size: Filas por lote. ``None`` (default) elige el lote por motor y operación: 20 000 en el INSERT y el
            DELETE de PostgreSQL y en el DELETE de SQL Server, 5000 en el resto (B-04). Con ``commit_every_n_chunks`` el
            default es 5000 en todas las operaciones. Un entero se usa en todas las operaciones.
        commit_every_n_chunks: Commit cada N lotes en lugar de una sola transacción (**crítico en MySQL/MariaDB** con
            millones de filas: acota el undo log). ``None`` (default): una transacción, atómica. Con la cadencia, un fallo
            a mitad deja confirmados los lotes anteriores.
        prefetch_blocks: Prepara el lote siguiente de INSERT y UPDATE en un hilo mientras se envía el actual (SQL Server
            INSERT −10,6 %, UPDATE −6,2 %; MySQL/MariaDB −2 % a −6 %). En una carga paralela añade un hilo por worker.

    Raises:
        ValueError: Si ``chunk_size`` no es ``None`` ni un entero ≥ 1, o ``commit_every_n_chunks`` tampoco.
    """

    chunk_size: int | None = None
    commit_every_n_chunks: int | None = None
    prefetch_blocks: bool = False

    def __post_init__(self) -> None:
        if self.chunk_size is not None:
            validate_chunk_size(self.chunk_size)
        every = self.commit_every_n_chunks
        if every is not None and (isinstance(every, bool) or not isinstance(every, int) or every < 1):
            raise InvalidArgumentError(
                f"commit_every_n_chunks debe ser None o un entero ≥ 1, recibido: {every}",
                code="OPTION_NOT_POSITIVE_INT_OR_NONE",
                params={"option": "commit_every_n_chunks", "value": repr(every)},
            )


@dataclass(frozen=True, kw_only=True)
class AuditOptions:
    """Auditoría de las operaciones: CSV heredado y eventos (:mod:`util_bbdd.audit`).

    Attributes:
        csv_path: CSV de auditoría (``str`` o ``Path``; se lee como ``Path``). ``None`` (default): sin CSV. Las
            escrituras de varios hilos al mismo CSV se serializan con un lock por ruta.
        strict: Con ``False`` (default) un fallo al escribir la auditoría no hace fallar la operación (se registra como
            ERROR y se cuenta en ``audit_failures``). Con ``True`` se propaga; dentro de una sesión, la auditoría se
            escribe antes del commit y el fallo la deshace.
        sink: Destino opcional de eventos (p. ej. ``JsonLinesAuditSink``), con la misma política de fallo que ``strict``.
            Se puede usar sin ``csv_path``.
        run_id: ``run_id`` de los eventos. ``None``: uno nuevo por instancia (o por carga paralela) si hay ``sink``.
        warn_if_disabled: Sin ``csv_path`` ni ``sink``, avisa una vez con un WARNING. Quien crea muchas instancias (los
            workers de ``ParallelBulkLoader``, ``dump``) lo desactiva y avisa una sola vez.

    Raises:
        ValueError: Si ``csv_path`` no es ``None``, ``str`` ni ``Path``.
    """

    csv_path: OptionalPathField = OptionalPathField(label="audit.csv_path")
    strict: bool = False
    sink: AuditSink | None = None
    run_id: str | None = None
    warn_if_disabled: bool = True

    @property
    def enabled(self) -> bool:
        """``True`` si hay CSV o destino de eventos."""
        return self.csv_path is not None or self.sink is not None


@dataclass(frozen=True, kw_only=True)
class RejectOptions:
    """Qué hacer con las filas que el destino no admite (PK duplicada, NOT NULL, valor demasiado largo...).

    Attributes:
        on_error: ``"raise"`` (default): un error de datos hace fallar la operación. ``"isolate"``: cada lote se envía
            en un SAVEPOINT; si falla con un error de datos se reenvía por mitades hasta aislar las filas malas, que se
            escriben en ``csv_path``, y el resto se aplica.
        csv_path: CSV de rechazos (``str`` o ``Path``). Obligatorio con ``"isolate"``; contiene datos de las filas.
        max_rejects: Filas que una operación (o una partición) puede rechazar; la siguiente la hace fallar. ``None``:
            sin límite.

    Raises:
        ValueError: Si ``on_error`` no es ``"raise"`` ni ``"isolate"``, ``"isolate"`` no lleva ``csv_path``, ``csv_path``
            o ``max_rejects`` se indican con ``"raise"``, o ``max_rejects`` no es ``None`` ni un entero ≥ 0.
    """

    on_error: Literal["raise", "isolate"] = "raise"
    csv_path: OptionalPathField = OptionalPathField(label="rejects.csv_path")
    max_rejects: int | None = None

    def __post_init__(self) -> None:
        validate_isolation(self.on_error, self.csv_path, self.max_rejects)
        optional_non_negative_int(self.max_rejects, "max_rejects")


@dataclass(frozen=True, kw_only=True)
class ExecutionOptions:
    """Vía de ejecución por motor y tratamiento de los datos antes de enviarlos.

    Attributes:
        fast_executemany: Con ``mssql+pyodbc``, activa ``fast_executemany`` en el dialecto del engine (afecta a todo el
            engine; INSERT ~12× más rápido con ODBC Driver 18). Default ``True``.
        insert_resolver: Estrategia INSERT propia. ``None``: la resolución automática por motor y driver. En una carga
            paralela la misma instancia se comparte entre hilos: debe ser thread-safe (las estrategias incluidas no
            guardan estado por ejecución).
        insert_via_openjson: SQL Server con pymssql (9.1.0) o mssql-python (9.3.0): el INSERT envía cada lote en un
            parámetro JSON y lo inserta con un ``INSERT … SELECT FROM OPENJSON`` (una sentencia por lote en lugar de un
            viaje por fila). Los lotes con valores que OPENJSON no convertiría exactos (binarios, zonas horarias, tipos
            mezclados…) o con nivel de compatibilidad < 130 van por ``executemany``. Con pyodbc no cambia nada (``fast_executemany``). Se ignora
            si se pasa ``insert_resolver``. Default ``True``.
        pg_copy_format: PostgreSQL con psycopg (9.1.0): ``"auto"`` envía el COPY de cada lote en formato binario cuando
            todas sus columnas son de tipos con conversión exacta (enteros, ``float``, ``numeric``, texto, ``bytea``,
            fechas, ``uuid``…) y sus valores del tipo Python que les corresponde; si no (JSON, arrays, tipos
            mezclados…), en texto, como antes. ``"text"``: siempre texto. Se ignora si se pasa ``insert_resolver``.
            Default ``"auto"``.
        insert_via_tuples_oracle: Oracle con oracledb (9.3.0): el INSERT envía cada lote como tuplas al ``executemany``
            del driver, con las mismas conversiones de tipo y ``setinputsizes`` que SQLAlchemy, en lugar de un ``dict``
            por fila (INSERT de 1M filas: −23 %). Las tablas con LOB, ``JSON`` o intervalos van por el ``executemany``
            de SQLAlchemy, como antes. Se ignora si se pasa ``insert_resolver``. Default ``True``.
        update_via_staging: MySQL/MariaDB y PostgreSQL: el UPDATE carga cada lote en una tabla temporal y aplica un único
            ``UPDATE`` con join (MySQL/MariaDB ~12,5×, PostgreSQL 2,35×). Sin el privilegio, WARNING y fila a fila.
            SQL Server (7.2.0): un ``UPDATE … JOIN OPENJSON`` por lote, sin tabla temporal; los lotes con valores que
            OPENJSON no convertiría exactos (binarios, zonas horarias…) o con nivel de compatibilidad < 130, por fila.
        strip_strings: Quita los espacios de los extremos de las cadenas. ``dump`` lo desactiva (copia fiel, PD-05).
        reflect_foreign_keys: La reflexión de la tabla destino lee sus FK. ``BulkCrud`` no las usa: con ``False`` la
            reflexión es más barata (``dump``, Q9).
        keep_nan: Escribe los ``NaN`` de ``float`` tal cual en lugar de convertirlos en ``NULL`` (9.1.0). Solo en
            ``DataFrame`` de ``dtype=object``, donde ``None`` y ``NaN`` se distinguen; lo usa ``dump`` con
            ``DumpConfig.nan_policy="keep"``. El motor destino debe admitir ``NaN`` en la columna (``float``).
        coerce_to_table: Convierte el **texto** que va a una columna numérica, lógica o de fecha al tipo de la columna,
            si es exacto (9.5.0): ``"1234"`` → entero, ``"1.50"`` → ``Decimal``, ``"true"`` → booleano, fechas ISO
            completas. El resto del texto se envía como está. No cambia los valores que ya tienen su tipo ni los
            textos que van a columnas de texto; los números y lógicos de una columna de objetos van a ellas como texto (11.2.1).
            Igual en INSERT, UPDATE, DELETE, vista previa y carga paralela. ``dump`` lo desactiva.
            En SQL Server, una columna con algún ``Decimal`` va como texto a una de texto también si está desactivado (11.2.3).
            Default ``True``.
        null_markers: Textos que son NULL en una columna numérica, lógica o de fecha (9.5.0), con ``coerce_to_table``;
            en las de texto se guardan tal cual. Para un fichero, ``DEFAULT_NULL_MARKERS``. Default ``()``.
        timezone_policy: Fechas con zona hacia una columna que no la guarda (9.5.0). ``"naive"`` (default): la hora
            local que trae el valor, sin la zona (``BulkCrud.preview`` avisa). ``"utc"``: la hora UTC.

    Raises:
        ValueError: Si ``timezone_policy`` no es ``"naive"`` ni ``"utc"``.
    """

    fast_executemany: bool = True
    insert_resolver: InsertStrategyResolver | None = None
    insert_via_openjson: bool = True
    pg_copy_format: Literal["text", "auto"] = "auto"
    insert_via_tuples_oracle: bool = True
    update_via_staging: bool = True
    strip_strings: bool = True
    reflect_foreign_keys: bool = True
    keep_nan: bool = False
    coerce_to_table: bool = True
    null_markers: tuple[str, ...] = ()
    timezone_policy: TimezonePolicy = "naive"

    def __post_init__(self) -> None:
        if self.timezone_policy not in ("naive", "utc"):
            raise InvalidArgumentError(
                f"timezone_policy debe ser 'naive' o 'utc', recibido: {self.timezone_policy!r}",
                code="OPTION_VALUE_INVALID",
                params={
                    "option": "timezone_policy",
                    "value": repr(self.timezone_policy),
                    "supported": ["naive", "utc"],
                },
            )


@dataclass(frozen=True, kw_only=True)
class RetryOptions:
    """Reintentos de una partición de una carga paralela ante errores transitorios.

    Attributes:
        max_retries: Reintentos por partición. Por defecto se decide por el código del error (``is_retriable``):
            desconexiones, deadlocks, lock wait timeouts, serialización y timeouts. UPDATE y DELETE reintentan al menos 2
            veces aunque sea 0 (son idempotentes por PK; InnoDB da deadlock en la frontera de particiones contiguas).
        backoff: ``(base, máximo)`` en segundos: antes de cada reintento se espera un valor aleatorio entre 0 y
            ``min(máximo, base · 2**(intento − 1))``. ``(0, 0)`` reintenta sin esperar.
        retry_on: Criterio propio de reintento (recibe la excepción). ``None``: ``is_retriable``.

    Un INSERT no se reintenta si se pierde la conexión durante el COMMIT: puede estar guardado (11.0.2).

    Raises:
        ValueError: Si ``max_retries`` no es un entero ≥ 0 o ``backoff`` no son dos números finitos ≥ 0.
    """

    max_retries: int = 0
    backoff: tuple[float, float] = (0.5, 30.0)
    retry_on: Callable[[BaseException], bool] | None = None

    def __post_init__(self) -> None:
        if isinstance(self.max_retries, bool) or not isinstance(self.max_retries, int) or self.max_retries < 0:
            raise InvalidArgumentError(
                f"max_retries debe ser un entero ≥ 0, recibido: {self.max_retries!r}",
                code="OPTION_NOT_NON_NEGATIVE_INT",
                params={"option": "max_retries", "value": repr(self.max_retries)},
            )
        if len(self.backoff) != 2 or not all(
            isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value) and value >= 0
            for value in self.backoff
        ):
            raise InvalidArgumentError(
                f"backoff debe ser (base, máximo) con números finitos ≥ 0, recibido: {self.backoff!r}",
                code="BULK_RETRY_BACKOFF_INVALID",
                params={"value": repr(self.backoff)},
            )
        object.__setattr__(self, "backoff", (float(self.backoff[0]), float(self.backoff[1])))

    def should_retry(self, exc: BaseException) -> bool:
        """``True`` si ``exc`` se reintenta (``retry_on`` o, sin él, ``is_retriable``).

        Args:
            exc: Excepción de la partición que ha fallado.
        """
        return (self.retry_on or is_retriable)(exc)


@dataclass(frozen=True, kw_only=True)
class ParallelOptions:
    """Ejecución paralela por particiones disjuntas, una ``BulkCrud`` y una conexión por hilo.

    En ``BulkCrud`` la carga paralela **deja de ser atómica**: cada partición es una transacción, y si alguna falla las
    demás quedan confirmadas (``ParallelLoadError``). Por eso ``BulkCrud`` no la usa salvo que se le pase este paquete.

    Attributes:
        mode: ``"manual"`` (default): ``max_workers`` hilos, recortados solo por los límites de seguridad (capacidad del
            pool, un solo escritor en SQLite, UPDATE de PostgreSQL sin privilegio ``TEMP``). ``"auto"``: además, las
            reglas medidas por motor y operación de :class:`~util_bbdd.bulk.ParallelPlanner` (en serie donde no ganan
            o no se han medido). ``"off"``: en serie.
        max_workers: Hilos como máximo (en ``"auto"``, tope de lo que decide el planificador). Default 4.
        partition_column: Columna por la que particionar un DataFrame en ``BulkCrud`` (UPDATE y DELETE). ``None``: la PK.
        min_rows: En ``"auto"``, filas mínimas para paralelizar. ``None`` (default): el menor volumen medido de cada
            regla (por debajo no hay medición).
        disable_constraints: Solo INSERT de ``ParallelBulkLoader``: desactiva las constraints de la tabla durante la
            carga (en SQL Server, PostgreSQL y Oracle una vez, antes de lanzar los hilos). Requiere permisos DDL.
        disable_indexes: Solo INSERT de ``ParallelBulkLoader`` (v3.2.0): ``True`` o ``"secondary"`` desactiva una vez,
            antes de lanzar los hilos, los índices secundarios no únicos de la tabla y los reconstruye al terminar
            (misma estrategia que ``DumpConfig.manage_indexes``; resultados en ``ParallelLoadResult.index_results``).
            Medido con 4 hilos y 1M filas: SQL Server −33 %, Oracle −82 % y MySQL −4 % a −6 % de tiempo total; en
            PostgreSQL (+3 %) y MariaDB (+11 %) fue **más lento** (se aplica igualmente y se avisa). Requiere permisos DDL.
            ``"all"`` (v3.3.0): además, índices únicos y PK/UNIQUE con sus FK entrantes (ver
            ``BulkCrud.maintenance_scope``); exige ``disable_constraints=True`` y lanza ``IndexRebuildError`` si un
            único no se reconstruye. Con 4 hilos solo compensa en SQL Server y Oracle.
        retry: Reintentos por partición (:class:`RetryOptions`).
        require_atomic: Solo ``BulkCrud`` (v4.5.0, G36 de util_bbdd_web): ``True`` fuerza un hilo para que cada
            ``bulk_*_from_df`` vaya en una transacción (``ParallelPlan.atomic``), sea cual sea ``mode``. Útil para
            dejar ``ParallelOptions`` configurado y pedir la atomicidad por carga. Exige ``BatchOptions`` sin
            ``commit_every_n_chunks``; ``ParallelBulkLoader`` no lo admite (cada partición es una transacción).
        constraints_journal: Con ``disable_constraints`` en SQL Server, PostgreSQL y Oracle (9.5.0): fichero donde se
            anota qué se desactiva, antes de hacerlo; se borra al restaurarlo. Si el proceso muere a mitad, el fichero
            queda y ``util_bbdd.dump.restore_constraints`` lo reactiva. Una carga con el diario de otra pendiente falla.
            Uno por carga. Default ``None``: sin diario.

    Raises:
        ValueError: Si ``mode`` no es ``"off"``, ``"manual"`` ni ``"auto"``, ``max_workers`` no es un entero ≥ 1 o
            ``min_rows`` no es ``None`` ni un entero ≥ 1, ``disable_indexes`` no es ``bool``, ``"secondary"`` ni
            ``"all"`` (o es ``"all"`` sin ``disable_constraints``), o ``require_atomic`` no es ``bool``.
    """

    mode: ParallelMode = "manual"
    max_workers: int = 4
    partition_column: str | None = None
    min_rows: int | None = None
    disable_constraints: bool = False
    disable_indexes: bool | IndexMode = False
    retry: RetryOptions = field(default_factory=RetryOptions)
    require_atomic: bool = False
    constraints_journal: Path | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.require_atomic, bool):
            raise InvalidArgumentError(
                f"require_atomic debe ser bool, recibido: {self.require_atomic!r}",
                code="OPTION_NOT_BOOL",
                params={"option": "require_atomic", "value": repr(self.require_atomic)},
            )
        if self.mode not in _PARALLEL_MODES:
            raise InvalidArgumentError(
                f"mode debe ser 'off', 'manual' o 'auto', recibido: {self.mode!r}",
                code="OPTION_VALUE_INVALID",
                params={"option": "mode", "value": repr(self.mode), "supported": list(_PARALLEL_MODES)},
            )
        _positive_int(self.max_workers, "max_workers")
        if self.min_rows is not None:
            _positive_int(self.min_rows, "min_rows")
        if resolve_index_mode(self.disable_indexes, "disable_indexes") == "all" and not self.disable_constraints:
            raise InvalidArgumentError(
                "ParallelOptions(disable_indexes='all') exige disable_constraints=True.",
                code="BULK_DISABLE_INDEXES_ALL_NEEDS_CONSTRAINTS",
                params={},
            )


@dataclass(frozen=True, kw_only=True)
class BulkOptions:
    """Todos los paquetes de una ``BulkCrud`` o un ``ParallelBulkLoader``: lo que comparten con sus workers.

    ``BulkCrud(engine, **options.as_kwargs())`` crea una instancia con estas opciones.
    """

    batch: BatchOptions = field(default_factory=BatchOptions)
    # lambda y no la clase: pyright no acepta como Callable[[], T] un dataclass con un campo descriptor (csv_path),
    # porque toma la instancia del descriptor como default del __init__ y no encaja con el tipo de su __set__.
    audit: AuditOptions = field(default_factory=lambda: AuditOptions())
    rejects: RejectOptions = field(default_factory=lambda: RejectOptions())
    execution: ExecutionOptions = field(default_factory=ExecutionOptions)
    parallel: ParallelOptions | None = None

    def __post_init__(self) -> None:
        # F2 del AUDIT_PLAN (sesión 2026-10-18b): con disable_indexes="all" los duplicados no dan error que apartar.
        if self.parallel is not None and self.parallel.disable_indexes == "all" and self.rejects.on_error == "isolate":
            raise InvalidArgumentError(
                "ParallelOptions(disable_indexes='all') no admite RejectOptions(on_error='isolate').",
                code="BULK_DISABLE_INDEXES_ALL_WITH_ISOLATE",
                params={},
            )
        if self.parallel is not None and self.parallel.require_atomic and self.batch.commit_every_n_chunks is not None:
            # G36: con commits periódicos la carga no es atómica ni en un hilo.
            raise InvalidArgumentError(
                "ParallelOptions(require_atomic=True) no admite BatchOptions(commit_every_n_chunks=...).",
                code="BULK_REQUIRE_ATOMIC_WITH_PERIODIC_COMMIT",
                params={},
            )

    @classmethod
    def of(
        cls,
        *,
        batch: BatchOptions | None = None,
        audit: AuditOptions | None = None,
        rejects: RejectOptions | None = None,
        execution: ExecutionOptions | None = None,
        parallel: ParallelOptions | None = None,
    ) -> BulkOptions:
        """``BulkOptions`` con los paquetes recibidos y los de por defecto en los ``None`` (salvo ``parallel``).

        Args:
            batch: Lotes y transacciones. ``None``: ``BatchOptions()``.
            audit: Auditoría de la carga. ``None``: ``AuditOptions()``.
            rejects: Filas rechazadas. ``None``: ``RejectOptions()``.
            execution: Vía de ejecución por motor y tratamiento de los datos. ``None``: ``ExecutionOptions()``.
            parallel: Ejecución paralela. ``None``: en serie.
        """
        return cls(
            batch=batch or BatchOptions(),
            audit=audit or AuditOptions(),
            rejects=rejects or RejectOptions(),
            execution=execution or ExecutionOptions(),
            parallel=parallel,
        )

    def for_worker(self, *, run_id: str | None) -> BulkOptions:
        """Opciones de la ``BulkCrud`` de una partición: sin ``parallel`` (un worker no vuelve a paralelizar), sin aviso
        de auditoría deshabilitada (lo da quien reparte, una vez) y con el ``run_id`` común de la carga.

        Args:
            run_id: ``run_id`` de los eventos de auditoría, común a todas las particiones (``None`` sin ``audit.sink``).
        """
        # S5886 es un falso positivo: replace() devuelve el tipo de su argumento (BulkOptions), no DataclassInstance.
        return replace(self, audit=replace(self.audit, warn_if_disabled=False, run_id=run_id), parallel=None)  # NOSONAR

    def as_kwargs(self) -> dict[str, Any]:
        """Los paquetes como argumentos de ``BulkCrud`` o ``ParallelBulkLoader``."""
        return {
            "batch": self.batch,
            "audit": self.audit,
            "rejects": self.rejects,
            "execution": self.execution,
            "parallel": self.parallel,
        }


__all__: list[str] = [
    "AuditOptions",
    "BatchOptions",
    "BulkOptions",
    "ExecutionOptions",
    "ParallelMode",
    "ParallelOptions",
    "RejectOptions",
    "RetryOptions",
]
