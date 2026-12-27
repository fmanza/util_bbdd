"""Cargas paralelas de una ``BulkCrud``: reparto de las filas, ``ParallelBulkLoader`` y contadores que suma.

Separado de ``crud`` en 9.9.2 (división de ficheros grandes) sin cambios de comportamiento. ``BulkCrud`` decide si la
operación va en paralelo (``parallel_plan``); aquí se reparte, se carga y se recoge el resultado.
"""

from __future__ import annotations

import logging
import math

from collections.abc import Callable, Iterable
from contextlib import AbstractContextManager
from dataclasses import replace
from typing import TYPE_CHECKING, Literal

import pandas as pd

from sqlalchemy import Engine, Table

from ..._core.exceptions import InvalidArgumentError, ParallelLoadError
from ...audit.counters import AuditCounters
from .._support.coerce import TableCoercer
from .._support.iterables import closing_iterable
from .._support.validation import ColumnMatcher
from ..options import BulkOptions, ParallelOptions
from .progress import BatchProgress
from .range_partitioner import HashPartitioner, RangePartitioner
from .session import SessionScope

if TYPE_CHECKING:
    from .parallel_loader import ParallelLoadResult


class ParallelDispatch:
    """Reparte y lanza las cargas paralelas de una instancia de ``BulkCrud``.

    Attributes:
        last_result: Resultado de la última carga paralela (None si no hubo).
        audit: Contadores de auditoría de las cargas paralelas (los de sus workers).
        rows_rejected: Filas rechazadas por las cargas paralelas.
    """

    def __init__(
        self,
        *,
        engine: Engine,
        options: BulkOptions,
        session: SessionScope,
        audit_run_id: str | None,
        db_info: str,
        reflect_table: Callable[[str], Table],
        coercer: Callable[[Table], TableCoercer],
        logger: logging.Logger,
    ) -> None:
        self._engine = engine
        self._options = options
        self._session = session
        self._audit_run_id = audit_run_id
        self.db_info = db_info
        self._reflect_table = reflect_table
        self._coercer = coercer
        self.logger = logger
        self.last_result: ParallelLoadResult | None = None
        self.audit: AuditCounters = AuditCounters()
        self.rows_rejected: int = 0

    def partitions(
        self, df: pd.DataFrame, tabla_destino: str, operation: Literal["insert", "update", "delete"], n: int
    ) -> list[pd.DataFrame] | None:
        """``df`` en ``n`` particiones disjuntas; ``None`` si en UPDATE/DELETE no hay columnas por las que repartirlo.

        INSERT: tramos consecutivos (cualquier reparto es disjunto). UPDATE y DELETE: por PK (o ``partition_column``),
        para que dos hilos no toquen la misma fila: por rangos si es una sola columna entera o datetime sin repetidos
        (como en las mediciones), por hash si no (PK compuesta, texto, UUID o valores repetidos: los rangos cortan por
        posición y dos filas con la misma clave podrían quedar en particiones distintas).
        """
        if operation == "insert":
            size: int = math.ceil(len(df) / n)
            return [df.iloc[start : start + size] for start in range(0, len(df), size)]
        columns = self._partition_columns(df, tabla_destino)
        if columns is None:
            return None
        # Repartir por la clave como se guardará: "1" y "01" son la misma fila en una columna numérica (B-4, 9.5.0).
        tabla = self._reflect_table(tabla_destino)
        matcher = ColumnMatcher((column.name for column in tabla.columns), self._engine.dialect.name)
        real = {name: matcher.match(name) or name for name in map(str, df.columns)}
        coercer = self._coercer(tabla)
        df = coercer.keys(df, columns, names=[real[name] for name in columns])
        if operation == "delete":  # antes de repartir: cada partición confirma por su cuenta (BK-16, 10.1.0)
            pk = {column.name for column in tabla.primary_key}
            keys = {name: target for name, target in real.items() if target in pk}
            coercer.require_numbers(df, list(keys), names=list(keys.values()))
        if len(columns) == 1 and RangePartitioner.is_rangeable(df[columns[0]]) and df[columns[0]].is_unique:
            return RangePartitioner.partition_dataframe(df, columns[0], n)
        return HashPartitioner.partition_dataframe(df, columns, n)

    def _partition_columns(self, df: pd.DataFrame, tabla_destino: str) -> list[str] | None:
        """Columnas de ``df`` por las que repartir un UPDATE/DELETE: ``partition_column`` o las de la PK de la tabla."""
        options = self._options.parallel
        column: str | None = None if options is None else options.partition_column
        if column is not None:
            if column not in df.columns:
                raise InvalidArgumentError(
                    f"ParallelOptions.partition_column '{column}' no es una columna del DataFrame.",
                    code="BULK_PARTITION_COLUMN_MISSING",
                    params={"column": str(column)},
                )
            return [column]
        tabla = self._reflect_table(tabla_destino)
        matcher = ColumnMatcher((col.name for col in tabla.columns), self._engine.dialect.name)
        by_target = {matcher.match(str(name)): str(name) for name in df.columns}
        pk: list[str | None] = [by_target.get(col.name) for col in tabla.primary_key]
        if not pk or any(name is None for name in pk):
            return None
        return [name for name in pk if name is not None]

    def load_partitions(
        self,
        partitions: list[pd.DataFrame],
        tabla_destino: str,
        operation: Literal["insert", "update", "delete"],
        workers: int,
        *,
        override_identity: bool,
        exclude_autoincrement_pk: bool,
        temp_tables_allowed: bool | None,
        progress: BatchProgress | None = None,
    ) -> None:
        """Carga las particiones con ``ParallelBulkLoader`` y suma sus contadores a los de la instancia.

        ``progress`` lo comparten las ``BulkCrud`` de las particiones (G1): sus eventos suman todos los hilos y, si se
        cancela, cada partición para antes de su siguiente lote y aquí se lanza ``OperationCancelledError``.
        """
        # Diferido: parallel_loader importa BulkCrud.
        from .parallel_loader import ParallelBulkLoader

        options = self._options
        assert options.parallel is not None  # lo comprueba BulkCrud.__run_in_parallel
        self._session.rows.start_operation()
        loader = ParallelBulkLoader(
            self._engine,
            batch=options.batch,
            # Los eventos de las particiones, con el run_id de la instancia; sin el INFO de auditoría deshabilitada en cada
            # carga (la instancia ya avisó al crearse).
            audit=replace(options.audit, run_id=self._audit_run_id, warn_if_disabled=False),
            rejects=options.rejects,
            execution=options.execution,
            parallel=replace(options.parallel, mode="manual", max_workers=workers),
        )
        # El privilegio TEMP ya comprobado por parallel_plan: el loader no abre otra conexión para consultarlo.
        loader._temp_tables_allowed = temp_tables_allowed  # noqa: SLF001 — mismo paquete (bulk)
        loader._progress = progress  # noqa: SLF001 — ídem: progreso común de las particiones (G1)
        loader._on_failed_run = self._add_result  # noqa: SLF001 — ídem
        readers = [lambda partition=partition: iter((partition,)) for partition in partitions]
        if operation == "insert":
            result = loader.load(
                tabla_destino,
                readers,
                override_identity=override_identity,
                exclude_autoincrement_pk=exclude_autoincrement_pk,
            )
        elif operation == "update":
            result = loader.update(tabla_destino, readers)
        else:
            result = loader.delete(tabla_destino, readers)
        self._record(result, tabla_destino, operation, progress)

    def load_chunks(
        self,
        chunks: Iterable[pd.DataFrame],
        tabla_destino: str,
        operation: Literal["insert", "update", "delete"],
        parallel: ParallelOptions,
        *,
        progress_scope: AbstractContextManager[BatchProgress | None],
        temp_tables_allowed: bool | None,
        override_identity: bool = False,
        exclude_autoincrement_pk: bool = False,
    ) -> int | None:
        """``bulk_*_from_chunks(parallel=...)``: cada bloque en su hilo y su transacción (L3.5, D-05).

        Devuelve ``None`` sin leer ningún bloque si el plan da un solo hilo (motor de un escritor, ``require_atomic``,
        ``mode="off"``, combinación sin medición…): el llamador sigue por la vía en serie, atómica.
        """
        # Diferido: parallel_loader importa BulkCrud.
        from .parallel_loader import ParallelBulkLoader

        options = self._options
        loader = ParallelBulkLoader(
            self._engine,
            batch=options.batch,
            audit=replace(options.audit, run_id=self._audit_run_id, warn_if_disabled=False),
            rejects=options.rejects,
            execution=options.execution,
            parallel=parallel,
        )
        loader._temp_tables_allowed = temp_tables_allowed  # noqa: SLF001 — mismo paquete (bulk)
        plan = loader._plan(operation, tabla_destino, loader._max_workers)  # noqa: SLF001 — mismo paquete (bulk)
        if not plan.parallel:
            self.logger.debug(f"bulk {operation.upper()} por bloques en serie: {'; '.join(plan.reasons)}")
            return None
        self._session.rows.start_operation()
        with (
            closing_iterable(chunks) as items,
            progress_scope as progress,
        ):
            loader._progress = progress  # noqa: SLF001 — progreso común de los bloques (G1)
            loader._on_failed_run = self._add_result  # noqa: SLF001 — si falla el origen, cuenta lo ya confirmado
            self.logger.info(f"▶️  bulk {operation.upper()} por bloques en paralelo → {tabla_destino} ({self.db_info}).")
            result = loader.load_chunks(
                operation,
                tabla_destino,
                items,
                override_identity=override_identity,
                exclude_autoincrement_pk=exclude_autoincrement_pk,
                plan=plan,
            )
            self._record(result, tabla_destino, operation, progress)
        return result.total_rows

    def _add_result(self, result: ParallelLoadResult) -> None:
        """``last_result`` y contadores de la instancia. También si la carga lanza un error al terminar."""
        self.last_result = result
        # G37: cada partición confirmó sus filas en su transacción; cuentan también si otra falló.
        self._session.rows.record_committed(result.total_rows)
        self.audit = self.audit + AuditCounters.of(result)
        self.rows_rejected += result.rows_rejected

    def _record(
        self,
        result: ParallelLoadResult,
        tabla_destino: str,
        operation: Literal["insert", "update", "delete"],
        progress: BatchProgress | None,
    ) -> None:
        """Suma el resultado de una carga paralela a los contadores de la instancia; ``ParallelLoadError`` si falló algo."""
        partitions: int = len(result.partition_results)
        self._add_result(result)
        if result.partition_errors and progress is not None:
            # G1: si se canceló, las particiones que no terminaron pararon por eso: se informa la cancelación. Si todas
            # terminaron, la carga está completa y no se lanza aunque el token se cancelara al final.
            progress.check()
        if result.partition_errors:
            raise ParallelLoadError(
                f"bulk {operation.upper()} en paralelo sobre '{tabla_destino}': fallaron {len(result.partition_errors)} "
                f"de {partitions} particiones; {result.total_rows} filas quedaron confirmadas. "
                f"{'; '.join(result.partition_errors)}",
                result=result,
            )
        self.logger.info(
            f"✅ bulk {operation.upper()} en paralelo finalizado: {result.total_rows} filas en "
            f"{result.elapsed_seconds:.2f} s ({self.db_info})."
        )
