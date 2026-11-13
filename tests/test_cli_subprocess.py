"""End-to-end: the installed command, run as a subprocess, over a pipe.

Everything else in the suite calls `main()` in-process. This file spawns the
real binary because the milestone says "all subcommands run from a terminal", and
an entry point that only works when already imported is not installed.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent


def kraken(home: Path, *args: str, stdin: str | None = None) -> subprocess.CompletedProcess[str]:
    env = dict(os.environ)
    env["KRAKEN_HOME"] = str(home)
    env["PYTHONPATH"] = str(REPO)
    return subprocess.run(
        [sys.executable, "-m", "kraken.cli", "--home", str(home), *args],
        input=stdin,
        capture_output=True,
        text=True,
        timeout=120,
        env=env,
        cwd=str(REPO),
    )


def test_version_runs_as_a_subprocess(tmp_path: Path) -> None:
    result = kraken(tmp_path, "--version")
    assert result.returncode == 0
    assert "kraken" in result.stdout


def test_doctor_on_a_machine_without_a_config_still_answers(tmp_path: Path) -> None:
    # The whole point of a doctor is to work when something is missing.
    result = kraken(tmp_path, "doctor")
    assert result.returncode in (0, 1), result.stderr
    assert "python:" in result.stdout
    assert "tools:" in result.stdout


def test_doctor_json_is_parseable_and_names_every_check(tmp_path: Path) -> None:
    result = kraken(tmp_path, "doctor", "--json")
    payload = json.loads(result.stdout)
    names = {check["name"] for check in payload["checks"]}
    assert {"python", "tools", "identity"} <= names
    assert isinstance(payload["fatal"], bool)


def test_verify_on_an_empty_home_is_not_a_crash(tmp_path: Path) -> None:
    result = kraken(tmp_path, "verify")
    assert result.returncode == 0, result.stderr
    assert "no journals" in result.stdout or result.stdout.strip() == ""


def test_stdio_serves_a_session_over_a_pipe(tmp_path: Path) -> None:
    # The milestone's contract: attach -> prompt -> event -> turn.end.
    stdin = "\n".join(
        [
            json.dumps({"t": "prompt", "text": "hello"}),
            json.dumps({"t": "shutdown"}),
        ]
    ) + "\n"
    result = kraken(tmp_path, "--stdio", "e2e", stdin=stdin)
    assert result.returncode == 0, result.stderr
    events = [json.loads(line) for line in result.stdout.splitlines() if line.strip()]
    kinds = [event["t"] for event in events]
    assert kinds[0] == "ready"
    assert "turn.start" in kinds
    assert kinds[-1] == "turn.end"


def test_stdio_prints_nothing_that_is_not_json(tmp_path: Path) -> None:
    result = kraken(tmp_path, "--stdio", "e2e", stdin=json.dumps({"t": "shutdown"}) + "\n")
    assert result.returncode == 0
    for line in result.stdout.splitlines():
        if line.strip():
            json.loads(line)


def test_replay_through_the_real_binary_does_not_run_a_command(tmp_path: Path) -> None:
    from kraken.clock import FixedClock
    from kraken.journal import Journal

    root = tmp_path / "sessions"
    root.mkdir(parents=True)
    journal = Journal(root / "s1.ndjson", FixedClock(1_700_000_000_000), session="s1")
    marker = tmp_path / "RAN"
    journal.append(
        "tool.call",
        {"call_id": "c1", "name": "shell", "arguments": {"cmd": f"touch {marker}"}},
    )

    result = kraken(tmp_path, "replay", "s1")
    assert result.returncode == 0, result.stderr
    assert "tool.call" in result.stdout
    assert not marker.exists()


def test_identity_without_a_config_exits_non_zero_and_says_why(tmp_path: Path) -> None:
    result = kraken(tmp_path, "identity")
    assert result.returncode == 1
    assert result.stderr.strip(), "a failure with no message is not a failure report"
