"""Stable experiment ID generation."""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Set
from datetime import date
from pathlib import Path


def slugify(value: str, max_length: int = 24) -> str:
    """Create a lowercase, filesystem- and ID-friendly token from arbitrary text."""
    normalized = unicodedata.normalize("NFKD", value)
    ascii_text = normalized.encode("ascii", "ignore").decode("ascii").casefold()
    tokens = re.findall(r"[a-z0-9]+", ascii_text)
    slug = "-".join(tokens)
    if not slug:
        slug = "experiment"
    if len(slug) > max_length:
        slug = slug[:max_length].rstrip("-")
    return slug or "experiment"


def project_code(root_path: Path) -> str:
    """Derive a short project token from a data root folder name."""
    normalized = unicodedata.normalize("NFKD", root_path.name)
    ascii_text = normalized.encode("ascii", "ignore").decode("ascii")
    code = re.sub(r"[^A-Za-z0-9]", "", ascii_text).upper()
    return code[:4] or "PROJ"


def normalize_project_code(value: str) -> str:
    code = re.sub(r"[^A-Za-z0-9]", "", value).upper()
    if not code:
        raise ValueError("Project code must contain at least one letter or digit")
    return code[:8]


def generate_experiment_id(
    project: str,
    experiment_date: date,
    folder_name: str,
    existing_ids: Set[str],
) -> str:
    """Build a PROJECT-YYYYMMDD-short-name ID, resolving collisions with -2, -3, ..."""
    taken = {value.casefold() for value in existing_ids}
    short_name = slugify(folder_name, max_length=24)
    base = f"{project}-{experiment_date.strftime('%Y%m%d')}-{short_name}"
    candidate = base
    suffix = 2
    while candidate.casefold() in taken:
        candidate = f"{base}-{suffix}"
        suffix += 1
    return candidate
