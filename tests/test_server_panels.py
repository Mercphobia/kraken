"""Server slash handlers: the panels' data source (docs/08-tui.md).

The TUI panels fetch on open: sessions, knowledge, identity, replay. These
tests drive the stdio server the way the client does and read the
slash.result events back: known commands answer with data, unknown ones
keep the honest error.
"""

from __future__ import annotations

import io
import json
from pathlib import Path

from kraken import wire
from kraken.clock import SystemClock
from kraken.knowledge import KnowledgeStore
from kraken.server import build_for_session
from kraken.session import SessionStore


def serve_one(tmp_path: Path, request: str) -> list[dict[str, object]]:
    out = io.StringIO()
    server = build_for_session("stdio", tmp_path, out, "0.1.0")
    server.handle(wire.parse_request(request))
    return [json.loads(line) for line in out.getvalue().splitlines() if line]


def slash(command: str, args: str = "") -> str:
    return json.dumps({"t": "slash", "command": command, "args": args})


def test_sessions_panel_lists_session_ids(tmp_path: Path) -> None:
    store = SessionStore(tmp_path / "sessions", SystemClock())
    first = store.create(cwd="/a")
    second = store.create(cwd="/b")
    events = serve_one(tmp_path, slash("sessions", "--json"))
    result = events[-1]
    assert result["ok"] is True
    listed = json.loads(result["stdout"])
    assert first.id in listed and second.id in listed


def test_knowledge_panel_returns_live_claims_only(tmp_path: Path) -> None:
    store = KnowledgeStore(tmp_path / "knowledge.json", SystemClock())
    kept = store.add("kept claim", source="test", session="s")
    gone = store.add("retracted claim", source="test", session="s")
    store.retract(gone.id, "no longer true")
    events = serve_one(tmp_path, slash("knowledge", "--json"))
    result = events[-1]
    assert result["ok"] is True
    claims = json.loads(result["stdout"])
    assert [claim["text"] for claim in claims] == ["kept claim"]
    assert claims[0]["id"] == kept.id


def test_identity_panel_reports_absence_without_error(tmp_path: Path) -> None:
    events = serve_one(tmp_path, slash("identity", "--json"))
    result = events[-1]
    assert result["ok"] is True
    assert json.loads(result["stdout"])["present"] is False


def test_identity_panel_returns_lines_when_present(tmp_path: Path) -> None:
    (tmp_path / "IDENTITY.md").write_text("be direct\nbe brief\n", encoding="utf-8")
    events = serve_one(tmp_path, slash("identity", "--json"))
    result = events[-1]
    assert result["ok"] is True
    assert json.loads(result["stdout"]) == ["be direct", "be brief"]


def test_replay_panel_summarizes_the_current_session(tmp_path: Path) -> None:
    store = SessionStore(tmp_path / "sessions", SystemClock())
    session = store.create(cwd="/a")
    journal = store.journal_for(session.id)
    journal.append("turn.start", {"turn": "t1", "parent_turn": None, "prompt": "hi"})
    journal.append("turn.end", {"turn": "t1", "answer": "hello", "reason": "stop"})
    out = io.StringIO()
    server = build_for_session(session.id, tmp_path, out, "0.1.0")
    server.handle(wire.parse_request(slash("replay", "--summary")))
    events = [json.loads(line) for line in out.getvalue().splitlines() if line]
    result = events[-1]
    assert result["ok"] is True
    assert "turns: 1" in result["stdout"]


def test_unknown_slash_command_still_errors(tmp_path: Path) -> None:
    events = serve_one(tmp_path, slash("bogus"))
    result = events[-1]
    assert result["ok"] is False
    assert "unknown slash command" in result["stderr"]


def test_files_slash_lists_workspace_paths_skipping_dependency_trees(
    tmp_path: Path, monkeypatch
) -> None:
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "main.ts").write_text("x", encoding="utf-8")
    (tmp_path / "README.md").write_text("r", encoding="utf-8")
    (tmp_path / ".git").mkdir()
    (tmp_path / ".git" / "HEAD").write_text("ref", encoding="utf-8")
    (tmp_path / "node_modules" / "pkg").mkdir(parents=True)
    (tmp_path / "node_modules" / "pkg" / "index.js").write_text("x", encoding="utf-8")
    monkeypatch.chdir(tmp_path)

    events = serve_one(tmp_path, slash("files", ""))
    result = events[-1]
    assert result["ok"] is True
    listed = json.loads(result["stdout"])
    assert "src/main.ts" in listed
    assert "README.md" in listed
    assert not any(path.startswith(".git") or path.startswith("node_modules") for path in listed)

    filtered = json.loads(serve_one(tmp_path, slash("files", "rdme"))[-1]["stdout"])
    assert filtered == ["README.md"]
