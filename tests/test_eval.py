"""Eval case loading and assertion logic."""

from __future__ import annotations

import json
from pathlib import Path

from kraken.eval import Case, EvalError, evaluate, load_cases


def test_load_cases_accepts_assertions(tmp_path: Path) -> None:
    path = tmp_path / "cases.json"
    path.write_text(
        json.dumps([{"id": "hello", "prompt": "say hi", "contains": ["hi"]}]),
        encoding="utf-8",
    )
    cases = load_cases(path)
    assert cases == [Case("hello", "say hi", ("hi",), ())]


def test_evaluate_checks_contains_not_contains_and_runner_errors() -> None:
    cases = [
        Case("ok", "one", ("yes",), ("no",)),
        Case("missing", "two", ("yes",), ()),
        Case("forbidden", "three", (), ("bad",)),
        Case("boom", "four", (), ()),
    ]

    def run(prompt: str) -> str:
        if prompt == "one":
            return "yes indeed"
        if prompt == "two":
            return "nope"
        if prompt == "three":
            return "bad answer"
        raise RuntimeError("provider down")

    results = evaluate(cases, run)
    assert [row.id for row in results] == ["ok", "missing", "forbidden", "boom"]
    assert [row.ok for row in results] == [True, False, False, False]
    assert "missing: yes" in results[1].detail
    assert "forbidden: bad" in results[2].detail
    assert "provider down" in results[3].detail


def test_load_cases_rejects_malformed_files(tmp_path: Path) -> None:
    bad = tmp_path / "bad.json"
    bad.write_text("{}", encoding="utf-8")
    try:
        load_cases(bad)
    except EvalError:
        pass
    else:
        raise AssertionError("expected EvalError")
