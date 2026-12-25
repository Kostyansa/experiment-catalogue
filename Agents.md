# Agent Instructions

## Architecture

Read and follow [the architecture guidelines](docs/GUIDELINES.md) before designing,
implementing, or reviewing changes. Include the link in subagent assignments along
with the use case, the invariant to preserve, and the expected verification.

## Linting and Static Analysis

After every major code change, run both Ruff (linting and formatting) and Mypy (static type checking) before considering the task complete. Fix all reported issues.

```powershell
.\.venv\Scripts\python.exe -m ruff check .
.\.venv\Scripts\python.exe -m ruff format --check .
.\.venv\Scripts\python.exe -m mypy .
```

To auto-fix formatting and lint issues:

```powershell
.\.venv\Scripts\python.exe -m ruff check --fix .
.\.venv\Scripts\python.exe -m ruff format .
```

Configuration for both tools lives in `pyproject.toml`.

## Version Control

Use Git to track all changes. Commit after every major change, following atomic commit principles:

- Each commit should represent one logical change and leave the repository in a working state.
- Keep unrelated changes in separate commits.
- Write clear, concise commit messages describing *why* the change was made (imperative mood, e.g., "Add ruff and mypy configuration").
- Stage only files relevant to the change (`git add <paths>`), and review `git status` and `git diff` before committing.
- Never commit secrets, virtual environments, caches, or IDE files (see `.gitignore`).

## Documentation

- Every proposal (e.g., an improvement suggestion) goes into the `docs/proposals` folder.
- Every accepted decision goes into the `docs/decisions` folder.
