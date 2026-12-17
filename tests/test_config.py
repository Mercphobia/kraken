"""Config loader tests (docs/05-engine.md, R4).

The file is TOML and is parsed with `tomllib`. What this module tests is the
policy on top of the parser: the required key set, defaults for the optional
lists, rejection of unknown keys by name, and the closed vocabularies for the
mode fields.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from kraken.config import ConfigError, load_config

MINIMAL = """\
[provider]
base_url = "https://api.example.com/v1"
model = "some-model"
api_key_env = "KRAKEN_API_KEY"
timeout_s = 300
stream = true

[budget]
max_tokens_per_turn = 100000
max_tool_calls_per_turn = 40
max_wall_s_per_turn = 900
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


def write_config(tmp_path: Path, text: str) -> Path:
    path = tmp_path / "config.toml"
    path.write_text(text, encoding="utf-8")
    return path


def test_parses_the_full_key_set(tmp_path: Path) -> None:
    config = load_config(write_config(tmp_path, MINIMAL))
    assert config.get("provider.model") == "some-model"
    assert config.get("provider.timeout_s") == 300
    assert config.get("provider.stream") is True
    assert config.get("harness.sandbox") is False
    assert config.get("budget.max_tool_calls_per_turn") == 40
    assert config.get("budget.max_delegation_depth") == 3
    assert config.get("harness.approval_timeout_s") == 300
    assert config.get("harness.taint") == "on"
    assert config.get("agent.authority") == "act"


def test_optional_lists_default_to_empty(tmp_path: Path) -> None:
    # An allow-list nobody wrote has to be empty, not generous.
    config = load_config(write_config(tmp_path, MINIMAL))
    assert config.get("harness.allow") == []
    assert config.get("harness.tool_env") == []
    assert config.get("harness.redact_env") == []


def test_optional_lists_are_read_when_present(tmp_path: Path) -> None:
    text = MINIMAL.replace(
        "journal_fsync = true",
        'journal_fsync = true\nallow = ["git status", "git diff"]\nredact_env = ["MY_TOKEN"]',
    )
    config = load_config(write_config(tmp_path, text))
    assert config.get("harness.allow") == ["git status", "git diff"]
    assert config.get("harness.redact_env") == ["MY_TOKEN"]


def test_unknown_key_is_rejected_with_its_name(tmp_path: Path) -> None:
    text = MINIMAL.replace("journal_fsync = true", "journal_fsync = true\napprovall = \"auto\"")
    with pytest.raises(ConfigError) as error:
        load_config(write_config(tmp_path, text))
    assert "harness.approvall" in str(error.value)


def test_missing_required_key_is_rejected_with_its_name(tmp_path: Path) -> None:
    text = MINIMAL.replace("max_delegation_depth = 3\n", "")
    with pytest.raises(ConfigError) as error:
        load_config(write_config(tmp_path, text))
    assert "budget.max_delegation_depth" in str(error.value)


def test_missing_required_section_is_reported(tmp_path: Path) -> None:
    text = MINIMAL.replace("[budget]", "[budgetting]")
    with pytest.raises(ConfigError) as error:
        load_config(write_config(tmp_path, text))
    assert "budget" in str(error.value)


def test_env_var_overrides_home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    home = tmp_path / "custom"
    home.mkdir()
    (home / "config.toml").write_text(MINIMAL, encoding="utf-8")
    monkeypatch.setenv("KRAKEN_HOME", str(home))
    assert load_config().get("provider.model") == "some-model"


def test_missing_file_stops_with_the_searched_path(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("KRAKEN_HOME", str(tmp_path / "nope"))
    with pytest.raises(ConfigError) as error:
        load_config()
    assert "config.toml" in str(error.value)
    assert str(tmp_path / "nope") in str(error.value)


def test_invalid_toml_is_reported_as_such(tmp_path: Path) -> None:
    with pytest.raises(ConfigError) as error:
        load_config(write_config(tmp_path, "[provider\nbase_url = 1"))
    assert "not valid TOML" in str(error.value)


def test_three_level_nesting_is_rejected(tmp_path: Path) -> None:
    # Two levels is the whole format. A third level means the author expected
    # a shape this project does not have, so it stops instead of guessing.
    text = MINIMAL + "\n[deep]\ninner = { leaf = 1 }\n"
    with pytest.raises(ConfigError) as error:
        load_config(write_config(tmp_path, text))
    assert "nesting" in str(error.value)


def test_invalid_approval_mode_is_rejected(tmp_path: Path) -> None:
    text = MINIMAL.replace('approval = "ask"', 'approval = "maybe"')
    with pytest.raises(ConfigError) as error:
        load_config(write_config(tmp_path, text))
    assert "approval" in str(error.value)


def test_never_mode_is_gone(tmp_path: Path) -> None:
    # v1 had `never`, which behaved like `auto` and recorded a different story.
    # Two names for one behaviour is a trap, so the vocabulary has two modes.
    text = MINIMAL.replace('approval = "ask"', 'approval = "never"')
    with pytest.raises(ConfigError) as error:
        load_config(write_config(tmp_path, text))
    assert "approval" in str(error.value)


def test_invalid_taint_mode_is_rejected(tmp_path: Path) -> None:
    text = MINIMAL.replace('taint = "on"', 'taint = "maybe"')
    with pytest.raises(ConfigError) as error:
        load_config(write_config(tmp_path, text))
    assert "taint" in str(error.value)


def test_api_key_is_never_a_config_key(tmp_path: Path) -> None:
    # Storing the secret in the config would put it in the one file that gets
    # copied between machines; only the env var name is allowed.
    text = MINIMAL.replace('api_key_env = "KRAKEN_API_KEY"', 'api_key = "KRAKEN_API_KEY"')
    with pytest.raises(ConfigError) as error:
        load_config(write_config(tmp_path, text))
    assert "provider.api_key" in str(error.value)
