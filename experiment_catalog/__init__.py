"""Experiment Catalog: local, manifest-backed catalog for experiment folders."""

from .catalog import Catalog, default_catalog_home
from .models import (
    SOURCE_CSV,
    SOURCE_INFERRED,
    SOURCE_MANIFEST,
    SOURCE_MANUAL,
    SOURCE_SCAN,
    CatalogError,
    CsvFacts,
    DataRoot,
    Experiment,
    FileRecord,
    ManifestError,
    ScanProgress,
    ScanSummary,
    SearchResult,
)

__all__ = [
    "SOURCE_CSV",
    "SOURCE_INFERRED",
    "SOURCE_MANIFEST",
    "SOURCE_MANUAL",
    "SOURCE_SCAN",
    "Catalog",
    "CatalogError",
    "CsvFacts",
    "DataRoot",
    "Experiment",
    "FileRecord",
    "ManifestError",
    "ScanProgress",
    "ScanSummary",
    "SearchResult",
    "default_catalog_home",
]
