"""Multiline and comment behaviour of the TOML config (docs/05-engine.md, R4).

`authority` and `style` are multi-line by nature, and in TOML that is the
format's own multiline string. This module keeps the behaviours the plan relies
on: lines are kept, a hash inside a string is text and not a comment, and an
empty string is refused by the kind check.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from kraken.config import ConfigError, load_config

HEAD = """\
[provider]
base_url = "https://example.test/v1"
model = "m"
api_key_env = "K"
timeout_s = 300
stream = false

[budget]
max_tokens_per_turn = 1000
max_tool_calls_per_turn = 10
max_wall_s_per_turn = 60
max_delegation_depth = 3

[harness]
approval = "ask"
approval_timeout_s = 300
taint = "on"
sandbox = false
journal_fsync = true

[tui]
theme = "dark"

[agent]
identity_file = "IDENTITY.md"
authority = "act"
style = "plain"
"""


def load_text(tmp_path: Path, text: str):
    path = tmp_path / "config.toml"
    path.write_text(text, encoding="utf-8")
    return load_config(path)


def test_multiline_style_keeps_each_line(tmp_path: Path) -> None:
    text = HEAD.replace('style = "plain"', 'style = """\nfirst line\nsecond line\n"""')
    assert load_text(tmp_path, text).get("agent.style") == "first line\nsecond line\n"


def test_hash_inside_a_string_is_text_not_a_comment(tmp_path: Path) -> None:
    text = HEAD.replace('style = "plain"', 'style = "note: this has a # hash"')
    assert load_text(tmp_path, text).get("agent.style") == "note: this has a # hash"


def test_trailing_comment_is_ignored(tmp_path: Path) -> None:
    text = HEAD.replace('style = "plain"', 'style = "plain"  # the author edits this')
    assert load_text(tmp_path, text).get("agent.style") == "plain"


def test_empty_style_is_refused_by_the_kind_check(tmp_path: Path) -> None:
    # A style with no content is a config nobody finished writing.
    text = HEAD.replace('style = "plain"', 'style = ""')
    with pytest.raises(ConfigError) as error:
        load_text(tmp_path, text)
    assert "agent.style" in str(error.value)
