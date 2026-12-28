"""Python tools (docs/06-tools.md, tier 3): the engine-side runner.

Tier-3 tools manipulate engine state, so they run in the engine process
instead of the tools binary. run_tool routes them by declaration; without
a home there is nowhere for their state to live, and that is a refusal
with a reason, not a silent no-op.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from kraken.harness import run
from kraken.tools import by_name


def test_knowledge_tool_round_trip(tmp_path: Path) -> None:
    spec = by_name("knowledge")
    added = run.run_tool(
        spec,
        {"action": "add", "text": "deploys run on port 8080", "source": "probe", "session": "s1"},
        home=tmp_path,
    )
    assert added.ok is True
    claim_id = added.meta["id"]

    queried = run.run_tool(spec, {"action": "query"}, home=tmp_path)
    assert "deploys run on port 8080" in queried.text

    retracted = run.run_tool(
        spec, {"action": "retract", "id": claim_id, "reason": "port moved"}, home=tmp_path
    )
    assert retracted.ok is True
    queried = run.run_tool(spec, {"action": "query"}, home=tmp_path)
    assert "deploys run on port 8080" not in queried.text
    fetched = run.run_tool(spec, {"action": "get", "id": claim_id}, home=tmp_path)
    assert "deploys run on port 8080" in fetched.text  # audit still reads it


def test_memory_tool_reports_full_memory(tmp_path: Path) -> None:
    spec = by_name("memory")
    result = run.run_tool(spec, {"action": "add", "target": "user", "fact": "likes tea"}, home=tmp_path)
    assert result.ok is True
    listed = run.run_tool(spec, {"action": "list"}, home=tmp_path)
    assert "likes tea" in listed.text


def test_skill_tools_round_trip(tmp_path: Path) -> None:
    manage = by_name("skill_manage")
    view = by_name("skill_view")
    created = run.run_tool(
        manage,
        {"action": "create", "name": "greet", "description": "Greet the user", "body": "say hi\n"},
        home=tmp_path,
    )
    assert created.ok is True
    shown = run.run_tool(view, {"name": "greet"}, home=tmp_path)
    assert "say hi" in shown.text
    assert "Kraken standard" in shown.text


def test_python_tool_without_a_home_is_refused_with_a_reason(tmp_path: Path) -> None:
    with pytest.raises(run.ToolNotRun) as caught:
        run.run_tool(by_name("memory"), {"action": "list"})
    assert "home" in str(caught.value)


def test_unknown_python_tool_action_is_a_tool_failure_not_a_crash(tmp_path: Path) -> None:
    result = run.run_tool(by_name("memory"), {"action": "explode"}, home=tmp_path)
    assert result.ok is False
    assert result.error is not None and "explode" in result.error


def test_recall_tool_searches_past_sessions(tmp_path: Path) -> None:
    from kraken.clock import FixedClock
    from kraken.journal import Journal

    root = tmp_path / "sessions"
    root.mkdir(parents=True, exist_ok=True)
    journal = Journal(root / "s1.ndjson", FixedClock(1_700_000_000_000), session="s1")
    journal.append("turn.start", {"turn": "t1", "parent_turn": None, "prompt": "the deploy script is make release"})

    spec = by_name("recall")
    found = run.run_tool(spec, {"query": "make release"}, home=tmp_path)
    assert found.ok is True
    assert "s1 turn.start" in found.text
    missing = run.run_tool(spec, {"query": "never said that"}, home=tmp_path)
    assert missing.text == "no matches in past sessions"
