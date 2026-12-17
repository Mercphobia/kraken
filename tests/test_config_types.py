"""Config type checking (docs/05-engine.md, R4).

TOML already knows the difference between `300`, `"300s"` and `true`, so the
loader does not have to guess. What it must still do is refuse a value whose
kind does not match the key, naming both.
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


def load(tmp_path: Path, text: str):
    path = tmp_path / "config.toml"
    path.write_text(text, encoding="utf-8")
    return load_config(path)


@pytest.mark.parametrize(
    "old, new, key",
    [
        ("timeout_s = 300", 'timeout_s = "300s"', "provider.timeout_s"),
        ("timeout_s = 300", "timeout_s = 1.5", "provider.timeout_s"),
        ("timeout_s = 300", "timeout_s = true", "provider.timeout_s"),
        ("timeout_s = 300", "timeout_s = -5", "provider.timeout_s"),
        ("timeout_s = 300", "timeout_s = 0", "provider.timeout_s"),
        ("stream = true", 'stream = "yes"', "provider.stream"),
        ("stream = true", "stream = 1", "provider.stream"),
        ('model = "some-model"', "model = 42", "provider.model"),
        ('model = "some-model"', 'model = ""', "provider.model"),
        ("journal_fsync = true", "journal_fsync = true\nallow = [1, 2]", "harness.allow"),
    ],
)
def test_wrong_value_kind_is_refused_with_the_key(
    tmp_path: Path, old: str, new: str, key: str
) -> None:
    text = MINIMAL.replace(old, new)
    with pytest.raises(ConfigError) as error:
        load(tmp_path, text)
    assert key in str(error.value)


def test_a_float_for_an_int_key_names_the_key(tmp_path: Path) -> None:
    # `tomllib` returns float for 1.5; the loader refuses the type before the
    # kind check and still names the key.
    with pytest.raises(ConfigError) as error:
        load(tmp_path, MINIMAL.replace("timeout_s = 300", "timeout_s = 1.5"))
    assert "provider.timeout_s" in str(error.value)


def test_required_values_are_reachable_by_kind(tmp_path: Path) -> None:
    config = load(tmp_path, MINIMAL)
    timeout = config.require("provider.timeout_s")
    assert isinstance(timeout, int) and not isinstance(timeout, bool)
    assert config.require("provider.stream") is True
    assert config.require("harness.approval") == "ask"


def test_require_names_the_missing_key(tmp_path: Path) -> None:
    config = load(tmp_path, MINIMAL)
    with pytest.raises(ConfigError) as error:
        config.require("provider.nope")
    assert "provider.nope" in str(error.value)


def test_unknown_key_of_a_known_shape_is_refused(tmp_path: Path) -> None:
    # v1 accepted keys nobody read yet. v2 refuses them by name: a typo must
    # not become a default.
    with pytest.raises(ConfigError) as error:
        load(tmp_path, MINIMAL.replace("stream = true", 'stream = true\nregion = "eu"'))
    assert "provider.region" in str(error.value)
