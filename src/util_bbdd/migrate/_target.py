"""Fuente de metadatos de un destino de migración."""

from __future__ import annotations

from typing import Any


def target_source(target: Any) -> Any:
    """``MetadataSource`` de un ``SyncDatabaseManager``, de un ``Engine`` de SQLAlchemy o la propia fuente recibida."""
    from .extractors._snapshot import metadata_source

    if hasattr(target, "raw_connection") and not hasattr(target, "metadata_source"):
        from ..metadata.source import CatalogSource

        return CatalogSource.from_engine(target)
    return metadata_source(target)


__all__: list[str] = ["target_source"]
