"""Named lifecycle hook events (docs/22): observational, never a veto."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from kraken import hooks
from kraken.clock import FixedClock
from kraken.journal import Journal
from kraken.provider import EchoProvider, Reply, ToolCall


def _journal(tmp_path: Path) -> Journal:
    return Journal(tmp_path / "s.ndjson", FixedClock(1_700_000_000_000), session="s")


def test_handlers_for_splits_command_and_http() -> None:
    handlers = hooks.handlers_for("Stop", ["echo hi", "https://example.test/hook"])
    assert [h.kind for h in handlers] == ["command", "http"]
    assert all(h.event == "Stop" for h in handlers)
    assert hooks.handlers_for("Stop", "") == ()


def test_event_bus_runs_command_and_records(tmp_path: Path) -> None:
    journal = _journal(tmp_path)
    out = tmp_path / "events.log"
    bus = hooks.EventBus(journal, hooks.handlers_for("PreToolUse", f"cat >> {out}"))
    bus.emit("PreToolUse", {"tool": "read", "call_id": "c1"})
    line = json.loads(out.read_text(encoding="utf-8").splitlines()[0])
    assert line["event"] == "PreToolUse"
    assert line["tool"] == "read" and line["call_id"] == "c1"
    record = next(r for r in journal.read_all() if r.kind == "hook.run")
    assert record.payload == {
        "event": "PreToolUse",
        "kind": "command",
        "ok": True,
        "ms": record.payload["ms"],
    }


def test_event_bus_failure_is_recorded_not_raised(tmp_path: Path) -> None:
    journal = _journal(tmp_path)
    bus = hooks.EventBus(journal, hooks.handlers_for("Stop", "exit 3"))
    bus.emit("Stop", {"turn": "t1"})
    record = next(r for r in journal.read_all() if r.kind == "hook.run")
    assert record.payload["ok"] is False and record.payload["event"] == "Stop"


def test_unknown_event_is_refused(tmp_path: Path) -> None:
    bus = hooks.EventBus(_journal(tmp_path))
    with pytest.raises(ValueError, match="unknown event"):
        bus.emit("NotAnEvent", {})


def test_legacy_config_names_map_to_events(tmp_path: Path) -> None:
    journal = _journal(tmp_path)
    config = {"hooks.after_tool": "true", "hooks.after_turn": "true"}
    bus = hooks.bus_for(journal, config=config)
    assert bus.has("PostToolUse") and bus.has("Stop")
    assert not bus.has("PreToolUse")


def test_plugin_manifest_accepts_named_and_legacy_events(tmp_path: Path) -> None:
    from kraken.plugins import PluginError, hook_commands, load_plugins

    home = tmp_path / "home"
    plugin = home / "plugins" / "audit"
    plugin.mkdir(parents=True)
    (plugin / "plugin.json").write_text(
        json.dumps(
            {
                "name": "audit",
                "hooks": {"UserPromptSubmit": "true", "after_tool": "true"},
            }
        ),
        encoding="utf-8",
    )
    assert [p.name for p in load_plugins(home)] == ["audit"]
    assert hook_commands(home, "UserPromptSubmit") == ("true",)
    assert hook_commands(home, "after_tool") == ("true",)
    assert hook_commands(home, "PostToolUse") == ("true",)

    broken = home / "plugins" / "bad"
    broken.mkdir()
    (broken / "plugin.json").write_text(
        json.dumps({"name": "bad", "hooks": {"NoSuchEvent": "true"}}), encoding="utf-8"
    )
    with pytest.raises(PluginError, match="unknown hook event"):
        from kraken.plugins import read_manifest

        read_manifest(broken)


BASE = """\
[provider]
base_url = "https://api.example.test/v1"
model = "gpt-test"
api_key_env = "TEST_KEY"
timeout_s = 5
stream = true

[budget]
max_tokens_per_turn = 120000
max_tool_calls_per_turn = 40
max_wall_s_per_turn = 900
max_delegation_depth = 3

[harness]
approval = "auto"
approval_timeout_s = 300
taint = "on"
sandbox = false
journal_fsync = true

[tui]
theme = "default"

[agent]
identity_file = "IDENTITY.md"
authority = "x"
style = "x"
"""


def test_loop_emits_named_turn_and_tool_events(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from kraken.config import load_config
    from kraken.runner import build_loop

    home = tmp_path / "kh"
    home.mkdir()
    log = tmp_path / "hook.log"
    events = ("UserPromptSubmit", "PreToolUse", "PostToolUse", "Stop")
    block = "\n".join(f'{name} = "cat >> {log}"' for name in events)
    text = BASE + f"\n[hooks]\n{block}\n"
    (home / "config.toml").write_text(text, encoding="utf-8")
    workspace = tmp_path / "repo"
    workspace.mkdir()
    (workspace / "a.txt").write_text("contents", encoding="utf-8")
    monkeypatch.chdir(workspace)
    script = [
        Reply(text="", tool_calls=[ToolCall(id="c1", name="read", arguments={"path": "a.txt"})]),
        Reply(text="done"),
    ]
    loop, journal = build_loop(
        load_config(home / "config.toml"),
        home,
        provider=EchoProvider(script),
        env={},
        approver=lambda request, summary: "approve",
    )
    result = loop.run("go")
    assert result.answer == "done"
    seen = [json.loads(line)["event"] for line in log.read_text(encoding="utf-8").splitlines()]
    assert seen.count("UserPromptSubmit") == 1
    assert seen.count("PreToolUse") == 1 and seen.count("PostToolUse") == 1
    assert seen.count("Stop") == 1
    # The hook is observation only: no decision changed and no call was skipped.
    hook_records = [r for r in journal.read_all() if r.kind == "hook.run"]
    assert hook_records and all(r.payload["ok"] is True for r in hook_records)


def test_loop_emits_stopfailure_on_budget(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from kraken.config import load_config
    from kraken.runner import build_loop

    home = tmp_path / "kh"
    home.mkdir()
    log = tmp_path / "stop.log"
    text = BASE.replace("max_tool_calls_per_turn = 40", "max_tool_calls_per_turn = 1")
    text += f'\n[hooks]\nStopFailure = "cat >> {log}"\n'
    (home / "config.toml").write_text(text, encoding="utf-8")
    workspace = tmp_path / "repo"
    workspace.mkdir()
    (workspace / "a.txt").write_text("contents", encoding="utf-8")
    monkeypatch.chdir(workspace)
    script = [
        Reply(text="", tool_calls=[ToolCall(id="c1", name="read", arguments={"path": "a.txt"})]),
        Reply(text="", tool_calls=[ToolCall(id="c2", name="read", arguments={"path": "a.txt"})]),
        Reply(text="done"),
    ]
    loop, _journal = build_loop(
        load_config(home / "config.toml"),
        home,
        provider=EchoProvider(script),
        env={},
        approver=lambda request, summary: "approve",
    )
    result = loop.run("go")
    assert result.reason == "budget"
    payload = json.loads(log.read_text(encoding="utf-8").splitlines()[0])
    assert payload["event"] == "StopFailure" and payload["reason"] == "budget"
