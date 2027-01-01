"""The harness entry point the loop calls: one call in, one recorded outcome out.

`execute_tool` is the policy (approval, which path runs), `audit` is the record,
and `run` is the process. This module exists so a scripted loop in Python shares
the exact same order of operations as the real engine -- two orderings of the
same three steps is two chances for the journal to disagree with itself.
"""

from __future__ import annotations

import os
from collections.abc import Callable
from pathlib import Path
from typing import TypedDict

from kraken.harness import approval, audit, sandbox, taint
from concurrent.futures import ThreadPoolExecutor, as_completed
from kraken.hooks import EventBus

from kraken.harness.execute import (
    Approver,
    Call,
    Executed,
    Prepared,
    execute_tool,
    finish_tool,
    prepare_tool,
)
from kraken.loop import ToolOutcome
from kraken.provider import ToolCall
from kraken.tools import CATALOG, ToolSpec

# The one argument each tool resolves before acting. Only paths are listed:
# the guard must never learn to read a command string, because that is the
# scanner docs/14-tanpa-filter.md excludes.
class _CallArguments(TypedDict):
    inside_workspace: bool
    guard: Callable[[Call], str | None] | None
    env: dict[str, str]
    allow: tuple[str, ...]
    tainted: bool
    control_file: bool
    taint_state: taint.TaintState | None
    taint_enabled: bool


class _FinishArguments(TypedDict):
    audit_trail: audit.Audit
    binary: Path | None
    prefix: list[str]
    cwd: Path | None
    snapshots: bool
    timeout_s: int
    home: Path | None
    delegate_fn: Callable[[str], str] | None
    ask_fn: Callable[..., str | None] | None
    taint_state: taint.TaintState | None
    taint_enabled: bool


PATH_ARGUMENTS: dict[str, tuple[str, ...]] = {
    "read": ("path",),
    "write": ("path",),
    "edit": ("path",),
    "list": ("path",),
    "search": ("path",),
    "shell": ("cwd",),
}


def outside_workspace(
    workspace: Path, name: str, arguments: dict[str, object]
) -> str | None:
    """The first path argument that resolves outside `workspace`, if any.

    A missing path means the tool defaults to the workspace, so it is inside.
    Resolution is the same `resolve_inside` the sandbox tests cover: `..` and
    symlinks are judged by where they land.
    """
    for value in sandbox.tool_paths(name, arguments):
        try:
            sandbox.resolve_inside(workspace, value)
        except (RuntimeError, OSError):
            # `expanduser()` raises RuntimeError for an unknown user and a
            # broken symlink can raise OSError. A path the sandbox cannot
            # resolve is outside by definition: failing closed keeps one
            # model-supplied string from taking the session down.
            return value
    return None


def catalog_specs(catalog: tuple[ToolSpec, ...] = CATALOG) -> dict[str, ToolSpec]:
    """The catalog keyed by name, which is how a call is resolved."""
    return {spec.name: spec for spec in catalog}


class AuditedTools:
    """A callable the loop can use as `execute`, with the harness in front."""

    def __init__(
        self,
        audit_trail: audit.Audit,
        *,
        mode: approval.Mode = approval.Mode.ASK,
        approver: Approver | None = None,
        specs: dict[str, ToolSpec] | None = None,
        timeout_s: int = 120,
        home: Path | None = None,
        workspace: Path | None = None,
        confine: bool = False,
        allow: tuple[str, ...] = (),
        tool_env: tuple[str, ...] = (),
        tainted: Callable[[], bool] | None = None,
        control_root: Path | None = None,
        taint_state: taint.TaintState | None = None,
        taint_enabled: bool = True,
        binary: Path | None = None,
        isolation: str = "none",
        after_tool: str | tuple[str, ...] = "",
        snapshots: bool = False,
        bus: EventBus | None = None,
    ) -> None:
        self.audit_trail = audit_trail
        # Named lifecycle bus (docs/22): PreToolUse / PostToolUse /
        # PostToolUseFailure, observational like every hook.
        self.bus = bus
        # Observational hook (hooks.after_tool): runs after the result is
        # recorded, cannot veto, problems are journaled as hook.run ok=false.
        self.after_tool = (
            (after_tool,)
            if isinstance(after_tool, str) and after_tool
            else tuple(command for command in after_tool if command.strip())
        )
        # harness.checkpoints: snapshot before write/edit so /undo has bytes.
        self.snapshots = snapshots
        # Injected tool binary; None means "discover it" (toolproc.find_binary).
        self.binary = Path(binary) if binary is not None else None
        # Isolation prefix prepended to every rust-tool spawn ("none", "bwrap",
        # "user", "container"); filled at the end of __init__, once workspace
        # and home are known.
        self.isolation = isolation
        self.prefix: list[str] = []
        self.mode = mode
        self.approver = approver
        self.specs = specs if specs is not None else catalog_specs()
        self.timeout_s = timeout_s
        self.home = home
        # `workspace` is what "inside" means for approval and the sandbox. None
        # keeps the caller's own notion (tests inject one), which is honest for
        # a harness that was handed no project root.
        self.workspace = Path(workspace) if workspace is not None else None
        self.confine = confine
        self.allow = tuple(allow)
        self.tool_env = tuple(tool_env)
        # Both are hooks the engine wires once the taint state exists:
        # a callable for "is this session tainted", and the directory whose
        # files the engine owns.
        self.tainted = tainted
        self.control_root = Path(control_root) if control_root is not None else None
        self.taint_state = taint_state
        self.taint_enabled = taint_enabled
        # Set after construction by whoever builds the loop: the delegator
        # executes through this same callable, so neither can be built
        # fully before the other exists.
        self.delegator: Callable[[str], str] | None = None
        # The asker answers the clarify tool (question -> answer). Set after
        # construction like the delegator: the wire server owns it.
        self.asker: Callable[..., str | None] | None = None
        self.executed: list[Executed] = []
        if isolation != "none":
            from kraken.harness import isolation as isolation_mod

            self.prefix = isolation_mod.Isolation(isolation).wrap(
                [],
                workspace=self.workspace if self.workspace is not None else Path.cwd(),
                home=self.home,
            )

    def _call_arguments(self, call: ToolCall) -> _CallArguments:
        """The context one call runs with: guard, cleaned env, taint, control."""
        outside = (
            outside_workspace(self.workspace, call.name, call.arguments)
            if self.workspace is not None
            else None
        )
        guard: Callable[[Call], str | None] | None = None
        # The environment is always cleaned: KRAKEN_* never reaches a tool
        # process, sandbox or not, and `harness.tool_env` names the only extra
        # variables that pass through.
        environment = sandbox.clean_environment(
            extra={name: os.environ[name] for name in self.tool_env if name in os.environ}
        )
        if self.confine and self.workspace is not None:
            workspace = self.workspace

            def guard(candidate: Call) -> str | None:
                blocked = outside_workspace(workspace, candidate.name, candidate.arguments)
                if blocked is None:
                    return None
                return f"sandbox: {blocked!r} resolves outside {workspace}"

        return {
            "inside_workspace": outside is None,
            "guard": guard,
            "env": environment,
            "allow": self.allow,
            "tainted": _is_tainted(self),
            "control_file": _is_control_file(call, self.control_root),
            "taint_state": self.taint_state,
            "taint_enabled": self.taint_enabled,
        }

    def __call__(self, call: ToolCall) -> ToolOutcome:
        self._emit(
            "PreToolUse",
            {
                "session": self.audit_trail.journal.session,
                "tool": call.name,
                "call_id": call.id,
                "arguments": call.arguments,
            },
        )
        result = execute_tool(
            call,
            self.specs,
            mode=self.mode,
            audit_trail=self.audit_trail,
            approver=self.approver,
            timeout_s=self.timeout_s,
            home=self.home,
            delegate_fn=self.delegator,
            ask_fn=self.asker,
            binary=self.binary,
            prefix=self.prefix,
            cwd=self.workspace,
            snapshots=self.snapshots,
            **self._call_arguments(call),
        )
        self.executed.append(result)
        outcome = ToolOutcome(
            ok=result.ran, text=result.text, ms=result.ms, meta=dict(result.meta)
        )
        self._emit(
            "PostToolUse" if outcome.ok else "PostToolUseFailure",
            {
                "session": self.audit_trail.journal.session,
                "tool": call.name,
                "call_id": call.id,
                "ok": outcome.ok,
                "text": outcome.text,
                "ms": outcome.ms,
            },
        )
        self._after_tool_hook(call, outcome)
        if outcome.ok and call.name in ("write", "edit", "apply_patch"):
            path = call.arguments.get("path")
            self._emit(
                "FileChanged",
                {
                    "session": self.audit_trail.journal.session,
                    "tool": call.name,
                    "path": str(path) if isinstance(path, str) else "",
                },
            )
        return outcome

    def _emit(self, event: str, payload: dict[str, object]) -> None:
        """Emit one named lifecycle event; a failing hook never stops a call."""
        if self.bus is None:
            return
        try:
            self.bus.emit(event, payload)
        except Exception:  # noqa: BLE001 - observation must not stop a tool call
            return

    def _after_tool_hook(self, call: ToolCall, outcome: ToolOutcome) -> None:
        if not self.after_tool:
            return
        from kraken import hooks

        for command in self.after_tool:
            hooks.run_hook(
                command,
                {
                    "event": "tool",
                    "session": self.audit_trail.journal.session,
                    "tool": call.name,
                    "call_id": call.id,
                    "ok": outcome.ok,
                    "text": outcome.text,
                },
                self.audit_trail.journal,
            )

    def batchable(self, call: ToolCall) -> bool:
        """Whether this call may run beside its neighbours: read-only tools.

        A `read` has no effect a parallel sibling could race with, so the loop
        is allowed to group consecutive reads. Everything else -- exec, net,
        write, destructive -- keeps the strictly sequential order.
        """
        spec = self.specs.get(call.name)
        return spec is not None and spec.risk == "read"

    def execute_many(
        self, calls: list[ToolCall], workers: int = 4
    ) -> list[ToolOutcome]:
        """Read-only calls: decisions and journal in call order, processes in parallel.

        Each call is prepared (validated, approved, `tool.call` written) in
        call order before any process starts, so the journal keeps call before
        its own result and the approval questions still come one at a time.
        The results that come back keep the call order regardless of which
        worker finished first, so history and the wire do not depend on timing.
        """
        prepared = []
        for call in calls:
            args = self._call_arguments(call)
            prepared.append(
                prepare_tool(
                    call,
                    self.specs,
                    mode=self.mode,
                    audit_trail=self.audit_trail,
                    approver=self.approver,
                    inside_workspace=args["inside_workspace"],
                    guard=args["guard"],
                    allow=args["allow"],
                    tainted=args["tainted"],
                    control_file=args["control_file"],
                )
            )
        outcomes: dict[int, Executed] = {}
        pending: list[tuple[int, Prepared]] = []
        for index, item in enumerate(prepared):
            if item.skipped is not None:
                outcomes[index] = item.skipped
            else:
                pending.append((index, item))
        finish: _FinishArguments = {
            "audit_trail": self.audit_trail,
            "binary": self.binary,
            "prefix": self.prefix,
            "cwd": self.workspace,
            "snapshots": self.snapshots,
            "timeout_s": self.timeout_s,
            "home": self.home,
            "delegate_fn": self.delegator,
            "ask_fn": self.asker,
            "taint_state": self.taint_state,
            "taint_enabled": self.taint_enabled,
        }
        if len(pending) > 1 and workers > 1:
            with ThreadPoolExecutor(max_workers=min(workers, len(pending))) as pool:
                futures = {
                    pool.submit(finish_tool, item, **finish): index for index, item in pending
                }
                for future in as_completed(futures):
                    outcomes[futures[future]] = future.result()
        else:
            for index, item in pending:
                outcomes[index] = finish_tool(item, **finish)
        results = [outcomes[index] for index in range(len(prepared))]
        rendered: list[ToolOutcome] = []
        for call, result in zip(calls, results):
            self.executed.append(result)
            outcome = ToolOutcome(ok=result.ran, text=result.text, ms=result.ms)
            rendered.append(outcome)
            self._after_tool_hook(call, outcome)
        return rendered


def _is_tainted(tools: AuditedTools) -> bool:
    """Callable hook, bool, or the shared state object: any one of them may be set."""
    if tools.tainted is not None:
        return bool(tools.tainted()) if callable(tools.tainted) else bool(tools.tainted)
    return tools.taint_state.on if tools.taint_state is not None else False


def _is_control_file(call: ToolCall, root: Path | None) -> bool:
    """Whether a write/edit target is a file the engine owns.

    Ownership is the directory the engine writes its own state into, not a list
    of names: a file inside the config home is the engine's whether it is called
    config.toml or anything else.
    """
    if root is None or call.name not in ("write", "edit", "apply_patch"):
        return False
    for value in sandbox.tool_paths(call.name, call.arguments):
        try:
            target = Path(value).expanduser()
            if not target.is_absolute():
                target = Path.cwd() / target
            target.resolve().relative_to(root.expanduser().resolve())
            return True
        except (ValueError, OSError):
            continue
    return False


__all__ = ["Approver", "AuditedTools", "Executed", "catalog_specs", "execute_tool"]
