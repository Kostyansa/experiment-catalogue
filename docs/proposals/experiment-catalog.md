# Proposal: Experiment Catalog

- **Status:** Draft — MVP scope defined
- **Date:** 2026-12-18
- **Purpose:** A flexible system for cataloging, searching, filtering, and preparing experimental data without relying on memorizing folder structure.

## Problem

The folder layout is understandable in principle, but finding a specific experiment, recalling
why it was run, or assembling the right files for analysis still requires navigating the tree
by memory. Folders encode hierarchy well but are poor at expressing cross-cutting attributes
(sample, instrument, status, tags, parameters), full-text search, or data readiness.

## Design Principles

1. **Files stay where they are.** The catalog indexes data in place and never reorganizes
   files unless explicitly asked to.
2. **Metadata is separate from layout.** Experiments are identified by stable IDs and
   metadata, not by path. Folders can evolve without breaking references.
3. **Flexible by default, structured when useful.** Free-form tags and custom fields work
   immediately; schemas and validation can be added per project or experiment type.
4. **Human-readable source of truth.** Per-experiment manifests (YAML/JSON) live alongside
   the data or in a catalog directory, with a rebuildable local index (e.g. SQLite) for
   fast search.
5. **Reproducible and scriptable.** Everything available in a UI/CLI is also available
   through a Python API and exportable as plain files.

## Metadata Size and Storage Footprint

**Question:** How big will metadata be for 10,000 files, and could it significantly increase
the size of the data?

**Answer:** No, not if hand-maintained metadata and per-file technical index data are kept
separate. Per-file index rows are compact, and the index is a rebuildable cache:

| Item | Typical size | For 10,000 files |
| --- | --- | --- |
| Experiment manifest (YAML, metadata only, no file list) | 1–5 KB per experiment | ~0.1–0.5 MB for 100 experiments |
| File row in SQLite index (path, size, mtime, role, experiment ID + indexes) | ~250–500 B per file | ~2.5–5 MB |
| Optional SHA-256 checksum per file (computed on demand) | 32 B + row overhead | ~0.4–0.8 MB |
| Generated JSON/YAML file inventory (only when exporting a bundle) | ~150–300 B per file | ~1.5–3 MB |
| Full-text index (names, notes, capped extracted text) | Depends on text volume | Usually a few MB or less |

For comparison, 10,000 files averaging 100 KB already represent about 1 GB of data; a
~5 MB index is under 0.5% of that. At 1 MB per file (10 GB total) it is under 0.05%.
SQLite handles millions of rows without difficulty, so 10,000 files is small by database
standards.

Design rules that keep metadata growth bounded:

- **Separate authoritative metadata from the derived index.** Experiment manifests (or a
  small backed-up catalog database) hold hand-maintained metadata; the SQLite per-file
  index is disposable and can be rebuilt by scanning.
- **Keep generated file inventories out of hand-edited manifests** unless exporting a
  self-contained bundle. This avoids duplication, merge conflicts, and version-control
  bloat.
- **Treat checksums as optional and lazy.** Use path + size + mtime for incremental
  scanning; compute SHA-256 only when verifying integrity, preparing data, or in a
  background policy. Hashing every file on every scan would cost I/O, not just space.
- **Do not store file contents.** Index only names and metadata; for documents, cap
  extracted full-text snippets and skip large binaries by default.
- **Store as much as possible at experiment level.** Per-file rows should carry only
  technical fields and role/relationship pointers.
- **Exclude the index/cache from backups and version control** when desired; rebuilding it
  should be cheap and safe.

## Metadata Sources and Collection Strategy

**Question:** Where do experiment records come from? If users must enter them, metadata
will be partial or missing.

**Answer:** Use an **auto-first, confirm-later** approach. A record is created and kept
useful automatically; human input is optional, incremental, and requested only where it
adds value.

For the MVP, automatic metadata generation covers the baseline: filesystem discovery,
automatic draft records, basic sidecar/header extraction, and manual overrides with
field-level provenance. Capture-at-source helpers, watched intake folders, derived
records, templates, bulk editing, and readiness profiles are post-MVP (see **MVP Scope**).

### Minimum automatic record

Scanning or registering a new experiment folder should immediately create a draft record
with automatically known facts:

- stable ID (derived from a scheme such as project/date/short-name, with collisions
  resolved and aliases supported);
- location, creation/modification timestamps, owner, file count, total size, file types;
- tentative grouping into experiments, file roles guessed from patterns and locations;
- text from README/notes or existing manifest files.

No form or mandatory field is required to get this baseline record.

### Additional automated sources

1. **Filesystem discovery (always on).** Walk configured roots; detect manifests,
   instrument folders, and experiment-like directories; rescan incrementally.
2. **Content and instrument metadata.** Format parsers/extractors read headers and embedded
   attributes (e.g. instrument logs, JSON/YAML/XML sidecars, tabular headers, image/array
   metadata) and propose parameters, sample names, timestamps, and instrument identity.
3. **Capture at source.** Provide a small helper/command used when starting an experiment
   (CLI command, script wrapper, Python API call, notebook hook) that writes a manifest
   with defaults and run context: operator, instrument, project, input parameters, git
   commit, environment, parent/input datasets, start time.
4. **Watched intake folders.** Instrument output dropped into an inbox directory can
   trigger automatic draft creation and attachment of files to the matching experiment.
5. **Derived records.** Analysis or processing scripts register outputs and link them to
   their inputs, so lineage is captured without manual bookkeeping.
6. **Templates, presets, and copying.** Project/instrument defaults; "duplicate setup" from
   a previous or parent experiment; bulk edit for shared fields.
7. **Human annotations (optional enrichment).** Title, purpose/hypothesis, tags, notes,
   status, conclusions, links. Keep these quick to add, and offer one-click acceptance of
   inferred suggestions.

### Provenance, confidence, and lifecycle

- **Every field records its source** (scan, format parser, run helper, template, manual
  edit, copied). Manual edits always win over automatic guesses; conflicts are shown, not
  silently overwritten.
- **Inferred values are marked as inferred** until confirmed, so automation never turns a
  guess into an unquestioned fact. The UI/CLI can show "auto-filled" items for quick
  review.
- **Completeness is tracked, not enforced at creation.** Metadata completeness is visible
  per record and per collection (missing fields list, filter by "incomplete").
- **Required fields are contextual.** Different readiness profiles (e.g. "ready for
  analysis", "ready for publication/export") define what must be present. Checks run when
  an experiment is selected for that use, showing exactly what is missing instead of
  blocking cataloging.
- **Metadata debt stays manageable:** suggest likely values from sibling/recent
  experiments, allow bulk completion, and flag stale or conflicting entries.

### Example flow (MVP)

1. User points the catalog at an existing folder tree (or registers a new experiment
   folder).
2. The catalog auto-creates or updates a draft record: ID, path, timestamps, parameters
   extracted from supported sidecars/headers, files with guessed roles.
3. A user optionally adds a title and tags (or accepts inferred values), later and only if
   needed.
4. The user finds the experiment later via a simple keyword or ID search.

Post-MVP, step 1 can also be triggered by a capture-at-source helper or a watched intake
folder, and readiness checks can list missing fields before analysis/export so they can be
completed via suggestions, templates, or bulk edits.

## MVP Scope

The MVP is fixed to the following three capabilities. Anything not listed here is
deferred and tracked in **Post-MVP Functionality**.

### 1. Cataloging and file import

- **Experiment records:** create and maintain records with a stable ID, core fields
  (title, description, status, tags, notes, timestamps, owner), and optional custom
  fields.
- **Import existing data:** scan or register one or more data roots and detect experiment
  folders; support sidecar manifests (`experiment.yaml`) when present, and import legacy
  folders that have none.
- **Non-destructive:** files stay in place; the catalog never moves, renames, or modifies
  source files during import or scanning.
- **File inventory:** index each imported file (path, size, mtime, type, inferred role)
  under its experiment; an incremental rescan picks up added, changed, missing, and moved
  files.
- **Storage:** authoritative experiment metadata in human-readable per-experiment
  manifests; per-file rows in a rebuildable SQLite index.
- **Manual edits:** records can be corrected or enriched at any time; each field tracks
  whether its value is automatic, inferred, or manual.

**Acceptance criteria**

- Pointing the catalog at a folder tree produces a browsable list of imported experiments
  and their files with no preparatory cleanup.
- A catalog entry can be created, viewed, edited, and removed from the catalog without
  deleting or touching data files.
- Rescanning updates the index without creating duplicate records and does not overwrite
  manual edits.

### 2. Automatic metadata generation

- **Draft records on import:** automatically generate stable ID, location, timestamps,
  owner, file count, total size, file types, inferred file roles, and text from
  README/notes or existing manifests.
- **Basic extraction:** read metadata from existing sidecars and common file headers
  (YAML/JSON/XML, tabular headers, instrument logs supported by built-in parsers).
- **Field-level provenance:** every generated value records its source (scan, extractor,
  manual edit); inferred values stay marked as inferred until confirmed or overridden.
- **No mandatory form:** no metadata form is required to create a record; missing
  information is reported as completeness rather than blocking import.
- **Refresh safely:** rescanning updates automatically derived fields while preserving
  manual overrides.

**Acceptance criteria**

- Importing an unannotated experiment folder produces a useful record without any user
  input.
- Every field shows where its value came from, and manual edits survive rescans.
- Metadata footprint stays within the estimates in "Metadata Size and Storage Footprint".

### 3. Simple search

- **Keyword search:** case-insensitive search across experiment ID, title, description,
  tags, notes, and file names/paths.
- **Direct lookup:** exact search by experiment ID (or alias), plus a plain list of all
  cataloged experiments when the query is empty.
- **Readable results:** each hit shows ID, title, date, path, and a short match context.
- **Deliberately limited:** no query language, boolean operators, facets, saved searches,
  or numeric range filters in the MVP.

**Acceptance criteria**

- A keyword query returns relevant matching experiments/files in a single call.
- Exact ID lookup keeps working after a folder is moved and rescanned (stable IDs).

### Out of scope for MVP (post-MVP)

- **Advanced search/filtering:** structured queries, AND/OR/NOT, facets, saved smart
  collections, range filters, timeline/board/lineage views.
- **Data preparation:** staging/export bundles, readiness checks, batch actions, format
  conversion, checksums for all files, derived-artifact tracking.
- **Broader automation:** capture-at-source helpers, watched intake folders, derived
  records, templates/presets, bulk edit, audit history, plugins.
- **Additional interfaces:** anything beyond the chosen MVP interface (e.g. local web UI
  views).

## Post-MVP Functionality

The following functionality is proposed for later phases and is not part of the MVP.

### Advanced searching and filtering

- Full-text search across extracted document text in addition to metadata and file names.
- Structured filters on tags, dates, status, owner, instrument, sample, project, custom
  fields, and numeric ranges (e.g. temperature, pressure, run time).
- Composable queries with AND/OR/NOT and saved smart collections that update
  automatically.
- Faceted browsing showing available tags/values with counts.
- Multiple views: table, timeline, status board (planned/running/done/failed), and
  relationship/lineage view.
- Quick lookup by alias or fuzzy text, recent and pinned experiments.

### Preparing data

- **Selection to dataset:** turn a query or hand-picked set of experiments into a
  consistent data bundle — collect files by role, verify required files are present, and
  produce a manifest describing what was included.
- **Readiness checks / checklists:** per-experiment or per-type checks that answer "is
  this ready for analysis?" (metadata complete, calibration present, QC passed, raw files
  checksummed, etc.).
- **Export and staging:** copy or link a selection into a clean staging directory with
  normalized names, or export metadata to CSV/JSON/Parquet for scripts and notebooks.
- **Batch actions on selections:** export manifests, run a processing pipeline, archive,
  or mark status across many experiments at once.
- **Reproducible bundles:** export the selection's metadata snapshot, provenance links,
  and file inventory, optionally with a configurable conversion step.
- **Track derived artifacts:** record outputs produced from inputs so processed data is
  discoverable and traceable back to its sources.
- **Dry-run mode:** preview what an export or preparation step will do before writing
  anything.

### Workflow, safety, and extensions

- Capture at source (helper command/API at experiment start), watched intake folders,
  derived records from analysis scripts.
- Templates, presets, "copy setup", and bulk edit for shared fields.
- Relationship/lineage graph, with checksums and processing history where useful.
- Audit trail of metadata changes and preparation runs.
- Plugin extension points for metadata extractors, validators, converters, and
  preparation steps.
- Interoperability imports/exports (CSV, JSON, YAML) and optional local web UI over the
  same core.

## Open Questions

1. What kinds of experimental data and file formats are involved, and how large are the
   typical experiments and collections?
2. Should authoritative metadata live primarily beside the data (sidecar manifests) or in
   a separate catalog store backed up with the project? The hybrid approach above is
   recommended, but the balance can shift toward either side.
3. Which instruments/acquisition tools could write or already emit metadata (sidecars,
   headers, logs), and can a helper command or script wrapper be introduced into the
   experiment workflow?
4. Which readiness profiles matter first (e.g. "ready for analysis", "ready for sharing
   or publication"), and what should each require?
5. What is the preferred first interface: Python API/CLI, or a graphical UI?
6. Are there existing conventions to honor (folder naming, manifest files, ELN/LIMS
   exports, instrument metadata formats)?
7. What does "preparing data" usually mean in practice: copying to a staging folder,
   converting formats, assembling analysis inputs, or something else?
