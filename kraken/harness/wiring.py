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

from kraken.harness import approval, audit, sandbox, taint
from kraken.harness.execute import Approver, Executed, execute_tool
from kraken.loop import ToolOutcome
from kraken.provider import ToolCall
from kraken.tools import CATALOG, ToolSpec

# The one argument each tool resolves before acting. Only paths are listed:
# the guard must never learn to read a command string, because that is the
# scanner docs/14-tanpa-filter.md excludes.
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
    for key in PATH_ARGUMENTS.get(name, ()):
        value = arguments.get(key)
        if not isinstance(value, str) or not value:
            continue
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
    ) -> None:
        self.audit_trail = audit_trail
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
        self.delegator = None
        self.executed: list[Executed] = []

    def __call__(self, call: ToolCall) -> ToolOutcome:
        outside = (
            outside_workspace(self.workspace, call.name, call.arguments)
            if self.workspace is not None
            else None
        )
        guard = None
        # The environment is always cleaned: KRAKEN_* never reaches a tool
        # process, sandbox or not, and `harness.tool_env` names the only extra
        # variables that pass through.
        environment = sandbox.clean_environment(
            extra={name: os.environ[name] for name in self.tool_env if name in os.environ}
        )
        if self.confine and self.workspace is not None:
            workspace = self.workspace

            def guard(candidate) -> str | None:
                blocked = outside_workspace(workspace, candidate.name, candidate.arguments)
                if blocked is None:
                    return None
                return f"sandbox: {blocked!r} resolves outside {workspace}"

        result = execute_tool(
            call,
            self.specs,
            mode=self.mode,
            audit_trail=self.audit_trail,
            approver=self.approver,
            timeout_s=self.timeout_s,
            home=self.home,
            delegate_fn=self.delegator,
            inside_workspace=outside is None,
            guard=guard,
            env=environment,
            allow=self.allow,
            tainted=_is_tainted(self),
            control_file=_is_control_file(call, self.control_root),
            taint_state=self.taint_state,
            taint_enabled=self.taint_enabled,
        )
        self.executed.append(result)
        return ToolOutcome(ok=result.ran, text=result.text, ms=result.ms)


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
    if root is None or call.name not in ("write", "edit"):
        return False
    value = call.arguments.get("path")
    if not isinstance(value, str) or not value:
        return False
    try:
        target = Path(value).expanduser()
        if not target.is_absolute():
            target = Path.cwd() / target
        target.resolve().relative_to(root.expanduser().resolve())
        return True
    except (ValueError, OSError):
        return False


__all__ = ["Approver", "AuditedTools", "Executed", "catalog_specs", "execute_tool"]
