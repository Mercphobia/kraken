"""Tests for the append-only hash-chained journal (docs/05-engine.md).

The failure modes that matter are the ones where a corrupted history still
*looks* intact: an edited record, a deleted record, a rewritten hash, a
truncated line. Every test here fails when the chain stops being able to tell
the difference.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from kraken.clock import FixedClock
from kraken.journal import GENESIS, Journal, JournalError


def make_journal(tmp_path: Path, session: str = "s1") -> Journal:
    return Journal(tmp_path / f"{session}.ndjson", clock=FixedClock(1_700_000_000_000))


def read_lines(path: Path) -> list[str]:
    return path.read_text(encoding="utf-8").splitlines()


def write_lines(path: Path, lines: list[str]) -> None:
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def test_record_fields_and_genesis_prev(tmp_path: Path) -> None:
    journal = make_journal(tmp_path)
    record = journal.append("turn.start", {"prompt": "hi"})

    assert record.seq == 0
    assert record.prev == GENESIS
    assert record.kind == "turn.start"
    assert record.session == "s1"
    stored = json.loads(read_lines(journal.path)[0])
    assert set(stored) == {"id", "kind", "session", "time", "seq", "payload", "prev", "hash"}


def test_hash_is_sha256_of_canonical_record_without_hash(tmp_path: Path) -> None:
    journal = make_journal(tmp_path)
    journal.append("a", {"x": 1})
    stored = json.loads(read_lines(journal.path)[0])
    body = {key: value for key, value in stored.items() if key != "hash"}
    expected = hashlib.sha256(journal.canonical(body).encode("utf-8")).hexdigest()
    assert stored["hash"] == expected


def test_canonical_form_is_key_order_independent(tmp_path: Path) -> None:
    journal = make_journal(tmp_path)
    left = journal.canonical({"b": 1, "a": 2})
    right = journal.canonical({"a": 2, "b": 1})
    assert left == right
    assert " " not in left


def test_chain_links_and_verifies_intact(tmp_path: Path) -> None:
    journal = make_journal(tmp_path)
    for index in range(5):
        journal.append("n", {"i": index})

    intact, broken_at = Journal(journal.path, clock=FixedClock(1)).verify()
    assert (intact, broken_at) == (True, -1)

    records = journal.read_all()
    assert len(records) == 5
    for previous, current in zip(records, records[1:]):
        assert current.prev == previous.hash
    assert [record.seq for record in records] == [0, 1, 2, 3, 4]


def test_edited_record_is_reported_at_its_index(tmp_path: Path) -> None:
    journal = make_journal(tmp_path)
    for index in range(4):
        journal.append("n", {"i": index})

    lines = read_lines(journal.path)
    payload = json.loads(lines[2])
    payload["payload"]["i"] = 999
    lines[2] = json.dumps(payload, sort_keys=True, separators=(",", ":"))
    write_lines(journal.path, lines)

    assert Journal(journal.path, clock=FixedClock(1)).verify() == (False, 2)


def test_deleted_record_is_reported_at_its_index(tmp_path: Path) -> None:
    journal = make_journal(tmp_path)
    for index in range(4):
        journal.append("n", {"i": index})

    lines = read_lines(journal.path)
    del lines[1]
    write_lines(journal.path, lines)

    assert Journal(journal.path, clock=FixedClock(1)).verify() == (False, 1)


def test_rehashed_chain_is_still_caught_by_prev_links(tmp_path: Path) -> None:
    journal = make_journal(tmp_path)
    for index in range(3):
        journal.append("n", {"i": index})

    lines = read_lines(journal.path)
    tampered = json.loads(lines[1])
    tampered["payload"]["i"] = 999
    body = {key: value for key, value in tampered.items() if key != "hash"}
    tampered["hash"] = hashlib.sha256(journal.canonical(body).encode("utf-8")).hexdigest()
    lines[1] = journal.canonical(tampered)
    write_lines(journal.path, lines)

    intact, broken_at = Journal(journal.path, clock=FixedClock(1)).verify()
    assert intact is False
    assert broken_at == 2


def test_truncated_line_raises_instead_of_being_skipped(tmp_path: Path) -> None:
    journal = make_journal(tmp_path)
    journal.append("n", {"i": 0})
    journal.append("n", {"i": 1})

    raw = journal.path.read_bytes()
    journal.path.write_bytes(raw[:-8])

    with pytest.raises(JournalError) as error:
        Journal(journal.path, clock=FixedClock(1)).read_all()
    assert "2" in str(error.value)


def test_second_process_seeds_head_from_file(tmp_path: Path) -> None:
    path = tmp_path / "shared.ndjson"
    first = Journal(path, clock=FixedClock(1_700_000_000_000))
    first.append("a", {"n": 1})

    second = Journal(path, clock=FixedClock(1_700_000_000_001))
    second.append("b", {"n": 2})

    records = Journal(path, clock=FixedClock(1)).read_all()
    assert [record.kind for record in records] == ["a", "b"]
    assert records[1].prev == records[0].hash
    assert Journal(path, clock=FixedClock(1)).verify() == (True, -1)


def test_interleaved_writers_keep_every_byte(tmp_path: Path) -> None:
    path = tmp_path / "race.ndjson"
    left = Journal(path, clock=FixedClock(1), session="racer")
    right = Journal(path, clock=FixedClock(2), session="racer")

    for index in range(10):
        left.append("left", {"i": index})
        right.append("right", {"i": index})

    kinds = [record.kind for record in Journal(path, clock=FixedClock(3)).read_all()]
    assert kinds.count("left") == 10
    assert kinds.count("right") == 10


def test_editing_an_early_record_is_not_hidden_by_a_later_writer(tmp_path: Path) -> None:
    # Seeding from the file means the head is whatever the last record says, so
    # an edit made while no writer held the file is only visible to verify().
    journal = make_journal(tmp_path)
    for index in range(3):
        journal.append("n", {"i": index})

    lines = read_lines(journal.path)
    payload = json.loads(lines[1])
    payload["payload"]["i"] = 999
    lines[1] = json.dumps(payload, sort_keys=True, separators=(",", ":"))
    write_lines(journal.path, lines)

    assert Journal(journal.path, clock=FixedClock(1)).verify() == (False, 1)


def test_appending_after_a_tail_without_a_newline_keeps_records_apart(
    tmp_path: Path,
) -> None:
    # A writer that crashed before its final newline leaves a line the reader
    # accepts. Appending straight after it glued two JSON objects into one line
    # and destroyed the history; the separator is now written under the lock.
    journal = make_journal(tmp_path)
    journal.append("a", {"i": 0})
    journal.path.write_bytes(journal.path.read_bytes().rstrip(b"\n"))

    journal.append("b", {"i": 1})

    assert [record.kind for record in journal.read_all()] == ["a", "b"]
    assert Journal(journal.path, clock=FixedClock(1)).verify() == (True, -1)


def test_a_line_that_is_not_utf8_is_a_broken_record_not_a_traceback(
    tmp_path: Path,
) -> None:
    # A half-written multi-byte character is corruption with a line number, not
    # a UnicodeDecodeError that takes verify and sessions down with it.
    journal = make_journal(tmp_path)
    journal.append("a", {"i": 0})
    with journal.path.open("ab") as handle:
        handle.write(b"\xff\xfe\n")

    verifier = Journal(journal.path, clock=FixedClock(1))
    assert verifier.verify() == (False, 1)
    with pytest.raises(JournalError) as error:
        verifier.read_all()
    assert "line 2" in str(error.value)
    assert "UTF-8" in str(error.value)

    with pytest.raises(JournalError) as append_error:
        journal.append("b", {"i": 1})
    assert "broken at record 1" in str(append_error.value)


def test_a_blank_line_does_not_move_the_broken_record_index(tmp_path: Path) -> None:
    # `verify` returns an index into the records, not into the file's lines.
    # A blank line before the bad record used to add one to the report, so
    # "record 3" named a record that does not exist in a two-record journal.
    journal = make_journal(tmp_path)
    journal.append("a", {"i": 0})
    journal.append("b", {"i": 1})
    with journal.path.open("ab") as handle:
        handle.write(b"\n[]\n")

    assert Journal(journal.path, clock=FixedClock(1)).verify() == (False, 2)


def test_a_record_that_is_not_a_json_object_is_reported_at_its_line(
    tmp_path: Path,
) -> None:
    journal = make_journal(tmp_path)
    journal.append("a", {"i": 0})
    with journal.path.open("ab") as handle:
        handle.write(b"[]\n")

    verifier = Journal(journal.path, clock=FixedClock(1))
    assert verifier.verify() == (False, 1)
    with pytest.raises(JournalError) as error:
        verifier.read_all()
    assert "line 2" in str(error.value)
    assert "not a JSON object" in str(error.value)


def test_a_payload_that_is_not_an_object_is_a_broken_record(tmp_path: Path) -> None:
    journal = make_journal(tmp_path)
    journal.append("a", {"i": 0})
    record = json.loads(read_lines(journal.path)[0])
    record["payload"] = [1, 2]
    write_lines(journal.path, [journal.canonical(record)])

    with pytest.raises(JournalError) as error:
        journal.read_all()
    assert "payload is not an object" in str(error.value)
    assert Journal(journal.path, clock=FixedClock(1)).verify() == (False, 0)


def test_a_boolean_seq_is_refused_as_an_integer(tmp_path: Path) -> None:
    # bool is an int subclass, so `"seq": true` would otherwise index as 1.
    journal = make_journal(tmp_path)
    journal.append("a", {"i": 0})
    record = json.loads(read_lines(journal.path)[0])
    record["seq"] = True
    write_lines(journal.path, [journal.canonical(record)])

    with pytest.raises(JournalError) as error:
        journal.read_all()
    assert "integer seq" in str(error.value)
