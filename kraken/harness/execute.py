"""One tool call, from declaration to recorded result.

Three modules do the work and this one orders them: approval decides, `run`
executes, `audit` records. The order is the policy -- nothing runs before it is
recorded, and a call that is not explicitly approved does not run at all -- so
it lives in one place instead of being repeated by every caller.

Most of the effort here is in the paths where a tool does not run. A tool that
ran and failed, a tool this engine does not know, and a tool that needs a person
who did not answer are three different facts, and collapsing them into "no text"
makes the journal lie about which one happened.

`Call` is a Protocol on `id`, `name` and `arguments` so the harness never imports
the provider: the loop owns the provider, and the harness must stay runnable
with a fake call in a test.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Protocol

from kraken.harness import approval, args as args_check, audit, run, taint
from kraken.tools import ToolSpec


class Call(Protocol):
    """What the harness needs from a tool call. `provider.ToolCall` satisfies it."""

    @property
    def id(self) -> str: ...

    @property
    def name(self) -> str: ...

    @property
    def arguments(self) -> dict[str, object]: ...


# Given a pending request and its one-line summary, returns "approve", "deny",
# or None when nobody answered. The summary is what a client renders, so the
# callback never has to build one.
Approver = Callable[[approval.Request, str], str | None]


@dataclass(frozen=True)
class Executed:
    """What the loop gets back: text for the model, and whether a tool ran."""

    text: str
    ms: int
    ran: bool
    # Side channel for the loop (tool_search names the tools it found). The
    # journal records what the model saw, so meta is never part of it.
    meta: dict[str, object] = field(default_factory=dict)


@dataclass(frozen=True)
class Prepared:
    """A call past the decision and the `tool.call` record, ready to run."""

    call: Call
    spec: ToolSpec | None
    skipped: Executed | None = None


def prepare_tool(
    call: Call,
    specs: dict[str, ToolSpec],
    *,
    mode: approval.Mode,
    audit_trail: audit.Audit,
    approver: Approver | None = None,
    inside_workspace: bool = True,
    guard: Callable[[Call], str | None] | None = None,
    allow: tuple[str, ...] = (),
    tainted: bool = False,
    control_file: bool = False,
) -> Prepared:
    """Everything up to and including the `tool.call` record.

    Returns a Prepared whose `skipped` holds the reason the call will not run,
    or None when a worker may proceed. Approvals happen here, in call order,
    so a batch of tool calls still asks its questions one at a time.
    """
    spec = specs.get(call.name)
    if spec is None:
        return Prepared(call, None, _skip(call, audit_trail, f"unknown tool {call.name!r}"))

    # A call that does not fit the declaration is refused before approval and
    # before any process starts: the schema is all the model was shown.
    problem = args_check.validate_arguments(spec.schema, call.arguments)
    if problem is not None:
        return Prepared(call, spec, _skip(call, audit_trail, f"invalid arguments: {problem}"))

    # A guard is a refusal by space, not by text: it may look at where a path
    # resolves and must never read the command string. It runs before approval
    # because a call the sandbox will not run should not ask a person either.
    if guard is not None:
        blocked = guard(call)
        if blocked is not None:
            return Prepared(call, spec, _skip(call, audit_trail, blocked))

    request = approval.Request(call_id=call.id, tool=spec, arguments=call.arguments)
    decision = _decide(
        request,
        mode,
        approver,
        inside_workspace,
        audit_trail,
        allow=allow,
        tainted=tainted,
        control_file=control_file,
    )
    audit_trail.approval_decision(call.id, decision.allowed, decision.reason)
    if not decision.allowed:
        return Prepared(call, spec, _skip(call, audit_trail, decision.reason))

    # Recorded before it runs: an action that is not in the journal did not
    # happen, so it must not happen before the journal can hold it.
    audit_trail.tool_call_record_note(call.id, spec.name, call.arguments, spec.risk)
    return Prepared(call, spec)


def finish_tool(
    prepared: Prepared,
    *,
    audit_trail: audit.Audit,
    binary: Path | None = None,
    timeout_s: int = 120,
    home: Path | None = None,
    delegate_fn=None,  # Callable[[str], str] | None, forwarded to the tool runner
    ask_fn=None,  # Callable[..., str | None] | None, forwarded to the tool runner
    env: dict[str, str] | None = None,
    taint_state: taint.TaintState | None = None,
    taint_enabled: bool = True,
    prefix: list[str] | None = None,
    cwd: Path | None = None,
    snapshots: bool = False,
) -> Executed:
    """Run a prepared call and record its outcome."""
    if prepared.skipped is not None:
        return prepared.skipped
    spec = prepared.spec
    call = prepared.call
    if spec is None:
        return _skip(call, audit_trail, f"unknown tool {call.name!r}")
    if snapshots and home is not None and spec.name in ("write", "edit", "apply_patch"):
        from kraken import checkpoints
        from kraken.harness import sandbox

        base = cwd if cwd is not None else Path.cwd()
        for raw_path in sandbox.tool_paths(spec.name, call.arguments):
            target = Path(raw_path).expanduser()
            if not target.is_absolute():
                target = base / target
            try:
                checkpoints.snapshot(
                    Path(home),
                    audit_trail.journal.session,
                    tool=spec.name,
                    call_id=call.id,
                    path=target,
                )
            except OSError:
                # A snapshot that cannot be written never blocks the tool; the
                # journal still has the call, which is the primary record.
                pass
    started = time.monotonic()
    try:
        result = run.run_tool(
            spec,
            call.arguments,
            binary=binary,
            timeout_s=timeout_s,
            home=home,
            delegate_fn=delegate_fn,
            ask_fn=ask_fn,
            env=env,
            prefix=prefix,
            cwd=cwd,
        )
    except run.ToolNotRun as error:
        return _skip(call, audit_trail, str(error))
    ms = int((time.monotonic() - started) * 1000)

    text = run.text_for_model(result)
    if audit_trail.secrets:
        # Exact secret values (provider key, redact_env) never reach the model
        # or the journal: docs/18 section 7 says secrets stay out of both.
        text = audit.scrub(text, audit_trail.secrets)
    if spec.taint_origin and taint_state is not None and taint_enabled:
        # Record the origin before the model sees the text. The wrapped form is
        # what goes into the journal too: it is what the model was given.
        taint_state.mark()
        audit_trail.journal.append("taint.set", {"tool": spec.name, "call_id": call.id})
        text = taint.wrap(text, tool=spec.name, call_id=call.id, nonce=taint.new_nonce())
    audit_trail.tool_result_note(call.id, spec.name, result.ok, text, ms=ms)
    return Executed(text=text, ms=ms, ran=True, meta=dict(result.meta))


def execute_tool(
    call: Call,
    specs: dict[str, ToolSpec],
    *,
    mode: approval.Mode,
    audit_trail: audit.Audit,
    approver: Approver | None = None,
    binary: Path | None = None,
    timeout_s: int = 120,
    inside_workspace: bool = True,
    home: Path | None = None,
    delegate_fn=None,  # Callable[[str], str] | None, forwarded to the tool runner
    ask_fn=None,  # Callable[..., str | None] | None, forwarded to the tool runner
    guard: Callable[[Call], str | None] | None = None,
    env: dict[str, str] | None = None,
    allow: tuple[str, ...] = (),
    tainted: bool = False,
    control_file: bool = False,
    taint_state: taint.TaintState | None = None,
    taint_enabled: bool = True,
    prefix: list[str] | None = None,
    cwd: Path | None = None,
    snapshots: bool = False,
) -> Executed:
    """Run one call, or record why it did not run.

    Tool failures come back as text with the reason attached, because the model
    reads it and decides what next. A failure to *start* the tool is not a tool
    failure; it becomes `tool.skipped`, and the loop reports it as a call that
    produced no result.
    """
    prepared = prepare_tool(
        call,
        specs,
        mode=mode,
        audit_trail=audit_trail,
        approver=approver,
        inside_workspace=inside_workspace,
        guard=guard,
        allow=allow,
        tainted=tainted,
        control_file=control_file,
    )
    return finish_tool(
        prepared,
        audit_trail=audit_trail,
        binary=binary,
        timeout_s=timeout_s,
        home=home,
        delegate_fn=delegate_fn,
        ask_fn=ask_fn,
        env=env,
        taint_state=taint_state,
        taint_enabled=taint_enabled,
        prefix=prefix,
        cwd=cwd,
        snapshots=snapshots,
    )


def _decide(
    request: approval.Request,
    mode: approval.Mode,
    approver: Approver | None,
    inside_workspace: bool,
    audit_trail: audit.Audit,
    *,
    allow: tuple[str, ...] = (),
    tainted: bool = False,
    control_file: bool = False,
) -> approval.Decision:
    reason = approval.approval_reason(
        request,
        mode,
        inside_workspace,
        tainted=tainted,
        control_file=control_file,
        allow=allow,
    )
    if mode is approval.Mode.PLAN and reason is not None:
        return approval.Decision(request.call_id, False, "plan_mode")
    if reason is None:
        if mode is approval.Mode.WILD:
            # Distinct from "approved": nobody was asked, and the journal says so.
            return approval.Decision(request.call_id, True, "wild")
        # An exact allow rule only removes the question; the decision still says
        # which way it was removed (`allow-rule`), so the journal can tell an
        # operator-written rule from a person pressing yes.
        if (
            mode is approval.Mode.ASK
            and request.tool.risk == "exec"
            and not request.tool.reversible
            and approval.matches_allow(request, allow)
        ):
            return approval.Decision(request.call_id, True, "allow_rule")
        return approval.approve(request, "approve", mode)
    summary = request.summary()
    audit_trail.approval_request(request.call_id, summary, reason)
    answer = approver(request, summary) if approver is not None else None
    # `tainted` and `control_file` are the two triggers `auto` does not skip,
    # so silence there is silence, not consent: the auto shortcut would approve
    # without an answer and the trigger would mean nothing.
    deciding_mode = approval.Mode.ASK if reason in ("tainted", "control_file") else mode
    return approval.approve(request, answer, deciding_mode)


def _skip(call: Call, audit_trail: audit.Audit, reason: str) -> Executed:
    audit_trail.journal.append(
        "tool.skipped", {"call_id": call.id, "name": call.name, "reason": reason}
    )
    if reason == "plan_mode":
        return Executed(
            text="[not run: plan mode runs read-only tools only; write the plan out and wait]",
            ms=0,
            ran=False,
        )
    return Executed(text=f"[not run: {reason}]", ms=0, ran=False)
