"""Audit: what gets written, before it happens, with secrets redacted.

Two rules carry the weight. `tool.call` is journaled before the tool runs, so a
tool that crashes leaves both the call and the failure; and arguments whose key
names look like credentials are redacted before they are written, because a
journal holding a token is a leak waiting to be found.

What stays out is deliberate: file contents and full tool output. The journal is
evidence, not a transcript.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from kraken.clock import FixedClock
from kraken.harness.audit import Audit, redact
from kraken.journal import Journal


def test_redaction_hits_key_shaped_names() -> None:
    arguments = {"api_key": "sk-live", "token": "abc", "password": "hunter2"}
    redacted = redact(arguments)
    assert redacted == {
        "api_key": "[REDACTED]",
        "token": "[REDACTED]",
        "password": "[REDACTED]",
    }


def test_redaction_is_case_insensitive_and_matches_substrings() -> None:
    arguments = {"API_KEY": "x", "github_token": "y", "clientSecret": "z"}
    assert redact(arguments) == {
        "API_KEY": "[REDACTED]",
        "github_token": "[REDACTED]",
        "clientSecret": "[REDACTED]",
    }


def test_redaction_keeps_ordinary_arguments() -> None:
    arguments = {"cmd": "ls -la", "path": "a.txt", "offset": 10}
    assert redact(arguments) == arguments


def test_redaction_walks_nested_values() -> None:
    arguments = {"env": {"DB_PASSWORD": "x", "PATH": "/bin"}}
    assert redact(arguments) == {"env": {"DB_PASSWORD": "[REDACTED]", "PATH": "/bin"}}


def test_redaction_does_not_mutate_the_callers_dict() -> None:
    # The tool still has to run with the real value; only the record is redacted.
    arguments = {"api_key": "sk-live"}
    redact(arguments)
    assert arguments == {"api_key": "sk-live"}


def make_audit(tmp_path: Path) -> tuple[Audit, Journal]:
    clock = FixedClock(1_700_000_000_000)
    journal = Journal(tmp_path / "s.ndjson", clock, session="s")
    return Audit(journal, clock), journal


def test_tool_call_is_written_before_the_tool_runs(tmp_path: Path) -> None:
    audit, journal = make_audit(tmp_path)
    seen: list[list[str]] = []

    def tool() -> str:
        seen.append([record.kind for record in journal.read_all()])
        return "done"

    audit.tool_call(
        call_id="c1",
        name="shell",
        arguments={"cmd": "ls"},
        risk="exec",
        body=tool,
    )
    # The assertion is ordering, not existence: at the moment the tool ran, the
    # call was already on disk.
    assert seen[0] == ["tool.call"]


def test_tool_call_does_not_run_when_it_cannot_be_recorded(tmp_path: Path) -> None:
    # The ordering rule is only meaningful if a failed record stops the tool.
    # chmod does not test it here: the tests run as root, where a read-only file
    # is still writable. A journal whose file is a directory fails to open for
    # every user, which is the real condition being simulated.
    audit, journal = make_audit(tmp_path)
    journal.path.unlink(missing_ok=True)
    journal.path.mkdir()

    ran: list[bool] = []
    with pytest.raises(Exception):
        audit.tool_call(
            call_id="c1",
            name="shell",
            arguments={},
            risk="exec",
            body=lambda: ran.append(True) or "",
        )
    assert ran == []


def test_recorded_arguments_are_redacted(tmp_path: Path) -> None:
    audit, journal = make_audit(tmp_path)
    audit.tool_call(
        call_id="c1",
        name="shell",
        arguments={"api_key": "sk-live", "cmd": "go"},
        risk="exec",
        body=lambda: "ok",
    )
    record = journal.read_all()[0]
    payload = record.payload
    assert payload["arguments"] == {"api_key": "[REDACTED]", "cmd": "go"}
    assert "sk-live" not in journal.path.read_text(encoding="utf-8")


def test_tool_call_records_risk_and_call_id(tmp_path: Path) -> None:
    audit, journal = make_audit(tmp_path)
    audit.tool_call(call_id="c9", name="write", arguments={}, risk="write", body=lambda: "")
    payload = journal.read_all()[0].payload
    assert payload["call_id"] == "c9"
    assert payload["risk"] == "write"
    assert payload["name"] == "write"


def test_failure_is_recorded_as_tool_error_not_result(tmp_path: Path) -> None:
    audit, journal = make_audit(tmp_path)
    with pytest.raises(RuntimeError):
        audit.tool_call(
            call_id="c1",
            name="read",
            arguments={"path": "a"},
            risk="read",
            body=lambda: (_ for _ in ()).throw(RuntimeError("permission denied")),
        )
    kinds = [record.kind for record in journal.read_all()]
    assert kinds == ["tool.call", "tool.error"]
    error = journal.read_all()[1].payload
    assert "permission denied" in str(error["message"])


def test_result_records_the_text_capped_and_a_summary(tmp_path: Path) -> None:
    audit, journal = make_audit(tmp_path)
    audit.tool_call(
        call_id="c1",
        name="read",
        arguments={"path": "a"},
        risk="read",
        body=lambda: "x" * 40_000,
    )
    result = journal.read_all()[1].payload
    # Resume and replay read the text the model saw back from the journal, so it
    # is stored -- capped at the tool contract's 32 KB. The summary stays short
    # for clients that render one line.
    assert result["bytes"] == 40_000
    assert len(result["text"]) == 32_768
    assert result["truncated_summary"] is True
    assert len(result["summary"]) == 200


def test_result_records_duration(tmp_path: Path) -> None:
    audit, journal = make_audit(tmp_path)
    audit.tool_call(call_id="c1", name="read", arguments={}, risk="read", body=lambda: "ok")
    assert "ms" in journal.read_all()[1].payload


def test_approval_request_and_decision_are_both_recorded(tmp_path: Path) -> None:
    audit, journal = make_audit(tmp_path)
    audit.approval_request(call_id="c1", summary="shell: ls -la", reason="cannot be undone")
    audit.approval_decision(call_id="c1", allowed=False, reason="no_answer")
    kinds = [record.kind for record in journal.read_all()]
    assert kinds == ["approval.request", "approval.decision"]
    decision = journal.read_all()[1].payload
    assert decision["allowed"] is False


def test_audit_redacts_the_approval_summary_too(tmp_path: Path) -> None:
    audit, journal = make_audit(tmp_path)
    audit.approval_request(
        call_id="c1", summary="shell: curl -H 'Authorization: Bearer sk-live'", reason="x"
    )
    text = journal.path.read_text(encoding="utf-8")
    assert "sk-live" not in text


def test_budget_warning_and_exhaustion_are_recorded(tmp_path: Path) -> None:
    audit, journal = make_audit(tmp_path)
    audit.budget_warning(kind="tokens", used=80, limit=100)
    audit.budget_exhausted(kind="tokens", used=100, limit=100)
    kinds = [record.kind for record in journal.read_all()]
    assert kinds == ["budget.warn", "budget.exhausted"]
    assert journal.read_all()[1].payload["used"] == 100
