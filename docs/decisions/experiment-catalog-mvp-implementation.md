# Decision: Experiment Catalog MVP Implementation Choices

- **Status:** Accepted
- **Date:** 2026-12-18
- **Related proposals:**
  - [Experiment Catalog](../proposals/experiment-catalog.md)
  - [Experiment Catalog MVP](../proposals/experiment-catalog-mvp.md)
  - [Experiment Catalog MVP Scope and Constraints](experiment-catalog-mvp.md)

## Context

The MVP scope decision left the desktop toolkit, packaging, supported operating
systems, and a few design-level details open. This records the choices made for the
first implementation.

## Decisions

1. **Desktop stack is Tkinter/ttk from the Python standard library.** The GUI lives in
   `experiment_catalog/gui.py` and only calls the core `Catalog` API in
   `experiment_catalog/catalog.py`; no catalog logic lives in the UI. Tkinter avoids a
   heavy GUI dependency and ships with CPython 3.12 on Windows, macOS, and Linux.
2. **Manifests are YAML via PyYAML.** `experiment.yaml` is read and written atomically
   with `yaml.safe_load`/`yaml.safe_dump`, preserving unknown top-level user keys and
   omitting empty/default fields to stay sparse.
3. **Index and configuration live in a per-user home directory.**
   `EXPERIMENT_CATALOG_HOME` overrides the location (useful for tests and portable
   setups). Default is `%LOCALAPPDATA%/ExperimentCatalog` on Windows and
   `~/.experiment_catalog` elsewhere. The home contains:
   - `catalog.sqlite3`: rebuildable SQLite index (WAL mode), containing experiment
     rows, file rows, alias rows, and extracted CSV facts.
   - `config.json`: registered data roots (path, project token, added timestamp) and
     ignored folder paths for experiments removed from the catalog. Keeping this
     outside SQLite allows the index file to be deleted and rebuilt by rescanning.
4. **Entry points.** `python -m experiment_catalog` and the installed
   `experiment-catalog` console script both launch the desktop GUI. There is no CLI
   requirement in the MVP; the `Catalog` class is the reusable Python API.
5. **Packaging target.** Standard Python package (`experiment_catalog`) installed
   from `pyproject.toml` with PyYAML as the only runtime dependency. Native installers
   are deferred until the GUI stabilizes; supported platforms are the three desktop
   OSes where CPython + Tk is available.
6. **Storage conventions.**
   - Experiment IDs use `PROJECT-YYYYMMDD-short-name`, where project defaults to the
     first four alphanumeric characters of the data root name (overridable via
     `add_root(..., project=...)`), date comes from the folder modification time on
     first import, and collisions receive `-2`, `-3`, … suffixes. Aliases are stored
     in manifests and the alias index.
   - Field provenance is stored compactly per experiment in the SQLite row
     (`field_sources`, encoded one-letter field/source pairs) rather than as extra
     manifest fields or a separate table, keeping experiment rows lean.
   - Manifests, data files, and folder contents are never modified except writing or
     updating `experiment.yaml`; removing an experiment only deletes index rows and
     records the folder as ignored in `config.json`.
   - Housekeeping directories (`.git`, `__pycache__`, `.venv`, IDE/tool caches,
     `node_modules`) and symlinked directories are skipped during folder discovery.
7. **Expected file counts.** No hard MVP limit is imposed; per-file index rows scale
   linearly as described in the scope decision. The implementation keeps rows to the
   minimal technical columns needed for inventory, roles, and CSV facts, and validates
   the 10,000-experiment/10,000-file footprint target during implementation.

## Consequences

- Tests use the standard-library `unittest` runner (no runtime test dependency) and
  exercise import, manifest loading, manual edits, moves, rebuilds, search, and a GUI
  smoke test.
- SQLite `LIKE` search remains the only search mechanism; no full-text index exists.
- CSV extraction is the only content extractor; other formats are inferred by
  extension/name only and deferred for structured extraction post-MVP.
