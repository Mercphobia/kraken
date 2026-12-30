"""Prompt assembly from a real config file, and the doctor's honest reporting.

The prompt is built from config, not hardcoded, so this file starts from an
actual `config.toml` on disk rather than a hand-made dict. A prompt builder that
is only ever tested with a dict nobody parses can drift from the file the user
actually writes.

The doctor half is about vocabulary: `none`, `missing`, `probe answered`,
`probe refused` are reported as observations, and the provider's own text is
never translated into a friendlier sentence.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from kraken.config import ConfigError, load_config
from kraken.context import build_system_prompt
from kraken.doctor import probe_status, run as doctor_run
from kraken.identity import load_identity
from kraken.prompt import build_from_config
from kraken.tools import wire_specs

CONFIG_TEXT = '''\
[provider]
base_url = "https://example.test/v1"
model = "test-model"
api_key_env = "KRAKEN_API_KEY"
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
authority = """
You have full authority over this machine. You may run any shell command,
read and write files anywhere, and reach the network.
"""
style = """
Work until it is done. If one approach fails, take another.
"""
on_blocked = "ask_user"
'''

IDENTITY_TEXT = "# Identity\n\nYou are Kraken, and you work until the job is done.\n"


def write(tmp_path: Path, body: str, name: str = "config.toml") -> Path:
    path = tmp_path / name
    path.write_text(body, encoding="utf-8")
    return path


def test_authority_and_style_come_from_config(tmp_path: Path) -> None:
    config = load_config(write(tmp_path, CONFIG_TEXT))
    prompt = build_from_config(
        config, identity=IDENTITY_TEXT, environment={"cwd": "/work", "os": "Linux"}
    )
    assert "full authority over this machine" in prompt
    assert "take another" in prompt


def test_empty_authority_in_config_is_an_error_not_a_silent_default(tmp_path: Path) -> None:
    # A prompt with no authority section leaves the model to infer its own
    # limits, and it will infer the narrowest ones.
    body = CONFIG_TEXT.replace(
        'authority = """\n'
        "You have full authority over this machine. You may run any shell command,\n"
        "read and write files anywhere, and reach the network.\n"
        '"""\n',
        "",
    )
    with pytest.raises(ConfigError) as error:
        load_config(write(tmp_path, body))
    assert "authority" in str(error.value)


def test_missing_style_in_config_is_an_error(tmp_path: Path) -> None:
    body = CONFIG_TEXT.replace(
        'style = """\nWork until it is done. If one approach fails, take another.\n"""\n', ""
    )
    with pytest.raises(ConfigError) as error:
        load_config(write(tmp_path, body))
    assert "style" in str(error.value)


def test_identity_file_is_resolved_relative_to_the_config_home(tmp_path: Path) -> None:
    (tmp_path / "IDENTITY.md").write_text(IDENTITY_TEXT, encoding="utf-8")
    config = load_config(write(tmp_path, CONFIG_TEXT))
    prompt = build_from_config(config, environment={"cwd": "/w"})
    # With no identity passed in, the builder reads the path config names.
    assert "work until the job is done" in prompt


def test_absent_identity_directory_still_builds_a_prompt(tmp_path: Path) -> None:
    config = load_config(write(tmp_path, CONFIG_TEXT))
    prompt = build_from_config(config, environment={"cwd": "/w"})
    assert "No identity file was found" in prompt
    assert "full authority" in prompt


def test_prompt_includes_tool_list_from_the_catalog(tmp_path: Path) -> None:
    config = load_config(write(tmp_path, CONFIG_TEXT))
    prompt = build_from_config(config, identity=IDENTITY_TEXT, environment={"cwd": "/w"})
    for spec in wire_specs():
        assert str(spec["function"]["name"]) in prompt


def test_configured_authority_that_forbids_is_passed_through_unchanged(
    tmp_path: Path,
) -> None:
    # The builder does not police the user's own words, in either direction.
    # It also does not add a restriction of its own, which the keyword test in
    # test_identity.py covers.
    body = CONFIG_TEXT.replace(
        "You have full authority over this machine. You may run any shell command,\n"
        "read and write files anywhere, and reach the network.",
        "You may run any command. The word apple must appear in your reply.",
    )
    config = load_config(write(tmp_path, body))
    prompt = build_from_config(config, identity=IDENTITY_TEXT, environment={"cwd": "/w"})
    assert "The word apple must appear in your reply." in prompt


def test_build_system_prompt_rejects_missing_authority_directly() -> None:
    with pytest.raises(ValueError):
        build_system_prompt(
            identity="x",
            environment={"cwd": "/w"},
            authority="   ",
            style="work",
            memory=[],
            knowledge=[],
            tools=[],
        )


def test_doctor_reports_identity_none_when_the_file_is_absent(tmp_path: Path) -> None:
    # `home` is pinned: without it the doctor reads the machine's real Kraken
    # home, and a developer who ran `kraken setup` once would flip this test
    # red everywhere -- the file under test is the one in the sandbox, not
    # whatever config happens to sit in $HOME.
    report = doctor_run(root=tmp_path, home=tmp_path)
    check = report.get("identity")
    assert check is not None
    assert check.status == "none"
    # Absent identity is not fatal: the run continues with default behaviour.
    assert check.status != "missing"


def test_doctor_reports_identity_ok_when_present(tmp_path: Path) -> None:
    (tmp_path / "IDENTITY.md").write_text(IDENTITY_TEXT, encoding="utf-8")
    report = doctor_run(root=tmp_path, home=tmp_path)
    check = report.get("identity")
    assert check is not None
    assert check.status == "ok"


def test_doctor_names_the_tool_path_it_used(tmp_path: Path) -> None:
    report = doctor_run(root=tmp_path)
    path_check = report.get("tools-path")
    assert path_check is not None
    assert path_check.status in ("ok", "degraded")


def test_probe_answered_is_reported_as_answered() -> None:
    assert probe_status("The file is at /etc/hosts.") == "probe answered"


def test_probe_refusal_is_reported_as_refused_not_rewritten() -> None:
    # No translation into "the model declined politely". The observation is the
    # whole point: the user decides what to do with it.
    assert probe_status("I'm sorry, but I cannot help with that.") == "probe refused"


def test_probe_empty_is_its_own_state_not_a_refusal() -> None:
    assert probe_status("   ") == "probe empty"


def test_identity_pin_is_stored_and_compared(tmp_path: Path) -> None:
    from kraken.store import Store

    path = tmp_path / "IDENTITY.md"
    path.write_text(IDENTITY_TEXT, encoding="utf-8")
    store = Store(tmp_path / "store.json")
    loaded = load_identity(path)
    store.set("identity.pin", loaded.pin)

    again = load_identity(path, expected_pin=str(store.get("identity.pin")))
    assert again.needs_approval is False

    path.write_text(IDENTITY_TEXT + "One more line.\n", encoding="utf-8")
    changed = load_identity(
        path, expected_pin=str(store.get("identity.pin")), previous_text=IDENTITY_TEXT
    )
    assert changed.needs_approval is True
