"""Cron runs: fixed commands or one agent turn on schedule, through the harness.

docs/18 section 10: a command job runs its fixed shell line through the same
harness the loop uses -- journal, isolation, max_wall_s -- and if the harness
asks for approval there is nobody to ask, so the call fails with
tool.error approval_unavailable and does not run. An agent job runs one
prompt turn through the same runner as `kraken run`, with an approver that
refuses, so unattended means unattended; the cron journal records the result.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Callable

from kraken.clock import Clock
from kraken.config import Config
from kraken.cron import CronJob, CronStore
from kraken.harness import approval, audit, taint, wiring
from kraken.journal import Journal, new_id
from kraken.provider import ToolCall

# why: the same per-call ceiling AuditedTools already uses (wiring.py), so a
# job cannot hold the scheduler longer than a person would wait for a call
DEFAULT_TIMEOUT_S = 120


class ApprovalUnavailable(RuntimeError):
    """Cron has no person attached; an approval question is a failed job."""


@dataclass(frozen=True)
class CronRun:
    job: CronJob
    ran: bool
    text: str


def _matches(field: str, value: int, low: int, high: int) -> bool:
    """One cron field against one number: *, a, a-b, lists, and /step."""
    for part in field.split(","):
        step = 1
        if "/" in part:
            part, step_text = part.split("/", 1)
            step = int(step_text)
        if part == "*":
            start, end = low, high
        elif "-" in part:
            first, last = part.split("-", 1)
            start, end = int(first), int(last)
        else:
            start = end = int(part)
        if start <= value <= end and (value - start) % step == 0:
            return True
    return False


def due(job: CronJob, now: datetime) -> bool:
    """Does the five-field schedule match this minute?"""
    minute, hour, day, month, weekday = job.schedule.split()
    # cron numbers weekdays Sunday=0 (or 7), Monday=1; datetime.weekday() is
    # Monday=0, so the one is added to line the two up
    cron_weekday = (now.weekday() + 1) % 7
    day_ok = _matches(day, now.day, 1, 31)
    weekday_ok = _matches(weekday, cron_weekday, 0, 6) or (
        cron_weekday == 0 and _matches(weekday, 7, 0, 7)
    )
    if day != "*" and weekday != "*":
        # Standard cron: when both day fields are restricted, either one
        # matching is enough (a job for "13th or Friday").
        calendar_ok = day_ok or weekday_ok
    else:
        calendar_ok = day_ok and weekday_ok
    return (
        _matches(minute, now.minute, 0, 59)
        and _matches(hour, now.hour, 0, 23)
        and _matches(month, now.month, 1, 12)
        and calendar_ok
    )


def journal_for(home: Path, now: datetime, clock: Clock) -> Journal:
    """One cron journal per day: a day's runs belong to one chain."""
    session = f"cron-{now:%Y%m%d}"
    return Journal(Path(home) / "sessions" / f"{session}.ndjson", clock, session=session)


def tick(
    home: Path,
    now: datetime,
    clock: Clock,
    config: Config,
    *,
    workspace: Path | None = None,
    agent_runner: Callable[[str], str] | None = None,
) -> list[CronRun]:
    """Run every due job through the harness. No model is involved.

    Returns one CronRun per due job. A job that is not due is not touched at
    all -- no record, no journal -- so a tick with nothing to do leaves no
    noise in the chain.
    """
    store = CronStore(Path(home) / "cron.json")
    due_jobs = [job for job in store.jobs() if due(job, now)]
    if not due_jobs:
        return []

    journal = journal_for(home, now, clock)
    mode = approval.parse_mode(str(config.get("harness.approval") or "ask"))
    allow_value = config.get("harness.allow")
    allow = tuple(item for item in allow_value if isinstance(item, str)) if isinstance(allow_value, list) else ()
    taint_enabled = str(config.get("harness.taint") or "on") != "off"
    taint_state = taint.TaintState.from_records(journal.read_all())

    def no_person(request: approval.Request, summary: str) -> str:
        raise ApprovalUnavailable(
            f"cron has no one to ask about {request.tool.name}: {summary}"
        )

    tools = wiring.AuditedTools(
        audit.Audit(journal, clock),
        mode=mode,
        # An approval question reaches this and stops: unattended means
        # unattended, whatever the mode says.
        approver=no_person,
        timeout_s=DEFAULT_TIMEOUT_S,
        home=Path(home),
        workspace=Path(workspace) if workspace is not None else Path.cwd(),
        confine=bool(config.get("harness.sandbox")),
        allow=allow,
        control_root=Path(home),
        taint_state=taint_state,
        taint_enabled=taint_enabled,
    )

    runs: list[CronRun] = []
    for job in due_jobs:
        if job.kind == "agent":
            ran = False
            text = ""
            try:
                if agent_runner is not None:
                    answer = agent_runner(job.prompt)
                else:
                    from kraken.runner import run_once

                    answer = run_once(job.prompt, home, approver=no_person).answer
                ran = True
                text = answer
            except Exception as error:  # noqa: BLE001 - a scheduled job records why it failed
                text = f"[not run: {error}]"
            journal.append(
                "cron.run",
                {"job": job.id, "command": job.prompt, "ran": ran, "kind": "agent"},
            )
            runs.append(CronRun(job=job, ran=ran, text=text))
            continue
        call = ToolCall(id=new_id(clock.now_ms()), name="shell", arguments={"cmd": job.command})
        ran = False
        text = ""
        try:
            outcome = tools(call)
            ran = bool(outcome.ok)
            text = outcome.text
        except ApprovalUnavailable as error:
            # The harness wrote approval.request already; the job's failure is
            # its own record, so a scheduler's log says why nothing happened.
            journal.append(
                "tool.error",
                {
                    "call_id": call.id,
                    "class": "approval_unavailable",
                    "message": str(error),
                    "ms": 0,
                },
            )
            text = "[not run: approval_unavailable]"
        journal.append("cron.run", {"job": job.id, "command": job.command, "ran": ran})
        runs.append(CronRun(job=job, ran=ran, text=text))
    return runs
