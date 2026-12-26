"""Packaging metadata keeps every subpackage in the built distribution."""

from __future__ import annotations

import tomllib
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent


def test_pyproject_includes_every_kraken_subpackage() -> None:
    data = tomllib.loads((REPO / "pyproject.toml").read_text(encoding="utf-8"))
    config = data["tool"]["setuptools"]["packages"]
    actual = {
        ".".join(path.parent.relative_to(REPO).parts)
        for path in (REPO / "kraken").rglob("__init__.py")
    }
    if isinstance(config, list):
        declared = set(config)
        assert actual <= declared, sorted(actual - declared)
        return
    include = config.get("find", {}).get("include", [])
    assert "kraken*" in include, config
