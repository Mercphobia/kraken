"""Session lifecycle and delegation lineage.

A session is one conversation and one journal file, so the session id is the
journal's own session name and records never carry a session argument. Nothing
here deletes a file: `delete` writes a tombstone and `rename` writes a record,
because the journal is append-only and removing a line breaks the chain for
every record after it.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

from kraken.clock import Clock
from kraken.journal import Journal, new_id

# Session ids become file names, so anything that could escape the directory is
# refused at construction rather than sanitized into something else.
SESSION_ID = re.compile(r"^[0-9A-Za-z][0-9A-Za-z._-]{0,63}$")


@dataclass
class Session:
    id: str
    cwd: str
    name: str = ""
    title: str = ""
    created: int = 0
    turns: list[str] = field(default_factory=list)
    messages: list[dict[str, object]] = field(default_factory=list)
    delegated: list[str] = field(default_factory=list)
    deleted: bool = False

    @property
    def label(self) -> str:
        """Derived once, here, so no client invents its own fallback order."""
        if self.name:
            return self.name
        if self.title:
            return self.title
        return self.id


class SessionStore:
    """Filesystem-backed session registry: one journal per session id."""

    def __init__(self, root: Path, clock: Clock) -> None:
        self.root = Path(root)
        self.clock = clock
        self._sessions: dict[str, Session] = {}
        self._journals: dict[str, Journal] = {}

    def journal_for(self, session_id: str) -> Journal:
        if session_id not in self._journals:
            if not SESSION_ID.match(session_id):
                raise ValueError(f"invalid session id {session_id!r}")
            self._journals[session_id] = Journal(
                self.root / f"{session_id}.ndjson", self.clock, session=session_id
            )
        return self._journals[session_id]

    def create(self, cwd: str, name: str = "") -> Session:
        session = Session(id=new_id(self.clock.now_ms()), cwd=cwd, name=name)
        session.created = self.clock.now_ms()
        if not SESSION_ID.match(session.id):
            raise ValueError(f"generated session id is not a valid name {session.id!r}")
        self._sessions[session.id] = session
        self.journal_for(session.id).append(
            "session.created", {"cwd": cwd, "name": name}
        )
        return session

    def get(self, session_id: str) -> Session:
        try:
            return self._sessions[session_id]
        except KeyError as error:
            raise KeyError(f"unknown session {session_id!r}") from error

    def all(self) -> list[Session]:
        # Deleted sessions stay listed behind the flag; the caller decides
        # whether to render them. Filtering here would make `--all` a lie.
        return list(self._sessions.values())

    def rename(self, session_id: str, name: str) -> Session:
        session = self.get(session_id)
        session.name = name
        # An empty rename is legal and means "no name", which falls back to the
        # title. Storing a blank title instead would render an empty row.
        self.journal_for(session_id).append("session.renamed", {"name": name})
        return session

    def delete(self, session_id: str) -> Session:
        session = self.get(session_id)
        session.deleted = True
        self.journal_for(session_id).append("session.deleted", {})
        return session

    def set_title(self, session_id: str, title: str) -> Session:
        session = self.get(session_id)
        if session.title:
            # The first prompt wins; a later turn must not retitle the session.
            return session
        session.title = title
        self.journal_for(session_id).append("session.titled", {"title": title})
        return session


@dataclass(frozen=True)
class Lineage:
    """The delegation chain for one turn, root first.

    A three-level delegation reads [None, root, mid] for the grandchild: the
    first entry is the absent parent above the root. The length is always one
    more than the number of delegations.
    """

    chain: list[str | None]


def record_lineage(journal: Journal, turn: str) -> Lineage:
    """Walk parent links backwards from `turn`, then flip to root-first order.

    The subtle part is what a child records. A child turn inherits the
    assigner's turn id as its own parent_turn, and after writing its first
    record it swaps that for its own id, otherwise every grandchild points at
    the root and the chain collapses to a single level.
    """
    parents: dict[str, str | None] = {}
    for record in journal.read_all():
        if record.kind != "turn.start":
            continue
        identifier = record.payload.get("turn")
        if not isinstance(identifier, str):
            identifier = record.id
        parent = record.payload.get("parent_turn")
        parents[identifier] = parent if isinstance(parent, str) else None

    walking: list[str] = []
    current: str | None = turn
    seen: set[str] = set()
    while current is not None and current not in seen:
        seen.add(current)
        walking.append(current)
        current = parents.get(current)

    chain: list[str | None] = [None]
    # walking is child-first; reversing puts the root next to the leading None.
    for step in reversed(walking):
        chain.append(step)
    return Lineage(chain=chain)
