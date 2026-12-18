# Decision: Experiment Catalog MVP Scope and Constraints

- **Status:** Accepted
- **Date:** 2026-12-18
- **Related proposals:**
  - [Experiment Catalog](../proposals/experiment-catalog.md)
  - [Experiment Catalog MVP](../proposals/experiment-catalog-mvp.md)

## Context

The Experiment Catalog MVP is fixed to three capabilities: cataloging and file import,
automatic metadata generation, and simple search. The open questions needed to make the
MVP scope concrete for design have been answered.

## Decisions

1. **Primary interface is a desktop GUI.** The MVP is delivered through a desktop
   graphical application. No separate CLI or scriptable API is required for the MVP;
   core logic stays separate from the UI so other interfaces can reuse it later. The
   exact desktop stack and packaging are design-phase choices.
2. **Every folder is an experiment, including nested folders.** One folder represents
   one experiment. Files directly inside a folder belong to that folder's experiment;
   child folders are separate experiments and are not merged into their parent.
3. **Initial metadata extraction format is CSV.** The built-in extractor reads CSV files
   (column headers, column count, row count, and basic properties such as
   delimiter/encoding where detected). Instrument-specific formats and other file
   formats are post-MVP. Sidecar manifests are loaded when present.
4. **Authoritative metadata lives in sparse sidecar manifests.** Each experiment's
   durable identity and user-authored metadata is stored in a sidecar manifest beside
   its data (e.g. `experiment.yaml`). Manifests never contain file inventories or
   derived/technical fields. The SQLite index (per-file rows, extracted facts, search
   data) is a rebuildable cache. Importing a legacy folder without a manifest creates a
   sparse draft sidecar without modifying existing data files.
5. **Core fields and ID scheme follow the overall proposal.** Core fields are a stable
   ID, title, description, status, tags, notes, timestamps, owner, plus optional custom
   fields. Stable IDs are derived from the project/date/short-name scheme, with
   collisions resolved and aliases supported.
6. **No existing conventions to honor.** There are no pre-existing folder naming,
   manifest, or ELN/LIMS conventions that the MVP must accommodate.
7. **Scale target is ~10,000 experiments with ~100 MB total data** (~10 KB per
   experiment on average), so metadata must remain lean relative to the data:
   - Sparse sidecar manifests: ~60–200 B minimal (~0.6–2 MB total), or ~0.5–1.5 KB if
     enriched (~5–15 MB total if every experiment is annotated).
   - SQLite experiment rows: ~200–400 B each incl. indexes (~2–4 MB total).
   - SQLite file rows: ~150–300 B per file incl. indexes (~1.5–3 MB for 10,000 files;
     scales linearly with file count).
   - No full-text index in the MVP; simple search uses SQL `LIKE`.
   - Typical logical footprint with sparse manifests and one file per experiment is
     roughly 4–9 MB.

## Consequences

- GUI acceptance criteria replace API-style wording in the MVP proposal.
- Every imported folder (including nested folders) maps to one experiment record; parent
  and child folders are separate experiments, and grouping heuristics are not part of
  the MVP.
- Only CSV needs a content extractor in the MVP; other parsers remain deferred.
- Metadata writes go to sidecar manifests inside experiment folders; the SQLite index
  can always be deleted and rebuilt from the manifests and a filesystem scan.
- Derived/technical metadata is recomputed on scan/extraction rather than persisted in
  manifests.
- Metadata size scales with the number of files: if experiments contain many files
  (e.g. 100,000 total), per-file index rows may dominate and the storage format should
  be revisited.
- 10,000 tiny sidecar files may incur filesystem allocation overhead beyond their
  logical byte size; this should be validated during implementation.
- Implementation details still to choose during design include the desktop GUI
  technology stack, packaging, and supported operating systems.
