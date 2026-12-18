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

**Question:** How big will metadata be for 10,000 experiments with about 100 MB of data,
and could it significantly increase the size of the data?

**Answer:** At this scale the average experiment is only ~10 KB, so metadata is not
negligible relative to the data and must be kept sparse. Authoritative sidecar manifests
hold only durable identity and user metadata; derived/technical fields and the file
inventory live in a rebuildable SQLite index:

| Item | Policy | Estimate for 10,000 experiments |
| --- | --- | --- |
| Sparse sidecar manifest (`experiment.yaml`) | Stable ID + user-authored metadata only; no file lists or derived fields | Minimal ~60–200 B → ~0.6–2 MB; enriched ~0.5–1.5 KB → ~5–15 MB if every experiment is annotated |
| SQLite experiment rows | Derived cache for search/display | ~200–400 B each incl. indexes → ~2–4 MB |
| SQLite file rows | Relative paths, integer timestamps, minimal columns | ~150–300 B per file incl. indexes → ~1.5–3 MB for 10k files; scales linearly with file count |
| Full-text index | Not used in the MVP; simple search uses SQL `LIKE` | 0 in MVP |
| File inventories / checksums in manifests | Not stored in the MVP | 0 |

With sparse manifests and one file per experiment, the typical logical footprint is
roughly 4–9 MB, a few percent of the 100 MB data. Caveats:

- If experiments contain many files (e.g. 100,000 files total), per-file rows dominate
  (~15–30 MB); keep rows compact and revisit the storage format if file counts are much
  higher than experiment counts.
- 10,000 tiny sidecar files can occupy more allocated disk space than their logical size
  on filesystems with large allocation units; validate this during implementation.

Design rules that keep metadata growth bounded:

- **Keep sidecar manifests sparse.** Store only stable identity and user-authored
  metadata in manifests; recompute derived fields on scan/extraction instead of writing
  them to disk.
- **Separate authoritative metadata from the derived index.** The SQLite index is
  disposable and can be rebuilt by scanning and extraction.
- **Keep generated file inventories and checksums out of manifests.** In the MVP,
  checksums are not stored; file inventory lives only in the index.
- **Avoid duplicate search indexes.** At 10,000 experiments, simple `LIKE` queries over
  the metadata and file tables are sufficient; add full-text indexing post-MVP only if
  needed.
- **Store as much as possible at experiment level.** Per-file rows should carry only
  technical fields and role pointers, using relative paths.
- **Do not store file contents.** Index only names and metadata; cap any extracted text.
- **Exclude the index/cache from backups and version control** when desired; rebuilding it
  should be cheap and safe.

## Metadata Sources and Collection Strategy

**Question:** Where do experiment records come from? If users must enter them, metadata
will be partial or missing.

**Answer:** Use an **auto-first, confirm-later** approach. A record is created and kept
useful automatically; human input is optional, incremental, and requested only where it
adds value.

For the MVP, automatic metadata generation covers the baseline: filesystem discovery,
automatic draft records, CSV header/table extraction, loading existing sidecar manifests,
and manual overrides with field-level provenance. Capture-at-source helpers, watched
intake folders, derived records, templates, bulk editing, readiness profiles, and
extractors for formats other than CSV are post-MVP (see the MVP proposal).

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

The MVP is defined in a separate proposal:
[Experiment Catalog MVP](experiment-catalog-mvp.md), where the MVP decisions are recorded.
It is a desktop GUI application covering:

1. Cataloging and file import (every folder, including nested folders, is an experiment;
   authoritative metadata in sidecar manifests)
2. Automatic metadata generation (CSV extraction, sidecar loading, field provenance)
3. Simple search (keyword and exact ID lookup)

Everything else is deferred and tracked in **Post-MVP Functionality** below.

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

## Open Questions (Post-MVP)

1. Which instruments/acquisition tools should be supported after CSV (custom extractors,
   capture helpers, watched intake folders)?
2. Which readiness profiles matter first (e.g. "ready for analysis", "ready for sharing
   or publication"), and what should each require?
3. What does "preparing data" usually mean in practice: copying to a staging folder,
   converting formats, assembling analysis inputs, or something else?
4. Which post-MVP GUI views and search capabilities are most valuable (filters/facets,
   timeline, lineage, batch actions)?
5. Which post-MVP interfaces should come next alongside the desktop GUI (CLI, Python API,
   local web UI)?
