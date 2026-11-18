"""The harness entry point the loop calls: one call in, one recorded outcome out.

`execute_tool` is the policy (approval, which path runs), `audit` is the record,
and `run` is the process. This module exists so a scripted loop in Python shares
the exact same order of operations as the real engine -- two orderings of the
same three steps is two chances for the journal to disagree with itself.
"""

from __future__ import annotations

from pathlib import Path

from kraken.harness import approval, audit, sandbox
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
        environment = None
        if self.confine and self.workspace is not None:
            workspace = self.workspace
            # The sandbox promise has two halves: the path cage below, and an
            # environment that does not carry the parent's credentials. Passing
            # a cleaned map to the binary is the half that used to be declared
            # in docs/07 and never wired.
            environment = sandbox.clean_environment()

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
        )
        self.executed.append(result)
        return ToolOutcome(ok=result.ran, text=result.text, ms=result.ms)


__all__ = ["Approver", "AuditedTools", "Executed", "catalog_specs", "execute_tool"]
