"""What machine this is, in the terms the platform doc cares about.

Termux is the odd target: one uid, no root, no namespaces, a `pkg` package
manager and a prefix instead of /usr. Detection here only reads the
environment, the kernel string and one path under a root that tests can fake;
it never runs a probe command, so `kraken doctor` stays offline and testable.
"""

from __future__ import annotations

import os
import platform as _platform
import shutil
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Mapping

TERMUX_PREFIX = "/data/data/com.termux/files/usr"
TERMUX_ROOT = "data/data/com.termux"

# Commands whose absence degrades a feature instead of stopping the engine.
CLIPBOARD_COMMANDS = ("wl-copy", "xclip", "termux-clipboard-set")
OPENER_COMMANDS = ("xdg-open", "termux-open")


@dataclass(frozen=True)
class Host:
    system: str
    machine: str
    termux: bool
    android: bool
    prefix: str
    termux_api: bool
    clipboard: str
    opener: str

    @property
    def label(self) -> str:
        """One line for the doctor's `platform` row."""
        base = f"{self.system} {self.machine}"
        if self.termux:
            return f"{base} (Termux)"
        if self.android:
            return f"{base} (Android kernel)"
        return base


def _finder(environ: Mapping[str, str], which: Callable[[str], str | None]) -> Callable[[str], str | None]:
    def find(name: str) -> str | None:
        found = which(name)
        if found:
            return found
        for directory in environ.get("PATH", "").split(os.pathsep):
            if not directory:
                continue
            candidate = Path(directory) / name
            if candidate.is_file():
                return str(candidate)
        return None

    return find


def detect(
    env: Mapping[str, str] | None = None,
    *,
    root: str | Path = "/",
    kernel: str | None = None,
    machine: str | None = None,
    which: Callable[[str], str | None] | None = None,
) -> Host:
    """Read the facts: env first, then the kernel, then a path under `root`."""
    environ = os.environ if env is None else env
    kernel_text = _platform.release() if kernel is None else kernel
    machine_text = _platform.machine() if machine is None else machine
    prefix = environ.get("PREFIX", "")
    termux = (
        bool(environ.get("TERMUX_VERSION"))
        or "com.termux" in prefix
        or (Path(root) / TERMUX_ROOT).is_dir()
    )
    android = termux or "android" in kernel_text.lower()
    if termux and not prefix:
        prefix = TERMUX_PREFIX
    find = _finder(environ, which if which is not None else shutil.which)
    termux_api = termux and find("termux-notification") is not None
    clipboard = next((name for name in CLIPBOARD_COMMANDS if find(name)), "")
    opener = next((name for name in OPENER_COMMANDS if find(name)), "")
    return Host(
        system=_platform.system().lower(),
        machine=machine_text,
        termux=termux,
        android=android,
        prefix=prefix if termux else "",
        termux_api=termux_api,
        clipboard=clipboard,
        opener=opener,
    )


__all__ = [
    "CLIPBOARD_COMMANDS",
    "OPENER_COMMANDS",
    "TERMUX_PREFIX",
    "TERMUX_ROOT",
    "Host",
    "detect",
]
