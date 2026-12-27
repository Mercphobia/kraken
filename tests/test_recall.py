"""Recall: search past sessions' journals for what was said and done.

The journal is the only record that survives compaction and restarts, so it
is what "remember how this was done before" reads. Read-only, newest first,
and a broken chain is skipped instead of raised.
"""

from __future__ import annotations

from pathlib import Path

from kraken.clock import FixedClock
from kraken.journal import Journal
from kraken.recall import MAX_HITS, search

CLOCK = FixedClock(1_700_000_000_000)


def _journal(home: Path, session: str) -> Journal:
    root = home / "sessions"
    root.mkdir(parents=True, exist_ok=True)
    return Journal(root / f"{session}.ndjson", CLOCK, session=session)


def test_search_finds_prompts_answers_and_tool_results(tmp_path: Path) -> None:
    journal = _journal(tmp_path, "s1")
    journal.append("turn.start", {"turn": "t1", "parent_turn": None, "prompt": "deploy the parser"})
    journal.append("turn.end", {"turn": "t1", "answer": "the parser deploys with make release"})
    journal.append(
        "tool.result",
        {"call_id": "c1", "name": "shell", "ok": True, "text": "make: parser built", "summary": "x"},
    )
    hits = search(tmp_path, "parser", clock=CLOCK)
    kinds = [hit.kind for hit in hits]
    assert kinds == ["turn.start", "turn.end", "tool.result"]


def test_search_is_case_insensitive_and_skips_empty_queries(tmp_path: Path) -> None:
    journal = _journal(tmp_path, "s1")
    journal.append("turn.start", {"turn": "t1", "parent_turn": None, "prompt": "Find the Parser"})
    assert [hit.kind for hit in search(tmp_path, "PARSER", clock=CLOCK)] == ["turn.start"]
    assert search(tmp_path, "   ", clock=CLOCK) == []


def test_search_can_be_narrowed_to_one_session_and_limited(tmp_path: Path) -> None:
    older = _journal(tmp_path, "001A00000000000000000000001")
    older.append("turn.start", {"turn": "t1", "parent_turn": None, "prompt": "alpha one"})
    newer = _journal(tmp_path, "001A00000000000000000000002")
    newer.append("turn.start", {"turn": "t2", "parent_turn": None, "prompt": "alpha two"})
    newer.append("turn.end", {"turn": "t2", "answer": "alpha three"})

    everything = search(tmp_path, "alpha", clock=CLOCK)
    assert [hit.session for hit in everything] == [
        "001A00000000000000000000002",
        "001A00000000000000000000002",
        "001A00000000000000000000001",
    ], "newest session first"
    only_older = search(tmp_path, "alpha", clock=CLOCK, session="001A00000000000000000000001")
    assert len(only_older) == 1
    assert len(search(tmp_path, "alpha", clock=CLOCK, limit=1)) == 1


def test_a_hit_states_what_it_omitted_when_it_is_cut(tmp_path: Path) -> None:
    journal = _journal(tmp_path, "s1")
    journal.append("turn.start", {"turn": "t1", "parent_turn": None, "prompt": "x" * 500})
    hit = search(tmp_path, "xxx", clock=CLOCK)[0]
    assert "chars omitted)" in hit.line()
    assert len(hit.line()) < 400


def test_a_broken_journal_is_skipped_not_raised(tmp_path: Path) -> None:
    good = _journal(tmp_path, "s1")
    good.append("turn.start", {"turn": "t1", "parent_turn": None, "prompt": "find me"})
    broken = _journal(tmp_path, "s2")
    broken.append("turn.start", {"turn": "t1", "parent_turn": None, "prompt": "find me too"})
    broken.path.write_text(broken.path.read_text(encoding="utf-8")[:-20], encoding="utf-8")

    hits = search(tmp_path, "find me", clock=CLOCK)
    assert [hit.session for hit in hits] == ["s1"]


def test_max_hits_is_twenty() -> None:
    assert MAX_HITS == 20


def test_search_requires_every_term_in_any_order(tmp_path: Path) -> None:
    journal = _journal(tmp_path, "s1")
    journal.append("turn.start", {"turn": "t1", "parent_turn": None, "prompt": "alpha beta gamma"})
    assert len(search(tmp_path, "gamma alpha", clock=CLOCK)) == 1
    assert search(tmp_path, "alpha missing", clock=CLOCK) == []


def test_rank_prefers_a_repeated_short_hit(tmp_path: Path) -> None:
    older = _journal(tmp_path, "001A00000000000000000000001")
    older.append("turn.start", {"turn": "t1", "parent_turn": None, "prompt": "alpha alpha alpha alpha alpha"})
    newer = _journal(tmp_path, "001A00000000000000000000002")
    newer.append("turn.start", {"turn": "t2", "parent_turn": None, "prompt": "alpha " + "filler " * 50})

    newest = search(tmp_path, "alpha", clock=CLOCK)
    assert newest[0].session == "001A00000000000000000000002"
    ranked = search(tmp_path, "alpha", clock=CLOCK, rank=True)
    assert ranked[0].session == "001A00000000000000000000001"


def test_fts_cache_refreshes_when_a_journal_grows(tmp_path: Path) -> None:
    journal = _journal(tmp_path, "s1")
    journal.append("turn.start", {"turn": "t1", "parent_turn": None, "prompt": "parser one"})
    assert len(search(tmp_path, "parser", clock=CLOCK)) == 1
    journal.append("turn.end", {"turn": "t1", "answer": "parser two"})
    hits = search(tmp_path, "parser", clock=CLOCK)
    assert [hit.kind for hit in hits] == ["turn.start", "turn.end"]


def test_a_home_without_sessions_finds_nothing(tmp_path: Path) -> None:
    assert search(tmp_path / "empty", "anything", clock=CLOCK) == []
