"""Secrets file: `<home>/secrets.env`, mode 0600, KEY=VALUE lines.

The config never holds a key (docs/05: `api_key` is refused by name). Setup
can take the key once and write it here instead of making the user export a
variable; the engine reads this file when resolving a provider's key and
lets the process environment win over it, so `export FOO=other` in a shell
still overrides what was stored. Tool subprocesses do not receive these
values: only the provider credential lookup and journal redaction read them.
"""

from __future__ import annotations

import os
from pathlib import Path

SECRETS_FILE = "secrets.env"


def path(home: Path) -> Path:
    return Path(home) / SECRETS_FILE


def parse_secrets(text: str) -> dict[str, str]:
    values: dict[str, str] = {}
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        name, _, value = line.partition("=")
        name = name.strip()
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        if name:
            values[name] = value
    return values


def load(home: Path | None) -> dict[str, str]:
    if home is None:
        return {}
    file = path(home)
    if not file.exists():
        return {}
    try:
        return parse_secrets(file.read_text(encoding="utf-8"))
    except OSError:
        return {}


def save(home: Path, name: str, value: str) -> Path:
    """Write or replace one KEY=VALUE into the file; keep the rest, mode 0600."""
    if not name or not name[0].isalpha() or not all(c.isalnum() or c == "_" for c in name):
        raise ValueError(f"secrets: {name!r} is not a variable name")
    file = path(home)
    Path(home).mkdir(parents=True, exist_ok=True)
    existing = file.read_text(encoding="utf-8").splitlines() if file.exists() else []
    lines: list[str] = []
    replaced = False
    for raw in existing:
        stripped = raw.strip()
        if stripped and not stripped.startswith("#") and "=" in stripped:
            key = stripped.split("=", 1)[0].strip()
            if key == name:
                if not replaced:
                    lines.append(f"{name}={value}")
                    replaced = True
                continue
        lines.append(raw)
    if not replaced:
        lines.append(f"{name}={value}")
    tmp = file.with_name(file.name + ".tmp")
    tmp.write_text("\n".join(lines) + "\n", encoding="utf-8")
    os.chmod(tmp, 0o600)
    tmp.replace(file)
    return file


def mask(value: str) -> str:
    """A key with its middle hidden: enough to recognize which one it is."""
    text = value.strip()
    if len(text) <= 8:
        return "*" * len(text)
    return f"{text[:3]}...{text[-4:]}"


def effective(home: Path | None, env: dict[str, str] | None = None) -> dict[str, str]:
    """Environment with stored secrets underneath: the shell still wins."""
    base = load(home) if home is not None else {}
    return {**base, **(env if env is not None else dict(os.environ))}
