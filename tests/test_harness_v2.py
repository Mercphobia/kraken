"""Harness v2 behaviours (docs/07-harness.md, docs/19 changes): allow rules,
taint, control files, exact-value redaction.

Each rule here is one the audit added: an operator-written exact allow rule
removes only its own question; taint and control files ask even in `auto`; a
configured secret value is removed wherever it appears, including inside a
shell command string.
"""

from __future__ import annotations

from pathlib import Path

from kraken.clock import FixedClock
from kraken.harness import approval, audit
from kraken.harness.wiring import AuditedTools
from kraken.journal import Journal
from kraken.provider import ToolCall
from kraken.tools import CATALOG

SPECS = {spec.name: spec for spec in CATALOG}
SECRET = "sk-supersecret-value-123"


def build(
    tmp_path: Path,
    *,
    mode: approval.Mode = approval.Mode.ASK,
    approver=None,
    allow: tuple[str, ...] = (),
    tainted=None,
    control_root: Path | None = None,
    secrets: tuple[str, ...] = (),
) -> tuple[AuditedTools, Journal]:
    clock = FixedClock(1_700_000_000_000)
    journal = Journal(tmp_path / "s.ndjson", clock, session="s")
    workspace = tmp_path / "ws"
    workspace.mkdir(exist_ok=True)
    tools = AuditedTools(
        audit.Audit(journal, clock, secrets=secrets),
        mode=mode,
        approver=approver,
        specs=SPECS,
        home=tmp_path,
        workspace=workspace,
        allow=allow,
        tainted=tainted,
        control_root=control_root,
    )
    return tools, journal


def kinds(journal: Journal) -> list[str]:
    return [record.kind for record in journal.read_all()]


def test_an_exact_allow_rule_removes_only_its_own_question(tmp_path: Path) -> None:
    tools, journal = build(tmp_path, allow=("git status",))

    outcome = tools(ToolCall(id="c1", name="shell", arguments={"cmd": "git status"}))

    assert outcome.ok is True
    assert "approval.request" not in kinds(journal)
    decisions = [r for r in journal.read_all() if r.kind == "approval.decision"]
    assert decisions[-1].payload["reason"] == "allow_rule"


def test_a_compound_command_is_not_covered_by_an_allow_rule(tmp_path: Path) -> None:
    # `git status; rm x` is not `git status`; the rule is exact on purpose.
    tools, journal = build(tmp_path, allow=("git status",))

    outcome = tools(ToolCall(id="c1", name="shell", arguments={"cmd": "git status; rm x"}))

    assert outcome.ok is False
    assert "approval.request" in kinds(journal)
    request = [r for r in journal.read_all() if r.kind == "approval.request"][0]
    assert request.payload["reason"] == "irreversible"


def test_tainted_asks_even_in_auto(tmp_path: Path) -> None:
    tools, journal = build(tmp_path, mode=approval.Mode.AUTO, tainted=lambda: True)

    outcome = tools(ToolCall(id="c1", name="shell", arguments={"cmd": "echo hi"}))

    assert outcome.ok is False
    request = [r for r in journal.read_all() if r.kind == "approval.request"][0]
    assert request.payload["reason"] == "tainted"


def test_tainted_ignores_an_allow_rule(tmp_path: Path) -> None:
    tools, journal = build(tmp_path, allow=("git status",), tainted=lambda: True)

    outcome = tools(ToolCall(id="c1", name="shell", arguments={"cmd": "git status"}))

    assert outcome.ok is False
    request = [r for r in journal.read_all() if r.kind == "approval.request"][0]
    assert request.payload["reason"] == "tainted"


def test_a_control_file_write_asks_even_in_auto(tmp_path: Path) -> None:
    engine_home = tmp_path / "kh"
    engine_home.mkdir()
    tools, journal = build(
        tmp_path, mode=approval.Mode.AUTO, control_root=engine_home
    )

    target = engine_home / "config.toml"
    outcome = tools(
        ToolCall(id="c1", name="write", arguments={"path": str(target), "content": "x"})
    )

    assert outcome.ok is False
    request = [r for r in journal.read_all() if r.kind == "approval.request"][0]
    assert request.payload["reason"] == "control_file"
    assert not target.exists()


def test_a_secret_value_is_redacted_inside_a_shell_command(tmp_path: Path) -> None:
    tools, journal = build(tmp_path, secrets=(SECRET,), mode=approval.Mode.AUTO)

    tools(
        ToolCall(
            id="c1",
            name="shell",
            arguments={"cmd": f"echo {SECRET}"},
        )
    )

    for record in journal.read_all():
        payload = str(record.payload)
        assert SECRET not in payload
    call = [r for r in journal.read_all() if r.kind == "tool.call"][0]
    assert call.payload["arguments"]["cmd"] == "echo [REDACTED]"


def test_the_result_text_is_stored_for_replay(tmp_path: Path) -> None:
    tools, journal = build(tmp_path, mode=approval.Mode.AUTO)

    tools(ToolCall(id="c1", name="shell", arguments={"cmd": "echo stored-text"}))

    result = [r for r in journal.read_all() if r.kind == "tool.result"][-1]
    assert "stored-text" in result.payload["text"]


def test_the_result_records_its_duration(tmp_path: Path) -> None:
    tools, journal = build(tmp_path, mode=approval.Mode.AUTO)

    outcome = tools(ToolCall(id="c1", name="shell", arguments={"cmd": "sleep 0.05"}))

    result = [r for r in journal.read_all() if r.kind == "tool.result"][-1]
    assert outcome.ok is True
    assert isinstance(result.payload["ms"], int)
    assert result.payload["ms"] >= 20
    assert outcome.ms >= 20
