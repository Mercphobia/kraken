"""Delegation: a turn assigns work to a child turn (docs/05-engine.md).

The child runs in the same journal, on the same provider and tool path, with
its turn.start carrying `parent_turn` -- the assigner's turn id -- which is
what `record_lineage` walks. The assigner is whichever turn is still open
when the delegation happens; a child that delegates again finds its own
turn open, so grandchildren point at their parent, not at the root, and
the chain keeps every level.

Depth is capped. A delegation chain that only stops when the budget dies
has no single place that decided to stop, and "the budget ran out" is not
a lineage anyone can audit.
"""

from __future__ import annotations

import copy

from kraken.clock import Clock
from kraken.journal import Journal
from kraken.loop import Budget, Execution, Loop
from kraken.provider import Provider

# why: the cap comes from `budget.max_delegation_depth` (default 3); past it
# the chain is a loop wearing a hierarchy's clothes.
MAX_DEPTH = 3


class DelegationError(RuntimeError):
    """Delegation cannot proceed: the depth cap, stated as a decision."""


class Delegator:
    """Callable the delegate tool runs: prompt in, the child's answer out."""

    def __init__(
        self,
        *,
        journal: Journal,
        provider: Provider,
        clock: Clock,
        execute: Execution,
        system: str,
        tools: list[dict[str, object]],
        budget_limits: tuple[int, int, int],
        max_depth: int = MAX_DEPTH,
        window_tokens: int = 0,
        retries: int = 0,
        fallbacks: list[Provider] | None = None,
        tainted=None,
        bus=None,
    ) -> None:
        self._journal = journal
        self._provider = provider
        self._clock = clock
        self._execute = execute
        self._system = system
        self._tools = tools
        self._budget_limits = budget_limits
        self._max_depth = max_depth
        self._window_tokens = window_tokens
        self._retries = retries
        self._fallbacks = list(fallbacks or [])
        self._tainted = tainted
        self._bus = bus
        self._depth = 0

    def _open_turn(self) -> str | None:
        """The innermost turn that has started and not yet ended."""
        started: list[str] = []
        ended: set[str] = set()
        for record in self._journal.read_all():
            turn = record.payload.get("turn")
            if not isinstance(turn, str):
                continue
            if record.kind == "turn.start":
                started.append(turn)
            elif record.kind == "turn.end":
                ended.add(turn)
        open_turns = [turn for turn in started if turn not in ended]
        return open_turns[-1] if open_turns else None

    def _provider_for(self, model: str) -> Provider:
        """The child's provider: a copy with `model` set when one was named.

        Empty model keeps the parent's provider untouched, so a delegation
        without a model costs nothing. A copy is enough because a provider's
        model is a plain attribute; the parent's provider is never mutated.
        """
        if not model or model == getattr(self._provider, "model", ""):
            return self._provider
        child = copy.copy(self._provider)
        child.model = model
        return child

    def __call__(self, prompt: str, model: str = "") -> str:
        if self._depth >= self._max_depth:
            raise DelegationError(
                f"delegate: depth cap {self._max_depth} reached; the chain stops here by decision"
            )
        child = Loop(
            journal=self._journal,
            provider=self._provider_for(model),
            clock=self._clock,
            execute=self._execute,
            budget=Budget(*self._budget_limits),
            tools=self._tools,
            system=self._system,
            window_tokens=self._window_tokens,
            retries=self._retries,
            fallbacks=list(self._fallbacks),
            tainted=self._tainted,
            bus=self._bus,
        )
        self._emit("SubagentStart", {"prompt": prompt, "depth": self._depth + 1})
        self._depth += 1
        try:
            result = child.run(prompt, parent_turn=self._open_turn())
        finally:
            self._depth -= 1
            self._emit(
                "SubagentStop",
                {"prompt": prompt, "depth": self._depth},
            )
        return result.answer

    def _emit(self, event: str, payload: dict[str, object]) -> None:
        """Emit one named lifecycle event; a failing hook never stops a child."""
        if self._bus is None:
            return
        try:
            self._bus.emit(event, {"session": self._journal.session, **payload})
        except Exception:  # noqa: BLE001 - observation must not stop delegation
            return
