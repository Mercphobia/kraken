"""The stdio server, exercised through a pipe rather than through its methods.

Calling `handle()` directly would test a function. The claim in the milestone is
that a client can spawn this and get a session, so the tests run lines through
`serve()` and parse the text that would have gone over the pipe.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import IO

import pytest

from kraken import server, wire


class Sink(IO[str]):
    """Stands in for stdout, keeping the exact bytes a client would receive.

    `IO[str]` is abstract; the read methods are stubs that raise, because a sink
    that silently returned "" on read would let a future change read from the
    wrong half of the wire without noticing.
    """

    def __init__(self) -> None:
        self.chunks: list[str] = []

    def readable(self) -> bool:
        return False

    def writable(self) -> bool:
        return True

    def seekable(self) -> bool:
        return False

    def read(self, size: int = -1) -> str:
        raise OSError("Sink is write-only")

    def readline(self, size: int = -1) -> str:
        raise OSError("Sink is write-only")

    def write(self, text: str) -> int:
        self.chunks.append(text)
        return len(text)

    def flush(self) -> None:
        return None

    @property
    def text(self) -> str:
        return "".join(self.chunks)

    def events(self) -> list[dict[str, object]]:
        return [json.loads(line) for line in self.text.splitlines() if line.strip()]


def run(lines: list[str], tmp_path: Path, session: str = "s1") -> list[dict[str, object]]:
    sink = Sink()
    srv = server.StdioServer(
        session=session,
        store=server.SessionStore(tmp_path / "sessions", server.SystemClock()),
        out=sink,
        model="m",
        version="0.1.0",
    )
    assert srv.serve(iter(lines)) == 0
    return sink.events()


def test_first_event_is_ready_with_a_version(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("KRAKEN_HOME", str(tmp_path / "empty"))
    events = run([], tmp_path)
    assert events[0]["t"] == "ready"
    assert events[0]["version"] == "0.1.0"
    assert events[0]["session"] == "s1"


def test_a_prompt_produces_start_and_end_even_when_the_engine_is_not_wired(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("KRAKEN_HOME", str(tmp_path / "empty"))
    events = run([json.dumps({"t": "prompt", "text": "hi"})], tmp_path)
    kinds = [event["t"] for event in events]
    # A prompt with no reply is the failure that reads as "still thinking".
    assert "error" in kinds
    assert kinds[-1] == "turn.end"
    turn_starts = [event for event in events if event["t"] == "turn.start"]
    assert turn_starts[0]["prompt"] == "hi"


def test_a_broken_line_reports_an_error_and_the_session_continues(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("KRAKEN_HOME", str(tmp_path / "empty"))
    events = run(["not json", json.dumps({"t": "cancel"})], tmp_path)
    errors = [event for event in events if event["t"] == "error"]
    assert errors, "a malformed line must not be swallowed"
    # Filtered by `where`: the missing-config notice is a different failure and
    # ordering between the two is not what this test is about.
    wire_errors = [event for event in errors if event["where"] == "wire"]
    assert wire_errors, "the malformed line produced no wire error"
    # The loop kept going, so the cancel after it was handled too.
    assert any(event["where"] == "engine" for event in errors)


def test_shutdown_stops_the_loop_without_processing_more(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("KRAKEN_HOME", str(tmp_path / "empty"))
    events = run(
        [json.dumps({"t": "shutdown"}), json.dumps({"t": "prompt", "text": "ignored"})],
        tmp_path,
    )
    assert not [event for event in events if event["t"] == "turn.start"]


def test_an_unknown_slash_command_is_answered_not_ignored(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("KRAKEN_HOME", str(tmp_path / "empty"))
    events = run([json.dumps({"t": "slash", "command": "nope"})], tmp_path)
    results = [event for event in events if event["t"] == "slash.result"]
    assert results, "a slash request always gets exactly one result"
    assert results[0]["ok"] is False
    assert results[0]["code"] == 2
    assert "nope" in str(results[0]["stderr"])


def test_every_line_the_server_writes_is_valid_json(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("KRAKEN_HOME", str(tmp_path / "empty"))
    sink = Sink()
    srv = server.StdioServer(
        session="s1",
        store=server.SessionStore(tmp_path / "sessions", server.SystemClock()),
        out=sink,
        version="0.1.0",
    )
    srv.serve(iter([json.dumps({"t": "prompt", "text": "multi\nline"})]))
    for line in sink.text.splitlines():
        json.loads(line)  # raises if the server ever emits prose or a raw newline


def test_build_for_session_refuses_a_path_shaped_session_id(tmp_path: Path) -> None:
    with pytest.raises(ValueError):
        server.build_for_session("../../x", tmp_path, Sink(), "0.1.0")
