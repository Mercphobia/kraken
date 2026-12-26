"""Recall: search past sessions' journals for what was said and done.

After a context is compacted or a process is gone, the journal is the only
place a finished turn still lives. This module reads those files back: it
looks at the records that carry text (a prompt, an answer, a tool result)
across every session in a home, newest first, and returns the matching
snippets. Read-only -- it never appends and never opens a journal for
writing, and a broken chain is skipped rather than raised: recall is a
convenience, not a verification.

This is the loop-closing half of self-improvement: memory and skills are
what the agent chooses to keep, recall is how it finds what it already did.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

from kraken.clock import Clock
from kraken.journal import Journal, JournalError
from kraken.session import SESSION_ID

# why: two hundred characters of context per hit is enough to recognize the
# passage; more would turn a list of hits into a second transcript
SNIPPET_CHARS = 200
# why: twenty hits is what a tool result the model reads through in one go
# can hold without compaction kicking in on a single recall
MAX_HITS = 20


@dataclass(frozen=True)
class Hit:
    session: str
    kind: str
    seq: int
    time: str
    text: str

    def line(self) -> str:
        flat = " ".join(self.text.split())
        if len(flat) > SNIPPET_CHARS:
            omitted = len(flat) - SNIPPET_CHARS
            flat = f"{flat[:SNIPPET_CHARS]} ... ({omitted} chars omitted)"
        return f"{self.session} {self.kind} #{self.seq}: {flat}"


def _text_of(kind: str, payload: Mapping[str, object]) -> str | None:
    """The record's searchable text, or None for records that carry none."""
    if kind == "turn.start":
        prompt = payload.get("prompt")
        return prompt if isinstance(prompt, str) else None
    if kind == "turn.end":
        answer = payload.get("answer")
        return answer if isinstance(answer, str) and answer else None
    if kind == "tool.result":
        text = payload.get("text") if isinstance(payload.get("text"), str) else payload.get("summary")
        return text if isinstance(text, str) and text else None
    return None


def search(
    home: Path,
    query: str,
    *,
    clock: Clock,
    session: str | None = None,
    limit: int = MAX_HITS,
) -> list[Hit]:
    """Every record whose text contains every query term, case-insensitive, newest first."""
    needle = query.strip().lower()
    terms = [term for term in needle.split() if term]
    if not terms:
        return []
    root = Path(home) / "sessions"
    if not root.exists():
        return []
    if session:
        ids = [session] if SESSION_ID.match(session) else []
    else:
        ids = sorted(
            (path.stem for path in root.glob("*.ndjson") if SESSION_ID.match(path.stem)),
            reverse=True,
        )
    hits: list[Hit] = []
    for session_id in ids:
        path = root / f"{session_id}.ndjson"
        if not path.exists():
            continue
        try:
            records = Journal(path, clock, session=session_id).read_all()
        except (JournalError, ValueError, OSError):
            continue
        for record in records:
            text = _text_of(record.kind, record.payload)
            if text is None:
                continue
            lowered = text.lower()
            if not all(term in lowered for term in terms):
                continue
            hits.append(
                Hit(session=session_id, kind=record.kind, seq=record.seq, time=record.time, text=text)
            )
            if len(hits) >= max(1, limit):
                return hits
    return hits
