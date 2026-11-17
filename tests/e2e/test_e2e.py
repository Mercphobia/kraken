"""End-to-end proofs (docs/11-milestones.md, final milestone).

Three claims, each checked the way a user would meet it:

1. A fresh copy of the tree, in an empty folder, bootstraps and passes
   its tests with no globally installed dependencies.
2. On a machine without a TTY, `doctor` exits 0 and reports the plain
   terminal tier, and the TUI runs in line mode against the real engine.
3. TTY machines (a VPS, Termux) are *not* proven here and are not claimed:
   the README carries them as unverified until someone runs them there.

The bootstrap test copies the working tree rather than cloning, so it
tests the code in front of it, committed or not. The nested run carries
KRAKEN_IN_BOOTSTRAP so this one test does not recurse into itself; the
outer run is the proof.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent.parent


def run(
    command: list[str],
    *,
    input: str | None = None,
    env: dict[str, str] | None = None,
    cwd: Path | None = None,
    stdin: int | None = None,
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        command,
        capture_output=True,
        text=True,
        timeout=600,
        input=input,
        env=env,
        cwd=cwd,
        stdin=stdin,
    )


def test_doctor_on_a_machine_without_a_tty(tmp_path: Path) -> None:
    from tests._helpers import config_home

    home = config_home(tmp_path / "kh")
    env = {
        **os.environ,
        "KRAKEN_HOME": str(home),
        "KRAKEN_PROVIDER": "echo",
        # The package must be importable no matter which interpreter the
        # suite itself runs under; a fresh venv has it installed, this one
        # may only have it on the path.
        "PYTHONPATH": str(REPO),
    }
    result = run(
        [sys.executable, "-m", "kraken.cli", "doctor"],
        stdin=subprocess.DEVNULL,
        env=env,
        cwd=tmp_path,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert "plain" in result.stdout


def test_tui_line_mode_against_the_real_engine(tmp_path: Path) -> None:
    env = {**os.environ, "KRAKEN_HOME": str(tmp_path), "PYTHONPATH": str(REPO)}
    result = run(
        [
            "node",
            str(REPO / "tui" / "src" / "main.ts"),
            "--",
            sys.executable,
            "-m",
            "kraken.cli",
            "--stdio",
        ],
        input="hello\nexit\n",
        env=env,
        cwd=tmp_path,
    )
    # The plain client opens with the ready line (version | model | session)
    # and renders the engine's honest no-provider error as a line of text.
    assert "stdio" in result.stdout
    assert "no provider configured for the stdio server" in result.stdout
    # Line mode is the plain tier: not one escape sequence in the output.
    assert "\x1b[" not in result.stdout


def test_bootstrap_in_an_empty_folder(tmp_path: Path) -> None:
    if os.environ.get("KRAKEN_IN_BOOTSTRAP"):
        # The nested suite's copy of this test: the outer run is the proof,
        # and recursing would nest bootstraps until the machine gave up.
        return
    target = tmp_path / "fresh"
    ignore = shutil.ignore_patterns(
        ".git", ".venv", "target", "__pycache__", "node_modules", "process-logs"
    )
    shutil.copytree(REPO, target, ignore=ignore)
    env = {
        **os.environ,
        "KRAKEN_IN_BOOTSTRAP": "1",
        "PATH": f"{Path.home() / '.cargo' / 'bin'}:{os.environ['PATH']}",
    }
    result = run(["bash", "bootstrap.sh", "--tests"], cwd=target, env=env)
    assert result.returncode == 0, result.stdout[-3000:] + result.stderr[-1000:]
