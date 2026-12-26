"""The installer scripts: they measure, name the fix, and stop only when they must.

A shell script is still program code. These tests run the real scripts the way
a new user would -- `bash script`, no mocking of the shell -- and check what
they print and the exit code: help text does no work, an old python stops the
bootstrap with the floor in the message, a Termux installer refuses a Linux
box, and the version comparison the scripts share handles the shapes a version
string actually takes (prerelease suffixes, three components, "10" > "9").
"""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent
SCRIPTS = (
    "bootstrap.sh",
    "scripts/lib.sh",
    "scripts/check-platform.sh",
    "scripts/install-linux.sh",
    "scripts/install-termux.sh",
    "scripts/build-tools.sh",
    "scripts/setup-hooks.sh",
    "scripts/backup-plan.sh",
    "scripts/setup-isolation.sh",
)


def bash(
    command: list[str], env: dict[str, str] | None = None
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["bash", *command],
        cwd=REPO,
        capture_output=True,
        text=True,
        timeout=60,
        env=env,
    )


@pytest.mark.parametrize("script", SCRIPTS)
def test_every_installer_script_parses(script: str) -> None:
    result = bash(["-n", script])
    assert result.returncode == 0, result.stderr


@pytest.mark.parametrize(
    ("have", "need", "expected"),
    [
        ("3.11", "3.11", True),
        ("3.14", "3.11", True),
        ("3.9", "3.11", False),
        ("22.18", "22.18", True),
        ("22.18.0-rc1", "22.18", True),
        ("22.17", "22.18", False),
        ("26.12", "22.18", True),
        ("10.0", "9.9", True),
        ("9.10", "9.9", True),
    ],
)
def test_version_at_least_compares_numeric_components(
    have: str, need: str, expected: bool
) -> None:
    result = bash(["-c", f'source scripts/lib.sh; version_at_least "{have}" "{need}"'])
    assert (result.returncode == 0) is expected, result.stderr


def test_check_platform_reports_a_pass_and_exits_zero() -> None:
    result = bash(["scripts/check-platform.sh"])
    assert result.returncode == 0, result.stderr
    assert "python3:" in result.stdout
    assert "ok (need >= 3.11)" in result.stdout
    assert "terminal:" in result.stdout


@pytest.mark.parametrize(
    "script", ["bootstrap.sh", "scripts/install-linux.sh", "scripts/install-termux.sh"]
)
def test_help_prints_usage_and_does_no_work(tmp_path: Path, script: str) -> None:
    result = bash([script, "--help"])
    assert result.returncode == 0, result.stderr
    assert "--tests" in result.stdout
    assert "--help" in result.stdout
    assert "venv" in result.stdout or "Termux" in result.stdout
    # Help must not reach the bootstrap: no venv appears anywhere near the call.
    assert not (REPO / ".venv-new").exists()


def test_the_termux_installer_refuses_a_non_termux_machine() -> None:
    env = {key: value for key, value in os.environ.items() if key != "TERMUX_VERSION"}
    result = bash(["scripts/install-termux.sh"], env=env)
    assert result.returncode == 1
    assert "this installer is for Termux" in result.stderr
    assert "install-linux.sh" in result.stderr


def test_bootstrap_stops_on_an_old_python_and_names_the_floor(tmp_path: Path) -> None:
    fake = tmp_path / "bin"
    fake.mkdir()
    shim = fake / "python3"
    # A python that reports 3.9 the way the lib helper asks it to.
    shim.write_text(
        "#!/usr/bin/env bash\n"
        'if [ "${1:-}" = "-c" ]; then echo 3.9; else echo "python3 shim"; fi\n',
        encoding="utf-8",
    )
    shim.chmod(0o755)
    env = {**os.environ, "PATH": f"{fake}:{os.environ['PATH']}"}
    result = bash(["bootstrap.sh"], env=env)
    assert result.returncode == 1
    assert "older than 3.11" in result.stderr


def test_setup_isolation_print_shows_commands_and_runs_nothing() -> None:
    result = bash(["scripts/setup-isolation.sh", "--print"])
    assert result.returncode == 0, result.stderr
    assert "sudo useradd" in result.stdout
    assert "sudoers.d/kraken-" in result.stdout
    assert "chmod 0700" in result.stdout
