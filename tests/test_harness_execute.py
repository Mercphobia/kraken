"""One call through the harness: recorded, approved, and never silently dropped.

The milestone (docs/11-milestones.md, M2) asks for four things here, and each
one is a test that can fail: a call is recorded before it runs, an unanswered
approval does not run, a credential never reaches the journal, and a tool this
engine does not know is a failed call rather than a missing one.

The binary under these tests is not the real one. A fake process is the only way
to make the failure paths (missing binary, exit 2, garbage stdout) happen on
demand; the real binary is covered by tests/test_toolproc.py.
"""

from __future__ import annotations

import json
import os
import stat
from pathlib import Path

import pytest

from kraken.clock import FixedClock
from kraken.harness import approval, audit
from kraken.harness.execute import execute_tool
from kraken.harness.run import ToolNotRun
from kraken.harness.wiring import AuditedTools
from kraken.journal import Journal
from kraken.loop import Budget, Loop
from kraken.provider import EchoProvider, Reply, ToolCall
from kraken.tools import highest_risk, ToolSpec

READ_SPEC = ToolSpec(
    name="read",
    description="Read a file.",
    effects=frozenset({"read"}),
    risk="read",
    reversible=True,
    schema={"type": "object", "properties": {"path": {"type": "string"}}},
    impl="rust",
)

EXEC_SPEC = ToolSpec(
    name="shell",
    description="Run a command.",
    effects=frozenset({"proc"}),
    risk=highest_risk(frozenset({"proc"})),
    reversible=False,
    schema={"type": "object", "properties": {"command": {"type": "string"}}},
    impl="rust",
)


def fake_binary(tmp_path: Path, body: str, exit_code: int = 0) -> Path:
    """A stand-in for kraken-tools: same argv, same one-object-on-stdout contract."""
    path = tmp_path / "fake-tools"
    path.write_text(
        "#!/bin/sh\n"
        f"{body}\n"
        f"exit {exit_code}\n",
        encoding="utf-8",
    )
    path.chmod(path.stat().st_mode | stat.S_IXUSR)
    return path


def ok_binary(tmp_path: Path, text: str = "file contents") -> Path:
    payload = json.dumps({"ok": True, "text": text, "meta": {}})
    return fake_binary(tmp_path, f"printf '%s\\n' '{payload}'")


def audit_trail(tmp_path: Path) -> tuple[audit.Audit, Journal]:
    clock = FixedClock(1_700_000_000_000)
    journal = Journal(tmp_path / "s.ndjson", clock, session="s")
    return audit.Audit(journal, clock), journal


def kinds(journal: Journal) -> list[str]:
    return [record.kind for record in journal.read_all()]


def test_a_reversible_read_runs_and_is_recorded(tmp_path: Path) -> None:
    trail, journal = audit_trail(tmp_path)
    result = execute_tool(
        ToolCall(id="c1", name="read", arguments={"path": "a.txt"}),
        {"read": READ_SPEC},
        mode=approval.Mode.ASK,
        audit_trail=trail,
        binary=ok_binary(tmp_path),
    )

    assert result.ran is True
    assert result.text == "file contents"
    assert kinds(journal) == ["approval.decision", "tool.call", "tool.result"]
    # Nothing was asked, so nothing claims a person said yes.
    assert journal.read_all()[0].payload["reason"] == "approved"


def test_an_exec_call_stopped_by_silence_never_reaches_the_binary(tmp_path: Path) -> None:
    trail, journal = audit_trail(tmp_path)
    ran_marker = tmp_path / "ran"
    binary = fake_binary(
        tmp_path,
        f'touch "{ran_marker}"\nprintf \'{{"ok":true,"text":"x","meta":{{}}}}\\n\'',
    )

    result = execute_tool(
        ToolCall(id="c2", name="shell", arguments={"command": "rm -rf /"}),
        {"shell": EXEC_SPEC},
        mode=approval.Mode.ASK,
        audit_trail=trail,
        approver=lambda request, summary: None,
        binary=binary,
    )

    assert result.ran is False
    assert not ran_marker.exists(), "silence executed the command"
    assert kinds(journal) == ["approval.request", "approval.decision", "tool.skipped"]
    assert journal.read_all()[1].payload["reason"] == "no_answer"


def test_an_explicit_approval_runs_the_call(tmp_path: Path) -> None:
    trail, journal = audit_trail(tmp_path)
    result = execute_tool(
        ToolCall(id="c3", name="shell", arguments={"command": "ls"}),
        {"shell": EXEC_SPEC},
        mode=approval.Mode.ASK,
        audit_trail=trail,
        approver=lambda request, summary: "approve",
        binary=ok_binary(tmp_path, "listed"),
    )

    assert result.ran is True
    assert kinds(journal) == ["approval.request", "approval.decision", "tool.call", "tool.result"]
    assert journal.read_all()[1].payload["allowed"] is True


def test_a_credential_argument_never_reaches_the_journal(tmp_path: Path) -> None:
    trail, journal = audit_trail(tmp_path)
    execute_tool(
        ToolCall(id="c4", name="shell", arguments={"api_key": "sk-live-should-not-persist"}),
        {"shell": EXEC_SPEC},
        mode=approval.Mode.AUTO,
        audit_trail=trail,
        binary=ok_binary(tmp_path),
    )

    raw = (tmp_path / "s.ndjson").read_text(encoding="utf-8")
    assert "sk-live-should-not-persist" not in raw
    assert "[REDACTED]" in raw


def test_an_unknown_tool_is_a_failed_call_not_a_silent_one(tmp_path: Path) -> None:
    trail, journal = audit_trail(tmp_path)
    result = execute_tool(
        ToolCall(id="c5", name="nope", arguments={}),
        {"read": READ_SPEC},
        mode=approval.Mode.AUTO,
        audit_trail=trail,
    )

    assert result.ran is False
    assert "unknown tool" in result.text
    assert kinds(journal) == ["tool.skipped"]


def test_a_missing_binary_is_a_skipped_record_not_an_exception(tmp_path: Path) -> None:
    trail, journal = audit_trail(tmp_path)
    result = execute_tool(
        ToolCall(id="c6", name="read", arguments={"path": "a"}),
        {"read": READ_SPEC},
        mode=approval.Mode.AUTO,
        audit_trail=trail,
        binary=tmp_path / "does-not-exist",
    )

    assert result.ran is False
    assert "not run" in result.text
    assert kinds(journal) == ["approval.decision", "tool.call", "tool.skipped"]


def test_a_python_only_declaration_is_refused_by_name(tmp_path: Path) -> None:
    python_spec = ToolSpec(
        name="read",
        description="Read a file.",
        effects=frozenset({"read"}),
        risk="read",
        reversible=True,
        schema={"type": "object", "properties": {}},
        impl="python",
    )
    trail, journal = audit_trail(tmp_path)
    result = execute_tool(
        ToolCall(id="c7", name="read", arguments={}),
        {"read": python_spec},
        mode=approval.Mode.AUTO,
        audit_trail=trail,
        binary=ok_binary(tmp_path),
    )

    assert result.ran is False
    assert "python" in result.text
    assert kinds(journal) == ["approval.decision", "tool.call", "tool.skipped"]


def test_a_tool_that_ran_and_failed_is_a_result_with_the_reason(tmp_path: Path) -> None:
    trail, journal = audit_trail(tmp_path)
    payload = json.dumps({"ok": False, "text": "no such file: a", "meta": {}, "error": "ENOENT"})
    result = execute_tool(
        ToolCall(id="c8", name="read", arguments={"path": "a"}),
        {"read": READ_SPEC},
        mode=approval.Mode.AUTO,
        audit_trail=trail,
        binary=fake_binary(tmp_path, f"printf '%s\\n' '{payload}'", exit_code=1),
    )

    assert result.ran is True
    assert "no such file: a" in result.text
    assert "ENOENT" in result.text
    records = journal.read_all()
    assert records[-1].kind == "tool.result"
    assert records[-1].payload["ok"] is False


def test_the_loop_runs_a_full_turn_through_the_harness(tmp_path: Path) -> None:
    trail, journal = audit_trail(tmp_path)
    tools = AuditedTools(
        trail,
        mode=approval.Mode.ASK,
        approver=lambda request, summary: "approve",
    )
    loop = Loop(
        journal=journal,
        provider=EchoProvider(
            [
                Reply(text="", tool_calls=[ToolCall(id="c9", name="read", arguments={"path": "a"})]),
                Reply(text="done"),
            ]
        ),
        clock=FixedClock(1_700_000_000_000),
        execute=tools,
        budget=Budget(max_tokens=1000, max_tool_calls=3, max_wall_s=60),
        tools=[],
    )

    result = loop.run("read a")

    assert result.answer == "done"
    assert journal.verify() == (True, -1)
    assert kinds(journal) == [
        "turn.start",
        "approval.decision",
        "tool.call",
        "tool.result",
        "turn.end",
    ]


def test_approve_refuses_an_unrecognised_answer(tmp_path: Path) -> None:
    request = approval.Request(call_id="c1", tool=EXEC_SPEC, arguments={})
    decision = approval.approve(request, "yesss", approval.Mode.ASK)
    assert decision.allowed is False
    assert decision.reason == "unrecognised_answer"


def test_mode_vocabulary_has_no_never(tmp_path: Path) -> None:
    # v1's `never` behaved like `auto` and recorded a different story; the
    # vocabulary is ask/auto/wild/plan now (the v2 audit log).
    with pytest.raises(approval.ModeError):
        approval.parse_mode("never")
    assert [mode.value for mode in approval.Mode] == ["ask", "auto", "wild", "plan"]


def test_mode_auto_approves_and_says_it_did_not_ask(tmp_path: Path) -> None:
    request = approval.Request(call_id="c1", tool=EXEC_SPEC, arguments={})
    decision = approval.approve(request, None, approval.Mode.AUTO)
    assert decision.allowed is True
    assert decision.reason == "approved_without_answer"


def test_a_mode_outside_the_vocabulary_is_refused() -> None:
    with pytest.raises(approval.ModeError):
        approval.parse_mode("sometimes")


def test_run_tool_refuses_a_python_declaration_without_touching_the_process() -> None:
    python_spec = ToolSpec(
        name="read",
        description="Read a file.",
        effects=frozenset({"read"}),
        risk="read",
        reversible=True,
        schema={"type": "object", "properties": {}},
        impl="python",
    )
    from kraken.harness.run import run_tool

    with pytest.raises(ToolNotRun):
        run_tool(python_spec, {}, binary=Path(os.devnull))
