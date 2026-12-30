"""Factory para crear Engine de SQLAlchemy según el tipo de base de datos."""

import logging

from collections.abc import Callable
from typing import TYPE_CHECKING, Any, ClassVar

if TYPE_CHECKING:
    from sqlalchemy.engine.base import Engine

from .._core.exceptions import ConnectionError, ValidationError, carried_argument
from ._pool_policy import enforce_sqlite_foreign_keys, engine_pool_kwargs, sqlite_connect_args
from ._url import get_test_query, render_url, sanitize_conn_str, server_url, sqlite_url


class SQLAlchemyEngineFactory:
    """Factory para crear y gestionar Engine de SQLAlchemy."""

    logger: logging.Logger = logging.getLogger(__name__)

    #: Motores cuyo Engine abre conexiones con :class:`~util_bbdd.connection.factory.ConnectionFactory` (``creator``):
    #: la URL solo elige el dialecto y TLS, charset, ``init_command``, ``dsn``/``sid``… se aplican igual que en los
    #: managers. SQLite y HSQLDB no tienen nada de eso que aplicar y siguen conectando por URL (SQLite, con
    #: ``sqlite_connect_args``).
    _NATIVE_CREATOR_TYPES: ClassVar[frozenset[str]] = frozenset(
        {"mariadb", "mysql", "oracle", "postgresql", "sqlserver"}
    )

    @staticmethod
    def _native_creator(
        db_type: str,
        conn_params: dict[str, Any],
        database: str,
        sql_server_driver: str,
    ) -> Callable[[], Any] | None:
        """``creator`` de ``create_engine`` que conecta con el driver nativo de la librería (``None`` si no aplica)."""
        if db_type not in SQLAlchemyEngineFactory._NATIVE_CREATOR_TYPES:
            return None
        from ..connection.factory import ConnectionFactory

        params: dict[str, Any] = dict(conn_params)
        if database:
            params["database"] = database

        # Con ``creator`` SQLAlchemy no llama a ``dialect.create_connect_args``: el CLIENT.FOUND_ROWS que añaden los
        # dialectos MySQL/MariaDB (``rowcount`` = filas encontradas) hay que pedirlo aquí.
        found_rows = db_type in ("mariadb", "mysql")

        def _creator() -> Any:
            return ConnectionFactory.create_connection(
                db_type, params, sql_server_driver=sql_server_driver, found_rows=found_rows
            )

        return _creator

    @staticmethod
    def create_engine(
        db_type: str,
        conn_params: dict[str, Any],
        database: str,
        sql_server_driver: str = "pymssql",
    ) -> Engine:
        """
        Crea un Engine de SQLAlchemy basado en el tipo de base de datos.

        Args:
            db_type: Tipo de base de datos ('mariadb', 'oracle', 'postgresql', etc.)
            conn_params: Parámetros de conexión validados
            database: Nombre de la base de datos
            sql_server_driver: Driver para SQL Server ('pymssql', 'pyodbc' o 'mssql_python')

        Returns:
            Engine de SQLAlchemy configurado

        Raises:
            ImportError: Si SQLAlchemy no está instalado
            ConnectionError: Si hay error creando la Engine
            InvalidArgumentError: ``CONNECTION_TLS_FILES_UNUSED`` si ``conn_params`` indica un fichero TLS que su
                ``tls_mode`` no usa (11.0.0)

        Note:
            oracle_client_mode: Si es ``thick`` para Oracle, inicializa el cliente en modo thick antes del Engine.
        """
        SQLAlchemyEngineFactory.logger.debug(f"🔧 Creando Engine de SQLAlchemy para {db_type}")

        # Fuera del ``try``, que lo convertiría en ``ConnectionError`` y perdería el código.
        from ..connection._tls import reject_unused_tls_files

        reject_unused_tls_files(db_type, conn_params)

        # Para Oracle: inicializar thick mode ANTES de crear el Engine si está activo
        from ..connection.oracle._thick_mode import init_oracle_thick_mode, wants_thick_mode

        if db_type == "oracle" and wants_thick_mode(conn_params):
            oracle_client_path: str | None = conn_params.get("oracle_client_path")
            if not oracle_client_path:
                raise ConnectionError(
                    "Para usar oracle_client_mode='thick' es obligatorio especificar oracle_client_path",
                    db_type="oracle",
                )
            init_oracle_thick_mode(oracle_client_path)

        try:
            from sqlalchemy import create_engine, text

            conn_str: str = SQLAlchemyEngineFactory._build_connection_string(
                db_type, conn_params, database, sql_server_driver
            )

            sanitized_conn_str: str = SQLAlchemyEngineFactory._sanitize_conn_str(conn_str)
            SQLAlchemyEngineFactory.logger.debug(f"📝 Connection string construido: {sanitized_conn_str}")

            # pool_pre_ping: valida conexiones antes de usarlas (detecta "Server has gone away").
            # Tamaño, espera y reciclado del pool: misma política que el AsyncEngine (``factory/_pool_policy.py``).
            pool_kwargs: dict[str, Any] = {"pool_pre_ping": True, "echo": False}
            pool_kwargs.update(engine_pool_kwargs(db_type, conn_params))
            creator = SQLAlchemyEngineFactory._native_creator(db_type, conn_params, database, sql_server_driver)
            if creator is not None:
                pool_kwargs["creator"] = creator
            if db_type == "sqlite":
                pool_kwargs["connect_args"] = sqlite_connect_args(conn_params)
            engine: Engine = create_engine(conn_str, **pool_kwargs)
            if db_type == "sqlite":
                enforce_sqlite_foreign_keys(engine)

            # Verificar que la conexión funciona con query apropiada por motor
            test_query: str = SQLAlchemyEngineFactory._get_test_query(db_type)
            try:
                with engine.connect() as conn:
                    conn.execute(text(test_query))
            except BaseException:
                engine.dispose()  # la conexión ya está en su pool y nadie más tiene el Engine
                raise

            SQLAlchemyEngineFactory.logger.info(f"✅ Engine de SQLAlchemy creado exitosamente para {db_type}")
            return engine

        except ImportError as e:
            SQLAlchemyEngineFactory.logger.error("❌ SQLAlchemy no está instalado")
            raise ConnectionError(
                "SQLAlchemy no instalado. Instala con: pip install sqlalchemy",
                db_type=db_type,
                details=str(e),
                category="driver",
            ) from e
        except ConnectionError:
            raise
        except Exception as e:
            SQLAlchemyEngineFactory.logger.error(f"❌ Error creando Engine de SQLAlchemy: {e}")
            raise ConnectionError(
                f"Error creando Engine de SQLAlchemy: {str(e)}", db_type=db_type, details=str(e), **carried_argument(e)
            ) from e

    @staticmethod
    def _build_connection_string(
        db_type: str, conn_params: dict[str, Any], database: str, sql_server_driver: str
    ) -> str:
        """URL de SQLAlchemy de ``db_type``; ``ConnectionError`` si el motor no tiene dialecto."""
        if db_type == "mariadb":
            return SQLAlchemyEngineFactory._build_mariadb_connection_string(conn_params, database)
        if db_type == "mysql":
            return SQLAlchemyEngineFactory._build_mysql_connection_string(conn_params, database)
        if db_type == "oracle":
            return SQLAlchemyEngineFactory._build_oracle_connection_string(conn_params, database)
        if db_type == "postgresql":
            return SQLAlchemyEngineFactory._build_postgresql_connection_string(conn_params, database)
        if db_type == "hsqldb":
            # Sin dialecto de SQLAlchemy para HSQLDB: antes se construía hsqldb+pyodbc://sa@… (usuario fijo,
            # jdbc_url ignorada) y fallaba con "Can't load plugin".
            raise ConnectionError(
                "HSQLDB no tiene dialecto de SQLAlchemy: use la conexión nativa del manager (JDBC con jaydebeapi)",
                db_type=db_type,
            )
        if db_type == "sqlserver":
            return SQLAlchemyEngineFactory._build_sqlserver_connection_string(conn_params, database, sql_server_driver)
        if db_type == "sqlite":
            return SQLAlchemyEngineFactory._build_sqlite_connection_string(conn_params)
        raise ConnectionError(f"Tipo de BD no soportado para SQLAlchemy: {db_type}", db_type=db_type)

    # Helpers compartidos con AsyncSQLAlchemyEngineFactory (``factory/_url.py``).
    _get_test_query = staticmethod(get_test_query)
    _sanitize_conn_str = staticmethod(sanitize_conn_str)
    _render_url = staticmethod(render_url)

    @staticmethod
    def _build_mariadb_connection_string(conn_params: dict[str, Any], database: str | None) -> str:
        """URL de MariaDB (Connector/Python); semántica común en ``factory/_url.py::server_url``."""
        return server_url("mariadb", "mariadb+mariadbconnector", conn_params, database)

    @staticmethod
    def _build_mysql_connection_string(conn_params: dict[str, Any], database: str | None) -> str:
        """URL de MySQL (``mysql+pymysql``); semántica común en ``factory/_url.py::server_url``."""
        return server_url("mysql", "mysql+pymysql", conn_params, database)

    @staticmethod
    def _build_oracle_connection_string(conn_params: dict[str, Any], database: str | None) -> str:
        """URL de Oracle (``oracle+oracledb``); semántica común en ``factory/_url.py::server_url``."""
        return server_url("oracle", "oracle+oracledb", conn_params, database)

    @staticmethod
    def _build_postgresql_connection_string(conn_params: dict[str, Any], database: str | None) -> str:
        """URL de PostgreSQL (psycopg 3); semántica común en ``factory/_url.py::server_url``."""
        return server_url("postgresql", "postgresql+psycopg", conn_params, database)

    @staticmethod
    def _build_sqlserver_connection_string(
        conn_params: dict[str, Any],
        database: str | None,
        sql_server_driver: str = "pymssql",
    ) -> str:
        """URL de SQL Server (``mssql+pymssql``, ``mssql+pyodbc`` o ``mssql+mssqlpython``); semántica común en
        ``factory/_url.py::server_url``."""
        drivername = {"pyodbc": "mssql+pyodbc", "mssql_python": "mssql+mssqlpython"}.get(
            sql_server_driver, "mssql+pymssql"
        )
        return server_url("sqlserver", drivername, conn_params, database)

    @staticmethod
    def _build_sqlite_connection_string(conn_params: dict[str, Any]) -> str:
        """
        Construye connection string para SQLite.

        Args:
            conn_params: Parámetros de conexión (requiere 'database').
                - database: Ruta al archivo SQLite o ':memory:' para BD en memoria

        Returns:
            Connection string para SQLite (URI de SQLAlchemy)

        Raises:
            ValidationError: Si faltan parámetros requeridos

        Examples:
            >>> conn_params = {"database": "/path/to/app.db"}
            >>> SQLAlchemyEngineFactory._build_sqlite_connection_string(conn_params)
            'sqlite:////path/to/app.db'
        """
        db_path: str = conn_params.get("database", ":memory:")

        if not db_path:
            raise ValidationError(
                "Se requiere el parámetro 'database' para SQLite",
                db_type="sqlite",
            )

        return sqlite_url(db_path, "sqlite")
