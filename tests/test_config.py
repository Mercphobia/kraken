"""Config parser tests (docs/05-engine.md, R4).

The parser is ~60 lines because the format is deliberately narrow. Anything
outside that narrow format is rejected with the line number, never guessed:
a config parser that silently ignores what it cannot read turns a typo into a
default, and a default is a decision nobody made.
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


def write_config(tmp_path: Path, text: str) -> Path:
    path = tmp_path / "config.yaml"
    path.write_text(text, encoding="utf-8")
    return path


def test_parses_the_full_key_set(tmp_path: Path) -> None:
    config = load_config(write_config(tmp_path, MINIMAL))
    assert config.get("provider.model") == "some-model"
    assert config.get("provider.timeout_s") == 300
    assert config.get("provider.stream") is True
    assert config.get("harness.sandbox") is False
    assert config.get("budget.max_tool_calls_per_turn") == 40


def test_env_var_overrides_home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    home = tmp_path / "custom"
    home.mkdir()
    (home / "config.yaml").write_text(MINIMAL, encoding="utf-8")
    monkeypatch.setenv("KRAKEN_HOME", str(home))
    assert load_config().get("provider.model") == "some-model"


def test_missing_file_stops_with_the_searched_path(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("KRAKEN_HOME", str(tmp_path / "nope"))
    with pytest.raises(ConfigError) as error:
        load_config()
    assert "config.yaml" in str(error.value)
    assert str(tmp_path / "nope") in str(error.value)


def test_key_with_a_dot_is_rejected(tmp_path: Path) -> None:
    # Dotted keys would silently create a second namespace inside a section.
    path = write_config(tmp_path, MINIMAL.replace("  model: some-model", "  model.name: some-model"))
    with pytest.raises(ConfigError) as error:
        load_config(path)
    assert "invalid key" in str(error.value)


def test_three_level_nesting_is_rejected(tmp_path: Path) -> None:
    # Two levels is the whole format. A third level means the author expected a
    # parser that this project does not have, so it stops instead of guessing.
    path = write_config(tmp_path, MINIMAL + "deep:\n  inner:\n    leaf: 1\n")
    with pytest.raises(ConfigError) as error:
        load_config(path)
    assert "nesting" in str(error.value)


def test_invalid_approval_mode_is_rejected(tmp_path: Path) -> None:
    path = write_config(tmp_path, MINIMAL.replace("approval: ask", "approval: maybe"))
    with pytest.raises(ConfigError) as error:
        load_config(path)
    assert "approval" in str(error.value)


def test_flat_list_is_accepted(tmp_path: Path) -> None:
    # The optional keys accept flat lists; the point is that a list parses at
    # all, not which section holds it.
    text = MINIMAL.replace(
        "api_key_env: KRAKEN_API_KEY", "api_key_env: KRAKEN_API_KEY\n  hosts:\n    - one\n    - two"
    )
    config = load_config(write_config(tmp_path, text))
    assert config.get("provider.hosts") == ["one", "two"]


def test_quoted_and_plain_values_are_both_strings(tmp_path: Path) -> None:
    path = write_config(tmp_path, MINIMAL.replace("model: some-model", 'model: "some-model"'))
    assert load_config(path).get("provider.model") == "some-model"


def test_api_key_is_never_a_config_key(tmp_path: Path) -> None:
    # Storing the secret in the config would put it in the one file that gets
    # copied between machines; only the env var name is allowed.
    path = write_config(tmp_path, MINIMAL.replace("api_key_env", "api_key"))
    with pytest.raises(ConfigError) as error:
        load_config(path)
    assert "provider.api_key" in str(error.value)


def test_missing_required_section_is_reported(tmp_path: Path) -> None:
    path = write_config(tmp_path, MINIMAL.replace("budget:", "budgetting:"))
    with pytest.raises(ConfigError) as error:
        load_config(path)
    assert "budget" in str(error.value)
