"""Core catalog logic: roots, scanning, manifests, SQLite index, and search."""

from __future__ import annotations

import getpass
import json
import os
import sqlite3
import tempfile
import threading
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from .extractors import extract_csv_facts, extract_readme_text, file_type_of, infer_role
from .ids import generate_experiment_id, normalize_project_code, project_code
from .manifest import MANIFEST_NAME, MANIFEST_SCHEMA, ManifestData, read_manifest, write_manifest
from .models import (
    SOURCE_INFERRED,
    SOURCE_MANIFEST,
    SOURCE_MANUAL,
    SOURCE_SCAN,
    CatalogError,
    CsvFacts,
    DataRoot,
    Experiment,
    FileRecord,
    ScanProgress,
    ScanSummary,
    SearchResult,
    decode_sources,
    encode_sources,
)

SKIP_DIR_NAMES = frozenset(
    {
        ".git",
        ".hg",
        ".svn",
        "__pycache__",
        ".venv",
        "venv",
        ".idea",
        ".mypy_cache",
        ".ruff_cache",
        ".pytest_cache",
        "node_modules",
    }
)

EDITABLE_FIELDS = frozenset(
    {"title", "description", "status", "tags", "notes", "owner", "custom_fields", "aliases"}
)


def default_catalog_home() -> Path:
    env_home = os.environ.get("EXPERIMENT_CATALOG_HOME")
    if env_home:
        return Path(env_home).expanduser()
    local_app_data = os.environ.get("LOCALAPPDATA")
    if local_app_data:
        return Path(local_app_data) / "ExperimentCatalog"
    return Path.home() / ".experiment_catalog"


def _utc_now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def _json_list(items: tuple[str, ...] | list[str]) -> str:
    return json.dumps(list(items), ensure_ascii=False, separators=(",", ":"))


def _json_map(items: Mapping[str, Any]) -> str:
    return json.dumps(dict(items), sort_keys=True, ensure_ascii=False, separators=(",", ":"))


def _detect_owner() -> str:
    try:
        return getpass.getuser()
    except (OSError, KeyError):
        return ""


def discover_folders(root: Path) -> list[Path]:
    """Return every non-skipped folder under root, including root itself."""
    folders: list[Path] = []

    def report_error(error: OSError) -> None:
        raise CatalogError(f"Cannot scan {root}: {error}") from error

    for dirpath, dirnames, _ in os.walk(root, followlinks=False, onerror=report_error):
        current = Path(dirpath)
        kept: list[str] = []
        for name in sorted(dirnames):
            if name in SKIP_DIR_NAMES:
                continue
            candidate = current / name
            if candidate.is_symlink():
                continue
            kept.append(name)
        dirnames[:] = kept
        folders.append(current)
    return folders


def _escape_like(term: str) -> str:
    return term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def _snippet(value: str, query: str, radius: int = 60) -> str:
    if not value:
        return ""
    lower = value.lower()
    position = lower.find(query.lower())
    if position < 0:
        text = value.strip()
        return text if len(text) <= radius * 2 else text[: radius * 2].rstrip() + "…"
    start = max(0, position - radius)
    end = min(len(value), position + len(query) + radius)
    prefix = "…" if start > 0 else ""
    suffix = "…" if end < len(value) else ""
    return prefix + value[start:end].replace("\n", " ").strip() + suffix


def _normalize_terms(value: object, field: str) -> tuple[str, ...]:
    if value is None:
        return ()
    if isinstance(value, str):
        raw_items: list[object] = list(value.replace("\n", ",").split(","))
    elif isinstance(value, (list, tuple, set, frozenset)):
        raw_items = list(value)
    else:
        raise CatalogError(f"{field} must be a list of strings")
    result: list[str] = []
    seen: set[str] = set()
    for item in raw_items:
        text = str(item).strip()
        if text and text.casefold() not in seen:
            seen.add(text.casefold())
            result.append(text)
    return tuple(result)


def _normalize_custom_fields(value: object) -> dict[str, str]:
    if value is None:
        return {}
    if not isinstance(value, Mapping):
        raise CatalogError("custom_fields must be a mapping")
    result: dict[str, str] = {}
    for raw_key, raw_value in value.items():
        key = str(raw_key).strip()
        if not key:
            continue
        result[key] = "" if raw_value is None else str(raw_value).strip()
    return result


def _parse_string_list_json(raw: str) -> tuple[str, ...]:
    loaded = json.loads(raw)
    return tuple(str(item) for item in loaded)


def _parse_custom_json(raw: str) -> dict[str, str]:
    loaded = json.loads(raw)
    return {str(key): str(value) for key, value in loaded.items()}


class Catalog:
    """Local experiment catalog backed by sidecar manifests and a rebuildable SQLite index."""

    def __init__(self, home: Path | str | None = None) -> None:
        self.home = Path(home).expanduser() if home is not None else default_catalog_home()
        self.home.mkdir(parents=True, exist_ok=True)
        self.db_path = self.home / "catalog.sqlite3"
        self.config_path = self.home / "config.json"
        self._init_db()

    # ------------------------------------------------------------------ storage setup

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        connection = sqlite3.connect(self.db_path, timeout=30.0)
        connection.row_factory = sqlite3.Row
        try:
            connection.execute("PRAGMA busy_timeout = 30000")
            connection.execute("PRAGMA foreign_keys = ON")
            yield connection
        finally:
            connection.close()

    def _init_db(self) -> None:
        with self._connect() as conn:
            conn.execute("PRAGMA journal_mode = WAL")
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS experiments (
                    id TEXT PRIMARY KEY,
                    root_path TEXT NOT NULL,
                    abs_path TEXT NOT NULL UNIQUE,
                    title TEXT NOT NULL,
                    description TEXT NOT NULL,
                    status TEXT NOT NULL,
                    tags TEXT NOT NULL,
                    notes TEXT NOT NULL,
                    owner TEXT NOT NULL,
                    custom_fields TEXT NOT NULL,
                    aliases TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    fs_created_at INTEGER NOT NULL,
                    fs_modified_at INTEGER NOT NULL,
                    file_count INTEGER NOT NULL,
                    total_size INTEGER NOT NULL,
                    file_types TEXT NOT NULL,
                    field_sources TEXT NOT NULL,
                    has_manifest INTEGER NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_experiments_abs_path ON experiments(abs_path);
                CREATE INDEX IF NOT EXISTS idx_experiments_root ON experiments(root_path);
                CREATE TABLE IF NOT EXISTS files (
                    experiment_id TEXT NOT NULL,
                    rel_path TEXT NOT NULL,
                    size INTEGER NOT NULL,
                    mtime INTEGER NOT NULL,
                    file_type TEXT NOT NULL,
                    role TEXT NOT NULL,
                    csv_columns INTEGER,
                    csv_rows INTEGER,
                    csv_headers TEXT,
                    csv_delimiter TEXT,
                    csv_encoding TEXT,
                    PRIMARY KEY (experiment_id, rel_path)
                );
                CREATE INDEX IF NOT EXISTS idx_files_rel_path ON files(rel_path);
                CREATE TABLE IF NOT EXISTS aliases (
                    alias TEXT PRIMARY KEY COLLATE NOCASE,
                    experiment_id TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_aliases_experiment ON aliases(experiment_id);
                CREATE TABLE IF NOT EXISTS meta (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL
                );
                """
            )
            conn.execute(
                "INSERT OR IGNORE INTO meta(key, value) VALUES ('schema_version', ?)",
                (str(MANIFEST_SCHEMA),),
            )
            conn.commit()

    # ------------------------------------------------------------------ configuration

    def _read_config(self) -> tuple[list[DataRoot], list[str]]:
        if not self.config_path.is_file():
            return [], []
        try:
            raw = json.loads(self.config_path.read_text(encoding="utf-8"))
        except (OSError, UnicodeError, json.JSONDecodeError) as exc:
            raise CatalogError(f"Cannot read catalog config {self.config_path}: {exc}") from exc
        if not isinstance(raw, dict):
            raise CatalogError("Catalog config must be a JSON object")
        roots: list[DataRoot] = []
        raw_roots = raw.get("roots", [])
        if isinstance(raw_roots, list):
            for item in raw_roots:
                if not isinstance(item, dict):
                    continue
                path = str(item.get("path", ""))
                project = str(item.get("project", "")) or project_code(Path(path))
                added_at = str(item.get("added_at", ""))
                if path:
                    roots.append(DataRoot(path=path, project=project, added_at=added_at))
        ignored_raw = raw.get("ignored", [])
        ignored = [str(item) for item in ignored_raw] if isinstance(ignored_raw, list) else []
        return roots, ignored

    def _write_config(self, roots: list[DataRoot], ignored: list[str]) -> None:
        payload = {
            "roots": [
                {"path": root.path, "project": root.project, "added_at": root.added_at}
                for root in roots
            ],
            "ignored": ignored,
        }
        text = json.dumps(payload, indent=2, ensure_ascii=False) + "\n"
        fd, temp_name = tempfile.mkstemp(prefix=".config-", suffix=".json", dir=self.home)
        temp_path = Path(temp_name)
        try:
            with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
                handle.write(text)
            temp_path.replace(self.config_path)
        except BaseException:
            temp_path.unlink(missing_ok=True)
            raise

    def list_roots(self) -> list[DataRoot]:
        roots, _ = self._read_config()
        return roots

    def add_root(self, path: Path | str, project: str | None = None) -> DataRoot:
        resolved = Path(path).expanduser().resolve()
        if not resolved.is_dir():
            raise CatalogError(f"Data root is not a directory: {resolved}")
        roots, ignored = self._read_config()
        key = os.path.normcase(str(resolved))
        for existing in roots:
            if os.path.normcase(str(Path(existing.path).resolve())) == key:
                # Re-adding a root re-enables folders removed from the catalog earlier.
                cleared = [item for item in ignored if not self._is_under(item, resolved)]
                if len(cleared) != len(ignored):
                    self._write_config(roots, cleared)
                return existing
        code = normalize_project_code(project) if project else project_code(resolved)
        root = DataRoot(path=str(resolved), project=code, added_at=_utc_now())
        roots.append(root)
        cleared = [item for item in ignored if not self._is_under(item, resolved)]
        self._write_config(roots, cleared)
        return root

    def remove_root(self, path: Path | str) -> bool:
        resolved = Path(path).expanduser().resolve()
        key = os.path.normcase(str(resolved))
        roots, ignored = self._read_config()
        remaining = [
            root for root in roots if os.path.normcase(str(Path(root.path).resolve())) != key
        ]
        if len(remaining) == len(roots):
            return False
        cleared = [item for item in ignored if not self._is_under(item, resolved)]
        self._write_config(remaining, cleared)
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT id FROM experiments WHERE root_path = ?", (str(resolved),)
            ).fetchall()
            for row in rows:
                self._delete_experiment_rows(conn, str(row["id"]))
            conn.commit()
        return True

    @staticmethod
    def _is_under(path: str, root: Path) -> bool:
        try:
            Path(path).resolve().relative_to(root)
        except ValueError:
            return False
        return True

    def _find_root(self, resolved: Path) -> DataRoot:
        roots, _ = self._read_config()
        key = os.path.normcase(str(resolved))
        for root in roots:
            if os.path.normcase(str(Path(root.path).resolve())) == key:
                return root
        raise CatalogError(f"Data root is not registered: {resolved}")

    # ------------------------------------------------------------------ scanning

    def scan_root(
        self,
        root_path: Path | str,
        progress: Callable[[ScanProgress], None] | None = None,
        cancel_event: threading.Event | None = None,
    ) -> ScanSummary:
        resolved = Path(root_path).expanduser().resolve()
        root = self._find_root(resolved)
        folders = discover_folders(Path(root.path))
        summary = ScanSummary(roots=[root.path])
        _, ignored_list = self._read_config()
        ignored = set(ignored_list)
        total = len(folders)
        seen: set[str] = set()
        # ---
        with self._connect() as conn:
            for index, folder in enumerate(folders):
                abs_str = str(folder)
                if cancel_event is not None and cancel_event.is_set():
                    summary.cancelled = True
                    break
                if progress is not None:
                    progress(ScanProgress(done=index, total=total, current=abs_str))
                if abs_str in ignored:
                    continue
                seen.add(abs_str)
                conn.execute("SAVEPOINT folder_scan")
                try:
                    outcome, folder_errors = self._scan_folder(conn, root, folder)
                    conn.execute("RELEASE SAVEPOINT folder_scan")
                    summary.folders_scanned += 1
                    if outcome == "added":
                        summary.added += 1
                    else:
                        summary.updated += 1
                    summary.errors.extend(folder_errors)
                except Exception as exc:  # keep scanning other folders on bad input
                    conn.execute("ROLLBACK TO SAVEPOINT folder_scan")
                    conn.execute("RELEASE SAVEPOINT folder_scan")
                    summary.errors.append(f"{abs_str}: {exc}")
                if index % 50 == 49:
                    conn.commit()
            conn.commit()
            if not summary.cancelled:
                rows = conn.execute(
                    "SELECT id, abs_path FROM experiments WHERE root_path = ?",
                    (root.path,),
                ).fetchall()
                for row in rows:
                    if str(row["abs_path"]) not in seen:
                        self._delete_experiment_rows(conn, str(row["id"]))
                        summary.removed += 1
                conn.commit()
            if progress is not None:
                progress(ScanProgress(done=len(folders), total=total, current=""))
        return summary

    def scan_all(
        self,
        progress: Callable[[ScanProgress], None] | None = None,
        cancel_event: threading.Event | None = None,
    ) -> ScanSummary:
        roots = self.list_roots()
        combined = ScanSummary(roots=[root.path for root in roots])
        # ---
        for root in roots:
            if cancel_event is not None and cancel_event.is_set():
                combined.cancelled = True
                break
            try:
                result = self.scan_root(root.path, progress=progress, cancel_event=cancel_event)
            except CatalogError as exc:
                combined.errors.append(str(exc))
                continue
            combined.folders_scanned += result.folders_scanned
            combined.added += result.added
            combined.updated += result.updated
            combined.removed += result.removed
            combined.errors.extend(result.errors)
            combined.cancelled = combined.cancelled or result.cancelled

        return combined

    def rebuild_index(
        self,
        progress: Callable[[ScanProgress], None] | None = None,
        cancel_event: threading.Event | None = None,
    ) -> ScanSummary:
        with self._connect() as conn:
            conn.executescript(
                """
                DELETE FROM aliases;
                DELETE FROM files;
                DELETE FROM experiments;
                """
            )
            conn.commit()
        return self.scan_all(progress=progress, cancel_event=cancel_event)

    def _all_taken_ids(self, conn: sqlite3.Connection) -> set[str]:
        taken: set[str] = set()
        for row in conn.execute("SELECT id FROM experiments"):
            taken.add(str(row["id"]))
        for row in conn.execute("SELECT alias FROM aliases"):
            taken.add(str(row["alias"]))
        return taken

    def _scan_folder(
        self,
        conn: sqlite3.Connection,
        root: DataRoot,
        folder: Path,
        manual_fields: set[str] | None = None,
    ) -> tuple[str, list[str]]:
        abs_str = str(folder)
        existing_path = conn.execute(
            "SELECT * FROM experiments WHERE abs_path = ?", (abs_str,)
        ).fetchone()
        manifest = read_manifest(folder)
        row_by_id: sqlite3.Row | None = None
        existing_row: sqlite3.Row | None = existing_path

        target_id: str
        if manifest is not None and manifest.id:
            row_by_id = conn.execute(
                "SELECT * FROM experiments WHERE id = ?", (manifest.id,)
            ).fetchone()
            if row_by_id is not None and str(row_by_id["abs_path"]) != abs_str:
                old_path = Path(str(row_by_id["abs_path"]))
                if old_path.exists():
                    raise CatalogError(
                        f"Duplicate experiment ID {manifest.id!r}: also present at {old_path}"
                    )
            target_id = manifest.id
            existing_row = row_by_id
        elif existing_path is not None:
            target_id = str(existing_path["id"])
            existing_row = existing_path
        else:
            target_id = generate_experiment_id(
                root.project,
                datetime.fromtimestamp(folder.stat().st_mtime).date(),
                folder.name,
                self._all_taken_ids(conn),
            )
            existing_row = None

        if existing_path is not None and str(existing_path["id"]) != target_id:
            self._delete_experiment_rows(conn, str(existing_path["id"]))
            existing_row = row_by_id

        now = _utc_now()
        manifest_written = False
        if manifest is None:
            created_at = str(existing_row["created_at"]) if existing_row is not None else now
            updated_at = str(existing_row["updated_at"]) if existing_row is not None else created_at
            manifest = ManifestData(
                id=target_id,
                created_at=created_at,
                updated_at=updated_at,
            )
        else:
            if manifest.id != target_id:
                manifest.id = target_id
                manifest_written = True
            if not manifest.created_at:
                manifest.created_at = (
                    str(existing_row["created_at"]) if existing_row is not None else now
                )
                manifest_written = True
            if not manifest.updated_at:
                manifest.updated_at = manifest.created_at
                manifest_written = True

        if manifest_written or not (folder / MANIFEST_NAME).is_file():
            write_manifest(folder, manifest)

        existing_sources: dict[str, str] = {}
        if existing_row is not None:
            existing_sources = decode_sources(str(existing_row["field_sources"]))

        def keep_manual(field: str, manifest_present: bool) -> bool:
            if not manifest_present:
                return False
            if manual_fields is not None and field in manual_fields:
                return True
            if existing_sources.get(field) != SOURCE_MANUAL or existing_row is None:
                return False
            return self._manifest_matches_row(field, existing_row, manifest)

        title_present = bool(manifest.title)
        title = manifest.title if title_present else folder.name
        title_source = (
            SOURCE_MANUAL
            if keep_manual("title", title_present)
            else SOURCE_MANIFEST
            if title_present
            else SOURCE_INFERRED
        )

        description_present = bool(manifest.description)
        readme_text = "" if description_present else extract_readme_text(folder)
        description = manifest.description if description_present else readme_text
        description_source = (
            SOURCE_MANUAL
            if keep_manual("description", description_present)
            else SOURCE_MANIFEST
            if description_present
            else SOURCE_INFERRED
        )

        status_present = bool(manifest.status)
        status = manifest.status if status_present else "draft"
        status_source = (
            SOURCE_MANUAL
            if keep_manual("status", status_present)
            else SOURCE_MANIFEST
            if status_present
            else SOURCE_INFERRED
        )

        tags_present = bool(manifest.tags)
        tags = tuple(manifest.tags)
        tags_source = (
            SOURCE_MANUAL
            if keep_manual("tags", tags_present)
            else SOURCE_MANIFEST
            if tags_present
            else SOURCE_SCAN
        )

        notes_present = bool(manifest.notes)
        notes = manifest.notes or ""
        notes_source = (
            SOURCE_MANUAL
            if keep_manual("notes", notes_present)
            else SOURCE_MANIFEST
            if notes_present
            else SOURCE_SCAN
        )

        owner_present = bool(manifest.owner)
        owner = manifest.owner if owner_present else _detect_owner()
        owner_source = (
            SOURCE_MANUAL
            if keep_manual("owner", owner_present)
            else SOURCE_MANIFEST
            if owner_present
            else SOURCE_SCAN
        )

        custom_present = bool(manifest.custom_fields)
        custom_fields = dict(manifest.custom_fields)
        custom_source = (
            SOURCE_MANUAL
            if keep_manual("custom_fields", custom_present)
            else SOURCE_MANIFEST
            if custom_present
            else SOURCE_SCAN
        )

        aliases_present = bool(manifest.aliases)
        aliases = tuple(manifest.aliases)
        aliases_source = (
            SOURCE_MANUAL
            if keep_manual("aliases", aliases_present)
            else SOURCE_MANIFEST
            if aliases_present
            else SOURCE_SCAN
        )

        created_at = manifest.created_at or now
        updated_at = manifest.updated_at or created_at
        created_source = SOURCE_MANUAL if keep_manual("created_at", True) else SOURCE_MANIFEST
        updated_source = SOURCE_MANUAL if keep_manual("updated_at", True) else SOURCE_MANIFEST

        sources = {
            "id": SOURCE_MANIFEST,
            "title": title_source,
            "description": description_source,
            "status": status_source,
            "tags": tags_source,
            "notes": notes_source,
            "owner": owner_source,
            "custom_fields": custom_source,
            "aliases": aliases_source,
            "created_at": created_source,
            "updated_at": updated_source,
        }

        old_files: dict[str, sqlite3.Row] = {
            str(row["rel_path"]): row
            for row in conn.execute("SELECT * FROM files WHERE experiment_id = ?", (target_id,))
        }
        file_errors: list[str] = []
        current_names: set[str] = set()
        file_count = 0
        total_size = 0
        file_types: dict[str, int] = {}
        try:
            entries = sorted(folder.iterdir(), key=lambda item: item.name.casefold())
        except OSError as exc:
            raise CatalogError(f"Cannot list folder {folder}: {exc}") from exc
        for entry in entries:
            if entry.name == MANIFEST_NAME:
                continue
            try:
                if not entry.is_file() or entry.is_symlink():
                    continue
                stat = entry.stat()
            except OSError:
                continue
            current_names.add(entry.name)
            size = int(stat.st_size)
            mtime = int(stat.st_mtime)
            ftype = file_type_of(entry)
            role = infer_role(entry.name)
            csv_facts: CsvFacts | None = None
            if ftype == "csv":
                old = old_files.get(entry.name)
                reused = False
                if (
                    old is not None
                    and int(old["size"]) == size
                    and int(old["mtime"]) == mtime
                    and old["csv_encoding"] is not None
                ):
                    try:
                        csv_facts = CsvFacts(
                            columns=int(old["csv_columns"] or 0),
                            rows=int(old["csv_rows"] or 0),
                            headers=tuple(json.loads(str(old["csv_headers"] or "[]"))),
                            delimiter=str(old["csv_delimiter"] or ","),
                            encoding=str(old["csv_encoding"]),
                        )
                        reused = True
                    except (TypeError, ValueError, json.JSONDecodeError):
                        reused = False
                if not reused:
                    try:
                        csv_facts = extract_csv_facts(entry)
                    except Exception as exc:  # a bad CSV should not abort folder import
                        file_errors.append(f"{entry}: CSV extraction failed: {exc}")
            conn.execute(
                """
                INSERT INTO files (
                    experiment_id, rel_path, size, mtime, file_type, role,
                    csv_columns, csv_rows, csv_headers, csv_delimiter, csv_encoding
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(experiment_id, rel_path) DO UPDATE SET
                    size = excluded.size,
                    mtime = excluded.mtime,
                    file_type = excluded.file_type,
                    role = excluded.role,
                    csv_columns = excluded.csv_columns,
                    csv_rows = excluded.csv_rows,
                    csv_headers = excluded.csv_headers,
                    csv_delimiter = excluded.csv_delimiter,
                    csv_encoding = excluded.csv_encoding
                """,
                (
                    target_id,
                    entry.name,
                    size,
                    mtime,
                    ftype,
                    role,
                    csv_facts.columns if csv_facts else None,
                    csv_facts.rows if csv_facts else None,
                    _json_list(csv_facts.headers) if csv_facts else None,
                    csv_facts.delimiter if csv_facts else None,
                    csv_facts.encoding if csv_facts else None,
                ),
            )
            file_count += 1
            total_size += size
            file_types[ftype] = file_types.get(ftype, 0) + 1

        for old_name in set(old_files) - current_names:
            conn.execute(
                "DELETE FROM files WHERE experiment_id = ? AND rel_path = ?",
                (target_id, old_name),
            )

        fs_created_at = int(folder.stat().st_ctime)
        fs_modified_at = int(folder.stat().st_mtime)
        values = (
            target_id,
            root.path,
            abs_str,
            title,
            description,
            status,
            _json_list(tags),
            notes,
            owner,
            _json_map(custom_fields),
            _json_list(aliases),
            created_at,
            updated_at,
            fs_created_at,
            fs_modified_at,
            file_count,
            total_size,
            _json_map(file_types),
            encode_sources(sources),
            1,
        )
        if existing_row is None:
            conn.execute(
                """
                INSERT INTO experiments (
                    id, root_path, abs_path, title, description, status, tags,
                    notes, owner, custom_fields, aliases, created_at, updated_at,
                    fs_created_at, fs_modified_at, file_count, total_size,
                    file_types, field_sources, has_manifest
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                values,
            )
            outcome = "added"
        else:
            conn.execute(
                """
                UPDATE experiments SET
                    id = ?, root_path = ?, abs_path = ?, title = ?,
                    description = ?, status = ?, tags = ?, notes = ?,
                    owner = ?, custom_fields = ?, aliases = ?,
                    created_at = ?, updated_at = ?, fs_created_at = ?,
                    fs_modified_at = ?, file_count = ?, total_size = ?,
                    file_types = ?, field_sources = ?, has_manifest = ?
                WHERE id = ?
                """,
                (*values, str(existing_row["id"])),
            )
            outcome = "updated"

        self._write_aliases(conn, target_id, aliases)
        return outcome, file_errors

    @staticmethod
    def _manifest_matches_row(field: str, row: sqlite3.Row, manifest: ManifestData) -> bool:
        if field == "title":
            return str(row["title"]) == (manifest.title or "")
        if field == "description":
            return str(row["description"]) == (manifest.description or "")
        if field == "status":
            return str(row["status"]) == (manifest.status or "")
        if field == "tags":
            return _parse_string_list_json(str(row["tags"])) == tuple(manifest.tags)
        if field == "notes":
            return str(row["notes"]) == (manifest.notes or "")
        if field == "owner":
            return str(row["owner"]) == (manifest.owner or "")
        if field == "custom_fields":
            return _parse_custom_json(str(row["custom_fields"])) == manifest.custom_fields
        if field == "aliases":
            return _parse_string_list_json(str(row["aliases"])) == tuple(manifest.aliases)
        if field == "created_at":
            return str(row["created_at"]) == (manifest.created_at or "")
        if field == "updated_at":
            return str(row["updated_at"]) == (manifest.updated_at or "")
        return False

    def _validate_aliases(
        self, conn: sqlite3.Connection, experiment_id: str, aliases: tuple[str, ...]
    ) -> None:
        for alias in aliases:
            id_conflict = conn.execute(
                "SELECT id FROM experiments WHERE id = ? COLLATE NOCASE AND id != ?",
                (alias, experiment_id),
            ).fetchone()
            if id_conflict is not None:
                raise CatalogError(
                    f"Alias {alias!r} conflicts with experiment ID {id_conflict['id']!r}"
                )
            alias_conflict = conn.execute(
                "SELECT experiment_id FROM aliases WHERE alias = ? COLLATE NOCASE "
                "AND experiment_id != ?",
                (alias, experiment_id),
            ).fetchone()
            if alias_conflict is not None:
                raise CatalogError(
                    f"Alias {alias!r} is already used by {alias_conflict['experiment_id']!r}"
                )

    def _write_aliases(
        self, conn: sqlite3.Connection, experiment_id: str, aliases: tuple[str, ...]
    ) -> None:
        self._validate_aliases(conn, experiment_id, aliases)
        conn.execute("DELETE FROM aliases WHERE experiment_id = ?", (experiment_id,))
        for alias in aliases:
            conn.execute(
                "INSERT INTO aliases(alias, experiment_id) VALUES (?, ?)",
                (alias, experiment_id),
            )

    @staticmethod
    def _delete_experiment_rows(conn: sqlite3.Connection, experiment_id: str) -> None:
        conn.execute("DELETE FROM files WHERE experiment_id = ?", (experiment_id,))
        conn.execute("DELETE FROM aliases WHERE experiment_id = ?", (experiment_id,))
        conn.execute("DELETE FROM experiments WHERE id = ?", (experiment_id,))

    # ------------------------------------------------------------------ metadata editing

    def update_experiment(self, experiment_id: str, changes: Mapping[str, object]) -> Experiment:
        unknown = set(changes) - EDITABLE_FIELDS
        if unknown:
            raise CatalogError(f"Cannot edit fields: {', '.join(sorted(unknown))}")
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM experiments WHERE id = ?", (experiment_id,)
            ).fetchone()
            if row is None:
                raise CatalogError(f"Unknown experiment: {experiment_id}")
            folder = Path(str(row["abs_path"]))
            if not folder.is_dir():
                raise CatalogError(f"Experiment folder no longer exists: {folder}")
            manifest = read_manifest(folder)
            if manifest is None:
                manifest = ManifestData(
                    id=experiment_id,
                    title=str(row["title"]) or None,
                    description=str(row["description"]) or None,
                    status=str(row["status"]) or None,
                    tags=list(_parse_string_list_json(str(row["tags"]))),
                    notes=str(row["notes"]) or None,
                    owner=str(row["owner"]) or None,
                    custom_fields=_parse_custom_json(str(row["custom_fields"])),
                    aliases=list(_parse_string_list_json(str(row["aliases"]))),
                    created_at=str(row["created_at"]),
                    updated_at=str(row["updated_at"]),
                )
            manifest.id = experiment_id
            if "aliases" in changes:
                self._validate_aliases(
                    conn, experiment_id, _normalize_terms(changes["aliases"], "aliases")
                )
            manual_present: set[str] = set()
            for field, raw_value in changes.items():
                if field in {"tags", "aliases"}:
                    terms = _normalize_terms(raw_value, field)
                    if field == "tags":
                        manifest.tags = list(terms)
                    else:
                        manifest.aliases = list(terms)
                    if terms:
                        manual_present.add(field)
                elif field == "custom_fields":
                    custom = _normalize_custom_fields(raw_value)
                    manifest.custom_fields = custom
                    if custom:
                        manual_present.add(field)
                else:
                    text = "" if raw_value is None else str(raw_value).strip()
                    setattr(manifest, field, text or None)
                    if text:
                        manual_present.add(field)
            manifest.updated_at = _utc_now()
            if not manifest.created_at:
                manifest.created_at = str(row["created_at"])
            write_manifest(folder, manifest)
            root = DataRoot(
                path=str(row["root_path"]),
                project=self._project_for_root(str(row["root_path"])),
                added_at="",
            )
            self._scan_folder(conn, root, folder, manual_fields=manual_present)
            conn.commit()
        updated = self.get_experiment(experiment_id)
        if updated is None:
            raise CatalogError(f"Experiment disappeared after update: {experiment_id}")
        return updated

    def _project_for_root(self, root_path: str) -> str:
        roots, _ = self._read_config()
        key = os.path.normcase(root_path)
        for root in roots:
            if os.path.normcase(root.path) == key:
                return root.project
        return project_code(Path(root_path))

    def remove_experiment(self, experiment_id: str) -> None:
        """Remove an experiment from the catalog without touching its data or manifest."""
        with self._connect() as conn:
            row = conn.execute(
                "SELECT abs_path FROM experiments WHERE id = ?", (experiment_id,)
            ).fetchone()
            if row is None:
                raise CatalogError(f"Unknown experiment: {experiment_id}")
            abs_path = str(row["abs_path"])
            self._delete_experiment_rows(conn, experiment_id)
            conn.commit()
        roots, ignored = self._read_config()
        if abs_path not in ignored:
            ignored.append(abs_path)
            self._write_config(roots, ignored)

    # ------------------------------------------------------------------ queries

    def _row_to_experiment(self, row: sqlite3.Row) -> Experiment:
        return Experiment(
            id=str(row["id"]),
            root_path=str(row["root_path"]),
            abs_path=str(row["abs_path"]),
            title=str(row["title"]),
            description=str(row["description"]),
            status=str(row["status"]),
            tags=_parse_string_list_json(str(row["tags"])),
            notes=str(row["notes"]),
            owner=str(row["owner"]),
            custom_fields=_parse_custom_json(str(row["custom_fields"])),
            aliases=_parse_string_list_json(str(row["aliases"])),
            created_at=str(row["created_at"]),
            updated_at=str(row["updated_at"]),
            fs_created_at=int(row["fs_created_at"]),
            fs_modified_at=int(row["fs_modified_at"]),
            file_count=int(row["file_count"]),
            total_size=int(row["total_size"]),
            file_types={
                str(key): int(value) for key, value in json.loads(str(row["file_types"])).items()
            },
            sources=decode_sources(str(row["field_sources"])),
            has_manifest=bool(row["has_manifest"]),
        )

    def get_experiment(self, experiment_id: str) -> Experiment | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM experiments WHERE id = ?", (experiment_id,)
            ).fetchone()
            return None if row is None else self._row_to_experiment(row)

    def list_files(self, experiment_id: str) -> list[FileRecord]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM files WHERE experiment_id = ? "
                "ORDER BY role, rel_path COLLATE NOCASE",
                (experiment_id,),
            ).fetchall()
        records: list[FileRecord] = []
        for row in rows:
            csv_facts: CsvFacts | None = None
            if row["csv_encoding"] is not None:
                csv_facts = CsvFacts(
                    columns=int(row["csv_columns"] or 0),
                    rows=int(row["csv_rows"] or 0),
                    headers=tuple(
                        str(item) for item in json.loads(str(row["csv_headers"] or "[]"))
                    ),
                    delimiter=str(row["csv_delimiter"] or ","),
                    encoding=str(row["csv_encoding"]),
                )
            records.append(
                FileRecord(
                    experiment_id=str(row["experiment_id"]),
                    rel_path=str(row["rel_path"]),
                    size=int(row["size"]),
                    mtime=int(row["mtime"]),
                    file_type=str(row["file_type"]),
                    role=str(row["role"]),
                    csv=csv_facts,
                )
            )
        return records

    def search(self, query: str = "", limit: int | None = None) -> list[SearchResult]:
        term = query.strip()
        with self._connect() as conn:
            if not term:
                sql = "SELECT * FROM experiments ORDER BY fs_modified_at DESC, id"
                params: list[Any] = []
                if limit is not None:
                    sql += " LIMIT ?"
                    params.append(limit)
                rows = conn.execute(sql, params).fetchall()
                return [
                    SearchResult(
                        experiment=self._row_to_experiment(row),
                        match_field="",
                        context="",
                        matched_files=(),
                    )
                    for row in rows
                ]

            pattern = f"%{_escape_like(term)}%"
            sql = """
                SELECT e.*,
                    CASE
                        WHEN e.id LIKE ? ESCAPE '\\' THEN 'id'
                        WHEN EXISTS (
                            SELECT 1 FROM aliases a
                            WHERE a.experiment_id = e.id AND a.alias LIKE ? ESCAPE '\\'
                        ) THEN 'alias'
                        WHEN e.title LIKE ? ESCAPE '\\' THEN 'title'
                        WHEN e.description LIKE ? ESCAPE '\\' THEN 'description'
                        WHEN e.tags LIKE ? ESCAPE '\\' THEN 'tags'
                        WHEN e.notes LIKE ? ESCAPE '\\' THEN 'notes'
                        ELSE 'file'
                    END AS match_field
                FROM experiments e
                WHERE e.id LIKE ? ESCAPE '\\'
                    OR e.id = ? COLLATE NOCASE
                    OR EXISTS (
                        SELECT 1 FROM aliases a
                        WHERE a.experiment_id = e.id
                          AND (a.alias LIKE ? ESCAPE '\\' OR a.alias = ? COLLATE NOCASE)
                    )
                    OR e.title LIKE ? ESCAPE '\\'
                    OR e.description LIKE ? ESCAPE '\\'
                    OR e.tags LIKE ? ESCAPE '\\'
                    OR e.notes LIKE ? ESCAPE '\\'
                    OR EXISTS (
                        SELECT 1 FROM files f
                        WHERE f.experiment_id = e.id AND f.rel_path LIKE ? ESCAPE '\\'
                    )
                ORDER BY
                    CASE
                        WHEN e.id = ? COLLATE NOCASE THEN 0
                        WHEN EXISTS (
                            SELECT 1 FROM aliases a
                            WHERE a.experiment_id = e.id AND a.alias = ? COLLATE NOCASE
                        ) THEN 1
                        ELSE 2
                    END,
                    e.fs_modified_at DESC,
                    e.id
            """
            params = [
                pattern,
                pattern,
                pattern,
                pattern,
                pattern,
                pattern,
                pattern,
                term,
                pattern,
                term,
                pattern,
                pattern,
                pattern,
                pattern,
                pattern,
                term,
                term,
            ]
            if limit is not None:
                sql += " LIMIT ?"
                params.append(limit)
            rows = conn.execute(sql, params).fetchall()
            results: list[SearchResult] = []
            for row in rows:
                experiment = self._row_to_experiment(row)
                matched_files = tuple(
                    str(file_row["rel_path"])
                    for file_row in conn.execute(
                        "SELECT rel_path FROM files WHERE experiment_id = ? "
                        "AND rel_path LIKE ? ESCAPE '\\' ORDER BY rel_path COLLATE NOCASE",
                        (experiment.id, pattern),
                    )
                )
                match_field = str(row["match_field"])
                context = self._build_context(experiment, match_field, matched_files, term)
                results.append(
                    SearchResult(
                        experiment=experiment,
                        match_field=match_field,
                        context=context,
                        matched_files=matched_files,
                    )
                )
            return results

    @staticmethod
    def _build_context(
        experiment: Experiment,
        match_field: str,
        matched_files: tuple[str, ...],
        term: str,
    ) -> str:
        if match_field == "id":
            return f"ID: {experiment.id}"
        if match_field == "alias":
            matched_alias = next(
                (alias for alias in experiment.aliases if term.casefold() in alias.casefold()),
                term,
            )
            return f"Alias: {matched_alias}"
        if match_field == "title":
            return f"Title: {_snippet(experiment.title, term)}"
        if match_field == "description":
            return f"Description: {_snippet(experiment.description, term)}"
        if match_field == "tags":
            matching = [tag for tag in experiment.tags if term.casefold() in tag.casefold()]
            label = ", ".join(matching) if matching else ", ".join(experiment.tags)
            return f"Tags: {label}"
        if match_field == "notes":
            return f"Notes: {_snippet(experiment.notes, term)}"
        if matched_files:
            extra = f" (+{len(matched_files) - 1} more)" if len(matched_files) > 1 else ""
            return f"File: {matched_files[0]}{extra}"
        return ""
