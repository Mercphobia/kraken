---
name: testing-pytest
description: pytest: fixtures, params, mocks, coverage, flaky
---

# Testing with pytest

## Structure

- `tests/test_*.py` mirroring the package; `conftest.py` for shared
  fixtures; one behavior per test; name the behavior.
- `pytest -q -x` for the loop; `-k name` to focus; `--lf` reruns the
  last failures.

## Fixtures

- Function-scoped by default; `tmp_path` for files; a factory fixture
  for objects with variations; `yield` fixtures for teardown.
- `@pytest.mark.parametrize("x,expected", [...])` for tables.

## Mocks and isolation

- `monkeypatch.setenv`, `monkeypatch.setattr` for env/clock;
  `unittest.mock.Mock` / `mocker` (pytest-mock) for outbound calls.
- Fake the network: a local `http.server` or `respx` for httpx; never
  assert against a live third-party.

## Coverage and speed

- `pytest --cov=pkg --cov-report=term-missing`; raise the bar on changed
  files (`--cov-fail-under` on CI is enough).
- Mark slow tests (`@pytest.mark.slow`) and skip in the fast loop;
  `pytest-xdist -n auto` for the suite.

## Flaky tests

- Find the order dependency: run single, then with `-p no:randomly`;
  log the seed; no `sleep`, poll with a deadline instead.

## Output

Green run, the failing test name before the fix, and the new regression
test.

## Harness

- Load with `skill_view`; the prompt lists only name and description.
- Done means the Output section above is filled from real command output, not
  summarised.
