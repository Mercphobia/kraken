"""Cron: schedules on the local machine (docs/06-tools.md, tier 3).

The store is the schedule: adding a job writes it durably, cancelling
removes it outright (a cancelled job that lingers as "disabled" is a job
someone must remember to fear). `crontab_line` renders a job in the form
a system crontab would take, so what is stored and what would run are the
same text.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import cast

from kraken.journal import new_id
from kraken.store import Store, Value

# One cron field: numbers, ranges, lists, and steps over * or a range.
_FIELD = re.compile(r"^(\*|\d+(-\d+)?)(/\d+)?(,\d+(-\d+)?(/\d+)?)*$")


@dataclass(frozen=True)
class CronJob:
    id: str
    schedule: str
    command: str
    kind: str = "command"
    prompt: str = ""

    def to_dict(self) -> dict[str, object]:
        data: dict[str, object] = {
            "id": self.id,
            "schedule": self.schedule,
            "command": self.command,
            "kind": self.kind,
        }
        if self.prompt:
            data["prompt"] = self.prompt
        return data

    @staticmethod
    def from_dict(data: Mapping[str, object]) -> "CronJob":
        return CronJob(
            id=str(data["id"]),
            schedule=str(data["schedule"]),
            command=str(data.get("command") or ""),
            kind=str(data.get("kind") or "command"),
            prompt=str(data.get("prompt") or ""),
        )


def validate_schedule(schedule: str) -> None:
    """Five fields, each a cron field. Anything else is refused at the door,
    because a schedule that cannot be parsed cannot be run -- and a typo'd
    schedule that is stored silently is a job that never fires."""
    fields = schedule.split()
    if len(fields) != 5:
        raise ValueError(f"cron: schedule {schedule!r} must have five fields")
    for field in fields:
        if not _FIELD.match(field):
            raise ValueError(f"cron: field {field!r} in {schedule!r} is not a cron field")


class CronStore:
    def __init__(self, path: Path) -> None:
        self._store = Store(Path(path))
        self._counter = 0

    def _jobs(self) -> list[CronJob]:
        raw = self._store.get("jobs")
        return [CronJob.from_dict(job) for job in raw if isinstance(job, dict)] if isinstance(raw, list) else []

    def _save(self, jobs: list[CronJob]) -> None:
        self._store.set("jobs", cast(Value, [job.to_dict() for job in jobs]))

    def add(
        self, schedule: str, command: str, *, kind: str = "command", prompt: str = ""
    ) -> CronJob:
        validate_schedule(schedule)
        if kind not in ("command", "agent"):
            raise ValueError(f"cron: unknown kind {kind!r}")
        if kind == "agent" and not prompt.strip():
            raise ValueError("cron: agent jobs need a prompt")
        self._counter += 1
        job = CronJob(
            id=f"{new_id()}-{self._counter}",
            schedule=schedule,
            command=command,
            kind=kind,
            prompt=prompt,
        )
        self._save([*self._jobs(), job])
        return job

    def jobs(self) -> list[CronJob]:
        return self._jobs()

    def cancel(self, job_id: str) -> CronJob:
        jobs = self._jobs()
        for index, job in enumerate(jobs):
            if job.id == job_id:
                removed = jobs.pop(index)
                self._save(jobs)
                return removed
        raise KeyError(f"cron: unknown job {job_id!r}")

    def crontab_line(self, job: CronJob) -> str:
        if job.kind == "agent":
            return f"{job.schedule} [agent] {job.prompt}"
        return f"{job.schedule} {job.command}"
