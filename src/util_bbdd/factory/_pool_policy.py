"""Pool y espera por bloqueos de los Engine, comunes a ``SQLAlchemyEngineFactory`` y ``AsyncSQLAlchemyEngineFactory``."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from ..connection.config import SQLiteConnectionConfig
from ..connection.sqlite._foreign_keys import set_foreign_keys

if TYPE_CHECKING:
    from sqlalchemy import Engine

#: Valores por defecto del pool de los Engine. ``pool_size``/``max_overflow``/``pool_timeout`` coinciden con los de
#: ``QueuePool``; ``pool_recycle`` coincide con el de los pools nativos (``MySQLPoolConfig``, ``MariaDBPoolConfig``).
ENGINE_POOL_DEFAULTS: dict[str, int] = {
    "pool_size": 5,
    "max_overflow": 10,
    "pool_timeout": 30,
    "pool_recycle": 3600,
}


def engine_pool_kwargs(db_type: str, conn_params: dict[str, Any], **overrides: int | None) -> dict[str, int]:
    """kwargs de pool para ``create_engine``/``create_async_engine`` a partir de ``conn_params``.

    El Engine tiene su propio pool, independiente del pool nativo del manager: con ``pool_size=N`` un manager puede
    mantener hasta ``N`` conexiones nativas más ``N + max_overflow`` del Engine.

    Args:
        db_type: Motor normalizado. SQLite devuelve ``{}``: SQLAlchemy usa ``SingletonThreadPool``/``NullPool``, que
            no admiten estos parámetros.
        conn_params: Parámetros de conexión del manager.
        **overrides: Valores explícitos que prevalecen sobre ``conn_params`` (``None`` se ignora).
    """
    if db_type == "sqlite":
        return {}
    kwargs: dict[str, int] = {}
    for key, default in ENGINE_POOL_DEFAULTS.items():
        value: Any = overrides.get(key)
        if value is None:
            value = conn_params.get(key)
        kwargs[key] = default if value is None else int(value)
    return kwargs


def sqlite_connect_args(conn_params: dict[str, Any]) -> dict[str, Any]:
    """``connect_args`` del Engine de SQLite: ``lock_timeout``, como en la conexión del manager.

    El Engine conecta por URL. No usa ``SQLiteConnection.connect`` como ``creator``: abre en autocommit y SQLAlchemy no
    podría deshacer una transacción.
    """
    lock_timeout = SQLiteConnectionConfig.from_params(
        {"database": ":memory:", "lock_timeout": conn_params.get("lock_timeout")}
    ).lock_timeout
    return {"timeout": lock_timeout}


def enforce_sqlite_foreign_keys(engine: Engine) -> None:
    """Activa ``PRAGMA foreign_keys`` en cada conexión nueva del Engine de SQLite, como en la del manager (11.0.0).

    Se llama antes de la primera conexión. Un ``AsyncEngine`` pasa su ``sync_engine``. Para desactivarlas, otro evento
    ``connect`` con ``OFF``: se ejecuta después de este.
    """
    from sqlalchemy import event

    def _enable(dbapi_connection: Any, _record: Any) -> None:
        set_foreign_keys(dbapi_connection, True)

    event.listen(engine, "connect", _enable)
