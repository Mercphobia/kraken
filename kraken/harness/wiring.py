"""The harness entry point the loop calls: one call in, one recorded outcome out.

`execute_tool` is the policy (approval, which path runs), `audit` is the record,
and `run` is the process. This module exists so a scripted loop in Python shares
the exact same order of operations as the real engine -- two orderings of the
same three steps is two chances for the journal to disagree with itself.
"""

from __future__ import annotations

from pathlib import Path

from kraken.harness import approval, audit
from kraken.harness.execute import Approver, Executed, execute_tool
from kraken.loop import ToolOutcome
from kraken.provider import ToolCall
from kraken.tools import CATALOG, ToolSpec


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
    ) -> None:
        self.audit_trail = audit_trail
        self.mode = mode
        self.approver = approver
        self.specs = specs if specs is not None else catalog_specs()
        self.timeout_s = timeout_s
        self.home = home
        # Set after construction by whoever builds the loop: the delegator
        # executes through this same callable, so neither can be built
        # fully before the other exists.
        self.delegator = None
        self.executed: list[Executed] = []

    def __call__(self, call: ToolCall) -> ToolOutcome:
        result = execute_tool(
            call,
            self.specs,
            mode=self.mode,
            audit_trail=self.audit_trail,
            approver=self.approver,
            timeout_s=self.timeout_s,
            home=self.home,
            delegate_fn=self.delegator,
        )
        self.executed.append(result)
        return ToolOutcome(ok=result.ran, text=result.text, ms=result.ms)


__all__ = ["Approver", "AuditedTools", "Executed", "catalog_specs", "execute_tool"]
