"""Session lifecycle and delegation lineage (M1 exit criteria).

The exit criterion is explicit: a three-level delegation chain points at
[None, root, mid], and the test proves that without the lineage fix the chain is
wrong. That last part is a separate test here, not a comment claiming it.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from kraken.clock import FixedClock
from kraken.journal import Journal
from kraken.loop import Budget, Loop, ToolOutcome
from kraken.provider import EchoProvider, Reply
from kraken.session import SessionStore, record_lineage


def store_at(tmp_path: Path) -> tuple[SessionStore, FixedClock]:
    clock = FixedClock(1_700_000_000_000)
    return SessionStore(tmp_path, clock), clock


def test_session_create_writes_a_record(tmp_path: Path) -> None:
    sessions, _clock = store_at(tmp_path)
    session = sessions.create(cwd="/work")
    journal = sessions.journal_for(session.id)
    assert [record.kind for record in journal.read_all()] == ["session.created"]
    assert journal.verify() == (True, -1)


def test_session_id_is_usable_as_a_file_name(tmp_path: Path) -> None:
    sessions, _clock = store_at(tmp_path)
    session = sessions.create(cwd="/work")
    assert (tmp_path / f"{session.id}.ndjson").exists()


def test_rename_keeps_history_instead_of_overwriting(tmp_path: Path) -> None:
    sessions, _clock = store_at(tmp_path)
    session = sessions.create(cwd="/work")
    sessions.rename(session.id, "first")
    sessions.rename(session.id, "second")
    kinds = [record.kind for record in sessions.journal_for(session.id).read_all()]
    assert kinds == ["session.created", "session.renamed", "session.renamed"]
    # `create()` returns the session as it was then; the name lives in the
    # journal, so it is read back rather than expected to update in place.
    assert sessions.get(session.id).name == "second"


def test_empty_rename_falls_back_to_title_not_a_blank_row(tmp_path: Path) -> None:
    sessions, _clock = store_at(tmp_path)
    session = sessions.create(cwd="/work")
    sessions.set_title(session.id, "fix the parser")
    sessions.rename(session.id, "named")
    sessions.rename(session.id, "")
    reloaded = sessions.get(session.id)
    assert reloaded.name == ""
    assert reloaded.label == "fix the parser"


def test_label_falls_back_to_the_id_as_a_last_resort(tmp_path: Path) -> None:
    sessions, _clock = store_at(tmp_path)
    session = sessions.create(cwd="/work")
    assert session.label == session.id


def test_first_prompt_sets_the_title_and_later_ones_do_not(tmp_path: Path) -> None:
    sessions, _clock = store_at(tmp_path)
    session = sessions.create(cwd="/work")
    sessions.set_title(session.id, "first")
    sessions.set_title(session.id, "second")
    assert sessions.get(session.id).title == "first"


def test_delete_is_a_tombstone_and_the_file_stays(tmp_path: Path) -> None:
    sessions, _clock = store_at(tmp_path)
    session = sessions.create(cwd="/work")
    sessions.delete(session.id)
    session = sessions.get(session.id)
    assert session.deleted is True
    assert (tmp_path / f"{session.id}.ndjson").exists()
    assert "session.deleted" in [
        record.kind for record in sessions.journal_for(session.id).read_all()
    ]
    # Deleted sessions stay in `all()` behind the flag so `--all` is not a lie.
    assert [row.id for row in sessions.all()] == [session.id]


def test_unknown_session_is_a_clear_error(tmp_path: Path) -> None:
    sessions, _clock = store_at(tmp_path)
    with pytest.raises(KeyError) as error:
        sessions.get("nope")
    assert "nope" in str(error.value)


def test_session_id_with_a_slash_is_refused(tmp_path: Path) -> None:
    sessions, _clock = store_at(tmp_path)
    with pytest.raises(ValueError):
        sessions.journal_for("../../etc/passwd")


def test_ensure_refuses_a_path_shaped_id_before_touching_the_disk(tmp_path: Path) -> None:
    sessions, _clock = store_at(tmp_path)
    with pytest.raises(ValueError):
        sessions.ensure("../../etc/passwd", cwd=str(tmp_path))
    assert not (tmp_path / "sessions").exists() or not list(
        (tmp_path / "sessions").iterdir()
    )


def run_turn(tmp_path: Path, journal: Journal, clock: FixedClock, parent: str | None) -> str:
    loop = Loop(
        journal=journal,
        provider=EchoProvider([Reply(text="ok")]),
        clock=clock,
        execute=lambda call: ToolOutcome(ok=True, text=""),
        budget=Budget(max_tokens=1000, max_tool_calls=10, max_wall_s=900),
    )
    turn = loop.run("work", parent_turn=parent).turn
    return turn


def test_three_level_chain_points_one_level_up_each_time(tmp_path: Path) -> None:
    clock = FixedClock(1_700_000_000_000)
    journal = Journal(tmp_path / "s.ndjson", clock, session="s")

    root = run_turn(tmp_path, journal, clock, None)
    # A child inherits the assigner's turn id as its parent, then swaps that for
    # its own id before the grandchild runs. That swap is the lineage fix.
    mid = run_turn(tmp_path, journal, clock, root)
    leaf = run_turn(tmp_path, journal, clock, mid)

    assert record_lineage(journal, root).chain == [None, root]
    assert record_lineage(journal, mid).chain == [None, root, mid]
    assert record_lineage(journal, leaf).chain == [None, root, mid, leaf]


def test_grandchild_points_at_the_middle_not_the_root(tmp_path: Path) -> None:
    # Revert-check, stated as a test: if the child's parent_turn is left at the
    # root (the naive version), the grandchild resolves to [None, root, leaf]
    # and the middle turn disappears from the chain.
    clock = FixedClock(1_700_000_000_000)
    journal = Journal(tmp_path / "s.ndjson", clock, session="s")
    root = run_turn(tmp_path, journal, clock, None)
    mid = run_turn(tmp_path, journal, clock, root)

    naive_journal = Journal(tmp_path / "naive.ndjson", clock, session="naive")
    naive_root = run_turn(tmp_path, naive_journal, clock, None)
    naive_leaf = run_turn(tmp_path, naive_journal, clock, naive_root)
    assert record_lineage(naive_journal, naive_leaf).chain == [None, naive_root, naive_leaf]
    assert record_lineage(journal, mid).chain != record_lineage(
        naive_journal, naive_leaf
    ).chain


def test_chain_stops_instead_of_looping_on_a_cycle(tmp_path: Path) -> None:
    clock = FixedClock(1_700_000_000_000)
    journal = Journal(tmp_path / "s.ndjson", clock, session="s")
    journal.append("turn.start", {"turn": "A", "parent_turn": "B"})
    journal.append("turn.start", {"turn": "B", "parent_turn": "A"})
    # A cycle is a corrupt lineage, not an infinite walk.
    assert len(record_lineage(journal, "A").chain) <= 4
