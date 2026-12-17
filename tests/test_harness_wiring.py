"""Workspace and sandbox wiring in front of the tool runner (docs/07-harness.md).

The approval table says a write runs without a person only while it stays
inside the workspace, and the sandbox flag says a call outside the cage does
not run at all. Both were decided from a hardcoded "inside" before this, so
every write counted as safe. These tests pin the two decisions to real paths.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from kraken.clock import FixedClock
from kraken.harness import approval, audit
from kraken.harness.wiring import AuditedTools, outside_workspace
from kraken.journal import Journal
from kraken.provider import ToolCall
from kraken.tools import CATALOG

SPECS = {spec.name: spec for spec in CATALOG}


def make_tools(
    tmp_path: Path,
    *,
    workspace: Path | None = None,
    confine: bool = False,
    mode: approval.Mode = approval.Mode.ASK,
    approver=None,
) -> tuple[AuditedTools, Journal]:
    clock = FixedClock(1_700_000_000_000)
    journal = Journal(tmp_path / "s.ndjson", clock, session="s")
    tools = AuditedTools(
        audit.Audit(journal, clock),
        mode=mode,
        approver=approver,
        specs=SPECS,
        home=tmp_path,
        workspace=workspace,
        confine=confine,
    )
    return tools, journal


def kinds(journal: Journal) -> list[str]:
    return [record.kind for record in journal.read_all()]


def test_a_write_outside_the_workspace_asks_a_person(tmp_path: Path) -> None:
    workspace = tmp_path / "ws"
    workspace.mkdir()
    target = tmp_path / "outside.txt"
    tools, journal = make_tools(tmp_path, workspace=workspace)

    # Silence is not consent; the default approver is absent.
    outcome = tools(ToolCall(id="c1", name="write", arguments={"path": str(target), "content": "x"}))

    assert outcome.ok is False
    assert not target.exists(), "a write nobody approved reached the disk"
    assert kinds(journal) == ["approval.request", "approval.decision", "tool.skipped"]
    assert journal.read_all()[1].payload["reason"] == "no_answer"


def test_an_approved_write_outside_the_workspace_runs(tmp_path: Path) -> None:
    workspace = tmp_path / "ws"
    workspace.mkdir()
    target = tmp_path / "outside.txt"
    tools, journal = make_tools(
        tmp_path, workspace=workspace, approver=lambda request, summary: "approve"
    )

    outcome = tools(ToolCall(id="c2", name="write", arguments={"path": str(target), "content": "x"}))

    assert outcome.ok is True
    assert target.read_text(encoding="utf-8") == "x"
    assert kinds(journal) == ["approval.request", "approval.decision", "tool.call", "tool.result"]
    assert journal.read_all()[1].payload["allowed"] is True


def test_a_write_inside_the_workspace_does_not_ask(tmp_path: Path) -> None:
    workspace = tmp_path / "ws"
    workspace.mkdir()
    target = workspace / "inside.txt"

    def refuse_to_be_asked(request, summary):
        raise AssertionError("an inside write must not ask a person")

    tools, journal = make_tools(tmp_path, workspace=workspace, approver=refuse_to_be_asked)
    outcome = tools(ToolCall(id="c3", name="write", arguments={"path": str(target), "content": "x"}))

    assert outcome.ok is True
    assert target.read_text(encoding="utf-8") == "x"
    assert "approval.request" not in kinds(journal)


def test_the_sandbox_refuses_before_asking(tmp_path: Path) -> None:
    workspace = tmp_path / "ws"
    workspace.mkdir()
    target = tmp_path / "outside.txt"

    def refuse_to_be_asked(request, summary):
        raise AssertionError("a sandbox refusal must not reach a person")

    tools, journal = make_tools(
        tmp_path,
        workspace=workspace,
        confine=True,
        approver=refuse_to_be_asked,
    )
    outcome = tools(ToolCall(id="c4", name="write", arguments={"path": str(target), "content": "x"}))

    assert outcome.ok is False
    assert not target.exists()
    assert kinds(journal) == ["tool.skipped"]
    reason = str(journal.read_all()[0].payload["reason"])
    assert "sandbox:" in reason


def test_the_sandbox_refuses_a_shell_cwd_outside(tmp_path: Path) -> None:
    workspace = tmp_path / "ws"
    workspace.mkdir()
    outside = tmp_path / "elsewhere"
    outside.mkdir()
    tools, journal = make_tools(tmp_path, workspace=workspace, confine=True)

    outcome = tools(
        ToolCall(id="c5", name="shell", arguments={"cmd": "true", "cwd": str(outside)})
    )

    assert outcome.ok is False
    assert kinds(journal) == ["tool.skipped"]
    assert "sandbox:" in str(journal.read_all()[0].payload["reason"])


def test_a_symlink_that_lands_outside_is_outside(tmp_path: Path) -> None:
    workspace = tmp_path / "ws"
    workspace.mkdir()
    outside = tmp_path / "elsewhere"
    outside.mkdir()
    (workspace / "link").symlink_to(outside)

    assert outside_workspace(workspace, "write", {"path": str(workspace / "link" / "x")})
    assert outside_workspace(workspace, "write", {"path": "../../etc/passwd"})
    assert outside_workspace(workspace, "write", {"path": str(workspace / "ok.txt")}) is None


def test_a_path_that_cannot_be_resolved_is_outside(tmp_path: Path) -> None:
    # `expanduser()` raises RuntimeError for a user that does not exist, and
    # that escaped the guard: one model-supplied path ended the session.
    workspace = tmp_path / "ws"
    workspace.mkdir()

    assert outside_workspace(
        workspace, "write", {"path": "~kraken-no-such-user/file.txt"}
    )

    tools, journal = make_tools(tmp_path, workspace=workspace, confine=True)
    outcome = tools(
        ToolCall(
            id="c-unknown-user",
            name="write",
            arguments={"path": "~kraken-no-such-user/file.txt", "content": "x"},
        )
    )
    assert outcome.ok is False
    assert "sandbox:" in str(journal.read_all()[0].payload["reason"])


def test_no_workspace_keeps_the_callers_own_notion(tmp_path: Path) -> None:
    # A harness handed no project root must not invent one: tests inject their
    # own `inside_workspace`, and a fake root here would override that.
    tools, journal = make_tools(tmp_path, workspace=None)
    outcome = tools(ToolCall(id="c6", name="write", arguments={"path": str(tmp_path / "a"), "content": "x"}))
    assert outcome.ok is True
    assert "approval.request" not in kinds(journal)


def test_an_unknown_tool_is_skipped_before_the_guard(tmp_path: Path) -> None:
    workspace = tmp_path / "ws"
    workspace.mkdir()
    tools, journal = make_tools(tmp_path, workspace=workspace, confine=True)
    outcome = tools(ToolCall(id="c7", name="not-a-tool", arguments={"path": str(tmp_path / "x")}))
    assert outcome.ok is False
    assert kinds(journal) == ["tool.skipped"]
    assert "unknown tool" in str(journal.read_all()[0].payload["reason"])


def test_the_sandbox_cleans_the_shell_environment(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    workspace = tmp_path / "ws"
    workspace.mkdir()
    monkeypatch.setenv("KRAKEN_AUDIT_SECRET", "sk-live-must-not-reach-the-shell")
    tools, _ = make_tools(tmp_path, workspace=workspace, confine=True, mode=approval.Mode.AUTO)

    outcome = tools(
        ToolCall(
            id="c8",
            name="shell",
            arguments={"cmd": "printenv KRAKEN_AUDIT_SECRET || echo absent"},
        )
    )

    assert outcome.ok is True
    assert "sk-live-must-not-reach-the-shell" not in outcome.text
    assert "absent" in outcome.text


def test_without_the_sandbox_kraken_env_is_still_not_forwarded(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # docs/07-harness.md: KRAKEN_* never reaches a tool process, sandbox or not.
    workspace = tmp_path / "ws"
    workspace.mkdir()
    monkeypatch.setenv("KRAKEN_AUDIT_SECRET", "hidden-value")
    tools, _ = make_tools(tmp_path, workspace=workspace, confine=False, mode=approval.Mode.AUTO)

    outcome = tools(
        ToolCall(id="c9", name="shell", arguments={"cmd": "printenv KRAKEN_AUDIT_SECRET"})
    )

    assert outcome.ok is True
    assert "hidden-value" not in outcome.text
