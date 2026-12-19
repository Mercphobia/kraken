"""Fault recovery for a process that stopped between a call and its result."""

from __future__ import annotations

from pathlib import Path

from kraken.clock import FixedClock
from kraken.journal import Journal
from kraken.loop import Budget, Loop, ToolOutcome
from kraken.provider import EchoProvider, Reply, ToolCall


def make_loop(tmp_path: Path) -> tuple[Loop, Journal, EchoProvider, list[ToolCall]]:
    clock = FixedClock(1_700_000_000_000)
    journal = Journal(tmp_path / "s.ndjson", clock, session="s")
    provider = EchoProvider([Reply(text="first"), Reply(text="second")])
    executed: list[ToolCall] = []

    def execute(call: ToolCall) -> ToolOutcome:
        executed.append(call)
        return ToolOutcome(ok=True, text="ran")

    loop = Loop(
        journal=journal,
        provider=provider,
        clock=clock,
        execute=execute,
        budget=Budget(max_tokens=1000, max_tool_calls=10, max_wall_s=900),
    )
    return loop, journal, provider, executed


def test_resume_closes_an_interrupted_call_once_without_rerunning_it(
    tmp_path: Path,
) -> None:
    loop, journal, _provider, executed = make_loop(tmp_path)
    journal.append(
        "tool.call",
        {"call_id": "c1", "name": "shell", "arguments": {"cmd": "touch marker"}},
    )

    loop.run("continue")
    loop.run("continue again")

    assert executed == []
    errors = [record for record in journal.read_all() if record.kind == "tool.error"]
    assert len(errors) == 1
    assert errors[0].payload["call_id"] == "c1"
    assert errors[0].payload["class"] == "interrupted"
    assert errors[0].payload["error"] == "interrupted"
    assert journal.verify() == (True, -1)


def test_resume_tells_the_model_the_previous_outcome_is_unknown(
    tmp_path: Path,
) -> None:
    loop, journal, provider, _executed = make_loop(tmp_path)
    journal.append(
        "tool.call",
        {"call_id": "c1", "name": "write", "arguments": {"path": "a.txt"}},
    )

    loop.run("check before trying again")

    first_request = provider.seen[0]
    recovery = [message for message in first_request if message.get("role") == "tool"]
    assert len(recovery) == 1
    assert recovery[0]["tool_call_id"] == "c1"
    assert "interrupted" in str(recovery[0]["content"])
    assert "unknown" in str(recovery[0]["content"])
    assistant = [message for message in first_request if message.get("role") == "assistant"]
    assert assistant and assistant[0]["tool_calls"][0]["id"] == "c1"
