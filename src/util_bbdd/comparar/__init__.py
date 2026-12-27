"""Módulo de comparación de esquemas de base de datos.

Compara dos esquemas usando ``sqlalchemy.engine.Inspector`` y devuelve un
modelo tipado de diferencias (``SchemaDiff``).

Ejemplo básico::

    from sqlalchemy import create_engine, inspect
    from util_bbdd.factory import SQLAlchemyEngineFactory
    from util_bbdd.comparar import SchemaComparator

    engine_a = SQLAlchemyEngineFactory.create_engine("mariadb", params_a, "DB_A")
    engine_b = SQLAlchemyEngineFactory.create_engine("mariadb", params_b, "DB_B")

    diff = SchemaComparator().compare(inspect(engine_a), inspect(engine_b))
"""

from util_bbdd._core.exceptions import (
    ComparerError,
    MetadataIntrospectionError,
    SchemaDiffValidationError,
)

from .comparator import SchemaComparator
from .contracts import DiffReporterProtocol, SchemaComparatorProtocol
from .models import (
    ColumnDefinition,
    ColumnDiff,
    CommentDiff,
    ConstraintDiff,
    ForeignKeyDiff,
    IndexDiff,
    NotCompared,
    RoutineDiff,
    SchemaDiff,
    TableDiff,
    TargetName,
    ViewDiff,
)
from .reporters import (
    ExcelDiffReporter,
    HtmlDiffReporter,
    MarkdownDiffReporter,
    SchemaDiffReporter,
    WordDiffReporter,
)

__all__: list[str] = [  # noqa: RUF022 — agrupación intencional por categoría
    # Excepciones
    "ComparerError",
    "MetadataIntrospectionError",
    "SchemaDiffValidationError",
    # Modelos
    "ColumnDefinition",
    "ColumnDiff",
    "CommentDiff",
    "ConstraintDiff",
    "ForeignKeyDiff",
    "IndexDiff",
    "NotCompared",
    "RoutineDiff",
    "SchemaDiff",
    "TableDiff",
    "TargetName",
    "ViewDiff",
    # Comparador
    "SchemaComparator",
    "SchemaComparatorProtocol",
    # Reporters
    "ExcelDiffReporter",
    "HtmlDiffReporter",
    "MarkdownDiffReporter",
    "SchemaDiffReporter",
    "WordDiffReporter",
    # Protocolos
    "DiffReporterProtocol",
]
