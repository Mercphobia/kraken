"""Recall: search past sessions' journals for what was said and done.

After a context is compacted or a process is gone, the journal is the only
place a finished turn still lives. This module reads those files back: it
looks at the records that carry text (a prompt, an answer, a tool result)
across every session in a home, newest first, and returns the matching
snippets.

The journals stay read-only; a small SQLite FTS5 cache under
``<home>/recall.sqlite`` mirrors the searchable records and is resynced when a
journal's size or mtime changes. Queries with a term shorter than three
characters fall back to a direct journal scan because a trigram index cannot
match them. A broken chain is skipped rather than raised: recall is a
convenience, not a verification.
"""

from __future__ import annotations

import math
import sqlite3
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

_SCHEMA = """
CREATE TABLE IF NOT EXISTS files(
    session TEXT PRIMARY KEY,
    size INTEGER NOT NULL,
    mtime_ns INTEGER NOT NULL
);
CREATE VIRTUAL TABLE IF NOT EXISTS recall_fts USING fts5(
    session UNINDEXED, kind UNINDEXED, seq UNINDEXED, time UNINDEXED,
    text, tokenize='trigram'
);
"""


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


def _session_ids(root: Path, session: str | None) -> list[str]:
    if session:
        return [session] if SESSION_ID.match(session) else []
    return sorted(
        (path.stem for path in root.glob("*.ndjson") if SESSION_ID.match(path.stem)),
        reverse=True,
    )


def _ordered(hits: list[Hit], limit: int) -> list[Hit]:
    """Newest session first, journal order inside one session."""
    ordered = sorted(hits, key=lambda hit: hit.seq)
    ordered.sort(key=lambda hit: hit.session, reverse=True)
    return ordered[: max(1, limit)]


def _ranked(hits: list[Hit], terms: list[str], query: str, limit: int) -> list[Hit]:
    """BM25-style relevance: rarer terms, repeated terms, and short hits win."""
    if not hits:
        return []
    total = len(hits)
    average = sum(max(1, len(hit.text.split())) for hit in hits) / total
    k1, b = 1.5, 0.75
    lowered = [hit.text.lower() for hit in hits]
    scores: list[float] = []
    for index, text in enumerate(lowered):
        length = max(1, len(text.split()))
        score = 0.0
        for term in terms:
            tf = text.count(term)
            if tf == 0:
                continue
            df = sum(1 for other in lowered if term in other)
            idf = math.log(1 + (total - df + 0.5) / (df + 0.5))
            score += idf * (tf * (k1 + 1)) / (tf + k1 * (1 - b + b * length / average))
        if query in text:
            score *= 1.25
        scores.append(score)
    order = sorted(range(total), key=lambda i: -scores[i])
    order = sorted(order, key=lambda i: hits[i].session, reverse=True)
    # A second stable pass puts score first while keeping newest-first ties.
    order = sorted(order, key=lambda i: -scores[i])
    return [hits[i] for i in order[: max(1, limit)]]


def _scan(
    root: Path, ids: list[str], terms: list[str], clock: Clock, limit: int, exhaustive: bool = False
) -> list[Hit]:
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
            if not exhaustive and len(hits) >= max(1, limit):
                return hits
    return hits


def _sync(conn: sqlite3.Connection, root: Path, ids: list[str], clock: Clock) -> None:
    conn.executescript(_SCHEMA)
    known = {
        str(row[0]): (int(row[1]), int(row[2]))
        for row in conn.execute("SELECT session, size, mtime_ns FROM files").fetchall()
    }
    existing = {
        path.stem
        for path in root.glob("*.ndjson")
        if SESSION_ID.match(path.stem)
    }
    for session_id in sorted(existing - set(ids)):
        conn.execute("DELETE FROM recall_fts WHERE session = ?", (session_id,))
        conn.execute("DELETE FROM files WHERE session = ?", (session_id,))
    for session_id in ids:
        path = root / f"{session_id}.ndjson"
        if not path.exists():
            continue
        try:
            stat = path.stat()
        except OSError:
            continue
        current = (stat.st_size, stat.st_mtime_ns)
        if known.get(session_id) == current:
            continue
        conn.execute("DELETE FROM recall_fts WHERE session = ?", (session_id,))
        try:
            records = Journal(path, clock, session=session_id).read_all()
        except (JournalError, ValueError, OSError):
            records = []
        for record in records:
            text = _text_of(record.kind, record.payload)
            if text is None:
                continue
            conn.execute(
                "INSERT INTO recall_fts(session, kind, seq, time, text) VALUES (?, ?, ?, ?, ?)",
                (session_id, record.kind, record.seq, record.time, text),
            )
        conn.execute(
            "INSERT INTO files(session, size, mtime_ns) VALUES (?, ?, ?) "
            "ON CONFLICT(session) DO UPDATE SET size = excluded.size, mtime_ns = excluded.mtime_ns",
            (session_id, stat.st_size, stat.st_mtime_ns),
        )
    conn.commit()


def _search_fts(
    home: Path, root: Path, ids: list[str], terms: list[str], clock: Clock, limit: int
) -> list[Hit]:
    """All FTS hits, ordered (the caller ranks or limits them)."""
    database = Path(home) / "recall.sqlite"
    with sqlite3.connect(database) as conn:
        _sync(conn, root, ids, clock)
        expression = " AND ".join('"' + term.replace('"', '""') + '"' for term in terms)
        rows = conn.execute(
            "SELECT session, kind, seq, time, text FROM recall_fts WHERE recall_fts MATCH ?",
            (expression,),
        ).fetchall()
    return [
        Hit(session=str(row[0]), kind=str(row[1]), seq=int(row[2]), time=str(row[3]), text=str(row[4]))
        for row in rows
    ]


def search(
    home: Path,
    query: str,
    *,
    clock: Clock,
    session: str | None = None,
    limit: int = MAX_HITS,
    rank: bool = False,
) -> list[Hit]:
    """Records containing every query term; newest first unless ``rank`` is on."""
    needle = query.strip().lower()
    terms = [term for term in needle.split() if term]
    if not terms:
        return []
    root = Path(home) / "sessions"
    if not root.exists():
        return []
    ids = _session_ids(root, session)
    if not ids:
        return []
    exhaustive = rank
    if any(len(term) < 3 for term in terms):
        hits = _scan(root, ids, terms, clock, limit, exhaustive=exhaustive)
    else:
        try:
            hits = _search_fts(Path(home), root, ids, terms, clock, limit)
        except sqlite3.Error:
            hits = _scan(root, ids, terms, clock, limit, exhaustive=exhaustive)
    if rank:
        return _ranked(hits, terms, needle, limit)
    return _ordered(hits, limit)
