"""Los dos lados de una comparación: qué se lee de cada uno y cómo (a la vez si se puede) (9.8.0)."""

from __future__ import annotations

from concurrent.futures import FIRST_COMPLETED, Future, ThreadPoolExecutor, wait
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Self

from sqlalchemy.engine import Engine
from sqlalchemy.pool import QueuePool

from .._core.names import by_any_case
from ..metadata.model import Kind
from ..metadata.visibility import COMPLETE, SchemaVisibility
from ._columns import engine_name, unqualify

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable, Mapping
    from types import TracebackType

    from sqlalchemy.engine import Inspector
    from sqlalchemy.engine.interfaces import ReflectedForeignKeyConstraint

    from ..metadata.model import CheckMeta, ColumnMeta, IndexMeta, SchemaSnapshot
    from ..metadata.reflection import TableMetadata

#: Lo que se lee del catálogo además de lo que da el ``Inspector``; el nombre es el que muestra el aviso.
DETAIL_KINDS: dict[Kind, str] = {
    Kind.COLUMNS: "COLUMNS",
    Kind.INDEXES: "INDEXES",
    Kind.CHECKS: "CHECKS",
    Kind.FOREIGN_KEYS: "FOREIGN_KEYS",
}


@dataclass
class Side:
    """Un lado de la comparación: su ``Inspector`` y lo leído de sus tablas."""

    inspector: Inspector
    schema: str | None
    tables: TableMetadata | None = None
    details: SchemaSnapshot | None = None
    sees: SchemaVisibility = COMPLETE
    engine: str = field(init=False)
    #: SQL Server: schema con el que se escribe lo que lleva el propio, porque una función exige nombre de dos partes y
    #: ``SCHEMABINDING``, todos; vacío, el propio se quita (10.7.0).
    write_as: str = ""
    #: Otro schema que cuenta como propio en las claves foráneas: el del destino, en el origen. ``dev.t`` y ``pro.t`` que
    #: apuntan las dos a ``pro.clientes`` no se diferencian (10.7.0).
    also_own: str = ""

    def __post_init__(self) -> None:
        self.engine = engine_name(self.inspector)

    @property
    def own_schema(self) -> str | None:
        """Schema leído: el pedido o el de por defecto de la conexión."""
        default: Any = getattr(self.inspector, "default_schema_name", None)
        return self.schema or (default if isinstance(default, str) else None)

    @property
    def version(self) -> tuple[int, ...]:
        """Versión del servidor que puede cambiar cómo reescribe las expresiones; ``()`` si no se sabe."""
        info: Any = getattr(getattr(self.inspector, "dialect", None), "server_version_info", None)
        if not isinstance(info, tuple):
            return ()
        return tuple(info[: 1 if self.engine == "postgresql" else 2])

    def written(self, definition: str) -> str:
        """``definition`` como va en el script: sin el schema propio o con el del destino."""
        return unqualify(definition, self.own_schema, self.engine, self.write_as)

    def bare(self, definition: str) -> str:
        """``definition``, ya escrita, sin schema: el mismo objeto con y sin él no es una diferencia."""
        return unqualify(definition, self.write_as, self.engine)

    def has(self, kind: Kind) -> bool:
        """Si se han leído los detalles de ``kind``."""
        return self.details is not None and kind in self.details.loaded

    def columns(self, table: str) -> dict[str, ColumnMeta]:
        """Columnas del catálogo de ``table``; se buscan con ``named``."""
        if self.details is None or not self.has(Kind.COLUMNS):
            return {}
        return by_any_case(self.details.columns(table), lambda c: c.name)

    def indexes(self, table: str) -> dict[str, IndexMeta]:
        """Índices del catálogo de ``table``; se buscan con ``named``."""
        if self.details is None or not self.has(Kind.INDEXES):
            return {}
        return by_any_case(self.details.indexes(table), lambda i: i.name)

    def all_indexes(self, table: str, reflected: Iterable[Mapping[str, Any]]) -> list[Mapping[str, Any]]:
        """Los índices del ``Inspector`` más los que omite: SQLAlchemy se salta los de expresión de SQLite."""
        found = list(reflected)
        names = {str(i.get("name") or "").lower() for i in found}
        if self.engine == "sqlite" and self.details is not None and self.has(Kind.INDEXES):
            found += [
                {"name": meta.name, "unique": meta.unique, "column_names": [None]}
                for meta in self.details.indexes(table)
                if meta.name.lower() not in names
            ]
        return found

    def checks(self, table: str) -> tuple[CheckMeta, ...]:
        """Restricciones ``CHECK`` de ``table``."""
        return self.details.checks(table) if self.details is not None and self.has(Kind.CHECKS) else ()

    def detail_kinds(self, kinds: Iterable[Kind], *, foreign_keys: bool) -> list[Kind]:
        """``kinds`` y, en PostgreSQL, las claves foráneas (10.7.0).

        Su ``Inspector`` no dice de qué schema es la tabla referenciada si está en el ``search_path``.
        """
        return [*kinds, *([Kind.FOREIGN_KEYS] if foreign_keys and self.engine == "postgresql" else [])]

    def with_schema(
        self, table: str, fks: Iterable[ReflectedForeignKeyConstraint]
    ) -> list[ReflectedForeignKeyConstraint]:
        """Las FKs de ``table`` con ``referred_schema`` solo si la tabla referenciada es de otro schema (10.7.0)."""
        catalog: dict[str, str] = {}
        if self.details is not None and self.has(Kind.FOREIGN_KEYS):
            catalog = {fk.name.lower(): fk.ref_schema for fk in self.details.foreign_keys(table)}
        own = {(self.own_schema or "").lower(), self.also_own.lower()}
        result: list[ReflectedForeignKeyConstraint] = []
        for fk in fks:
            referred = catalog.get((fk.get("name") or "").lower()) or fk.get("referred_schema")
            result.append({**fk, "referred_schema": referred if referred and referred.lower() not in own else None})
        return result

    def sees_columns(self, table: str) -> bool:
        """Si el usuario ve todas las columnas de ``table``."""
        return self.sees.sees_columns(table)

    def hidden_fks(self, table: str) -> dict[str, str]:
        """``{nombre en minúsculas: nombre}`` de las FKs de ``table`` que el usuario no puede leer enteras."""
        return {name.lower(): name for owner, name in self.sees.hidden_fks if owner.lower() == table.lower()}

    def quote(self, name: str) -> str:
        """``name`` citado, si hace falta, con la sintaxis del motor."""
        return str(self.inspector.dialect.identifier_preparer.quote(name))


def can_read_together(source: Inspector, target: Inspector) -> bool:
    """Si los dos lados se pueden leer a la vez: cada uno por su conexión.

    En serie si alguno es una ``Connection`` ya abierta, si es el mismo ``Inspector`` o el mismo ``Engine`` sin un pool
    de varias conexiones, y en SQLite (en proceso: no se gana nada, y ``:memory:`` es de un solo hilo).
    """
    a, b = getattr(source, "bind", None), getattr(target, "bind", None)
    if not isinstance(a, Engine) or not isinstance(b, Engine) or source is target:
        return False
    if "sqlite" in (a.dialect.name, b.dialect.name):
        return False
    return a is not b or isinstance(a.pool, QueuePool)


class SideReader:
    """Lee el origen y el destino: a la vez, con un hilo por lado, o en serie (C-15)."""

    def __init__(self, *, together: bool) -> None:
        self.together = together
        self._pool: ThreadPoolExecutor | None = None

    def __enter__(self) -> Self:
        if self.together:
            self._pool = ThreadPoolExecutor(2, thread_name_prefix="comparar")
        return self

    def __exit__(
        self, exc_type: type[BaseException] | None, exc: BaseException | None, tb: TracebackType | None
    ) -> None:
        if self._pool is not None:
            self._pool.shutdown(wait=True, cancel_futures=True)

    def both[S, T](
        self, source: Callable[[], S], target: Callable[[], T], *, between: Callable[[], None] | None = None
    ) -> tuple[S, T]:
        """Resultados de los dos lados; ``between`` se llama en este hilo cuando ha acabado el primero.

        Si falla alguno se lanza su error (el del origen, si fallan los dos) cuando han acabado ambos.
        """
        if self._pool is None:
            first = source()
            if between is not None:
                between()
            return first, target()
        left, right = self._pool.submit(source), self._pool.submit(target)
        pending: list[Future[Any]] = [left, right]
        wait(pending, return_when=FIRST_COMPLETED)
        if between is not None:
            between()
        wait(pending)
        return left.result(), right.result()


__all__: list[str] = ["DETAIL_KINDS", "Side", "SideReader", "can_read_together"]
