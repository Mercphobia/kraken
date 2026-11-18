"""Replay a journal. Read-only, and the import list is what makes that true.

This module imports the journal and the clock. It does not import `loop`,
`toolproc`, `tools`, or subprocess, and a test asserts that by parsing this
file's imports -- because "we promise not to execute anything" is a comment, and
a comment cannot fail a build.

A replayed `tool.call` for the shell appears in the output as a recorded fact
with its summary, and no shell runs.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Protocol

from kraken.clock import SystemClock
from kraken.journal import Journal, JournalError, Record
from kraken.session import SESSION_ID


class ReplayArgs(Protocol):
    """The argparse namespace this command needs, named so the type is checkable.

    An untyped namespace would let a typo like `args.sesion` pass static checking
    and fail at runtime, which is what the ratchet exists to prevent.
    """

    session: str
    summary: bool
    json: bool
    home: str | None


def journal_path(home: Path, session: str) -> Path:
    if not SESSION_ID.match(session):
        raise ValueError(f"invalid session id {session!r}")
    return home / "sessions" / f"{session}.ndjson"


def summarize(records: list[Record]) -> dict[str, object]:
    """One object describing what happened, derived from records only."""
    turns = 0
    tool_calls = 0
    failures = 0
    kinds: dict[str, int] = {}
    for record in records:
        kinds[record.kind] = kinds.get(record.kind, 0) + 1
        if record.kind == "turn.start":
            turns += 1
        elif record.kind == "tool.call":
            tool_calls += 1
        elif record.kind in {"tool.error", "error"}:
            failures += 1
    return {
        "records": len(records),
        "turns": turns,
        "tool_calls": tool_calls,
        "failures": failures,
        "kinds": kinds,
    }


def run_replay(args: ReplayArgs) -> int:
    from kraken.config import config_home

    home = Path(args.home) if args.home else config_home()
    try:
        path = journal_path(home, args.session)
    except ValueError as exc:
        print(str(exc), file=sys.stderr)
        return 2

    if not path.exists():
        print(f"no journal for session {args.session}", file=sys.stderr)
        return 1

    journal = Journal(path, SystemClock(), session=args.session)
    try:
        records = journal.read_all()
    except JournalError as error:
        # The records cannot be printed, and printing a shorter history as if
        # it were the whole one would make replay the place tampering hides.
        print(str(error), file=sys.stderr)
        return 1
    intact, broken = journal.verify()
    if not intact:
        # Every output mode warns. A JSON consumer reads stderr too; staying
        # quiet there made a tampered chain look like a clean one.
        print(f"WARNING chain broken at record {broken}", file=sys.stderr)

    if args.json:
        # `--json` on replay means the raw NDJSON stream, per docs/04-wire.md.
        for record in records:
            print(
                json.dumps(
                    {"kind": record.kind, "payload": record.payload, "hash": record.hash},
                    ensure_ascii=False,
                )
            )
        return 0

    if args.summary:
        print(json.dumps(summarize(records), ensure_ascii=False, sort_keys=True))
        return 0

    for record in records:
        payload = json.dumps(record.payload, ensure_ascii=False, sort_keys=True)
        print(f"{record.kind} {payload}")
    return 0
