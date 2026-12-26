"""What a write or edit would change, as diff lines for the approval dock.

The dock's job is to show the change before a person answers. This module
builds the lines from the call's own arguments and the file on disk -- it does
not run the tool and does not ask the model anything -- and caps the output so
one huge write cannot scroll the question off the screen. A cap states how
many lines it left out.
"""

from __future__ import annotations

import difflib
from pathlib import Path

# why: the dock is a preview, not an editor; this many lines covers every
# approval a person reads through, and the cap names what it dropped
MAX_DIFF_LINES = 200
# why: three lines of context is the usual hunk size: enough neighbours to
# recognize the place, not twice the output for a one-line edit
CONTEXT_LINES = 3


def _new_contents(tool: str, arguments: dict[str, object], current: str) -> str | None:
    """The file as it would read after the call, or None when there is no diff."""
    if tool == "write":
        content = arguments.get("content")
        return content if isinstance(content, str) else None
    if tool == "edit":
        old = arguments.get("old")
        new = arguments.get("new")
        if not isinstance(old, str) or not isinstance(new, str):
            return None
        if old not in current:
            return None
        count = -1 if arguments.get("all") is True else 1
        return current.replace(old, new, count)
    return None


def _apply_patch_preview(
    arguments: dict[str, object], workspace: Path | None
) -> list[tuple[str, str, str]]:
    edits = arguments.get("edits")
    if not isinstance(edits, list):
        return []
    state: dict[Path, str] = {}
    labels: dict[Path, str] = {}
    order: list[Path] = []
    for item in edits:
        if not isinstance(item, dict):
            continue
        raw_path = item.get("path")
        if not isinstance(raw_path, str) or not raw_path:
            continue
        target = Path(raw_path).expanduser()
        if not target.is_absolute():
            target = (workspace or Path.cwd()) / target
        if target not in state:
            state[target] = target.read_text(encoding="utf-8", errors="replace") if target.is_file() else ""
            labels[target] = raw_path
            order.append(target)
        current = state[target]
        if item.get("create") is True:
            content = item.get("content")
            if isinstance(content, str):
                state[target] = content
        elif item.get("delete") is True:
            state[target] = ""
        else:
            old = item.get("old")
            new = item.get("new")
            if isinstance(old, str) and isinstance(new, str) and old in current:
                count = -1 if item.get("replace_all") is True else 1
                state[target] = current.replace(old, new, count)
    return [(labels[path], path.read_text(encoding="utf-8", errors="replace") if path.is_file() else "", state[path]) for path in order]


def diff_lines(
    tool: str, arguments: dict[str, object], workspace: Path | None = None
) -> list[str]:
    """Unified-diff lines for a write/edit/apply_patch call; [] when nothing to show."""
    if tool == "apply_patch":
        chunks: list[str] = []
        for label, current, candidate in _apply_patch_preview(arguments, workspace):
            if candidate == current:
                continue
            chunks.extend(
                difflib.unified_diff(
                    current.splitlines(),
                    candidate.splitlines(),
                    fromfile=f"a/{label}",
                    tofile=f"b/{label}",
                    lineterm="",
                    n=CONTEXT_LINES,
                )
            )
        if len(chunks) > MAX_DIFF_LINES:
            hidden = len(chunks) - MAX_DIFF_LINES
            return [*chunks[:MAX_DIFF_LINES], f"... ({hidden} more diff lines omitted)"]
        return chunks
    if tool not in ("write", "edit"):
        return []
    path_value = arguments.get("path")
    if not isinstance(path_value, str) or not path_value:
        return []
    target = Path(path_value).expanduser()
    if not target.is_absolute():
        target = (workspace or Path.cwd()) / target
    current = target.read_text(encoding="utf-8", errors="replace") if target.is_file() else ""
    new_text = _new_contents(tool, arguments, current)
    if new_text is None or new_text == current:
        return []
    lines = list(
        difflib.unified_diff(
            current.splitlines(),
            new_text.splitlines(),
            fromfile=f"a/{path_value}",
            tofile=f"b/{path_value}",
            lineterm="",
            n=CONTEXT_LINES,
        )
    )
    if len(lines) > MAX_DIFF_LINES:
        hidden = len(lines) - MAX_DIFF_LINES
        # The marker is a plain diff line so the dock renders it as text and
        # the count is visible above the hint.
        return [*lines[:MAX_DIFF_LINES], f"... ({hidden} more diff lines omitted)"]
    return lines
