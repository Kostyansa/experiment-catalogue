# Example data roots

These files contain synthetic measurements for exploring Experiment Catalog.
Add either directory as a data root in the desktop app.

| Root | Layout | What to explore |
| --- | --- | --- |
| `LegacyFlat` | Flat experiment folders without manifests | Automatic IDs, CSV facts, and README descriptions |
| `NestedArchive` | Campaign folders containing runs and repeats | Nested experiments, existing manifests, tags, aliases, and mixed CSV delimiters |

Every folder, including the root and intermediate campaign folders, becomes an
experiment. Files belong to the folder that directly contains them.

The first scan creates `experiment.yaml` files in folders without manifests and
may update existing manifests. Copy the example root to a temporary directory
before importing if you want to keep the repository unchanged. The catalog index
is stored in the application's catalog home.
