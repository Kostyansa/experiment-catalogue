# Example Project

This example project explores how to work with AI agents through a small, practical project. It is written for non-developers who want to understand how to describe an idea, review a proposal, and guide an agent toward a useful result.

The example is **Experiment Catalog**, a desktop application for organizing experiment folders, viewing their metadata, and searching across them.

## Working with an agent

1. **Describe the outcome.** Explain who needs the feature, what they want to do, and what success looks like. Include an example when possible.
2. **Discuss the proposal.** Ask the agent to explain its approach and any open questions in plain language. Proposals live in [docs/proposals](docs/proposals).
3. **Record decisions.** Once you accept an approach, record the decision and its reasoning in [docs/decisions](docs/decisions).
4. **Review the result.** Ask the agent to demonstrate the change, report checks it ran, and call out limitations. Try the application with sample data when practical.

Keep requests focused, share constraints early, and ask for clarification when an explanation is unclear. Review changes before relying on them.

## Try Experiment Catalog

The app requires Python 3.12 or later with Tk support. From the project folder, run the following in a terminal to create an environment and install the app.

```sh
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -e .
python -m experiment_catalog
```

On Windows, activate the environment with `.\.venv\Scripts\Activate.ps1` in PowerShell. If your system uses `python` instead of `python3`, use that command to create the environment.

In the app, select **Add Root…** and choose a folder containing experiments. Search for an experiment and select it to inspect its details. Each subfolder is treated as a separate experiment.

Scanning creates or updates `experiment.yaml` files in the selected folders. To explore safely, copy one of the [example data roots](resources/example_roots/README.md) to a temporary location before adding it. The example measurements are synthetic.

## Project guidance

[Agents.md](Agents.md) contains instructions for agents working in this repository, including how to check code, document decisions, and commit changes.
