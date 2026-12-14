# Contributing

## Local setup

```bash
python -m venv .venv
source .venv/bin/activate
python -m pip install -e ".[dev]"
```

## Checks

```bash
ruff check .
ruff format --check .
pytest
```

## Engineering expectations

- Add tests for normal behavior, invalid input, and failure paths.
- Keep simulation side-effect free.
- Do not add an action that performs external operations without an explicit registration boundary.
- Document operational and security implications.
- Keep API behavior deterministic where practical.
