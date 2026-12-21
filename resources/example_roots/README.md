# Example data roots

These roots contain synthetic materials-characterization measurements for
exploring Experiment Catalog. They are illustrative, not reference spectra.

| Root | Layout | Experiments |
| --- | --- | --- |
| `LegacyFlat` | Related ceramic specimens in flat folders, with README descriptions and no initial manifests | 12 |
| `NestedArchive` | Ceramic screening, coating and polymer campaigns with individual runs, some with YAML metadata and aliases | 13 |

Counts include the root and intermediate campaign folders. Each folder is an
experiment and owns only its directly contained files.

The examples include IR, PXRD, Raman, DCS and XPS CSV measurements. Some nested
files use semicolon delimiters to exercise CSV detection.

Copy either root to a temporary directory, then add the copy as a data root in
the desktop app. Scanning creates or updates `experiment.yaml` files, so importing
the repository copies can change tracked files. The catalog index is stored in
the application's catalog home.
