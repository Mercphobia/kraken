"""Sandbox: a resolved path cage, and honest about its limits.

Two properties matter. First, containment is decided by where a path actually
lands after resolution, not by what it is called: `ws/etc/shadow` is allowed
because it is inside the workspace while `/etc/shadow` is not, and a symlink is
judged by its target. Refusing by name would be a blacklist, which in the
harness is the scanner this project excludes.

Second, what it is not is written down rather than hidden. On platforms without
namespaces this is path and environment confinement only, and the doctor reports
`sandbox: path-only` instead of implying isolation.
"""

from __future__ import annotations

import os
from pathlib import Path

# The environment a sandboxed shell may see. Everything else is dropped, because
# an agent's shell inherits whatever the parent had, and that is how an AWS key
# ends up in a subprocess nobody was thinking about.
ALLOWED_ENVIRONMENT = ("PATH", "HOME", "LANG", "TERM", "TMPDIR", "SHELL", "USER")


PATH_KEYS: dict[str, tuple[str, ...]] = {
    "read": ("path",),
    "write": ("path",),
    "edit": ("path",),
    "list": ("path",),
    "search": ("path",),
    "shell": ("cwd",),
}


def tool_paths(name: str, arguments: dict[str, object]) -> list[str]:
    """Every path argument a call names, including nested apply_patch edits."""
    values: list[str] = []
    for key in PATH_KEYS.get(name, ()):
        value = arguments.get(key)
        if isinstance(value, str) and value:
            values.append(value)
    if name == "apply_patch":
        edits = arguments.get("edits")
        if isinstance(edits, list):
            for item in edits:
                if isinstance(item, dict):
                    path = item.get("path")
                    if isinstance(path, str) and path:
                        values.append(path)
    return values


class SandboxError(RuntimeError):
    """A path or working directory escaped the workspace."""


def resolve_inside(workspace: Path, candidate: str) -> Path:
    """Resolve `candidate` against `workspace` and refuse anything that leaves it.

    Resolution happens on the real path, so `..`, `a/../..`, and a symlink
    pointing out are all caught by the same comparison.
    """
    root = Path(workspace).expanduser()
    if not root.exists():
        raise SandboxError(f"sandbox: workspace {root} does not exist")
    root = root.resolve()

    path = Path(candidate).expanduser()
    if not path.is_absolute():
        path = root / path

    # `strict=False` because the target usually does not exist yet; the parent
    # is resolved, which is what matters for the containment check.
    resolved = path.resolve()

    try:
        resolved.relative_to(root)
    except ValueError as error:
        raise SandboxError(
            f"sandbox: {candidate!r} resolves to {resolved}, outside {root}"
        ) from error
    return resolved


def confine_environment(
    workspace: Path, cwd: str | None = None, extra: dict[str, str] | None = None
) -> tuple[Path, dict[str, str]]:
    """The working directory and environment one sandboxed tool call may use.

    A `cwd` outside the workspace is refused rather than silently replaced: a
    tool that quietly runs somewhere else is worse than one that says no.
    """
    root = Path(workspace).expanduser().resolve()
    if cwd is None:
        working = root
    else:
        working = resolve_inside(root, cwd)
        if not working.is_dir():
            raise SandboxError(f"sandbox: cwd {working} is not a directory")
    return working, clean_environment(extra=extra)


def clean_environment(
    source: dict[str, str] | None = None, extra: dict[str, str] | None = None
) -> dict[str, str]:
    """Keep the allowed names, then add exactly what the declaration asked for.

    `source` defaults to the real process environment, which is the case that
    matters: the subprocess must not inherit a credential by accident.
    """
    from_os = os.environ if source is None else source
    cleaned = {
        name: value
        for name, value in from_os.items()
        if name in ALLOWED_ENVIRONMENT
    }
    for name in extra or {}:
        if name not in ALLOWED_ENVIRONMENT:
            cleaned[name] = (extra or {})[name]
    return cleaned


def describe(workspace: Path) -> str:
    """What the doctor prints. `path-only` is a real limitation, so it is a word."""
    return f"path-only ({Path(workspace).expanduser()})"
