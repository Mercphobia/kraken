"""Delegation (docs/06-tools.md tier 3, docs/05-engine.md): a turn assigns
work to a child turn, in the same journal, with the lineage recorded.

The milestone's done criterion, as tests: delegation from inside the loop
runs, and the child's turn.start carries the assigner's turn id, so
record_lineage walks [None, parent, child]. A delegate tool with no
delegator wired is an explicit refusal, and delegation depth is capped.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from kraken.clock import FixedClock
from kraken.delegate import DelegationError, Delegator
from kraken.harness import approval, audit, run, wiring
from kraken.journal import Journal
from kraken.loop import Budget, Loop, ToolOutcome
from kraken.provider import EchoProvider, Reply, ToolCall
from kraken.session import record_lineage
from kraken.tools import by_name

CLOCK = FixedClock(1_700_000_000_000)
LIMITS = (100_000, 40, 900)


def make_journal(tmp_path: Path) -> Journal:
    return Journal(tmp_path / "s.ndjson", CLOCK, session="s")


def test_delegation_from_inside_the_loop_records_lineage(tmp_path: Path) -> None:
    journal = make_journal(tmp_path)
    provider = EchoProvider(
        [
            Reply(text="", tool_calls=[ToolCall(id="c1", name="delegate", arguments={"prompt": "subtask"})]),
            Reply(text="child answer"),
            Reply(text="final answer"),
        ]
    )
    tools = wiring.AuditedTools(
        audit.Audit(journal, CLOCK), mode=approval.Mode.AUTO, home=tmp_path
    )
    tools.delegator = Delegator(
        journal=journal,
        provider=provider,
        clock=CLOCK,
        execute=tools,
        system="sys",
        tools=[],
        budget_limits=LIMITS,
    )
    loop = Loop(
        journal=journal,
        provider=provider,
        clock=CLOCK,
        execute=tools,
        budget=Budget(*LIMITS),
        tools=[],
        system="sys",
    )
    result = loop.run("assign this")
    assert result.answer == "final answer"

    starts = [r for r in journal.read_all() if r.kind == "turn.start"]
    assert len(starts) == 2
    parent_turn = starts[0].payload["turn"]
    child = starts[1]
    assert child.payload["prompt"] == "subtask"
    assert child.payload["parent_turn"] == parent_turn
    lineage = record_lineage(journal, str(child.payload["turn"]))
    assert lineage.chain == [None, parent_turn, child.payload["turn"]]
    assert journal.verify() == (True, -1)


def test_delegator_alone_runs_a_root_child(tmp_path: Path) -> None:
    journal = make_journal(tmp_path)
    provider = EchoProvider([Reply(text="done")])
    delegator = Delegator(
        journal=journal,
        provider=provider,
        clock=CLOCK,
        execute=lambda call: ToolOutcome(ok=True, text=""),
        system="sys",
        tools=[],
        budget_limits=LIMITS,
    )
    assert delegator("a task") == "done"
    starts = [r for r in journal.read_all() if r.kind == "turn.start"]
    assert starts[0].payload["parent_turn"] is None


def test_delegate_tool_without_a_delegator_is_refused(tmp_path: Path) -> None:
    with pytest.raises(run.ToolNotRun) as caught:
        run.run_tool(by_name("delegate"), {"prompt": "anything"}, home=tmp_path)
    assert "delegator" in str(caught.value)


def test_delegation_depth_is_capped(tmp_path: Path) -> None:
    journal = make_journal(tmp_path)

    class AlwaysDelegate:
        def request(
            self,
            messages: list[dict[str, object]],
            tools: list[dict[str, object]] | None = None,
        ) -> Reply:
            return Reply(
                text="",
                tool_calls=[ToolCall(id="c", name="delegate", arguments={"prompt": "deeper"})],
            )

    provider = AlwaysDelegate()
    tools = wiring.AuditedTools(
        audit.Audit(journal, CLOCK), mode=approval.Mode.AUTO, home=tmp_path
    )
    tools.delegator = Delegator(
        journal=journal,
        provider=provider,
        clock=CLOCK,
        execute=tools,
        system="sys",
        tools=[],
        budget_limits=LIMITS,
    )
    loop = Loop(
        journal=journal,
        provider=provider,
        clock=CLOCK,
        execute=tools,
        budget=Budget(*LIMITS),
        tools=[],
        system="sys",
    )
    with pytest.raises(DelegationError):
        loop.run("start")
