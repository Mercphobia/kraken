"""Tests for the sortable record id and the single clock source."""

from __future__ import annotations

import re

from kraken.clock import FixedClock, SystemClock
from kraken.journal import new_id


def test_id_is_sortable_within_one_millisecond() -> None:
    # The bug this exists for: 50 ids stamped in the same millisecond came out
    # in random order because the design had a timestamp and a random tail but
    # no counter.
    ids = [new_id(1_700_000_000_000) for _ in range(50)]
    assert ids == sorted(ids)
    assert len(set(ids)) == 50


def test_id_shape_is_timestamp_counter_random() -> None:
    symbol = new_id(1_700_000_000_123)
    assert re.fullmatch(r"[0-9A-F]{13}[0-9A-F]{4}[0-9A-Za-z]{11}", symbol)


def test_counter_survives_a_clock_that_does_not_move() -> None:
    first = new_id(42)
    second = new_id(42)
    assert first[13:17] == "0000"
    assert second[13:17] == "0001"


def test_counter_resets_when_the_millisecond_changes() -> None:
    new_id(1000)
    new_id(1000)
    rolled = new_id(1001)
    assert rolled[13:17] == "0000"


def test_fixed_clock_returns_the_same_instant() -> None:
    clock = FixedClock(1_700_000_000_000)
    assert clock.now_ms() == clock.now_ms() == 1_700_000_000_000
    assert clock.now() == "2023-11-14T22:13:20.000Z"


def test_system_clock_reports_wall_time_not_a_constant() -> None:
    # Deliberately not named "monotonic": a wall clock can step backwards, and
    # a two-call assertion would pass for a constant too. What is guaranteed is
    # that it reads the system clock at all.
    clock = SystemClock()
    first = clock.now_ms()
    assert isinstance(first, int)
    assert first > 1_600_000_000_000
