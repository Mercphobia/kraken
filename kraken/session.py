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
from kraken.journal import Journal, JournalError, Payload, new_id

# Session ids become file names, so anything that could escape the directory is
# refused at construction rather than sanitized into something else.
SESSION_ID = re.compile(r"^[0-9A-Za-z][0-9A-Za-z._-]{0,63}$")

# why: 1 is the layout the opening record carries today; a journal written by a
# later version names its own number and this build refuses to guess (docs/05)
SCHEMA_VERSION = 1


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
    """Filesystem-backed session registry: one journal per session id.

    The journal is the source of truth. Nothing here keeps a second copy of a
    session that could disagree with it: loading replays the records in order,
    and every mutation writes a record first. A cache filled only by `create()`
    looked right in every test that made its own data, and lost every session
    written by another process -- which is what `kraken sessions` saw.
    """

    def __init__(self, root: Path, clock: Clock) -> None:
        self.root = Path(root)
        self.clock = clock
        self._journals: dict[str, Journal] = {}

    def journal_for(self, session_id: str) -> Journal:
        if session_id not in self._journals:
            if not SESSION_ID.match(session_id):
                raise ValueError(f"invalid session id {session_id!r}")
            self._journals[session_id] = Journal(
                self.root / f"{session_id}.ndjson", self.clock, session=session_id
            )
        return self._journals[session_id]

    def session_ids(self) -> list[str]:
        """Journal files that carry a valid session id, oldest first.

        The id starts with a millisecond timestamp, so name order is creation
        order. A file that is not a journal is ignored rather than parsed: the
        directory is also where a person puts notes.
        """
        if not self.root.exists():
            return []
        names = [
            path.stem
            for path in self.root.glob("*.ndjson")
            if SESSION_ID.match(path.stem)
        ]
        return sorted(names)

    def load(self, session_id: str) -> Session:
        """Rebuild one session by replaying its records. Read-only."""
        session = Session(id=session_id, cwd="")
        for record in self.journal_for(session_id).read_all():
            self._apply(session, record.kind, record.payload)
        if session.created == 0:
            # `session.created` never carried a timestamp; the id does --
            # `new_id` starts with 13 hex digits of milliseconds. Derived here
            # so sorting by "recent" means something for old and new journals.
            prefix = session_id[:13]
            if len(prefix) == 13 and all(ch in "0123456789ABCDEFabcdef" for ch in prefix):
                session.created = int(prefix, 16)
        return session

    def _apply(self, session: Session, kind: str, payload: Payload) -> None:
        """One record, applied to the state it describes.

        Unknown kinds are ignored on purpose: a journal written by a later
        version must still be listable, and guessing at a record's meaning is
        worse than leaving the state as it was.
        """
        if kind == "session.created":
            cwd = payload.get("cwd")
            name = payload.get("name")
            session.cwd = cwd if isinstance(cwd, str) else ""
            session.name = name if isinstance(name, str) else ""
        elif kind == "session.renamed":
            name = payload.get("name")
            session.name = name if isinstance(name, str) else ""
        elif kind == "session.titled":
            title = payload.get("title")
            session.title = title if isinstance(title, str) else ""
        elif kind == "session.deleted":
            session.deleted = True
        elif kind == "turn.start":
            turn = payload.get("turn")
            if isinstance(turn, str):
                session.turns.append(turn)

    def create(self, cwd: str, name: str = "") -> Session:
        session = Session(id=new_id(self.clock.now_ms()), cwd=cwd, name=name)
        session.created = self.clock.now_ms()
        if not SESSION_ID.match(session.id):
            raise ValueError(f"generated session id is not a valid name {session.id!r}")
        self.journal_for(session.id).append(
            "session.created", {"cwd": cwd, "name": name, "schema": SCHEMA_VERSION}
        )
        return session

    def fork(self, source_id: str, turns: int | None = None) -> Session:
        """New session that carries a prefix of `source_id`'s journal.

        The cut lands after a `turn.end`, so a fork never starts mid-turn:
        `turns` keeps the first N finished turns, None keeps every finished
        turn. Records are re-appended to a fresh journal (its own hash chain)
        and a `session.forked` record names the source, so verify and replay
        treat the fork as the ordinary session it is. The source is untouched.
        """
        source = self.get(source_id)
        records = self.journal_for(source_id).read_all()
        cut = 0
        completed = 0
        for index, record in enumerate(records):
            if record.kind != "turn.end":
                continue
            if turns is not None and completed >= turns:
                break
            completed += 1
            cut = index + 1
            if turns is not None and completed >= turns:
                break
        kept = completed if turns is None else min(turns, completed)
        session = self.create(cwd=source.cwd)
        journal = self.journal_for(session.id)
        journal.append(
            "session.forked",
            {"from": source_id, "turns": kept, "records": max(0, cut - 1)},
        )
        for record in records[1:cut]:
            journal.append(record.kind, record.payload)
        return self.load(session.id)

    def get(self, session_id: str) -> Session:
        if not (self.root / f"{session_id}.ndjson").exists():
            raise KeyError(f"unknown session {session_id!r}")
        return self.load(session_id)

    def ensure(self, session_id: str, cwd: str, name: str = "") -> Session:
        """Load a fixed session id, creating its first record when absent.

        The wire server is spawned with the session id already chosen, so it
        cannot use `create()` (which generates one). The id is still checked
        against the same pattern, because it becomes a file name.
        """
        if not SESSION_ID.match(session_id):
            raise ValueError(f"invalid session id {session_id!r}")
        path = self.root / f"{session_id}.ndjson"
        if not path.exists():
            self.journal_for(session_id).append(
                "session.created", {"cwd": cwd, "name": name, "schema": SCHEMA_VERSION}
            )
        return self.load(session_id)

    def all(self) -> list[Session]:
        # Deleted sessions stay listed behind the flag; the caller decides
        # whether to render them. Filtering here would make `--all` a lie.
        return [self.load(session_id) for session_id in self.session_ids()]

    def rows(self, include_deleted: bool = False) -> list[dict[str, object]]:
        """One row per session, with a broken journal reported instead of raised.

        Listing sessions is the command a person runs *because* something is
        wrong. One unreadable journal must not take the other sessions down
        with it, and it must not disappear from the list either: the row says
        which record broke.
        """
        rows: list[dict[str, object]] = []
        for session_id in self.session_ids():
            try:
                session = self.load(session_id)
            except JournalError as error:
                rows.append(
                    {
                        "id": session_id,
                        "label": session_id,
                        "cwd": "",
                        "created": 0,
                        "turns": 0,
                        "deleted": False,
                        "broken": max(0, (error.line or 1) - 1),
                        "error": str(error),
                    }
                )
                continue
            if session.deleted and not include_deleted:
                continue
            rows.append(
                {
                    "id": session.id,
                    "label": session.label,
                    "cwd": session.cwd,
                    "created": session.created,
                    "turns": len(session.turns),
                    "deleted": session.deleted,
                    "broken": -1,
                    "error": "",
                }
            )
        return rows

    def rename(self, session_id: str, name: str) -> Session:
        # The record is the state: the returned session is replayed from the
        # journal, so a later `load()` cannot disagree with this return value.
        # An empty rename is legal and means "no name", which falls back to the
        # title; storing a blank title instead would render an empty row.
        self.get(session_id)
        self.journal_for(session_id).append("session.renamed", {"name": name})
        return self.get(session_id)

    def delete(self, session_id: str) -> Session:
        self.get(session_id)
        self.journal_for(session_id).append("session.deleted", {})
        return self.get(session_id)

    def set_title(self, session_id: str, title: str) -> Session:
        session = self.get(session_id)
        if session.title:
            # The first prompt wins; a later turn must not retitle the session.
            return session
        self.journal_for(session_id).append("session.titled", {"title": title})
        return self.get(session_id)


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
