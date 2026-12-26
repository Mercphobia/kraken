"""Cron runs (docs/18 section 10): fixed commands, no model, same harness.

A due job runs its command through the audited shell tool; an approval
question has nobody to answer, so it fails with tool.error
approval_unavailable and the command does not run. A job that is not due
leaves no record at all.
"""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

from _helpers import config_home
from kraken.clock import FixedClock
from kraken.config import load_config
from kraken.cron import CronJob, CronStore
from kraken.cronrun import due, journal_for, tick

FIXED = datetime(2026, 12, 20, 10, 30)  # a Sunday


def _job(schedule: str) -> CronJob:
    return CronJob(id="j1", schedule=schedule, command="echo hi")


def _auto_config(home: Path):
    path = home / "config.toml"
    path.write_text(
        path.read_text(encoding="utf-8").replace('approval = "ask"', 'approval = "auto"'),
        encoding="utf-8",
    )
    return load_config(path)


def test_due_matches_the_five_fields() -> None:
    assert due(_job("* * * * *"), FIXED) is True
    assert due(_job("30 10 * * *"), FIXED) is True
    assert due(_job("31 10 * * *"), FIXED) is False
    assert due(_job("*/5 * * * *"), FIXED) is True  # minute 30 is a multiple of 5
    assert due(_job("*/7 * * * *"), FIXED) is False  # 30 is not
    assert due(_job("30 10 * 12 *"), FIXED) is True
    assert due(_job("30 10 * 11 *"), FIXED) is False
    assert due(_job("30 10-12 * * *"), FIXED) is True


def test_sunday_is_both_zero_and_seven() -> None:
    # 2026-12-20 is a Sunday; datetime.weekday() calls it 6, cron calls it 0/7
    assert due(_job("30 10 * * 0"), FIXED) is True
    assert due(_job("30 10 * * 7"), FIXED) is True
    assert due(_job("30 10 * * 1"), FIXED) is False


def test_two_restricted_day_fields_match_either() -> None:
    # the 20th is a Sunday, not a Friday: "20th OR Friday" still matches
    assert due(_job("30 10 20 * 5"), FIXED) is True
    assert due(_job("30 10 13 * 5"), FIXED) is False


def test_a_due_job_runs_the_command_when_auto(tmp_path: Path) -> None:
    home = config_home(tmp_path / "kh")
    target = tmp_path / "ran.txt"
    CronStore(home / "cron.json").add("30 10 * * *", f"touch {target}")

    runs = tick(home, FIXED, FixedClock(1_700_000_000_000), _auto_config(home))

    assert len(runs) == 1 and runs[0].ran is True
    assert target.exists(), "the command really executed"
    journal = journal_for(home, FIXED, FixedClock(1_700_000_000_000))
    kinds = [record.kind for record in journal.read_all()]
    assert "tool.call" in kinds and "tool.result" in kinds and "cron.run" in kinds
    assert journal.verify() == (True, -1)


def test_in_ask_mode_the_job_fails_with_approval_unavailable(tmp_path: Path) -> None:
    home = config_home(tmp_path / "kh")
    target = tmp_path / "never.txt"
    CronStore(home / "cron.json").add("30 10 * * *", f"touch {target}")

    runs = tick(home, FIXED, FixedClock(1_700_000_000_000), load_config(home / "config.toml"))

    assert len(runs) == 1 and runs[0].ran is False
    assert "approval_unavailable" in runs[0].text
    assert not target.exists(), "the command did not run"
    journal = journal_for(home, FIXED, FixedClock(1_700_000_000_000))
    records = journal.read_all()
    errors = [record for record in records if record.kind == "tool.error"]
    assert errors and errors[-1].payload["class"] == "approval_unavailable"
    assert any(record.kind == "approval.request" for record in records)
    assert journal.verify() == (True, -1)


def test_a_job_that_is_not_due_leaves_no_record(tmp_path: Path) -> None:
    home = config_home(tmp_path / "kh")
    CronStore(home / "cron.json").add("0 3 * * *", "echo hi")

    runs = tick(home, FIXED, FixedClock(1_700_000_000_000), _auto_config(home))

    assert runs == []
    assert not (home / "sessions" / "cron-20261220.ndjson").exists()


def test_a_cancelled_job_never_fires(tmp_path: Path) -> None:
    home = config_home(tmp_path / "kh")
    store = CronStore(home / "cron.json")
    job = store.add("30 10 * * *", "echo hi")
    store.cancel(job.id)

    assert tick(home, FIXED, FixedClock(1_700_000_000_000), _auto_config(home)) == []


def test_agent_job_runs_a_prompt_turn_and_records_it(tmp_path: Path) -> None:
    home = config_home(tmp_path / "kh")
    store = CronStore(home / "cron.json")
    job = store.add("30 10 * * *", "", kind="agent", prompt="summarize today")

    runs = tick(
        home,
        FIXED,
        FixedClock(1_700_000_000_000),
        _auto_config(home),
        agent_runner=lambda prompt: f"answered {prompt}",
    )

    assert len(runs) == 1 and runs[0].ran is True
    assert runs[0].text == "answered summarize today"
    journal = journal_for(home, FIXED, FixedClock(1_700_000_000_000))
    fired = [record for record in journal.read_all() if record.kind == "cron.run"]
    assert fired and fired[0].payload["kind"] == "agent"
    assert fired[0].payload["command"] == "summarize today"


def test_agent_job_records_runner_failure_without_raising(tmp_path: Path) -> None:
    home = config_home(tmp_path / "kh")
    CronStore(home / "cron.json").add(
        "30 10 * * *", "", kind="agent", prompt="hello"
    )

    def broken(prompt: str) -> str:
        raise RuntimeError("provider down")

    runs = tick(
        home, FIXED, FixedClock(1_700_000_000_000), _auto_config(home), agent_runner=broken
    )
    assert runs[0].ran is False
    assert "provider down" in runs[0].text


def test_the_journal_names_the_job_and_what_it_ran(tmp_path: Path) -> None:
    home = config_home(tmp_path / "kh")
    store = CronStore(home / "cron.json")
    job = store.add("30 10 * * *", "echo from cron")

    tick(home, FIXED, FixedClock(1_700_000_000_000), _auto_config(home))

    journal = journal_for(home, FIXED, FixedClock(1_700_000_000_000))
    fired = [record for record in journal.read_all() if record.kind == "cron.run"]
    assert fired and fired[0].payload["command"] == "echo from cron"
    assert fired[0].payload["job"] == job.id
    calls = [record for record in journal.read_all() if record.kind == "tool.call"]
    assert calls[-1].payload["arguments"] == {"cmd": "echo from cron"}
