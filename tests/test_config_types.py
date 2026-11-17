"""Config type checking (docs/05-engine.md, R4).

The earlier parser accepted any unquoted text as a string, so `timeout_s: 300s`
loaded as `'300s'` and only failed when a provider request tried to use it. A
config that loads and is wrong is worse than one that refuses to load.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from kraken.config import ConfigError, load_config

MINIMAL = """\
provider:
  base_url: https://api.example.com/v1
  model: some-model
  api_key_env: KRAKEN_API_KEY
  timeout_s: 300
  stream: true
budget:
  max_tokens_per_turn: 100000
  max_tool_calls_per_turn: 40
  max_wall_s_per_turn: 900
harness:
  approval: ask
  sandbox: false
  journal_fsync: true
tui:
  theme: dark
"""


def load(tmp_path: Path, text: str):
    path = tmp_path / "config.yaml"
    path.write_text(text, encoding="utf-8")
    return load_config(path)


@pytest.mark.parametrize(
    "line, key",
    [
        ("  timeout_s: 300s", "provider.timeout_s"),
        ("  timeout_s: 1.5", "provider.timeout_s"),
        ("  timeout_s: true", "provider.timeout_s"),
        ("  timeout_s: -5", "provider.timeout_s"),
        ("  timeout_s: 0", "provider.timeout_s"),
        ("  stream: yes", "provider.stream"),
        ("  stream: 1", "provider.stream"),
        ("  model: 42", "provider.model"),
    ],
)
def test_wrong_value_kind_is_refused_with_the_key(tmp_path: Path, line: str, key: str) -> None:
    text = MINIMAL
    if line.strip().startswith("timeout_s"):
        text = MINIMAL.replace("  timeout_s: 300", line)
    elif line.strip().startswith("stream"):
        text = MINIMAL.replace("  stream: true", line)
    else:
        text = MINIMAL.replace("  model: some-model", line)
    with pytest.raises(ConfigError) as error:
        load(tmp_path, text)
    assert key in str(error.value)


def test_unclosed_quote_is_refused(tmp_path: Path) -> None:
    with pytest.raises(ConfigError) as error:
        load(tmp_path, MINIMAL.replace("theme: dark", 'theme: "dark'))
    assert "unclosed quote" in str(error.value)


def test_inline_comment_is_refused_instead_of_glued_to_the_value(tmp_path: Path) -> None:
    with pytest.raises(ConfigError) as error:
        load(tmp_path, MINIMAL.replace("base_url: https://api.example.com/v1", "base_url: https://api.example.com/v1  # prod"))
    assert "inline comment" in str(error.value)


def test_required_key_with_empty_value_is_refused(tmp_path: Path) -> None:
    # A bare key opens a list, so `model:` alone parses as []; the kind check is
    # what stops that from becoming a valid config.
    with pytest.raises(ConfigError) as error:
        load(tmp_path, MINIMAL.replace("  model: some-model", "  model:"))
    assert "provider.model" in str(error.value)


def test_three_level_nesting_at_three_spaces_is_refused(tmp_path: Path) -> None:
    with pytest.raises(ConfigError) as error:
        load(tmp_path, MINIMAL + "deep:\n  inner:\n   leaf: 1\n")
    assert "nesting" in str(error.value)


def test_three_level_nesting_at_four_spaces_is_refused(tmp_path: Path) -> None:
    with pytest.raises(ConfigError) as error:
        load(tmp_path, MINIMAL + "deep:\n  inner:\n    leaf: 1\n")
    assert "nesting" in str(error.value)


def test_required_values_are_reachable_by_kind(tmp_path: Path) -> None:
    config = load(tmp_path, MINIMAL)
    timeout = config.require("provider.timeout_s")
    assert isinstance(timeout, int) and not isinstance(timeout, bool)
    assert config.require("provider.stream") is True
    mode = config.require("harness.approval")
    assert mode == "ask"


def test_require_names_the_missing_key(tmp_path: Path) -> None:
    config = load(tmp_path, MINIMAL)
    with pytest.raises(ConfigError) as error:
        config.require("provider.nope")
    assert "provider.nope" in str(error.value)


def test_unknown_key_of_a_known_shape_is_accepted(tmp_path: Path) -> None:
    # Nothing reads provider.region yet; accepting a value the parser could
    # read is what keeps the schema from being a second, stale copy.
    config = load(tmp_path, MINIMAL.replace("  stream: true", "  stream: true\n  region: eu"))
    assert config.get("provider.region") == "eu"
