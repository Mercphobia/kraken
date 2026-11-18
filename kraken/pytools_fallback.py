"""The tier-1 file tools in Python, for a machine without the binary.

The plan says the engine still works where the Rust binary was never built.
Without this, the binary's absence turned every file tool into a skip. The
fallback mirrors the binary's output shape (same truncation, same messages)
because the model reads one or the other and must not have to learn two
dialects.

This module is separate from `pytools` for one reason: the fallback is the
path taken on a machine that already has less working, so it is kept small
enough to read in one sitting. `pytools` is the tier-3 adapter and gets the
engine home; nothing here needs it.
"""

from __future__ import annotations

import os
import tempfile
from pathlib import Path

from kraken.toolproc import ToolResult


class ToolNotWired(RuntimeError):
    """A python tool whose engine wiring is absent (e.g. no delegator).

    Distinct from a tool failure: nothing ran, so the harness records it
    the way it records a missing binary, not as a result the tool gave.
    """


def ok(text: str, meta: dict[str, object] | None = None) -> ToolResult:
    return ToolResult(ok=True, text=text, meta=meta or {}, error=None)


def fail(name: str, error: Exception) -> ToolResult:
    return ToolResult(ok=False, text="", meta={}, error=f"{name}: {error}")


# Tools whose implementation exists in Python for the case where the binary is
# missing. Only these fall back; a missing binary for anything else is still a
# skip, because pretending a shell ran would be a lie.
PYTHON_FALLBACK = frozenset({"read", "write", "list"})

# Mirrors tools-rs/crates/cli/src/contract.rs. Kept as literals rather than read
# from the Rust source: the fallback must work on a machine with no source tree.
DEFAULT_LIMIT = 32 * 1024
READ_CEILING = 4 * 1024 * 1024


def truncate_middle(text: str, limit: int = DEFAULT_LIMIT) -> tuple[str, bool]:
    """Cut to roughly `limit` bytes, keeping head and tail (contract.rs).

    Head-only loses the last lines, and the last lines of a long output are
    usually the interesting ones. The cut lands on a character boundary: slicing
    raw bytes splits a multi-byte character and the caller then holds text that
    is not valid UTF-8.
    """
    raw = text.encode("utf-8")
    size = len(raw)
    if size <= limit:
        return text, False

    marker_budget = 48
    keep = max(0, limit - marker_budget)
    head_target = keep * 2 // 3
    tail_target = keep - head_target

    head_end = _floor_boundary(raw, head_target)
    tail_start = _ceil_boundary(raw, size - tail_target)
    dropped = max(0, tail_start - head_end)
    head = raw[:head_end].decode("utf-8")
    tail = raw[tail_start:].decode("utf-8")
    marker = f"\n\u2026 [truncated {dropped} bytes] \u2026\n"
    return f"{head}{marker}{tail}", True


def _floor_boundary(raw: bytes, index: int) -> int:
    at = min(index, len(raw))
    while at > 0 and at < len(raw) and raw[at] & 0xC0 == 0x80:
        at -= 1
    return at


def _ceil_boundary(raw: bytes, index: int) -> int:
    at = min(index, len(raw))
    while at < len(raw) and raw[at] & 0xC0 == 0x80:
        at += 1
    return at


def _read(home: Path, args: dict[str, object]) -> ToolResult:
    path = args.get("path")
    if not isinstance(path, str) or not path:
        raise ValueError("read: path is required")
    offset = int(str(args.get("offset", 0) or 0))
    if offset < 0:
        raise ValueError("read: offset must be zero or greater")
    limit = args.get("limit")
    limit = int(str(limit)) if limit is not None else DEFAULT_LIMIT
    if limit < 1:
        raise ValueError("read: limit must be at least 1")
    ceiling = args.get("max_bytes")
    ceiling = int(str(ceiling)) if ceiling is not None else READ_CEILING

    with open(path, "rb") as handle:
        if offset:
            handle.seek(offset)
        # One byte over the ceiling is enough to know it was cut.
        buffer = handle.read(ceiling + 1)

    beyond_ceiling = len(buffer) > ceiling
    text, truncated = truncate_middle(buffer.decode("utf-8", errors="replace"), limit)
    if beyond_ceiling:
        text += (
            f"\n[read stopped at the {ceiling} byte ceiling for this call; "
            "pass offset to continue]"
        )
    return ok(
        text,
        {
            "bytes": len(buffer),
            "truncated": truncated or beyond_ceiling,
            "impl": "python-fallback",
        },
    )


def _write(home: Path, args: dict[str, object]) -> ToolResult:
    path_text = args.get("path")
    if not isinstance(path_text, str) or not path_text:
        raise ValueError("write: path is required")
    content = args.get("content")
    if not isinstance(content, str):
        raise ValueError("write: content must be a string")
    path = Path(path_text)

    if args.get("create_parents"):
        parent = path.parent
        if str(parent) not in ("", "."):
            parent.mkdir(parents=True, exist_ok=True)

    # Same commit point as the Rust tool: write beside the target and rename,
    # so a crash mid-write leaves the old file intact instead of empty. The
    # temporary name is created fresh with O_EXCL: a predictable
    # `<target>.kraken-tmp` can be pre-planted as a symlink and would send the
    # write to the symlink's target, outside the workspace.
    parent = path.parent if str(path.parent) not in ("", ".") else Path(".")
    descriptor, temporary = tempfile.mkstemp(
        dir=parent, prefix=f".{path.name}.kraken-tmp."
    )
    data = content.encode("utf-8")
    try:
        with os.fdopen(descriptor, "wb") as handle:
            handle.write(data)
        os.replace(temporary, path)
    except OSError:
        try:
            os.unlink(temporary)
        except OSError:
            pass
        raise

    return ok(
        f"wrote {len(data)} bytes to {path_text}",
        {"bytes": len(data), "truncated": False, "impl": "python-fallback"},
    )


def _list(home: Path, args: dict[str, object]) -> ToolResult:
    raw_path = args.get("path")
    root = Path(raw_path) if isinstance(raw_path, str) and raw_path else Path(".")
    recursive = bool(args.get("recursive", False))
    limit = args.get("limit")
    limit = int(str(limit)) if limit is not None else DEFAULT_LIMIT

    lines: list[str] = []
    if recursive:
        _collect(root, root, lines, set())
    else:
        try:
            entries = list(os.scandir(root))
        except OSError as error:
            raise ValueError(f"{root}: {error.strerror or error}") from error
        for entry in entries:
            lines.append(_describe(entry, root))

    lines.sort()
    joined = "\n".join(lines)
    text, truncated = truncate_middle(joined, limit)
    return ok(
        text,
        {
            "bytes": len(joined.encode("utf-8")),
            "truncated": truncated,
            "impl": "python-fallback",
        },
    )


def _collect(root: Path, directory: Path, lines: list[str], seen: set[str]) -> None:
    """Recursive listing, with a visited set so a symlink loop cannot hang.

    The Rust tool does not descend through a symlinked directory; this walk
    tracks the resolved directory it has already seen so a cycle terminates
    either way. The fallback is the path taken on a machine that already has
    less working, so it does not reproduce that failure.
    """
    try:
        marker = str(directory.resolve())
    except OSError:
        marker = ""
    if marker:
        if marker in seen:
            return
        seen.add(marker)

    try:
        entries = list(os.scandir(directory))
    except OSError as error:
        lines.append(f"{directory}: {error}")
        return
    for entry in entries:
        lines.append(_describe(entry, root))
        try:
            descend = entry.is_dir(follow_symlinks=False)
        except OSError:
            descend = False
        if descend:
            _collect(root, Path(entry.path), lines, seen)


def _describe(entry: os.DirEntry[str], root: Path) -> str:
    path = Path(entry.path)
    try:
        relative = path.relative_to(root)
    except ValueError:
        relative = path
    try:
        if entry.is_dir(follow_symlinks=False):
            kind = "dir "
        elif entry.is_symlink():
            kind = "link"
        else:
            kind = "file"
    except OSError:
        kind = "file"
    try:
        size = entry.stat(follow_symlinks=False).st_size
    except OSError:
        size = 0
    return f"{kind} {size:>10} {relative}"


_FALLBACKS = {
    "read": _read,
    "write": _write,
    "list": _list,
}


def run_fallback(name: str, arguments: dict[str, object]) -> ToolResult:
    """Run a file tool in-process, for a machine without the binary.

    Called only for a name in `PYTHON_FALLBACK`; anything else stays a skip.
    Errors become `ok=False` results with the reason, the same contract the
    binary uses, because the model reads both.
    """
    handler = _FALLBACKS.get(name)
    if handler is None:
        raise ToolNotWired(f"{name}: no python fallback exists for this tool")
    try:
        return handler(Path("."), arguments)
    except (OSError, ValueError, TypeError, RecursionError) as error:
        return fail(name, error)
