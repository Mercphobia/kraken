"""Parallel delegation helper: order, validation, and refusals."""

from __future__ import annotations

from pathlib import Path

import pytest

from kraken import pytools
from kraken.harness import run
from kraken.tools import CATALOG

SPECS = {spec.name: spec for spec in CATALOG}


def test_parallel_delegate_returns_answers_in_prompt_order(tmp_path: Path) -> None:
    def delegate(prompt: str) -> str:
        return prompt.upper()

    result = pytools.run_python_tool(
        "delegate_parallel",
        {"prompts": ["alpha", "beta", "gamma"]},
        tmp_path,
        delegate_fn=delegate,
    )

    assert result.ok is True
    assert "[1] ALPHA" in result.text
    assert result.text.index("ALPHA") < result.text.index("BETA") < result.text.index("GAMMA")
    assert result.meta["answers"] == 3


def test_parallel_delegate_refuses_empty_or_bad_prompts(tmp_path: Path) -> None:
    bad = pytools.run_python_tool(
        "delegate_parallel", {"prompts": ["  "]}, tmp_path, delegate_fn=lambda p: p
    )
    assert bad.ok is False
    assert "at least one prompt" in str(bad.error)

    wrong = pytools.run_python_tool(
        "delegate_parallel", {"prompts": ["ok", 3]}, tmp_path, delegate_fn=lambda p: p
    )
    assert wrong.ok is False


def test_parallel_delegate_without_delegator_is_a_skip(tmp_path: Path) -> None:
    with pytest.raises(run.ToolNotRun):
        run.run_tool(
            SPECS["delegate_parallel"],
            {"prompts": ["one"]},
            home=tmp_path,
        )
