"""Sparse sidecar manifest (`experiment.yaml`) reading and writing."""

from __future__ import annotations

import os
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

from .models import ManifestError

MANIFEST_NAME = "experiment.yaml"
MANIFEST_SCHEMA = 1
KNOWN_KEYS = {
    "schema",
    "id",
    "aliases",
    "title",
    "description",
    "status",
    "tags",
    "notes",
    "owner",
    "custom_fields",
    "created_at",
    "updated_at",
}


@dataclass(slots=True)
class ManifestData:
    """User-authored metadata stored in a sparse sidecar manifest."""

    id: str | None = None
    aliases: list[str] = field(default_factory=list)
    title: str | None = None
    description: str | None = None
    status: str | None = None
    tags: list[str] = field(default_factory=list)
    notes: str | None = None
    owner: str | None = None
    custom_fields: dict[str, str] = field(default_factory=dict)
    created_at: str | None = None
    updated_at: str | None = None
    extra: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        data: dict[str, Any] = dict(self.extra)
        data["schema"] = MANIFEST_SCHEMA
        if self.id:
            data["id"] = self.id
        if self.created_at:
            data["created_at"] = self.created_at
        if self.updated_at:
            data["updated_at"] = self.updated_at
        if self.aliases:
            data["aliases"] = list(self.aliases)
        if self.title:
            data["title"] = self.title
        if self.description:
            data["description"] = self.description
        if self.status:
            data["status"] = self.status
        if self.tags:
            data["tags"] = list(self.tags)
        if self.notes:
            data["notes"] = self.notes
        if self.owner:
            data["owner"] = self.owner
        if self.custom_fields:
            data["custom_fields"] = dict(self.custom_fields)
        return data


def manifest_path(folder: Path) -> Path:
    return folder / MANIFEST_NAME


def _optional_str(data: dict[str, Any], key: str) -> str | None:
    value = data.get(key)
    if value is None:
        return None
    if isinstance(value, (str, int, float, bool)):
        text = str(value).strip()
        return text or None
    raise ManifestError(f"Manifest field {key!r} must be a string")


def _string_list(data: dict[str, Any], key: str) -> list[str]:
    value = data.get(key)
    if value is None:
        return []
    if isinstance(value, str):
        items: list[Any] = [value]
    elif isinstance(value, list):
        items = value
    else:
        raise ManifestError(f"Manifest field {key!r} must be a list of strings")
    result: list[str] = []
    seen: set[str] = set()
    for item in items:
        if not isinstance(item, (str, int, float)):
            raise ManifestError(f"Manifest field {key!r} must contain strings")
        text = str(item).strip()
        if text and text.casefold() not in seen:
            seen.add(text.casefold())
            result.append(text)
    return result


def _custom_fields(data: dict[str, Any]) -> dict[str, str]:
    value = data.get("custom_fields")
    if value is None:
        return {}
    if not isinstance(value, dict):
        raise ManifestError("Manifest field 'custom_fields' must be a mapping")
    result: dict[str, str] = {}
    for key, item in value.items():
        if not isinstance(key, str) or not key.strip():
            raise ManifestError("Custom field names must be non-empty strings")
        if item is None:
            continue
        if isinstance(item, (dict, list)):
            raise ManifestError(f"Custom field {key!r} must be a scalar value")
        result[key.strip()] = str(item).strip()
    return result


def read_manifest(folder: Path) -> ManifestData | None:
    """Load a sidecar manifest, or return None when the folder has none."""
    path = manifest_path(folder)
    if not path.is_file():
        return None
    try:
        raw_text = path.read_text(encoding="utf-8-sig")
        loaded = yaml.safe_load(raw_text)
    except (OSError, UnicodeError, yaml.YAMLError) as exc:
        raise ManifestError(f"Cannot read {path}: {exc}") from exc
    if loaded is None:
        loaded = {}
    if not isinstance(loaded, dict):
        raise ManifestError(f"{path} must contain a YAML mapping")
    data: dict[str, Any] = {str(key): value for key, value in loaded.items()}
    extra = {key: value for key, value in data.items() if key not in KNOWN_KEYS}
    manifest_id = _optional_str(data, "id")
    return ManifestData(
        id=manifest_id,
        aliases=_string_list(data, "aliases"),
        title=_optional_str(data, "title"),
        description=_optional_str(data, "description"),
        status=_optional_str(data, "status"),
        tags=_string_list(data, "tags"),
        notes=_optional_str(data, "notes"),
        owner=_optional_str(data, "owner"),
        custom_fields=_custom_fields(data),
        created_at=_optional_str(data, "created_at"),
        updated_at=_optional_str(data, "updated_at"),
        extra=extra,
    )


def write_manifest(folder: Path, data: ManifestData) -> Path:
    """Atomically write a sparse sidecar manifest inside the folder."""
    path = manifest_path(folder)
    text = yaml.safe_dump(
        data.to_dict(),
        sort_keys=False,
        allow_unicode=True,
        default_flow_style=False,
    )
    try:
        fd, temp_name = tempfile.mkstemp(prefix=".experiment-", suffix=".yaml", dir=folder)
        temp_path = Path(temp_name)
        try:
            with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
                handle.write(text)
            temp_path.replace(path)
        except BaseException:
            temp_path.unlink(missing_ok=True)
            raise
    except OSError as exc:
        raise ManifestError(f"Cannot write {path}: {exc}") from exc
    return path
