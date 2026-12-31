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

from kraken import server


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


def test_a_slash_that_raises_still_releases_the_pending_panel(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # The TUI pops its pending-panel queue on `slash.result`; an `error` here
    # left the panel pending and the next reply filled the wrong one.
    monkeypatch.setenv("KRAKEN_HOME", str(tmp_path / "empty"))
    sink = Sink()
    srv = server.StdioServer(
        session="s1",
        store=server.SessionStore(tmp_path / "sessions", server.SystemClock()),
        out=sink,
        version="0.1.0",
    )

    def broken(*_args: object) -> None:
        raise ValueError("knowledge store is unreadable")

    monkeypatch.setattr(srv, "_slash", broken)
    assert srv.serve(iter([json.dumps({"t": "slash", "command": "knowledge"})])) == 0

    results = [event for event in sink.events() if event["t"] == "slash.result"]
    assert len(results) == 1
    assert results[0]["ok"] is False
    assert results[0]["code"] == 1
    assert "unreadable" in str(results[0]["stderr"])


def test_a_handler_crash_is_a_fatal_event_not_a_bare_traceback(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("KRAKEN_HOME", str(tmp_path / "empty"))
    sink = Sink()
    srv = server.StdioServer(
        session="s1",
        store=server.SessionStore(tmp_path / "sessions", server.SystemClock()),
        out=sink,
        version="0.1.0",
    )

    def broken(_request: object) -> None:
        raise RuntimeError("handler exploded")

    monkeypatch.setattr(srv, "handle", broken)
    assert srv.serve(iter([json.dumps({"t": "slash", "command": "sessions"})])) == 0

    fatal = [event for event in sink.events() if event["t"] == "error" and event["fatal"]]
    assert fatal, "a crashing handler must still produce one wire event"
    assert "handler exploded" in str(fatal[0]["message"])
    assert srv.stopped is True


def test_a_broken_engine_names_the_engine_not_the_provider(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from kraken.provider import EchoProvider

    home = tmp_path / "kh"
    home.mkdir()
    (home / "config.toml").write_text(
        "[provider]\n"
        'base_url = "https://example.test/v1"\n'
        'model = "test-model"\n'
        'api_key_env = "KRAKEN_API_KEY"\n'
        "timeout_s = 300\n"
        "stream = false\n"
        "[budget]\n"
        "max_tokens_per_turn = 1000\n"
        "max_tool_calls_per_turn = 10\n"
        "max_wall_s_per_turn = 60\n"
        "max_delegation_depth = 3\n"
        "[harness]\n"
        'approval = "ask"\n'
        "approval_timeout_s = 300\n"
        'taint = "on"\n'
        "sandbox = false\n"
        "journal_fsync = true\n"
        "[tui]\n"
        'theme = "dark"\n'
        "[agent]\n"
        'identity_file = "IDENTITY.md"\n'
        'authority = "act"\n'
        'style = "plain"\n',
        encoding="utf-8",
    )

    def broken(*_args: object, **_kwargs: object) -> None:
        raise ValueError("context store is unreadable")

    monkeypatch.setattr("kraken.runner.build_loop", broken)
    sink = Sink()
    srv = server.StdioServer(
        session="s1",
        store=server.SessionStore(home / "sessions", server.SystemClock()),
        out=sink,
        version="0.1.0",
        home=home,
        provider=EchoProvider(),
    )
    assert srv.serve(iter([json.dumps({"t": "prompt", "text": "hi"})])) == 0

    errors = [event for event in sink.events() if event["t"] == "error"]
    engine = [event for event in errors if event["where"] == "engine"]
    assert engine, errors
    assert engine[0]["message"] == "engine not wired"
    assert "unreadable" in str(engine[0]["detail"])


def test_a_sigint_during_a_turn_ends_the_turn_not_the_engine(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Ctrl+C in the blocked socket read arrives as KeyboardInterrupt, a
    # BaseException: the turn's own `except Exception` never saw it, so the
    # whole engine died with a traceback and the client lost the session.
    # One interrupted turn must cost one turn, not the engine.
    from kraken.provider import EchoProvider

    home = tmp_path / "kh"
    home.mkdir()
    (home / "config.toml").write_text(
        "[provider]\n"
        'base_url = "https://example.test/v1"\n'
        'model = "test-model"\n'
        'api_key_env = "KRAKEN_API_KEY"\n'
        "timeout_s = 300\n"
        "stream = false\n"
        "[budget]\n"
        "max_tokens_per_turn = 1000\n"
        "max_tool_calls_per_turn = 10\n"
        "max_wall_s_per_turn = 60\n"
        "max_delegation_depth = 3\n"
        "[harness]\n"
        'approval = "ask"\n'
        "approval_timeout_s = 300\n"
        'taint = "on"\n'
        "sandbox = false\n"
        "journal_fsync = true\n"
        "[tui]\n"
        'theme = "dark"\n'
        "[agent]\n"
        'identity_file = "IDENTITY.md"\n'
        'authority = "act"\n'
        'style = "plain"\n',
        encoding="utf-8",
    )

    sink = Sink()
    srv = server.StdioServer(
        session="s1",
        store=server.SessionStore(home / "sessions", server.SystemClock()),
        out=sink,
        version="0.1.0",
        home=home,
        provider=EchoProvider(),
    )

    original_prepare = srv._prepare
    calls = {"n": 0}

    def prepare_with_interrupt() -> None:
        original_prepare()
        assert srv._loop is not None
        original_run = srv._loop.run

        def run(text: str, **kwargs: object) -> object:
            calls["n"] += 1
            if calls["n"] == 1:
                raise KeyboardInterrupt
            return original_run(text, **kwargs)  # type: ignore[arg-type]

        monkeypatch.setattr(srv._loop, "run", run)

    monkeypatch.setattr(srv, "_prepare", prepare_with_interrupt)

    assert srv.serve(
        iter(
            [
                json.dumps({"t": "prompt", "text": "one"}),
                json.dumps({"t": "prompt", "text": "two"}),
            ]
        )
    ) == 0

    events = sink.events()
    starts = [event for event in events if event["t"] == "turn.start"]
    assert len(starts) == 2, "the second prompt is still served"
    ends = [event for event in events if event["t"] == "turn.end"]
    assert ends[0]["reason"] == "cancelled"
    errors = [event for event in events if event["t"] == "error" and event["where"] == "engine"]
    assert errors and errors[0]["fatal"] is False
    assert srv.stopped is False


def test_a_prompt_without_text_does_not_leave_a_turn_pending(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # The cancel check treats a queued prompt as busy. A malformed prompt never
    # becomes a turn, so it must not swallow the next cancel as "busy".
    monkeypatch.setenv("KRAKEN_HOME", str(tmp_path / "empty"))
    events = run(
        [json.dumps({"t": "prompt"}), json.dumps({"t": "cancel"})], tmp_path
    )
    errors = [event for event in events if event["t"] == "error"]
    assert any(event["where"] == "wire" for event in errors)
    assert any(
        event["where"] == "engine" and "nothing to cancel" in str(event["message"])
        for event in errors
    )


def test_a_cancel_before_the_prompt_does_not_cancel_that_prompt(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Order is the contract: a cancel that arrived while nothing was running
    # answers "nothing to cancel" and leaves the following prompt alone.
    monkeypatch.setenv("KRAKEN_HOME", str(tmp_path / "empty"))
    events = run(
        [json.dumps({"t": "cancel"}), json.dumps({"t": "prompt", "text": "hi"})],
        tmp_path,
    )
    starts = [event for event in events if event["t"] == "turn.start"]
    assert starts and starts[0]["prompt"] == "hi"
    ends = [event for event in events if event["t"] == "turn.end"]
    assert ends and ends[-1]["reason"] == "error"  # no provider in this home


def test_a_reader_that_dies_reports_a_fatal_event(tmp_path: Path) -> None:
    # stderr is invisible to a client reading stdout; a broken input pipe
    # must still arrive as one wire event before the server exits.
    sink = Sink()
    srv = server.StdioServer(
        session="s1",
        store=server.SessionStore(tmp_path / "sessions", server.SystemClock()),
        out=sink,
        version="0.1.0",
    )

    class Broken:
        def __iter__(self):
            return self

        def __next__(self):
            raise OSError("input pipe broke")

    assert srv.serve(Broken()) == 0
    fatal = [event for event in sink.events() if event["t"] == "error" and event["fatal"]]
    assert fatal
    assert "input pipe broke" in str(fatal[0]["message"])
