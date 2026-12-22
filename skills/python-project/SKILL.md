---
name: python-project
description: Python project: venv, layout, typing, ruff, pytest
---

# Python project setup

## Layout

```
project/
  pyproject.toml
  src/pkg/__init__.py
  tests/
  .gitignore
```

`pyproject.toml`: `[project]` name/version/dependencies,
`[project.scripts]`, `[tool.ruff]`,
`[tool.pytest.ini_options] testpaths = ["tests"]`.

## Environment

```
python3 -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"
```

Dev tools: `pytest>=8`, `ruff`, `mypy`.

## Typing and lint

- `ruff check . && ruff format .`; hints on public functions; `mypy src`.
- No bare `except`; `# why:` comment on every magic number.

## Tests

- pytest fixtures for temp dirs (`tmp_path`); one assert per behavior;
  `-x --pdb` on the first failure; `pytest --cov=src`.

## Packaging

- `python -m build`; install the wheel; `pipx install` for a CLI.

## Output

`pytest` green, `ruff` clean, `python -m pkg` runs.

## Harness

- Load with `skill_view`; the prompt lists only name and description.
- Done means the Output section above is filled from real command output, not
  summarised.
