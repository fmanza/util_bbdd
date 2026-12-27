"""Borra del destino lo que creó una ejecución de ``MigrationPlan`` (10.0.0).

Reglas, en este orden:

1. Solo tablas, vistas y secuencias cuya sentencia de creación está entre las posiciones aplicadas: un ``CREATE TABLE``
   falla si la tabla existe, así que la que se aplicó es de la ejecución.
2. Una tabla con filas no se borra.
3. Una tabla cuyas columnas ya no son las del plan no se borra: alguien la cambió o la recreó.
4. Una tabla a la que apunta otra que se queda no se borra.
5. Lo que no se borra se devuelve con su motivo y con sus claves: si ya se le había quitado una para deshacer un ciclo,
   se vuelve a poner; si su tabla referenciada ya no está, se dice.

Nunca usa ``CASCADE`` ni desactiva la comprobación de claves. Las filas se vuelven a mirar justo antes de cada
``DROP TABLE``: en PostgreSQL, SQL Server, MariaDB y MySQL, con la tabla bloqueada; en Oracle el ``DROP`` confirma antes de
empezar y queda una ventana mínima, por lo que la tabla va a la papelera (sin ``PURGE``).
"""

from __future__ import annotations

import re

from collections.abc import Iterable, Iterator, Sequence
from contextlib import contextmanager, suppress
from typing import TYPE_CHECKING, Any

from .._core.exceptions import InvalidArgumentError, InvalidArgumentTypeError, OperationCancelledError
from ..metadata.model import ColumnMeta, Kind, SchemaSnapshot
from ..metadata.name_resolution import table_names_case_sensitive
from ._references import type_class
from ._statements import ParsedStatement, emitted_name, first_sql_line, has_sql, parse_statement, quote_name
from .ir.results import KeptObject, UndoneObject, UndoReason, UndoResult

if TYPE_CHECKING:
    from ..progress import ProgressReporter
    from ._audit_events import MigrationAuditRecorder
    from .ir.models import CanonicalTable, MigrationPlan

_MYSQL_FAMILY = frozenset({"mariadb", "mysql"})
#: Espera máxima por un bloqueo: deshacer no debe quedarse esperando a quien use la tabla.
_LOCK_TIMEOUT_SECONDS = 5
#: Errores de «la usa otro objeto» en un ``DROP`` sin ``CASCADE``.
_REFERENCED = {
    "mariadb": re.compile(r"\b(1451|1217)\b"),
    "mysql": re.compile(r"\b(3730|1451|1217)\b"),
    "postgresql": re.compile(r"2BP01"),
    "sqlserver": re.compile(r"\b(3726|3729)\b"),
    "oracle": re.compile(r"ORA-02449"),
}

_FAMILIES: dict[str, frozenset[str]] = {
    "número": frozenset(
        "TINYINT SMALLINT MEDIUMINT INT INTEGER BIGINT SERIAL SMALLSERIAL BIGSERIAL NUMBER DECIMAL NUMERIC DEC FLOAT DOUBLE "
        "REAL BINARY_FLOAT BINARY_DOUBLE MONEY SMALLMONEY".split()
    ),
    "texto": frozenset("CHAR VARCHAR NCHAR NVARCHAR CHARACTER VARCHAR2 NVARCHAR2 TEXT TINYTEXT MEDIUMTEXT LONGTEXT NTEXT "
                       "CLOB NCLOB LONG".split()),
    "fecha": frozenset("DATE DATETIME DATETIME2 SMALLDATETIME DATETIMEOFFSET TIMESTAMP TIMESTAMPTZ".split()),
    "binario": frozenset("BLOB TINYBLOB MEDIUMBLOB LONGBLOB BYTEA VARBINARY RAW IMAGE".split()),
}  # fmt: skip
#: Tamaño de los enteros donde el motor los guarda como tipos distintos.
_INTEGER_SIZE = {"SMALLINT": 2, "SMALLSERIAL": 2, "INT": 4, "INTEGER": 4, "SERIAL": 4, "BIGINT": 8, "BIGSERIAL": 8}
_DECIMAL = frozenset({"DECIMAL", "NUMERIC", "DEC", "NUMBER"})
_SIZED_TEXT = frozenset({"CHAR", "VARCHAR", "NCHAR", "NVARCHAR", "CHARACTER", "VARCHAR2", "NVARCHAR2"})


def _base(column_type: str) -> str:
    match = re.match(r"\s*([A-Za-z_]+[0-9]?)", column_type)
    return match.group(1).upper() if match else ""


def _family(column_type: str) -> str | None:
    base = _base(column_type)
    return next((family for family, names in _FAMILIES.items() if base in names), None)


def _arguments(column_type: str) -> tuple[int, ...] | None:
    """Números entre paréntesis, sin una escala 0 final (``NUMBER(10,0)`` es ``NUMBER(10)``); ``None`` si no hay."""
    match = re.search(r"\(\s*(\d+)\s*(?:,\s*(-?\d+)\s*)?(?:CHAR|BYTE)?\s*\)", column_type, re.IGNORECASE)
    if match is None:
        return None
    scale = int(match.group(2) or 0)
    return (int(match.group(1)), scale) if scale else (int(match.group(1)),)


def same_type(planned: str, actual: str, engine: str) -> bool:
    """Si la columna del destino sigue siendo del tipo que creó el plan; lo que no se sabe comparar se da por igual.

    El catálogo no escribe los tipos como el DDL (``SERIAL`` → ``integer``, ``JSON`` → ``longtext``), así que se comparan
    la familia, el tamaño de los enteros y los argumentos de textos y decimales.

    Example:
        >>> same_type("VARCHAR(30)", "character varying(30)", "postgresql"), same_type("INT", "bigint", "postgresql")
        (True, False)
    """
    planned_family, actual_family = _family(planned), _family(actual)
    if planned_family is None or actual_family is None:
        return True
    if planned_family != actual_family:
        return False
    if engine in _MYSQL_FAMILY:
        planned_class, actual_class = type_class(planned), type_class(actual)
        if planned_class is not None and actual_class is not None and planned_class != actual_class:
            return False
    planned_base, actual_base = _base(planned), _base(actual)
    if engine != "oracle" and planned_base in _INTEGER_SIZE and actual_base in _INTEGER_SIZE:
        return _INTEGER_SIZE[planned_base] == _INTEGER_SIZE[actual_base]
    sized = _DECIMAL if planned_base in _DECIMAL else _SIZED_TEXT
    if planned_base not in sized or actual_base not in sized:
        return True
    planned_size, actual_size = _arguments(planned), _arguments(actual)
    return planned_size is None or actual_size is None or planned_size == actual_size


def changed_columns(table: CanonicalTable, columns: Sequence[ColumnMeta], engine: str) -> str | None:
    """Primera diferencia entre las columnas del plan y las del destino, o ``None`` si son las mismas."""
    planned = [column for column in table.columns if not column.omit]
    expected = [emitted_name(column.name, engine) for column in planned]
    actual = [column.name for column in sorted(columns, key=lambda c: c.ordinal)]
    if expected != actual:
        added = [name for name in actual if name not in expected]
        lost = [name for name in expected if name not in actual]
        if not added and not lost:
            return "el orden de las columnas ha cambiado"
        parts = [f"tiene de más {', '.join(added)}"] if added else []
        parts += [f"le falta {', '.join(lost)}"] if lost else []
        return " y ".join(parts)
    found = {column.name: column.data_type for column in columns}
    for name, column in zip(expected, planned, strict=True):
        if not same_type(column.target_type, found[name], engine):
            return f"la columna {name} es {found[name]} y el plan la creó {column.target_type}"
    return None


class PlanUndoer:
    """Una ejecución de :meth:`MigrationPlan.undo`.

    Args:
        plan: Plan que se ejecutó.
        positions: Posiciones aplicadas (``ExecutionResult.applied_positions``).
        target: Manager o ``Engine`` del destino.
        progress: Progreso y cancelación.
        recorder: Rastro de auditoría, si se pidió.
        dry_run: No borrar nada.
    """

    def __init__(
        self,
        plan: MigrationPlan,
        positions: Iterable[int],
        target: Any,
        *,
        progress: ProgressReporter,
        recorder: MigrationAuditRecorder | None,
        dry_run: bool,
    ) -> None:
        self._engine = plan.target_engine
        self._target = target
        self._source, self._requested_schema = plan._target_source(target, None)
        self._schema = self._requested_schema or ""
        self._progress = progress
        self._recorder = recorder
        self._dry_run = dry_run
        self._planned = {emitted_name(table.name, self._engine): table for table in plan.tables}
        self._applied = self._parse(plan, positions)
        self._undone: list[UndoneObject] = []
        self._kept: list[KeptObject] = []
        #: Tabla que se queda → motivo, y tablas a las que apunta cada una en el destino.
        self._staying: dict[str, tuple[UndoReason, str]] = {}
        self._references: dict[str, set[str]] = {}
        #: Tabla → ``(clave quitada, tabla a la que apuntaba, sentencia que la creó)``.
        self._removed_keys: dict[str, list[tuple[str, str, str]]] = {}
        self._total = 0
        self._done = 0
        self._interrupted = False

    # ── qué se creó ──────────────────────────────────────────────────────────
    @staticmethod
    def _parse(plan: MigrationPlan, positions: Iterable[int]) -> list[tuple[ParsedStatement, str]]:
        statements = [statement.strip() for statement in plan.emit_statements() if has_sql(statement)]
        wanted = list(dict.fromkeys(positions))
        invalid = [p for p in wanted if type(p) is not int or not 1 <= p <= len(statements)]
        if invalid:
            raise InvalidArgumentError(
                f"undo: posiciones que no son del plan ({', '.join(map(repr, invalid[:5]))}); tiene {len(statements)} "
                "sentencias. Pasa ExecutionResult.applied_positions de una ejecución de este mismo plan",
                code="MIGRATE_UNDO_POSITION_INVALID",
                params={"positions": invalid[:5], "total": len(statements)},
            )
        return [(parse_statement(statements[p - 1]), statements[p - 1]) for p in sorted(wanted)]

    def _created(self, kind: str) -> list[str]:
        """Nombres de lo creado de ese tipo, de lo último a lo primero."""
        return [parsed.name for parsed, _ in reversed(self._applied) if parsed.kind == kind and parsed.name]

    def result(self) -> UndoResult:
        """Lo hecho hasta ahora."""
        return UndoResult(self._schema, tuple(self._undone), tuple(self._kept), self._dry_run, self._interrupted)

    # ── ejecución ────────────────────────────────────────────────────────────
    def run(self) -> UndoResult:
        """Decide qué se puede borrar, lo borra y devuelve el resultado.

        Raises:
            OperationCancelledError: Cancelado entre dos objetos; lleva en ``result`` lo borrado hasta entonces.
        """
        failure: BaseException | None = None
        try:
            self._connect_and_undo()
        except BaseException as error:
            failure = error
            if isinstance(error, OperationCancelledError):
                error.result = self.result()
            raise
        finally:
            if self._recorder is not None:
                counts = {"undone": len(self._undone), "kept": len(self._kept)}
                self._recorder.finish_undo(**counts, error=failure, dry_run=self._dry_run)
        return self.result()

    def _connect_and_undo(self) -> None:
        owned = hasattr(self._target, "get_sqlalchemy_engine")
        engine = self._target.get_sqlalchemy_engine() if owned else self._target
        if not hasattr(engine, "raw_connection"):
            raise InvalidArgumentTypeError(
                f"undo necesita un SyncDatabaseManager o un Engine de SQLAlchemy, no {type(self._target).__name__}",
                code="MIGRATE_UNDO_NEEDS_CONNECTION",
                params={"type": type(self._target).__name__},
            )
        try:
            connection = engine.raw_connection()
            try:
                with self._session(connection):
                    try:
                        self._undo(connection)
                    except BaseException:
                        self._interrupted = True
                        self._restore_pending_keys(connection)
                        raise
            finally:
                connection.close()
        finally:
            if owned:
                engine.dispose()
            if not self._dry_run:
                self._source.invalidate(self._requested_schema)

    def _undo(self, connection: Any) -> None:
        self._source.invalidate(self._requested_schema)
        tables = self._created("table")
        kinds = (Kind.TABLES, Kind.VIEWS, Kind.FOREIGN_KEYS)
        snapshot: SchemaSnapshot = self._source.snapshot(self._requested_schema, kinds=kinds)
        self._schema = snapshot.schema
        views, sequences = self._created("view"), self._created("sequence")
        self._total = len(views) + len(tables) + len(sequences)
        self._progress.emit("undo", 0, self._total)

        self._keep_what_is_not_ours(tables)
        present = self._present(tables, [table.name for table in snapshot.tables()])
        self._decide(connection, present, snapshot)

        existing_views = self._present(views, [view.name for view in snapshot.views()])
        for name in views:
            self._progress.check("undo")
            if name in existing_views:
                self._drop(connection, "view", name, f"DROP VIEW {self._qualified(existing_views[name])}")
            else:
                self._keep("view", name, "missing", "ya no existe")
        self._drop_cycle_keys(connection, [name for name in tables if name in present])
        for name in tables:
            self._progress.check("undo")
            if name in self._staying:
                reason, detail = self._staying[name]
                self._keep("table", name, reason, detail + self._restore_keys(connection, name))
            elif not self._drop_table(connection, name, present[name]):
                self._stay_with_references(name)
        for name in sequences:
            self._progress.check("undo")
            self._drop_sequence(connection, name)

    # ── qué se queda ─────────────────────────────────────────────────────────
    def _present(self, names: Sequence[str], existing: Sequence[str]) -> dict[str, str]:
        """``{nombre del plan: nombre en el destino}``; solo sin distinguir mayúsculas si el servidor no lo hace."""
        exact = {name: name for name in names if name in set(existing)}
        absent = [name for name in names if name not in exact]
        if absent and self._engine in _MYSQL_FAMILY and table_names_case_sensitive(self._source, self._engine) is False:
            folded = {name.casefold(): name for name in existing}
            exact |= {name: folded[name.casefold()] for name in absent if name.casefold() in folded}
        return exact

    def _decide(self, connection: Any, present: dict[str, str], snapshot: SchemaSnapshot) -> None:
        """Rellena ``_staying``: las que tienen filas o han cambiado, y las que referencian las que se quedan."""
        columns: SchemaSnapshot | None = None
        if present:
            columns = self._source.snapshot(self._schema, kinds=(Kind.COLUMNS,), tables=sorted(present.values()))
        for name in self._created("table"):
            if name not in present or columns is None:
                self._staying[name] = ("missing", "ya no existe")
                continue
            difference = changed_columns(self._planned[name], columns.columns(present[name]), self._engine)
            if difference is not None:
                self._staying[name] = ("changed", f"ya no es la tabla que creó el plan: {difference}")
                continue
            try:
                if self._has_rows(connection, present[name]):
                    self._staying[name] = ("has_rows", "tiene filas")
            except Exception as error:  # noqa: BLE001 - sin permiso para leerla, no se sabe si está vacía
                self._staying[name] = ("error", self._message(error))
            finally:
                with suppress(Exception):
                    connection.rollback()
        by_real = {real: name for name, real in present.items()}
        for key in snapshot.all_foreign_keys():
            if key.ref_schema in (self._schema, "") and key.ref_table in by_real:
                referencing = by_real.get(key.table, key.table)
                if referencing != by_real[key.ref_table]:
                    self._references.setdefault(referencing, set()).add(by_real[key.ref_table])
        for referencing in list(self._references):
            if referencing not in present or referencing in self._staying:
                self._stay_with_references(referencing)

    def _stay_with_references(self, name: str) -> None:
        """Las tablas a las que apunta ``name``, que se queda, también se quedan; y las que referencian estas."""
        for referenced in sorted(self._references.get(name, ())):
            if referenced not in self._staying:
                self._staying[referenced] = ("referenced", f"la referencia {name}, que no se borra")
                self._stay_with_references(referenced)

    def _keep_what_is_not_ours(self, tables: Sequence[str]) -> None:
        """Índices, claves y triggers puestos en una tabla que ya existía, y rutinas: no se tocan, pero se dicen."""
        for parsed, statement in self._applied:
            if parsed.kind in ("index", "foreign_key", "trigger") and parsed.table not in tables:
                detail = f"está en la tabla {parsed.table}, que no creó esta ejecución"
                self._keep(parsed.kind, parsed.name or "", "table_not_created", detail)
            elif parsed.kind == "other" and re.match(r"CREATE\b", first_sql_line(statement).strip(), re.IGNORECASE):
                self._keep("routine", first_sql_line(statement).strip(), "unsupported", "las rutinas no se borran")

    # ── borrado ──────────────────────────────────────────────────────────────
    def _drop_cycle_keys(self, connection: Any, tables: Sequence[str]) -> None:
        """Quita las claves añadidas aparte que apuntan a una tabla que se borra antes que la suya (ciclos)."""
        order = {name: index for index, name in enumerate(name for name in tables if name not in self._staying)}
        verb = "FOREIGN KEY" if self._engine in _MYSQL_FAMILY else "CONSTRAINT"
        for parsed, creation in self._applied:
            table = parsed.table or ""
            if parsed.kind != "foreign_key" or table not in order or parsed.name is None:
                continue
            foreign_keys = self._planned[table].foreign_keys
            referenced = next(
                (emitted_name(fk.ref_table, self._engine) for fk in foreign_keys
                 if emitted_name(fk.name, self._engine) == parsed.name), ""
            )  # fmt: skip
            if order.get(referenced, len(order)) >= order[table]:
                continue
            self._progress.check("undo")
            if self._dry_run:
                continue
            statement = f"ALTER TABLE {self._qualified(table)} DROP {verb} {quote_name(parsed.name, self._engine)}"
            error = self._send(connection, statement)
            if error is None:
                self._removed_keys.setdefault(table, []).append((parsed.name, referenced, creation))

    def _restore_pending_keys(self, connection: Any) -> None:
        """Al interrumpirse, repone las claves quitadas a las tablas que siguen, y anota las que no se pueda (10.8.0)."""
        dropped = {item.name for item in self._undone if item.kind == "table"}
        for table in [name for name in self._removed_keys if name not in dropped]:
            for key, reason in self._lost_keys(connection, table):
                self._keep(
                    "foreign_key", key, "error", f"se quitó de la tabla {table} y no se ha podido reponer: {reason}"
                )

    def _restore_keys(self, connection: Any, table: str) -> str:
        """Vuelve a poner las claves quitadas a una tabla que al final se queda; devuelve lo que no se pudo."""
        lost = [f"{key} ({reason})" for key, reason in self._lost_keys(connection, table)]
        return f". Ha perdido su clave {', '.join(lost)}" if lost else ""

    def _lost_keys(self, connection: Any, table: str) -> list[tuple[str, str]]:
        """Repone las claves quitadas a ``table``; ``(clave, motivo)`` de las que no se pudo.

        Las tablas a las que apuntan van antes en el orden de borrado: aquí ya se sabe si siguen.
        """
        dropped = {item.name for item in self._undone if item.kind == "table"}
        lost = []
        for name, referenced, creation in self._removed_keys.pop(table, ()):
            if referenced in dropped:
                lost.append((name, f"apuntaba a {referenced}, ya borrada"))
                continue
            schema = self._schema if self._engine == "postgresql" else None
            error = self._send(connection, creation, search_path=schema)
            if error is not None:
                lost.append((name, self._message(error)))
        return lost

    def _drop_table(self, connection: Any, name: str, real: str) -> bool:
        """Borra una tabla si sigue vacía; ``False`` si se queda."""
        statement = f"DROP TABLE {self._qualified(real)}"
        if self._dry_run:
            return self._record("table", name, None, statement)
        try:
            with self._locked(connection, real):
                filled = self._has_rows(connection, real, locking=True)
                if filled:
                    connection.rollback()
                else:
                    self._execute(connection, statement)
                    connection.commit()
        except Exception as error:  # noqa: BLE001 - lo que rechaza el motor se queda y se dice
            with suppress(Exception):
                connection.rollback()
            return self._record("table", name, error, statement, self._restore_keys(connection, name))
        if filled:
            self._keep("table", name, "has_rows", f"tiene filas{self._restore_keys(connection, name)}")
            return False
        return self._record("table", name, None, statement)

    def _drop_sequence(self, connection: Any, name: str) -> None:
        """Una secuencia solo se borra si no queda la tabla cuyo trigger la usa."""
        from .emitters.oracle import _seq_name

        table = next((table for table in self._planned if _seq_name(table) == name), None)
        dropped = {item.name for item in self._undone if item.kind == "table"}
        if table is not None and table not in dropped:
            reason = self._staying.get(table)
            if table not in self._created("table") or (reason is None or reason[0] != "missing"):
                self._keep("sequence", name, "in_use", f"la usa la tabla {table}, que no se borra")
                return
        self._drop(connection, "sequence", name, f"DROP SEQUENCE {self._qualified(name)}")

    def _drop(self, connection: Any, kind: str, name: str, statement: str) -> None:
        self._record(kind, name, None if self._dry_run else self._send(connection, statement), statement)

    def _send(self, connection: Any, statement: str, *, search_path: str | None = None) -> Exception | None:
        """Ejecuta y confirma; devuelve el error, con la transacción ya deshecha.

        ``search_path``: schema de PostgreSQL para una sentencia del plan, que no lo escribe.
        """
        try:
            if search_path is not None:
                self._execute(connection, f"SET LOCAL search_path = {quote_name(search_path, self._engine)}")
            self._execute(connection, statement)
            connection.commit()
        except Exception as error:  # noqa: BLE001 - lo decide quien llama
            with suppress(Exception):
                connection.rollback()
            return error
        return None

    def _record(self, kind: str, name: str, error: Exception | None, statement: str, note: str = "") -> bool:
        if error is not None:
            referenced = _REFERENCED[self._engine].search(
                f"{getattr(error, 'sqlstate', '')} {getattr(error, 'errno', '')} {error}"
            )
            self._keep(kind, name, "referenced" if referenced else "error", self._message(error) + note)
            return False
        self._undone.append(UndoneObject(kind, name, statement))
        if self._recorder is not None:
            self._recorder.undo(kind, name, statement, None)
        self._advance(name)
        return True

    def _keep(self, kind: str, name: str, reason: UndoReason, detail: str) -> None:
        self._kept.append(KeptObject(kind, name, reason, detail))
        if self._recorder is not None:
            self._recorder.undo(kind, name, None, f"{reason}: {detail}")
        if kind in ("view", "table", "sequence"):
            self._advance(name)

    def _advance(self, name: str) -> None:
        self._done += 1
        self._progress.emit("undo", self._done, self._total, name)

    # ── servidor ─────────────────────────────────────────────────────────────
    def _qualified(self, name: str) -> str:
        """Con el schema delante: nunca otra tabla del mismo nombre que la sesión encuentre antes."""
        return f"{quote_name(self._schema, self._engine)}.{quote_name(name, self._engine)}"

    @staticmethod
    def _message(error: Exception) -> str:
        return (" ".join(str(error).split()) or type(error).__name__)[:500]

    @staticmethod
    def _execute(connection: Any, statement: str) -> list[Any]:
        cursor = connection.cursor()
        try:
            cursor.execute(statement)
            return list(cursor.fetchall()) if cursor.description else []
        finally:
            cursor.close()

    def _has_rows(self, connection: Any, table: str, *, locking: bool = False) -> bool:
        name = self._qualified(table)
        if self._engine == "sqlserver":
            return bool(
                self._execute(
                    connection, f"SELECT TOP 1 1 FROM {name}{' WITH (TABLOCKX, HOLDLOCK)' if locking else ''}"
                )
            )
        if self._engine == "oracle":
            return bool(self._execute(connection, f"SELECT 1 FROM {name} WHERE ROWNUM = 1"))
        if self._engine == "postgresql":  # con políticas de fila activas da error en vez de esconder filas
            self._execute(connection, "SET LOCAL row_security = off")
        return bool(self._execute(connection, f"SELECT 1 FROM {name} LIMIT 1"))

    @contextmanager
    def _locked(self, connection: Any, table: str) -> Iterator[None]:
        """Bloquea la tabla hasta borrarla donde el motor lo permite (SQL Server, al mirar las filas)."""
        name = self._qualified(table)
        if self._engine == "postgresql":
            self._execute(connection, f"LOCK TABLE {name} IN ACCESS EXCLUSIVE MODE")
        elif self._engine in _MYSQL_FAMILY:
            with suppress(Exception):  # sin el permiso LOCK TABLES se sigue con la ventana mínima
                self._execute(connection, f"LOCK TABLES {name} WRITE")
            try:
                yield
            finally:
                with suppress(Exception):
                    self._execute(connection, "UNLOCK TABLES")
            return
        yield

    @contextmanager
    def _session(self, connection: Any) -> Iterator[None]:
        """Claves comprobadas y espera corta por bloqueos; al terminar, la sesión queda como estaba."""
        if self._engine in _MYSQL_FAMILY:
            ((checks, wait),) = self._execute(connection, "SELECT @@foreign_key_checks, @@lock_wait_timeout")
            before = f"SET SESSION foreign_key_checks = {int(checks)}, lock_wait_timeout = {int(wait)}"
            during = f"SET SESSION foreign_key_checks = 1, lock_wait_timeout = {_LOCK_TIMEOUT_SECONDS}"
        elif self._engine == "sqlserver":
            ((wait,),) = self._execute(connection, "SELECT @@LOCK_TIMEOUT")
            before = f"SET LOCK_TIMEOUT {int(wait)}"
            during = f"SET LOCK_TIMEOUT {_LOCK_TIMEOUT_SECONDS * 1000}"
        elif self._engine == "postgresql":
            ((wait,),) = self._execute(connection, "SHOW lock_timeout")
            before = f"SET lock_timeout = '{wait}'"
            during = f"SET lock_timeout = {_LOCK_TIMEOUT_SECONDS * 1000}"
        else:
            yield
            return
        self._execute(connection, during)
        connection.commit()  # en PostgreSQL, un ROLLBACK posterior desharía el SET
        try:
            yield
        finally:
            with suppress(Exception):
                connection.rollback()
                self._execute(connection, before)
                connection.commit()


__all__: list[str] = ["PlanUndoer", "changed_columns", "same_type"]
