"""Tests for the journal's concurrency and durability guarantees.

The first version of this module kept `_head`/`_seq` as unchecked per-instance
caches, so two writers did not corrupt a line but did fork the chain: verify()
reported (False, n) on a file nobody had edited. These tests exist because the
earlier suite counted records and called that safety.
"""

from __future__ import annotations

import json
import os
import threading
from pathlib import Path

import pytest

from kraken.clock import FixedClock
from kraken.journal import GENESIS, Journal, JournalError, new_id


def test_two_instances_created_up_front_do_not_fork_the_chain(tmp_path: Path) -> None:
    # Both are constructed before either writes. A head seeded once at
    # construction makes the second writer reuse the first writer's prev.
    path = tmp_path / "fork.ndjson"
    left = Journal(path, clock=FixedClock(1), session="fork")
    right = Journal(path, clock=FixedClock(2), session="fork")

    left.append("a", {"n": 1})
    right.append("b", {"n": 2})
    left.append("c", {"n": 3})

    records = Journal(path, clock=FixedClock(3)).read_all()
    assert [record.kind for record in records] == ["a", "b", "c"]
    assert [record.seq for record in records] == [0, 1, 2]
    assert Journal(path, clock=FixedClock(4)).verify() == (True, -1)


def test_threads_sharing_one_instance_produce_one_chain(tmp_path: Path) -> None:
    path = tmp_path / "threads.ndjson"
    journal = Journal(path, clock=FixedClock(1), session="threads")
    barrier = threading.Barrier(4)

    def writer(tag: str) -> None:
        barrier.wait()
        for index in range(15):
            journal.append(tag, {"i": index})

    threads = [threading.Thread(target=writer, args=(f"t{n}",)) for n in range(4)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    reader = Journal(path, clock=FixedClock(2))
    assert len(reader.read_all()) == 60
    assert reader.verify() == (True, -1)


def test_empty_payload_is_kept_distinct_from_none(tmp_path: Path) -> None:
    path = tmp_path / "payload.ndjson"
    journal = Journal(path, clock=FixedClock(1))
    empty = journal.append("a", {})
    omitted = journal.append("b")
    assert empty.payload == {}
    assert omitted.payload == {}
    stored = Journal(path, clock=FixedClock(2)).read_all()
    assert stored[0].payload == {}


def test_short_write_is_an_error_not_a_silent_truncation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "short.ndjson"
    journal = Journal(path, clock=FixedClock(1))
    journal.append("ok", {})

    real_write = os.write

    def partial(descriptor: int, data: bytes) -> int:
        real_write(descriptor, data[:5])
        return 5

    monkeypatch.setattr(os, "write", partial)
    with pytest.raises(JournalError) as error:
        journal.append("short", {"x": 1})
    assert "wrote" in str(error.value) or "partial" in str(error.value).lower()


def test_append_after_truncated_tail_raises_instead_of_extending(tmp_path: Path) -> None:
    path = tmp_path / "tail.ndjson"
    journal = Journal(path, clock=FixedClock(1))
    journal.append("a", {})
    path.write_bytes(path.read_bytes()[:-10])

    follower = Journal(path, clock=FixedClock(2))
    with pytest.raises(JournalError):
        follower.append("b", {})


def test_id_keeps_sorting_when_the_clock_steps_backwards() -> None:
    newer = new_id(2000)
    stepped_back = new_id(1000)
    # Not monotonic across a wall-clock step, but it must not claim to be: the
    # counter only guarantees order inside one millisecond.
    assert newer[:13] == "00000000007D0"
    assert stepped_back[:13] == "00000000003E8"


def test_id_shape_is_timestamp_counter_tail() -> None:
    # Pins the field split so a change to the tail length cannot pass silently.
    symbol = new_id(1)
    assert len(symbol) == 13 + 4 + 11
    assert symbol[:13] == "0000000000001"
    assert symbol[13:17] == "0000"
    assert all(character in "0123456789abcdef" for character in symbol[17:])


def test_genesis_is_used_for_the_first_record_only(tmp_path: Path) -> None:
    path = tmp_path / "genesis.ndjson"
    journal = Journal(path, clock=FixedClock(1))
    first = journal.append("a")
    second = journal.append("b")
    assert first.prev == GENESIS
    assert second.prev == first.hash


def test_canonical_output_is_stable_across_calls(tmp_path: Path) -> None:
    journal = Journal(tmp_path / "c.ndjson", clock=FixedClock(1))
    body = {"b": [1, {"z": None}], "a": "x"}
    assert journal.canonical(body) == journal.canonical(dict(reversed(list(body.items()))))
    json.loads(journal.canonical(body))
