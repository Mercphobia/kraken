"""`kraken run` end to end, with the echo provider and no network.

The echo provider is deliberate: it makes the test about the wiring, not about
someone else's server. What it proves is that a prompt typed into a terminal
reaches the loop and comes back as an answer, and that the journal holds what
happened -- the milestone claim, checked instead of asserted.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from _helpers import config_home
from kraken.clock import SystemClock
from kraken.journal import Journal
from kraken.knowledge import KnowledgeStore
from kraken.memory import MemoryStore
from kraken.provider import EchoProvider
from kraken.runner import EXIT_BAD_CALL, EXIT_FAILED, EXIT_OK, run_command, run_once


class Args:
    def __init__(self, prompt=None, home=None, as_json=False) -> None:
        self.prompt = prompt
        self.home = str(home) if home else None
        self.json = as_json


class Sink:
    def __init__(self) -> None:
        self.text = ""

    def write(self, text: str) -> None:
        self.text += text

    def flush(self) -> None:
        pass


ECHO_ENV = {"KRAKEN_PROVIDER": "echo", "KRAKEN_TEST_KEY": "k"}


def test_one_prompt_comes_back_as_an_answer(tmp_path: Path) -> None:
    home = config_home(tmp_path)
    result = run_once("halo", home, env=ECHO_ENV)
    assert result.answer.startswith("halo")
    assert result.reason
    assert result.turn


def test_the_prompt_reaches_the_journal_unchanged(tmp_path: Path) -> None:
    home = config_home(tmp_path)
    prompt = "  dua spasi, satu tab\tdan baris baru\nkedua  "
    result = run_once(prompt, home, env=ECHO_ENV)

    journal = Journal(
        home / "sessions" / f"{result.session}.ndjson", SystemClock()
    )
    records = journal.read_all()
    started = next(record for record in records if record.kind == "turn.start")
    assert started.payload["prompt"] == prompt
    assert journal.verify() == (True, -1)


def test_stdout_is_the_answer_and_nothing_else(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("KRAKEN_PROVIDER", "echo")
    monkeypatch.setenv("KRAKEN_TEST_KEY", "k")
    home = config_home(tmp_path)
    out, err = Sink(), Sink()
    code = run_command(Args("halo", home), out=out, err=err)

    assert code == EXIT_OK
    assert out.text.strip().startswith("halo")
    assert "halo" not in err.text
    assert "turn" in err.text


def test_json_puts_one_object_on_stdout(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("KRAKEN_PROVIDER", "echo")
    monkeypatch.setenv("KRAKEN_TEST_KEY", "k")
    home = config_home(tmp_path)
    out, err = Sink(), Sink()
    code = run_command(Args("halo", home, as_json=True), out=out, err=err)

    assert code == EXIT_OK
    payload = json.loads(out.text)
    assert set(payload) == {
        "session",
        "turn",
        "answer",
        "reason",
        "tool_calls",
        "tokens",
    }
    assert payload["answer"].startswith("halo")
    assert err.text == "", "the machine-readable mode leaves stderr for real errors"


def test_an_empty_prompt_is_refused_before_any_work(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("KRAKEN_PROVIDER", "echo")
    monkeypatch.setenv("KRAKEN_TEST_KEY", "k")
    home = config_home(tmp_path)
    out, err = Sink(), Sink()
    assert run_command(Args("   ", home), out=out, err=err) == EXIT_BAD_CALL
    assert out.text == ""
    assert "empty prompt" in err.text


def test_a_missing_config_names_the_path_it_looked_at(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("KRAKEN_PROVIDER", "echo")
    monkeypatch.setenv("KRAKEN_TEST_KEY", "k")
    out, err = Sink(), Sink()
    code = run_command(Args("halo", tmp_path / "nowhere"), out=out, err=err)
    assert code == EXIT_FAILED
    assert "nowhere" in err.text


def test_a_failing_provider_is_reported_whole(tmp_path: Path) -> None:
    """No provider key and no echo: the config's own sentence, not a summary."""
    home = config_home(tmp_path)
    out, err = Sink(), Sink()
    code = run_command(Args("halo", home), out=out, err=err)

    assert code == EXIT_FAILED
    assert out.text == ""
    assert "KRAKEN_TEST_KEY" in err.text


def test_the_session_it_wrote_can_be_listed_afterwards(tmp_path: Path) -> None:
    home = config_home(tmp_path)
    result = run_once("halo", home, env=ECHO_ENV)

    from kraken.cli import main

    assert main(["--home", str(home), "verify", result.session]) == 0


def test_memory_and_live_knowledge_reach_the_system_prompt(tmp_path: Path) -> None:
    home = config_home(tmp_path)
    MemoryStore(home / "memory.json").add("user", "prefers tabs over spaces")
    claims = KnowledgeStore(home / "knowledge.json", SystemClock())
    claims.add("the deploy host is alpha", source="test", session="s")
    retired = claims.add("the deploy host is beta", source="test", session="s")
    claims.retract(retired.id, "superseded by a later measurement")

    provider = EchoProvider()
    run_once("hi", home, env=ECHO_ENV, provider=provider)

    system = provider.seen[0][0]
    assert system["role"] == "system"
    text = str(system["content"])
    assert "# 5. Memory" in text
    assert "prefers tabs over spaces" in text
    assert "the deploy host is alpha" in text
    # A retracted claim must not reach the model; that is what makes retraction
    # mean something rather than hide a record.
    assert "the deploy host is beta" not in text
