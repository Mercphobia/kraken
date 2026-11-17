"""A store that only knows what it created this process forgets everything else.

Found by running it: `kraken run` wrote a session, `kraken sessions` in a new
process printed "no sessions" while `kraken verify` listed both journals. The
bytes on disk were right and the listing was wrong, which is the worse of the
two failures -- it makes the CLI look like it lost work.

Loading is read-only and derived from the journal: every change to a session is
written as a record (docs/05-engine.md), so replaying the records in order
rebuilds the state without a second source of truth.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from kraken.clock import FixedClock
from kraken.journal import Journal
from kraken.session import SessionStore


def store_at(tmp_path: Path) -> SessionStore:
    return SessionStore(tmp_path, FixedClock(1_700_000_000_000))


def test_a_second_store_sees_sessions_written_by_the_first(tmp_path: Path) -> None:
    first = store_at(tmp_path)
    created = first.create(cwd="/work", name="alpha")

    second = store_at(tmp_path)
    assert [session.id for session in second.all()] == [created.id]
    assert second.get(created.id).label == "alpha"


def test_loading_replays_rename_title_and_delete(tmp_path: Path) -> None:
    first = store_at(tmp_path)
    session = first.create(cwd="/work")
    first.set_title(session.id, "first prompt")
    first.rename(session.id, "renamed")
    first.delete(session.id)

    loaded = store_at(tmp_path).get(session.id)
    assert loaded.title == "first prompt"
    assert loaded.name == "renamed"
    assert loaded.deleted is True
    assert loaded.label == "renamed"


def test_loading_keeps_turns_in_order(tmp_path: Path) -> None:
    first = store_at(tmp_path)
    session = first.create(cwd="/work")
    journal = first.journal_for(session.id)
    journal.append("turn.start", {"turn": "t1", "parent_turn": None})
    journal.append("turn.end", {"turn": "t1", "answer": "a", "reason": "stop"})
    journal.append("turn.start", {"turn": "t2", "parent_turn": "t1"})

    assert store_at(tmp_path).get(session.id).turns == ["t1", "t2"]


def test_a_truncated_journal_is_reported_not_skipped(tmp_path: Path) -> None:
    first = store_at(tmp_path)
    session = first.create(cwd="/work")
    path = tmp_path / f"{session.id}.ndjson"
    path.write_text(path.read_text(encoding="utf-8")[:-20], encoding="utf-8")

    with pytest.raises(Exception) as caught:
        store_at(tmp_path).all()
    assert "truncated" in str(caught.value).lower() or session.id in str(caught.value)


def test_a_file_that_is_not_a_session_id_is_ignored(tmp_path: Path) -> None:
    (tmp_path / "notes.txt").write_text("not a journal", encoding="utf-8")
    assert store_at(tmp_path).all() == []


def test_loading_does_not_write(tmp_path: Path) -> None:
    first = store_at(tmp_path)
    first.create(cwd="/work")
    before = {path.name: path.read_bytes() for path in tmp_path.glob("*")}

    store_at(tmp_path).all()
    after = {path.name: path.read_bytes() for path in tmp_path.glob("*")}
    assert before == after, "listing sessions must not append records"


def test_an_empty_directory_is_not_an_error(tmp_path: Path) -> None:
    assert store_at(tmp_path / "missing").all() == []


def test_an_unknown_session_says_so(tmp_path: Path) -> None:
    with pytest.raises(KeyError):
        store_at(tmp_path).get("nope")


def test_journal_is_still_the_only_writer(tmp_path: Path) -> None:
    """The test that would have caught the cache: two processes, one file."""
    first = store_at(tmp_path)
    created = first.create(cwd="/work")

    second = store_at(tmp_path)
    second.rename(created.id, "from-the-second")
    third = store_at(tmp_path)
    assert third.get(created.id).name == "from-the-second"
    journal = Journal(tmp_path / f"{created.id}.ndjson", first.clock)
    assert journal.verify() == (True, -1)
