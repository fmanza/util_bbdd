"""Etiquetas de los dos lados de una comparación, sin datos de conexión (G23).

Separado de ``comparator`` en 9.9.2 (división de ficheros grandes) sin cambios de comportamiento.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from sqlalchemy.engine import make_url
from sqlalchemy.exc import ArgumentError

if TYPE_CHECKING:
    from sqlalchemy.engine import URL, Inspector

#: Abreviaturas de dialect SQLAlchemy para nombres de fichero de reporte.
_DIALECT_ABBREV: dict[str, str] = {
    "postgresql": "pg",
    "mariadb": "maria",
    "mysql": "mysql",
    "oracle": "ora",
    "mssql": "mssql",
    "sqlite": "sqlite",
    "hsqldb": "hsqldb",
}


def parse_url_safe(inspector: Inspector) -> URL | None:
    """Parsea la URL del engine asociado al inspector; devuelve None si no es posible."""
    engine: Any | None = getattr(inspector, "engine", None)
    url_raw: Any = getattr(engine, "url", None)
    if url_raw is None:
        return None
    try:
        return make_url(str(url_raw))
    except ArgumentError, ValueError:
        return None


def engine_name(inspector: Inspector, url_obj: URL | None) -> str:
    """Nombre del motor (``postgresql``, ``oracle``…) sin driver; ``db`` si no se puede saber."""
    if url_obj is not None and url_obj.drivername:
        return url_obj.drivername.split("+")[0].lower()
    dialect_name: Any = getattr(getattr(inspector, "dialect", None), "name", None)
    return dialect_name.lower() if isinstance(dialect_name, str) and dialect_name else "db"


def effective_schema(inspector: Inspector, schema: str | None, url_obj: URL | None) -> str | None:
    """Schema que identifica el lado comparado: el pedido, el ``default_schema_name`` del inspector o el de la URL.

    Sin los dos primeros, la URL solo aporta lo que en el motor ya es el schema: el usuario en Oracle y la base de
    datos en MariaDB/MySQL. Nunca host, puerto ni ruta.
    """
    if schema:
        return schema
    default_schema: Any = getattr(inspector, "default_schema_name", None)
    if isinstance(default_schema, str) and default_schema:
        return default_schema
    if url_obj is None:
        return None
    dialect = (url_obj.drivername or "").split("+")[0].lower()
    if dialect == "oracle":
        return url_obj.username or None
    if dialect in ("mariadb", "mysql"):
        return (url_obj.database or "").split("?")[0] or None
    return None


def build_label(inspector: Inspector, schema: str | None) -> str:
    """Etiqueta por defecto de un lado de la comparación: ``motor [schema]``.

    No lleva datos de conexión (host, puerto, usuario, ruta del fichero SQLite ni parámetros de la URL): la etiqueta
    llega al log, al ``SchemaDiff`` y a todos los informes (G23). Para distinguir dos lados con el mismo motor y
    schema, pasa ``source_label``/``target_label`` a :meth:`SchemaComparator.compare`.
    """
    url_obj = parse_url_safe(inspector)
    engine = engine_name(inspector, url_obj)
    own_schema = effective_schema(inspector, schema, url_obj)
    return f"{engine} [{own_schema}]" if own_schema else engine


def build_short_label(inspector: Inspector, schema: str | None) -> str:
    """Etiqueta compacta para el nombre de fichero de reporte: ``<motor abreviado>_<schema>``.

    Mismo schema que :func:`build_label` y, como ella, sin host, puerto, usuario ni ruta (G23).
    """
    url_obj = parse_url_safe(inspector)
    engine = engine_name(inspector, url_obj)
    own_schema = effective_schema(inspector, schema, url_obj)
    engine_short = _DIALECT_ABBREV.get(engine, engine[:6])
    return "_".join(part for part in (engine_short, own_schema) if part)
