"""Private modes for the state that lives in the Kraken home.

The threat model says the operator's home, config, identity, journal, tokens
and anchors are 0600 inside 0700 directories. Leaving that to the process
umask makes it true only when the umask happens to be 077; a machine with
umask 022 would leave the journal world-readable. So creation sets the mode
explicitly and an existing file or directory that is wider is tightened.
"""

from __future__ import annotations

import os
from pathlib import Path

DIR_MODE = 0o700
FILE_MODE = 0o600


def ensure_private_dir(path: Path) -> Path:
    """mkdir -p with 0700, and tighten an existing directory others can enter."""
    target = Path(path)
    if not target.exists():
        target.mkdir(parents=True, exist_ok=True)
        os.chmod(target, DIR_MODE)
    elif not target.is_symlink():
        mode = target.stat().st_mode & 0o777
        if mode & 0o077:
            os.chmod(target, DIR_MODE)
    return target


def write_private(path: Path, text: str) -> Path:
    """Atomic write that is 0600 before any byte lands on the final name."""
    target = Path(path)
    ensure_private_dir(target.parent)
    tmp = target.with_name(target.name + ".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, FILE_MODE)
    try:
        os.fchmod(fd, FILE_MODE)
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(text)
        tmp.replace(target)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise
    return target


def tighten(path: Path) -> bool:
    """chmod an existing file to 0600 when it is wider; True when changed."""
    target = Path(path)
    try:
        if target.is_symlink() or not target.is_file():
            return False
        if target.stat().st_mode & 0o077:
            os.chmod(target, FILE_MODE)
            return True
    except OSError:
        return False
    return False


def loose_modes(home: Path) -> list[str]:
    """Paths under `home` whose mode lets group or other in (for the doctor).

    Only the secret state is walked -- sessions, anchors, auth, stores -- and
    not installed skills or a workspace kept in the home: those are data the
    operator shares on purpose and the 0700 home already keeps others out.
    """
    root = Path(home)
    if not root.exists():
        return []
    checked: list[Path] = []
    for name in ("config.toml", "IDENTITY.md", "secrets.env"):
        candidate = root / name
        if candidate.exists():
            checked.append(candidate)
    for directory in ("sessions", "anchors", "auth", "memory", "knowledge", "cron"):
        base = root / directory
        if base.is_dir():
            checked.append(base)
            checked.extend(sorted(base.rglob("*")))
    loose: list[str] = []
    for path in checked:
        try:
            if path.is_symlink():
                continue
            mode = path.stat().st_mode & 0o777
        except OSError:
            continue
        if mode & 0o077:
            suffix = "/" if path.is_dir() else ""
            loose.append(f"{path.relative_to(root)}{suffix} ({oct(mode)})")
    return loose


__all__ = [
    "DIR_MODE",
    "FILE_MODE",
    "ensure_private_dir",
    "loose_modes",
    "tighten",
    "write_private",
]
