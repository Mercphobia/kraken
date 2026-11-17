"""Cron (docs/06-tools.md, tier 3): schedules written, and cancellable.

The milestone's done criteria, as tests: adding a job writes the schedule
(durable across store instances, and renderable as a crontab line), and a
job can be cancelled -- after which it is gone, not merely disabled.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from kraken.cron import CronStore


def test_add_writes_the_schedule(tmp_path: Path) -> None:
    store = CronStore(tmp_path / "cron.json")
    job = store.add("0 7 * * *", "run the backup")
    assert job.schedule == "0 7 * * *"
    assert CronStore(tmp_path / "cron.json").jobs()[0].id == job.id
    assert store.crontab_line(job) == "0 7 * * * run the backup"


def test_cancel_removes_the_job(tmp_path: Path) -> None:
    store = CronStore(tmp_path / "cron.json")
    job = store.add("*/15 * * * *", "poll the queue")
    removed = store.cancel(job.id)
    assert removed.id == job.id
    assert store.jobs() == []


def test_cancel_unknown_job_raises(tmp_path: Path) -> None:
    store = CronStore(tmp_path / "cron.json")
    with pytest.raises(KeyError):
        store.cancel("no-such-job")


def test_a_malformed_schedule_is_refused_at_the_door(tmp_path: Path) -> None:
    store = CronStore(tmp_path / "cron.json")
    with pytest.raises(ValueError):
        store.add("every morning", "not a cron expression")
    with pytest.raises(ValueError):
        store.add("0 7 * *", "only four fields")
