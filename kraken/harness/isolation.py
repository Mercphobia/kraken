"""Isolation: who may write what, enforced by identity rather than path names.

On a VPS a tool process can run as a separate user (`sudo -n -u kraken-agent --`)
or inside a container, so it cannot write the journal, config, identity or
skills. On Termux there is one uid and nothing here applies: the doctor says
`none (advisory)` and the invariants are advisory.

Detection is honest: `user` mode is only reported when the sudo probe actually
succeeds, and `container` only when the operator asks for it by name.
"""

from __future__ import annotations

import os
import subprocess
from dataclasses import dataclass

AGENT_USER = "kraken-agent"
ISOLATION_MODES = ("none", "user", "container")


@dataclass(frozen=True)
class Isolation:
    mode: str = "none"
    detail: str = ""

    @property
    def advisory(self) -> bool:
        return self.mode == "none"

    def wrap(self, argv: list[str], user: str = AGENT_USER) -> list[str]:
        """The command to run instead of `argv`, prefixed by the isolation wrapper."""
        if self.mode == "user":
            return ["sudo", "-n", "-u", user, "--", *argv]
        if self.mode == "container":
            return ["podman", "run", "--rm", "--network=none", *argv]
        return list(argv)


def _probe_user(user: str) -> bool:
    try:
        done = subprocess.run(
            ["sudo", "-n", "-u", user, "--", "true"], capture_output=True, timeout=10
        )
    except (OSError, subprocess.SubprocessError):
        return False
    return done.returncode == 0


def detect(env: dict[str, str] | None = None, probe_user: bool | None = None) -> Isolation:
    """Which isolation is actually available on this machine.

    `KRAKEN_ISOLATION=user|container` asks for one explicitly; without it only a
    successful sudo probe counts, and anything else is `none`.
    """
    source = os.environ if env is None else env
    want = source.get("KRAKEN_ISOLATION", "").strip()
    if want == "container":
        return Isolation("container", "podman run --rm")
    if want == "user":
        return Isolation("user", f"sudo -n -u {AGENT_USER}")
    probe = _probe_user(AGENT_USER) if probe_user is None else probe_user
    if probe:
        return Isolation("user", f"sudo -n -u {AGENT_USER}")
    return Isolation("none", "no separate user or container runtime")


def describe(isolation: Isolation) -> str:
    """The doctor's line. `none (advisory)` is a real limitation, so it is a word."""
    if isolation.mode == "none":
        return "none (advisory)"
    return f"{isolation.mode} ({isolation.detail})"
