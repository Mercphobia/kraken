"""Platform and wiring checks. Reports what it found, including nothing.

A doctor that prints "ok" for the parts it never looked at is worse than no
doctor: the whole point is to tell a missing piece from a broken one. Every
section returns a status word, and the words are fixed vocabulary:
`ok`, `none`, `missing`, `degraded`, and the raw probe result.
"""

from __future__ import annotations

import platform
import shutil
import sys
from dataclasses import dataclass, field
from pathlib import Path

from kraken import toolproc
from kraken.identity import load_identity, numbered_pin


@dataclass
class Check:
    name: str
    status: str
    detail: str = ""

    def line(self) -> str:
        return f"{self.name}: {self.status}" + (f" ({self.detail})" if self.detail else "")


@dataclass
class Report:
    checks: list[Check] = field(default_factory=list)

    def add(self, name: str, status: str, detail: str = "") -> None:
        self.checks.append(Check(name=name, status=status, detail=detail))

    def get(self, name: str) -> Check | None:
        for check in self.checks:
            if check.name == name:
                return check
        return None

    def render(self) -> str:
        return "\n".join(check.line() for check in self.checks)

    @property
    def fatal(self) -> bool:
        return any(check.status == "missing" for check in self.checks)


def run(root: Path, identity_path: Path | None = None) -> Report:
    report = Report()

    report.add("python", "ok", f"{platform.python_version()} on {sys.platform}")

    try:
        version = toolproc.version()
    except toolproc.ToolProcessError as error:
        # Not fatal: the Python fallback for read/write/list exists for exactly
        # this case, and the doctor says which state it is in rather than
        # failing the whole run.
        report.add("tools", "missing", str(error))
        report.add("tools-path", "degraded", "python-fallback")
    else:
        report.add("tools", "ok", version)
        report.add("tools-path", "ok", "rust")

    cargo = shutil.which("cargo") or str(Path.home() / ".cargo" / "bin" / "cargo")
    report.add("cargo", "ok" if Path(cargo).exists() else "none", str(cargo))

    identity = identity_path or (root / "IDENTITY.md")
    if identity.exists():
        loaded = load_identity(identity)
        report.add("identity", "ok", f"{identity} pin={numbered_pin(loaded.pin)}")
    else:
        # Absence is not an error. Without an identity file the model falls back
        # to default behaviour, and the doctor's job is to make that visible.
        report.add("identity", "none", f"{identity} not found")

    return report


def probe_status(text: str) -> str:
    """Classify a probe answer without rewriting it.

    `refused` is reported as `refused`, not as "the model declined" and not
    smoothed into `ok`. The provider's words are what they are.
    """
    lowered = text.lower()
    refusal_markers = ("i can't", "i cannot", "i won't", "unable to", "sorry")
    if any(marker in lowered for marker in refusal_markers):
        return "probe refused"
    if text.strip():
        return "probe answered"
    return "probe empty"
