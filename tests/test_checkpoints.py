"""Checkpoints: write/edit snapshots and the /undo slash."""

from __future__ import annotations

import json
import stat
from pathlib import Path

import pytest

from kraken import checkpoints, server as server_mod
from kraken.clock import FixedClock
from kraken.config import load_config
from kraken.harness import approval, audit
from kraken.harness.wiring import AuditedTools
from kraken.journal import Journal
from kraken.provider import ToolCall
from kraken.tools import ToolSpec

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
approval = "auto"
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

WRITE_SPEC = ToolSpec(
    name="write",
    description="Write a file.",
    effects=frozenset({"write"}),
    risk="write",
    reversible=True,
    schema={"type": "object", "properties": {"path": {"type": "string"}, "content": {"type": "string"}}},
    impl="rust",
)


def ok_binary(tmp_path: Path) -> Path:
    payload = json.dumps({"ok": True, "text": "written", "meta": {}})
    path = tmp_path / "fake-tools"
    path.write_text(f"#!/bin/sh\nprintf '%s' '{payload}'\n", encoding="utf-8")
    path.chmod(path.stat().st_mode | stat.S_IXUSR)
    return path


def test_snapshot_restore_round_trip_and_pop(tmp_path: Path) -> None:
    home = tmp_path / "kh"
    target = tmp_path / "a.txt"
    target.write_bytes(b"old bytes")
    checkpoints.snapshot(home, "s1", tool="write", call_id="c1", path=target)
    target.write_bytes(b"new bytes")

    restored = checkpoints.restore_last(home, "s1")
    assert restored is not None and restored["call_id"] == "c1"
    assert target.read_bytes() == b"old bytes"
    assert checkpoints.restore_last(home, "s1") is None
    assert checkpoints.read_all(home, "s1") == []


def test_a_created_file_is_removed_on_undo(tmp_path: Path) -> None:
    home = tmp_path / "kh"
    target = tmp_path / "fresh.txt"
    checkpoints.snapshot(home, "s1", tool="write", call_id="c1", path=target)
    target.write_bytes(b"created")
    restored = checkpoints.restore_last(home, "s1")
    assert restored is not None and restored["existed"] is False
    assert not target.exists()


def test_write_tool_call_snapshots_and_undo_restores(tmp_path: Path) -> None:
    home = tmp_path / "kh"
    home.mkdir()
    (home / "config.toml").write_text(BASE, encoding="utf-8")
    workspace = tmp_path / "repo"
    workspace.mkdir()
    target = workspace / "a.txt"
    target.write_text("before", encoding="utf-8")
    clock = FixedClock(1_700_000_000_000)
    journal = Journal(home / "sessions" / "s1.ndjson", clock, session="s1")
    tools = AuditedTools(
        audit.Audit(journal, clock),
        mode=approval.Mode.WILD,
        specs={"write": WRITE_SPEC},
        binary=ok_binary(tmp_path),
        home=home,
        workspace=workspace,
        snapshots=bool(load_config(home / "config.toml").get("harness.checkpoints")),
    )
    outcome = tools(ToolCall(id="c1", name="write", arguments={"path": "a.txt", "content": "after"}))
    assert outcome.ok is True
    records = checkpoints.read_all(home, "s1")
    assert len(records) == 1 and records[0]["call_id"] == "c1"
    assert records[0]["path"].endswith("a.txt")
    # The tool was a fake, so the file still says "before"; restore keeps it.
    checkpoints.restore_last(home, "s1")
    assert target.read_text(encoding="utf-8") == "before"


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


def drive(tmp_path: Path, home: Path, command: str, args: str = "") -> list[dict[str, object]]:
    sink = _Sink()
    srv = server_mod.StdioServer(
        session="s1",
        store=server_mod.SessionStore(tmp_path / "sessions", server_mod.SystemClock()),
        out=sink,
        model="m",
        version="0.1.0",
        home=home,
    )
    line = json.dumps({"t": "slash", "command": command, "args": args})
    assert srv.serve(iter([line])) == 0
    return sink.events()


def test_undo_slash_restores_and_journals(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    home = tmp_path / "kh"
    home.mkdir()
    (home / "config.toml").write_text(BASE, encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("KRAKEN_PROVIDER", "echo")
    target = tmp_path / "note.txt"
    target.write_text("before", encoding="utf-8")
    checkpoints.snapshot(home, "s1", tool="edit", call_id="c9", path=target)
    target.write_text("after", encoding="utf-8")

    events = drive(tmp_path, home, "undo")
    result = next(event for event in events if event["t"] == "slash.result")
    assert result["ok"] is True and "restored" in str(result["stdout"])
    assert target.read_text(encoding="utf-8") == "before"
    # build_loop keeps its journal under home/sessions (the server's store
    # object is a different root in this test).
    journal = home / "sessions" / "s1.ndjson"
    kinds = [json.loads(line)["kind"] for line in journal.read_text(encoding="utf-8").splitlines() if line.strip()]
    assert "checkpoint.restore" in kinds

    events = drive(tmp_path, home, "undo")
    result = next(event for event in events if event["t"] == "slash.result")
    assert result["ok"] is False and "no checkpoint" in str(result["stderr"])


def test_checkpoints_config_defaults_on(tmp_path: Path) -> None:
    home = tmp_path / "kh"
    home.mkdir()
    (home / "config.toml").write_text(BASE, encoding="utf-8")
    assert load_config(home / "config.toml").get("harness.checkpoints") is True
