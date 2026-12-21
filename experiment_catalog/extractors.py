"""Automatic metadata extraction: CSV facts, file roles, and README text."""

from __future__ import annotations

import csv
import io
import re
from pathlib import Path

from .models import CsvFacts

ROLE_DATA = "data"
ROLE_README = "readme"
ROLE_METADATA = "metadata"
ROLE_SCRIPT = "script"
ROLE_IMAGE = "image"
ROLE_DOCUMENT = "document"
ROLE_CONFIG = "config"
ROLE_OTHER = "other"

_DATA_EXTENSIONS = {
    "csv",
    "tsv",
    "parquet",
    "xlsx",
    "xls",
    "dat",
    "h5",
    "hdf5",
    "npy",
    "npz",
    "feather",
    "arrow",
}
_SCRIPT_EXTENSIONS = {"py", "ipynb", "r", "sh", "ps1", "js", "ts", "jl", "m"}
_IMAGE_EXTENSIONS = {"png", "jpg", "jpeg", "tif", "tiff", "bmp", "gif", "svg", "webp"}
_DOCUMENT_EXTENSIONS = {"pdf", "doc", "docx", "odt", "rtf", "tex", "pptx", "ppt"}
_CONFIG_EXTENSIONS = {"yaml", "yml", "json", "toml", "ini", "cfg", "xml"}
_TEXT_EXTENSIONS = {"md", "txt", "rst"}


def file_type_of(path: Path) -> str:
    suffix = path.suffix.lower().lstrip(".")
    return suffix or "file"


def infer_role(name: str) -> str:
    """Guess a coarse role for a data file from its name and extension."""
    lower = name.casefold()
    path = Path(lower)
    ext = path.suffix.lstrip(".")
    stem = path.stem
    if stem.startswith("readme") or stem.startswith("notes"):
        return ROLE_README
    if ext in _TEXT_EXTENSIONS:
        return ROLE_README
    if lower in {"experiment.yaml", "experiment.yml"} or "manifest" in stem:
        return ROLE_METADATA
    if ext in _DATA_EXTENSIONS:
        return ROLE_DATA
    if ext in _SCRIPT_EXTENSIONS:
        return ROLE_SCRIPT
    if ext in _IMAGE_EXTENSIONS:
        return ROLE_IMAGE
    if ext in _DOCUMENT_EXTENSIONS:
        return ROLE_DOCUMENT
    if ext in _CONFIG_EXTENSIONS:
        return ROLE_CONFIG
    return ROLE_OTHER


def _detect_encoding(sample: bytes) -> str:
    if sample.startswith(b"\xef\xbb\xbf"):
        return "utf-8-sig"
    if sample.startswith((b"\xff\xfe", b"\xfe\xff")):
        return "utf-16"
    try:
        sample.decode("utf-8")
    except UnicodeDecodeError:
        try:
            sample.decode("cp1252")
        except UnicodeDecodeError:
            return "latin-1"
        return "cp1252"
    return "utf-8"


def _detect_delimiter(header_line: str, sample_text: str) -> str:
    candidates = [",", ";", "\t", "|"]
    try:
        dialect = csv.Sniffer().sniff(sample_text, delimiters="".join(candidates))
        if dialect.delimiter in candidates:
            return dialect.delimiter
    except csv.Error:
        pass
    counts = {delimiter: header_line.count(delimiter) for delimiter in candidates}
    best = max(counts, key=lambda key: counts[key])
    return best if counts[best] > 0 else ","


def extract_csv_facts(path: Path) -> CsvFacts:
    """Read headers and table shape without loading the whole file into memory."""
    with path.open("rb") as binary:
        sample = binary.read(65536)
    encoding = _detect_encoding(sample)
    sample_text = sample.decode(encoding, errors="replace")
    first_line = ""
    for line in sample_text.splitlines():
        if line.strip():
            first_line = line
            break
    delimiter = _detect_delimiter(first_line, sample_text[:8192])

    with path.open("r", encoding=encoding, errors="replace", newline="") as handle:
        reader = csv.reader(handle, delimiter=delimiter)
        headers: tuple[str, ...] = ()
        row_count = 0
        for row in reader:
            if not row or all(not cell.strip() for cell in row):
                continue
            if not headers:
                headers = tuple(cell.strip() for cell in row)
            else:
                row_count += 1
    return CsvFacts(
        columns=len(headers),
        rows=row_count,
        headers=headers,
        delimiter=delimiter,
        encoding=encoding,
    )


def extract_readme_text(folder: Path, max_chars: int = 500) -> str:
    """Return a short plain-text excerpt from a README/notes file if present."""
    candidates: list[Path] = []
    try:
        entries = list(folder.iterdir())
    except OSError:
        return ""
    for entry in entries:
        if not entry.is_file():
            continue
        lower = entry.name.casefold()
        stem = entry.stem.casefold()
        if stem.startswith("readme") or stem.startswith("notes") or lower == "readme":
            candidates.append(entry)
    if not candidates:
        return ""
    candidates.sort(key=lambda p: (0 if p.stem.casefold().startswith("readme") else 1, p.name))
    for candidate in candidates:
        try:
            raw = candidate.read_text(encoding="utf-8-sig", errors="replace")
        except OSError:
            continue
        lines: list[str] = []
        for raw_line in raw.splitlines():
            line = raw_line.strip()
            if not line:
                if lines:
                    lines.append("")
                continue
            if line.startswith("#"):
                line = line.lstrip("#").strip()
            if line:
                lines.append(line)
            if sum(len(part) + 1 for part in lines) >= max_chars:
                break
        text = " ".join(part for part in lines if part).strip()
        text = re.sub(r"\s+", " ", text)
        if text:
            return text[:max_chars]
    return ""


def looks_like_csv_text(text: str) -> bool:
    """Small helper retained for parsing tests and future extractors."""
    reader = csv.reader(io.StringIO(text))
    return any(reader)
