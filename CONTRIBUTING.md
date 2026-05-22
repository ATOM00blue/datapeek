# Contributing to datapeek

Thanks for your interest in improving datapeek! This project aims to stay **fast, lean, and
genuinely useful**, so contributions that keep dependencies minimal and the output instant
are especially welcome.

## Getting started

```bash
git clone https://github.com/ATOM00blue/datapeek
cd datapeek

python -m venv .venv
# Linux/macOS:
. .venv/bin/activate
# Windows (PowerShell):
.venv\Scripts\Activate.ps1

pip install -e ".[dev]"
```

## Running the tests

```bash
pytest
```

The test suite generates small synthetic datasets in a temp directory (see
`tests/conftest.py`) and covers loading, profiling, quality alerts, the HTML report, and the
CLI end-to-end. Please add tests for any new behavior.

## Linting

We use [ruff](https://github.com/astral-sh/ruff):

```bash
ruff check .
ruff format .
```

## Trying it locally

```bash
# Generate a sample dataset and profile it:
python -c "import pandas as pd, numpy as np; pd.DataFrame({'a': np.random.randn(1000), 'b': ['x','y']*500}).to_csv('demo.csv', index=False)"
datapeek demo.csv --open
```

## Guidelines

- **Keep core dependencies to `pandas` + `rich`.** Anything else should be an optional extra.
- **No JavaScript / CDN assets** in the HTML report — charts are hand-rolled inline SVG.
- Prefer pure-stdlib solutions where reasonable.
- Match the existing code style; add type hints and docstrings.
- Keep the tool **cross-platform** (Windows, macOS, Linux). Avoid POSIX-only assumptions.
- One focused change per pull request, with tests.

## Reporting bugs / requesting features

Open an issue with:
- a minimal example (a tiny dataset or the command you ran),
- what you expected vs. what happened,
- your OS and Python version (`datapeek --version`).

By contributing, you agree that your contributions will be licensed under the MIT License.
