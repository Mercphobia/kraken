"""Plan mode, custom slash commands, and the /commands list."""

from __future__ import annotations

import json
import stat
from pathlib import Path

import pytest

from kraken import server as server_mod
from kraken.clock import FixedClock
from kraken.harness import approval, audit
from kraken.harness.wiring import AuditedTools
from kraken.journal import Journal
from kraken.provider import ToolCall
from kraken.tools import ToolSpec

READ = ToolSpec(
    name="read",
    description="Read a file.",
    effects=frozenset({"read"}),
    risk="read",
    reversible=True,
    schema={"type": "object", "properties": {"path": {"type": "string"}}},
    impl="rust",
)

WRITE = ToolSpec(
    name="write",
    description="Write a file.",
    effects=frozenset({"write"}),
    risk="write",
    reversible=True,
    schema={"type": "object", "properties": {"path": {"type": "string"}}},
    impl="rust",
)

BASE = """\
[provider]
base_url = "https://api.example.test/v1"
model = "gpt-test"
api_key_env = "TEST_KEY"
timeout_s = 5
stream = true
retries = 0

[budget]
max_tokens_per_turn = 120000
max_tool_calls_per_turn = 40
max_wall_s_per_turn = 900
max_delegation_depth = 3

[harness]
approval = "plan"
approval_timeout_s = 300
taint = "on"
sandbox = false
journal_fsync = true

[tui]
theme = "dark"

[agent]
identity_file = "IDENTITY.md"
authority = "unrestricted"
style = "terse"
"""


def ok_binary(tmp_path: Path, text: str) -> Path:
    payload = json.dumps({"ok": True, "text": text, "meta": {}})
    path = tmp_path / "fake-tools"
    path.write_text(f"#!/bin/sh\nprintf '%s' '{payload}'\n", encoding="utf-8")
    path.chmod(path.stat().st_mode | stat.S_IXUSR)
    return path


# ------------------------------------------------------------------ plan mode


def test_plan_mode_runs_reads_and_skips_effectful_calls(tmp_path: Path) -> None:
    clock = FixedClock(1_700_000_000_000)
    journal = Journal(tmp_path / "s.ndjson", clock, session="s")
    asked: list[str] = []
    tools = AuditedTools(
        audit.Audit(journal, clock),
        mode=approval.Mode.PLAN,
        approver=lambda request, summary: asked.append(summary) or "approve",
        specs={"read": READ, "write": WRITE},
        binary=ok_binary(tmp_path, "contents"),
        home=tmp_path,
        workspace=tmp_path,
    )
    read = tools(ToolCall(id="c1", name="read", arguments={"path": "a"}))
    assert read.ok is True and read.text == "contents"
    write = tools(ToolCall(id="c2", name="write", arguments={"path": "a"}))
    assert write.ok is False
    assert "plan mode runs read-only tools only" in write.text
    assert asked == []
    skipped = next(r for r in journal.read_all() if r.kind == "tool.skipped")
    assert skipped.payload["reason"] == "plan_mode"
    decisions = [r for r in journal.read_all() if r.kind == "approval.decision"]
    assert any(r.payload["reason"] == "plan_mode" and r.payload["allowed"] is False for r in decisions)


def test_config_accepts_plan_and_doctor_reports_it(tmp_path: Path) -> None:
    from kraken import doctor
    from kraken.config import load_config

    home = tmp_path / "kh"
    home.mkdir()
    (home / "config.toml").write_text(BASE, encoding="utf-8")
    assert load_config(home / "config.toml").get("harness.approval") == "plan"
    report = doctor.run(tmp_path, home=home)
    check = report.get("approval")
    assert check is not None and check.status == "plan" and "read-only" in check.detail


# ------------------------------------------------------------------ custom slash commands


class _Sink:
    def __init__(self) -> None:
        self.text = ""

    def write(self, chunk: str) -> int:
        self.text += chunk
        return len(chunk)

    def flush(self) -> None:
        return None

    def events(self) -> list[dict[str, object]]:
        return [json.loads(line) for line in self.text.splitlines() if line.strip()]


def drive(tmp_path: Path, home: Path, commands: list[dict[str, object]]) -> list[dict[str, object]]:
    sink = _Sink()
    srv = server_mod.StdioServer(
        session="s1",
        store=server_mod.SessionStore(tmp_path / "sessions", server_mod.SystemClock()),
        out=sink,
        model="m",
        version="0.1.0",
        home=home,
    )
    lines = [json.dumps(command) for command in commands]
    assert srv.serve(iter(lines)) == 0
    return sink.events()


def test_a_workspace_command_becomes_a_prompt_turn(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    home = tmp_path / "kh"
    home.mkdir()
    (home / "config.toml").write_text(BASE, encoding="utf-8")
    workspace = tmp_path / "repo"
    commands = workspace / ".kraken" / "commands"
    commands.mkdir(parents=True)
    (commands / "review.md").write_text("Review $ARGUMENTS with extra care.\n", encoding="utf-8")
    monkeypatch.chdir(workspace)
    monkeypatch.setenv("KRAKEN_PROVIDER", "echo")
    events = drive(
        tmp_path, home, [{"t": "slash", "command": "review", "args": "src/app.py"}]
    )
    kinds = [event["t"] for event in events]
    assert "slash.result" in kinds
    result = next(event for event in events if event["t"] == "slash.result")
    assert result["ok"] is True and "command: review" in str(result["stdout"])
    start = next(event for event in events if event["t"] == "turn.start")
    assert start["prompt"] == "Review src/app.py with extra care."
    end = next(event for event in events if event["t"] == "turn.end")
    assert end["answer"] == "Review src/app.py with extra care."


def test_the_commands_slash_lists_workspace_commands(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    home = tmp_path / "kh"
    home.mkdir()
    (home / "config.toml").write_text(BASE, encoding="utf-8")
    workspace = tmp_path / "repo"
    commands = workspace / ".kraken" / "commands"
    commands.mkdir(parents=True)
    (commands / "review.md").write_text("Review it", encoding="utf-8")
    (commands / "deploy.md").write_text("Deploy it", encoding="utf-8")
    (commands / "not a slug.md").write_text("ignored", encoding="utf-8")
    monkeypatch.chdir(workspace)
    events = drive(tmp_path, home, [{"t": "slash", "command": "commands"}])
    result = next(event for event in events if event["t"] == "slash.result")
    assert result["ok"] is True
    assert sorted(str(result["stdout"]).splitlines()) == ["/deploy", "/review"]

    # An unknown command that is not a file keeps the honest error.
    events = drive(tmp_path, home, [{"t": "slash", "command": "nope"}])
    result = next(event for event in events if event["t"] == "slash.result")
    assert result["ok"] is False and "unknown slash command" in str(result["stderr"])


def test_allow_slash_persists_an_exact_command(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    home = tmp_path / "kh"
    home.mkdir()
    (home / "config.toml").write_text(BASE, encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("KRAKEN_PROVIDER", "echo")
    events = drive(tmp_path, home, [{"t": "slash", "command": "allow", "args": "git status"}])
    result = next(event for event in events if event["t"] == "slash.result")
    assert result["ok"] is True and "added" in str(result["stdout"])
    from kraken.config import load_config

    assert load_config(home / "config.toml").get("harness.allow") == ["git status"]
    text = (home / "config.toml").read_text(encoding="utf-8")
    assert 'allow = ["git status"]' in text

    events = drive(tmp_path, home, [{"t": "slash", "command": "allow", "args": "git status"}])
    result = next(event for event in events if event["t"] == "slash.result")
    assert "already allowed" in str(result["stdout"])

    events = drive(tmp_path, home, [{"t": "slash", "command": "allow", "args": ""}])
    result = next(event for event in events if event["t"] == "slash.result")
    assert result["ok"] is False and result["code"] == 2


# ------------------------------------------------------------------ hooks


def test_hooks_listen_and_record(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from kraken.config import load_config
    from kraken.provider import EchoProvider, Reply
    from kraken.runner import build_loop

    home = tmp_path / "kh"
    home.mkdir()
    log = tmp_path / "hook.log"
    text = BASE.replace(
        "journal_fsync = true",
        f'journal_fsync = true\n\n[hooks]\nafter_tool = "cat >> {log}"\nafter_turn = "cat >> {log}"',
    )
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
    events = [json.loads(line) for line in log.read_text(encoding="utf-8").splitlines()]
    tool_event = next(event for event in events if event["event"] == "tool")
    assert tool_event["tool"] == "read" and "contents" in tool_event["text"]
    turn_event = next(event for event in events if event["event"] == "turn")
    assert turn_event["answer"] == "done" and turn_event["reason"] == "stop"
    kinds = [record.kind for record in journal.read_all()]
    assert kinds.count("hook.run") >= 2


def test_a_failing_hook_is_recorded_and_ignored(tmp_path: Path) -> None:
    from kraken import hooks
    from kraken.clock import FixedClock
    from kraken.journal import Journal

    journal = Journal(tmp_path / "s.ndjson", FixedClock(1_700_000_000_000), session="s")
    assert hooks.run_hook("exit 3", {"event": "turn"}, journal) is False
    record = next(r for r in journal.read_all() if r.kind == "hook.run")
    assert record.payload["ok"] is False and record.payload["event"] == "turn"


# ------------------------------------------------------------------ /mode and /init


def test_mode_slash_switches_the_approval_mode(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    home = tmp_path / "kh"
    home.mkdir()
    (home / "config.toml").write_text(BASE.replace('approval = "plan"', 'approval = "ask"'), encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("KRAKEN_PROVIDER", "echo")
    events = drive(tmp_path, home, [{"t": "slash", "command": "mode", "args": "plan"}])
    result = next(event for event in events if event["t"] == "slash.result")
    assert result["ok"] is True and "ask -> plan" in str(result["stdout"])
    kinds: list[str] = []
    for path in (home / "sessions").glob("*.ndjson"):
        for line in path.read_text(encoding="utf-8").splitlines():
            if line.strip():
                kinds.append(str(json.loads(line)["kind"]))
    assert "approval.mode" in kinds
    events = drive(tmp_path, home, [{"t": "slash", "command": "mode", "args": "bogus"}])
    result = next(event for event in events if event["t"] == "slash.result")
    assert result["ok"] is False and result["code"] == 2


def test_init_slash_writes_agents_md_from_detected_files(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    home = tmp_path / "kh"
    home.mkdir()
    (home / "config.toml").write_text(BASE, encoding="utf-8")
    workspace = tmp_path / "repo"
    workspace.mkdir()
    (workspace / "pyproject.toml").write_text("[project]\nname = 'x'\n", encoding="utf-8")
    (workspace / "package.json").write_text("{}", encoding="utf-8")
    monkeypatch.chdir(workspace)
    events = drive(tmp_path, home, [{"t": "slash", "command": "init"}])
    result = next(event for event in events if event["t"] == "slash.result")
    assert result["ok"] is True
    written = workspace / "AGENTS.md"
    assert written.exists()
    text = written.read_text(encoding="utf-8")
    assert "pytest" in text and "npm test" in text and "## Build and test" in text
    assert "go" not in text.split("## Conventions")[0].replace("google", "")

    events = drive(tmp_path, home, [{"t": "slash", "command": "init"}])
    result = next(event for event in events if event["t"] == "slash.result")
    assert result["ok"] is False and "already exists" in str(result["stderr"])
