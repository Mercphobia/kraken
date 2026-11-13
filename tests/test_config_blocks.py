"""The `|` literal block, which authority and style depend on.

Added because authority and style are multi-line by nature and the only way to
write them without escaping is a block. The parser keeps every line indented
deeper than the key, drops the author's common indentation rather than a fixed
width, and stops at the first line that is not deeper.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from kraken.config import ConfigError, load_config

HEAD = """\
provider:
  base_url: https://example.test/v1
  model: m
  api_key_env: K
  timeout_s: 300
  stream: false
budget:
  max_tokens_per_turn: 1000
  max_tool_calls_per_turn: 10
  max_wall_s_per_turn: 60
harness:
  approval: ask
  sandbox: false
  journal_fsync: true
tui:
  theme: dark
"""


def load(tmp_path: Path, body: str):
    path = tmp_path / "config.yaml"
    path.write_text(HEAD + body, encoding="utf-8")
    return load_config(path)


def test_block_keeps_each_line(tmp_path: Path) -> None:
    config = load(tmp_path, "agent:\n  style: |\n    first line\n    second line\n")
    assert config.get("agent.style") == "first line\nsecond line"


def test_block_strips_the_common_indentation(tmp_path: Path) -> None:
    config = load(tmp_path, "agent:\n  style: |\n      deep\n      deeper\n")
    assert config.get("agent.style") == "deep\ndeeper"


def test_block_keeps_inner_relative_indentation(tmp_path: Path) -> None:
    config = load(tmp_path, "agent:\n  style: |\n    top\n      nested\n")
    assert config.get("agent.style") == "top\n  nested"


def test_block_stops_at_the_next_key(tmp_path: Path) -> None:
    config = load(
        tmp_path,
        "agent:\n  style: |\n    only this\n  max_steps: 40\n",
    )
    assert config.get("agent.style") == "only this"
    assert config.get("agent.max_steps") == 40


def test_block_trailing_blank_lines_are_dropped(tmp_path: Path) -> None:
    config = load(tmp_path, "agent:\n  style: |\n    text\n\n\n")
    assert config.get("agent.style") == "text"


def test_empty_block_is_refused_by_the_kind_check(tmp_path: Path) -> None:
    # An empty block parses to "", and for a declared string key the kind check
    # refuses it. That is the right outcome: a style block with no content is a
    # config nobody finished writing.
    with pytest.raises(ConfigError) as error:
        load(tmp_path, "agent:\n  style: |\n")
    assert "agent.style" in str(error.value)


def test_block_preserves_colons_and_hashes_inside_text(tmp_path: Path) -> None:
    config = load(tmp_path, "agent:\n  style: |\n    note: this has a # hash\n")
    # Inside a block, `#` is text, not a comment. A parser that stripped it
    # would silently edit the user's instructions.
    assert config.get("agent.style") == "note: this has a # hash"
