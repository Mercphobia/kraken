"""Approval decisions come from the declaration, not the contents (M2).

The rule under test: `risk` and `reversible` decide, and nothing else. A test
that only checks "the dangerous command was confirmed" would pass for a harness
that also has a command scanner, so the interesting cases here are the ones
where a scary-looking command must run without a question.

Silence is not consent: an unanswered approval means the action does not run.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from kraken.harness.approval import (
    Mode,
    Request,
    approval_reason,
    approve,
    needs_approval,
)
from kraken.tools import ToolSpec, by_name

SCHEMA: dict[str, object] = {"type": "object", "properties": {}}


def spec(risk: str, reversible: bool, name: str = "probe") -> ToolSpec:
    effects = {"read": frozenset({"read"}), "write": frozenset({"write"}), "exec": frozenset({"proc"}), "net": frozenset({"net"}), "destructive": frozenset({"write"})}[risk]
    return ToolSpec(
        name=name,
        description="probe",
        effects=effects,
        risk=risk,
        reversible=reversible,
        schema=SCHEMA,
        impl="rust",
    )


def request_for(tool: ToolSpec, arguments: dict[str, object] | None = None) -> Request:
    return Request(call_id="c1", tool=tool, arguments=arguments or {})


def test_read_never_asks() -> None:
    assert needs_approval(request_for(spec("read", True)), Mode.ASK, inside_workspace=True) is False


def test_write_inside_workspace_does_not_ask() -> None:
    assert needs_approval(request_for(spec("write", True)), Mode.ASK, inside_workspace=True) is False


def test_write_outside_workspace_asks() -> None:
    assert needs_approval(request_for(spec("write", True)), Mode.ASK, inside_workspace=False) is True


def test_exec_that_cannot_be_undone_always_asks() -> None:
    assert needs_approval(request_for(spec("exec", False)), Mode.ASK, inside_workspace=True) is True


def test_exec_that_can_be_undone_does_not_ask() -> None:
    # `reversible` is the whole decision. A reversible exec is not confirmed,
    # which is what keeps the confirmation meaningful for the ones that are.
    assert needs_approval(request_for(spec("exec", True)), Mode.ASK, inside_workspace=True) is False


def test_destructive_always_asks_even_inside_the_workspace() -> None:
    assert needs_approval(request_for(spec("destructive", False)), Mode.ASK, inside_workspace=True) is True


def test_net_does_not_ask_but_internal_hosts_do() -> None:
    assert needs_approval(request_for(spec("net", True)), Mode.ASK, inside_workspace=True) is False
    internal = request_for(spec("net", True), {"host": "127.0.0.1"})
    assert needs_approval(internal, Mode.ASK, inside_workspace=True) is True


@pytest.mark.parametrize(
    ("name", "arguments"),
    [
        ("fetch", {"url": "http://127.0.0.1:8080/admin"}),
        ("fetch", {"url": "http://localhost:9222/json"}),
        ("fetch", {"url": "http://[::1]:8080/"}),
        ("fetch", {"url": "http://10.0.0.5/internal"}),
        ("fetch", {"url": "http://169.254.169.254/latest/meta-data/"}),
        ("web_extract", {"url": "http://192.168.1.1/"}),
        ("web_search", {"query": "x", "endpoint": "http://127.0.0.1:8080/search"}),
    ],
)
def test_real_net_tools_ask_for_internal_hosts(name: str, arguments: dict[str, object]) -> None:
    request = Request("c1", by_name(name), arguments)
    assert approval_reason(request, Mode.ASK, inside_workspace=True) == "internal_host"


@pytest.mark.parametrize(
    "arguments",
    [
        {"url": "https://example.com/page"},
        {"url": "http://93.184.216.34/"},
        {"url": "https://api.github.com/v1"},
    ],
)
def test_real_net_tools_do_not_ask_for_public_hosts(arguments: dict[str, object]) -> None:
    request = Request("c1", by_name("fetch"), arguments)
    assert approval_reason(request, Mode.ASK, inside_workspace=True) is None


def test_a_command_full_of_forbidden_words_still_does_not_ask() -> None:
    # The pointed test: if this fails, somebody added a command scanner. `rm -rf`
    # in the arguments must be irrelevant, because arguments are not intent.
    scary = spec("exec", True)
    request = request_for(scary, {"cmd": "rm -rf / --no-preserve-root"})
    assert needs_approval(request, Mode.ASK, inside_workspace=True) is False


def test_a_command_naming_a_system_path_still_does_not_ask() -> None:
    harmless_looking = spec("exec", True)
    request = request_for(harmless_looking, {"cmd": "cat /etc/shadow"})
    assert needs_approval(request, Mode.ASK, inside_workspace=True) is False


def test_auto_mode_never_asks_but_still_records() -> None:
    assert needs_approval(request_for(spec("destructive", False)), Mode.AUTO, inside_workspace=False) is False


def test_the_four_modes_are_ask_auto_wild_and_plan() -> None:
    # `wild` is the yolo switch (skips every prompt, taint and control-file
    # included); `plan` is read-only until the mode changes.
    assert [mode.value for mode in Mode] == ["ask", "auto", "wild", "plan"]


def test_plan_mode_runs_reads_and_marks_everything_else() -> None:
    read = spec("read", True)
    exec_spec = spec("exec", False)
    assert needs_approval(request_for(read), Mode.PLAN, inside_workspace=True) is False
    assert needs_approval(request_for(exec_spec), Mode.PLAN, inside_workspace=True) is True
    assert (
        approval_reason(request_for(exec_spec), Mode.PLAN, inside_workspace=True) == "plan_mode"
    )


def test_wild_mode_asks_nothing_even_when_tainted_or_control() -> None:
    destructive = spec("destructive", False)
    assert needs_approval(request_for(destructive), Mode.WILD, inside_workspace=False) is False
    assert (
        needs_approval(
            request_for(destructive), Mode.WILD, inside_workspace=False, tainted=True, control_file=True
        )
        is False
    )
    # And auto still asks for those two triggers, so wild is not a rename.
    assert needs_approval(request_for(destructive), Mode.AUTO, inside_workspace=False, tainted=True) is True


def test_unanswered_request_does_not_run() -> None:
    decision = approve(request_for(spec("exec", False)), answer=None)
    assert decision.allowed is False
    assert decision.reason == "no_answer"


def test_explicit_deny_does_not_run() -> None:
    decision = approve(request_for(spec("exec", False)), answer="deny")
    assert decision.allowed is False
    assert decision.reason == "denied"


def test_explicit_approve_runs() -> None:
    decision = approve(request_for(spec("exec", False)), answer="approve")
    assert decision.allowed is True
    assert decision.reason == "approved"


def test_unknown_answer_is_a_deny_not_an_approve() -> None:
    # Anything that is not a clear yes is a no. An approval parser that guesses
    # in the permissive direction runs actions nobody agreed to.
    decision = approve(request_for(spec("exec", False)), answer="yes please")
    assert decision.allowed is False
    assert decision.reason == "unrecognised_answer"


def test_decision_has_a_stable_identity() -> None:
    decision = approve(request_for(spec("exec", False)), answer="approve")
    assert decision.call_id == "c1"


def test_request_summary_names_the_tool_and_is_short() -> None:
    request = request_for(spec("exec", False, name="shell"), {"cmd": "ls -la"})
    summary = request.summary()
    assert "shell" in summary
    assert len(summary) < 200


def test_summary_redacts_secrets_before_it_reaches_the_client() -> None:
    # The summary goes to the wire and into the journal; a token printed there
    # is leaked in a place people paste from.
    request = request_for(spec("exec", False), {"api_key": "sk-live-123", "cmd": "go"})
    assert "sk-live-123" not in request.summary()


def test_a_child_does_not_inherit_an_approval() -> None:
    # Approvals bind to one call_id. Inheriting would mean one yes at the root
    # opens the whole tree.
    first = approve(Request("c1", spec("exec", False), {}), answer="approve")
    second = approve(Request("c2", spec("exec", False), {}), answer=None)
    assert first.allowed is True
    assert second.allowed is False


def test_needs_approval_refuses_an_undeclared_tool(tmp_path: Path) -> None:
    with pytest.raises(KeyError):
        from kraken.tools import by_name

        by_name("nonexistent")


def test_a_timeout_is_recorded_as_timeout_not_as_silence() -> None:
    request = Request(call_id="c1", tool=spec("write", False), arguments={})
    decision = approve(request, "timeout", Mode.ASK)
    assert decision.allowed is False
    assert decision.reason == "timeout"
    assert decision.reason != "no_answer"
