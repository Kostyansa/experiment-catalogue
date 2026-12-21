"""Core data models shared by the catalog, storage, and GUI layers."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

# Field provenance sources. Values are the durable identifiers stored in the index.
SOURCE_SCAN = "scan"
SOURCE_CSV = "csv"
SOURCE_MANIFEST = "manifest"
SOURCE_INFERRED = "inferred"
SOURCE_MANUAL = "manual"

SOURCE_LABELS: dict[str, str] = {
    SOURCE_SCAN: "Automatic (scan)",
    SOURCE_CSV: "Automatic (CSV extractor)",
    SOURCE_MANIFEST: "Manifest (user metadata)",
    SOURCE_INFERRED: "Inferred",
    SOURCE_MANUAL: "Manual edit",
}

# Compact codes keep field provenance small in SQLite rows.
FIELD_CODES: dict[str, str] = {
    "id": "i",
    "title": "t",
    "description": "d",
    "status": "s",
    "tags": "g",
    "notes": "n",
    "owner": "o",
    "custom_fields": "c",
    "aliases": "a",
    "created_at": "r",
    "updated_at": "u",
}
SOURCE_CODES: dict[str, str] = {
    SOURCE_SCAN: "s",
    SOURCE_CSV: "c",
    SOURCE_MANIFEST: "m",
    SOURCE_MANUAL: "u",
    SOURCE_INFERRED: "i",
}
CODE_TO_FIELD: dict[str, str] = {code: name for name, code in FIELD_CODES.items()}
CODE_TO_SOURCE: dict[str, str] = {code: name for name, code in SOURCE_CODES.items()}


def encode_sources(sources: dict[str, str]) -> str:
    """Encode a field->source mapping compactly for SQLite storage."""
    parts: list[str] = []
    for name, code in FIELD_CODES.items():
        source = sources.get(name)
        if source is None:
            continue
        source_code = SOURCE_CODES.get(source)
        if source_code is None:
            continue
        parts.append(f"{code}:{source_code}")
    return ",".join(parts)


def decode_sources(raw: str) -> dict[str, str]:
    """Decode the compact SQLite provenance string back into field->source."""
    sources: dict[str, str] = {}
    for part in raw.split(","):
        if not part:
            continue
        field_code, _, source_code = part.partition(":")
        field_name = CODE_TO_FIELD.get(field_code)
        source_name = CODE_TO_SOURCE.get(source_code)
        if field_name is not None and source_name is not None:
            sources[field_name] = source_name
    return sources


@dataclass(frozen=True, slots=True)
class CsvFacts:
    columns: int
    rows: int
    headers: tuple[str, ...]
    delimiter: str
    encoding: str


@dataclass(frozen=True, slots=True)
class FileRecord:
    experiment_id: str
    rel_path: str
    size: int
    mtime: int
    file_type: str
    role: str
    csv: CsvFacts | None = None

    @property
    def sources(self) -> dict[str, str]:
        """Provenance for each file field; CSV facts come from the CSV extractor."""
        result = {
            "rel_path": SOURCE_SCAN,
            "size": SOURCE_SCAN,
            "mtime": SOURCE_SCAN,
            "file_type": SOURCE_SCAN,
            "role": SOURCE_INFERRED,
        }
        if self.csv is not None:
            result["csv"] = SOURCE_CSV
        return result


@dataclass(frozen=True, slots=True)
class Experiment:
    id: str
    root_path: str
    abs_path: str
    title: str
    description: str
    status: str
    tags: tuple[str, ...]
    notes: str
    owner: str
    custom_fields: dict[str, str]
    aliases: tuple[str, ...]
    created_at: str
    updated_at: str
    fs_created_at: int
    fs_modified_at: int
    file_count: int
    total_size: int
    file_types: dict[str, int]
    sources: dict[str, str]
    has_manifest: bool

    @property
    def folder_name(self) -> str:
        return Path(self.abs_path).name

    @property
    def rel_path(self) -> str:
        try:
            return str(Path(self.abs_path).relative_to(self.root_path))
        except ValueError:
            return self.folder_name


@dataclass(frozen=True, slots=True)
class DataRoot:
    path: str
    project: str
    added_at: str


@dataclass(frozen=True, slots=True)
class SearchResult:
    experiment: Experiment
    match_field: str
    context: str
    matched_files: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class ScanProgress:
    done: int
    total: int
    current: str


@dataclass(slots=True)
class ScanSummary:
    roots: list[str] = field(default_factory=list)
    folders_scanned: int = 0
    added: int = 0
    updated: int = 0
    removed: int = 0
    errors: list[str] = field(default_factory=list)
    cancelled: bool = False


class CatalogError(Exception):
    """Raised for invalid catalog operations."""


class ManifestError(CatalogError):
    """Raised when a sidecar manifest cannot be parsed or serialized."""
