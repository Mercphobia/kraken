"""Memory: facts that hold in every session (docs/10-skills.md).

Two targets: `user` (about the person) and `memory` (the agent's own
notes). Memory is loaded into every turn, so it is quota'd: an unbounded
memory charges every future turn for facts nobody re-reads. When the quota
is full the store refuses the addition and shows what it currently holds --
the refusal carries the material a consolidation needs, instead of a bare
"no" that forces a second round trip to find out why.
"""

from __future__ import annotations

from pathlib import Path
from typing import cast

from kraken.store import Store, Value

# why: 2200 characters is the default quota the plan fixes -- large enough
# for the facts that matter every session, small enough that the whole
# memory costs a bounded slice of every turn's context.
DEFAULT_QUOTA_CHARS = 2200

TARGETS = ("user", "memory")


class MemoryFullError(RuntimeError):
    """The quota is full; the message lists the current contents."""


class MemoryStore:
    def __init__(self, path: Path, quota_chars: int = DEFAULT_QUOTA_CHARS) -> None:
        self._store = Store(Path(path))
        self._quota = quota_chars

    def _check_target(self, target: str) -> None:
        if target not in TARGETS:
            raise ValueError(f"memory: unknown target {target!r} (expected one of {TARGETS})")

    def facts(self, target: str) -> list[str]:
        self._check_target(target)
        raw = self._store.get(target)
        return [str(item) for item in raw] if isinstance(raw, list) else []

    def all_facts(self) -> list[str]:
        """Every fact, user target first: the order context assembly uses."""
        return [*self.facts("user"), *self.facts("memory")]

    def total_chars(self) -> int:
        return sum(len(fact) for fact in self.all_facts())

    def add(self, target: str, fact: str) -> None:
        self._check_target(target)
        if self.total_chars() + len(fact) > self._quota:
            contents = "\n".join(f"- {held}" for held in self.all_facts())
            raise MemoryFullError(
                f"memory is full ({self.total_chars()}/{self._quota} chars); "
                f"consolidate before adding. Current contents:\n{contents}"
            )
        self._store.set(target, cast(Value, [*self.facts(target), fact]))

    def remove(self, target: str, index: int) -> str:
        """Drop one fact by position -- the consolidation the quota asks for."""
        self._check_target(target)
        facts = self.facts(target)
        removed = facts.pop(index)
        self._store.set(target, cast(Value, facts))
        return removed
