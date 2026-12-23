"""Session fork (branch from a prefix) and the /model switch."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from kraken import cli, runner
from kraken.clock import FixedClock
from kraken.config import load_config
from kraken.journal import Journal
from kraken.provider import build_chain, resolve_specs
from kraken.session import SessionStore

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
approval = "ask"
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


def write_home(tmp_path: Path) -> Path:
    home = tmp_path / "kh"
    home.mkdir(parents=True, exist_ok=True)
    (home / "config.toml").write_text(BASE, encoding="utf-8")
    return home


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


def drive_slash(tmp_path: Path, home: Path, command: str, args: str = "") -> list[dict[str, object]]:
    from kraken import server as server_mod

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


# ------------------------------------------------------------------ /model


def test_kraken_model_env_swaps_only_the_active_model(tmp_path: Path) -> None:
    home = write_home(tmp_path, )
    config = load_config(home / "config.toml")
    plain = resolve_specs(config)
    assert plain[0].model == "gpt-test"
    chain = build_chain(config, {"TEST_KEY": "k", "KRAKEN_MODEL": "other-model"}, home=home)
    assert getattr(chain[0], "model") == "other-model"
    assert getattr(chain[0], "base_url") == "https://api.example.test/v1"


def test_slash_model_switches_for_the_session_and_journals(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("TEST_KEY", "k")
    home = write_home(tmp_path)
    events = drive_slash(tmp_path, home, "model", "gpt-switched")
    results = [event for event in events if event["t"] == "slash.result"]
    assert results and results[0]["ok"] is True
    assert "gpt-test -> gpt-switched" in str(results[0]["stdout"])

    kinds: list[str] = []
    for path in (home / "sessions").glob("*.ndjson"):
        for line in path.read_text(encoding="utf-8").splitlines():
            if line.strip():
                kinds.append(str(json.loads(line)["kind"]))
    assert "provider.model" in kinds

    events = drive_slash(tmp_path, home, "model", "")
    results = [event for event in events if event["t"] == "slash.result"]
    assert results and results[0]["ok"] is False and results[0]["code"] == 2


def test_run_command_passes_model_override_through(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    captured: dict[str, object] = {}

    def fake_run_once(prompt, home, **kwargs):
        captured.update(kwargs)
        return SimpleNamespace(
            session="s", turn="t", answer="a", reason="stop", tool_calls=0, tokens=0
        )

    monkeypatch.setattr(runner, "run_once", fake_run_once)
    args = SimpleNamespace(
        prompt="hi", home=str(tmp_path / "kh"), provider=None, model="m-override", json=True
    )
    assert runner.run_command(args, out=_Sink(), err=_Sink()) == 0
    env = captured.get("env")
    assert isinstance(env, dict) and env.get("KRAKEN_MODEL") == "m-override"


# ------------------------------------------------------------------ fork


def make_session_with_turns(tmp_path: Path, turns: int, partial: bool) -> tuple[SessionStore, str]:
    clock = FixedClock(1_700_000_000_000)
    store = SessionStore(tmp_path / "sessions", clock)
    session = store.create(cwd="/work", name="src")
    journal = store.journal_for(session.id)
    for number in range(turns):
        journal.append("turn.start", {"turn": f"t{number}", "prompt": f"p{number}", "parent_turn": None})
        journal.append("turn.end", {"turn": f"t{number}", "answer": f"a{number}", "reason": "stop"})
    if partial:
        journal.append("turn.start", {"turn": "tpartial", "prompt": "half", "parent_turn": None})
        journal.append("turn.start", {"turn": "tpartial2", "prompt": "x", "parent_turn": None})
    return store, session.id


def _kinds(journal: Journal) -> list[str]:
    return [record.kind for record in journal.read_all()]


def test_fork_keeps_complete_turns_only(tmp_path: Path) -> None:
    store, source = make_session_with_turns(tmp_path, turns=2, partial=True)
    forked = store.fork(source)
    journal = store.journal_for(forked.id)
    kinds = _kinds(journal)
    # The half-written turn is dropped, both finished turns are carried whole.
    assert kinds.count("turn.end") == 2
    assert kinds.count("turn.start") == 2
    assert kinds[0] == "session.created" and kinds[1] == "session.forked"
    forked_record = journal.read_all()[1]
    assert forked_record.payload["from"] == source
    assert forked_record.payload["turns"] == 2
    assert journal.verify() == (True, -1)
    assert forked.cwd == "/work"
    # The source is untouched.
    assert len(store.journal_for(source).read_all()) == 1 + 4 + 2


def test_fork_turns_limit_and_zero(tmp_path: Path) -> None:
    store, source = make_session_with_turns(tmp_path, turns=3, partial=False)
    one = store.fork(source, turns=1)
    assert _kinds(store.journal_for(one.id)).count("turn.end") == 1
    empty = store.fork(source, turns=0)
    assert _kinds(store.journal_for(empty.id)).count("turn.end") == 0
    with pytest.raises(KeyError):
        store.fork("no-such-session")


def test_cli_fork_prints_the_new_session(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    store, source = make_session_with_turns(tmp_path, turns=1, partial=False)
    home = write_home(tmp_path)
    store2 = SessionStore(home / "sessions", FixedClock(1_700_000_000_000))
    moved = store2.create(cwd="/work", name="src")
    journal = store2.journal_for(moved.id)
    journal.append("turn.start", {"turn": "t0", "prompt": "p", "parent_turn": None})
    journal.append("turn.end", {"turn": "t0", "answer": "a", "reason": "stop"})

    assert cli.main(["--home", str(home), "fork", moved.id, "--json"]) == 0
    report = json.loads(capsys.readouterr().out)
    assert report["from"] == moved.id and report["session"] != moved.id
    assert (home / "sessions" / f"{report['session']}.ndjson").exists()

    assert cli.main(["--home", str(home), "fork", moved.id]) == 0
    assert "forked from" in capsys.readouterr().out
    assert cli.main(["--home", str(home), "fork", "missing-session"]) != 0
    assert "fork:" in capsys.readouterr().err
