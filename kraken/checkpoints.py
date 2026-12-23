"""Checkpoints: the bytes a write/edit is about to replace, kept for `/undo`.

One checkpoint per mutating call, a JSON line in
`<home>/checkpoints/<session>.jsonl`: the path, the call id, and the file's
bytes before the call (base64; null when the file did not exist yet). The file
lives beside the journal in the 0600 home. `restore_last` puts the newest one
back and removes that line, so a second `/undo` walks one step further back;
each restore is a `checkpoint.restore` record in the journal.
"""

from __future__ import annotations

import base64
import json
import os
import time
from pathlib import Path

from kraken.private import ensure_private_dir, write_private

CHECKPOINT_TOOLS = ("write", "edit")


def checkpoints_file(home: Path, session: str) -> Path:
    return Path(home) / "checkpoints" / f"{session}.jsonl"


def snapshot(
    home: Path, session: str, *, tool: str, call_id: str, path: Path
) -> dict[str, object]:
    """Record what `path` holds right now, before a mutating call replaces it."""
    target = Path(path)
    existed = target.is_file()
    data = target.read_bytes() if existed else None
    record: dict[str, object] = {
        "tool": tool,
        "call_id": call_id,
        "path": str(target),
        "existed": existed,
        "content": base64.b64encode(data).decode("ascii") if data is not None else None,
        "time": time.time(),
    }
    file = checkpoints_file(home, session)
    ensure_private_dir(file.parent)
    with file.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(record) + "\n")
    os.chmod(file, 0o600)
    return record


def read_all(home: Path, session: str) -> list[dict[str, object]]:
    file = checkpoints_file(home, session)
    if not file.exists():
        return []
    records: list[dict[str, object]] = []
    try:
        for line in file.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            try:
                loaded = json.loads(line)
            except json.JSONDecodeError:
                continue
            if isinstance(loaded, dict):
                records.append(loaded)
    except OSError:
        return []
    return records


def restore_last(home: Path, session: str) -> dict[str, object] | None:
    """Put the newest checkpoint back and drop it from the list."""
    records = read_all(home, session)
    if not records:
        return None
    record = records[-1]
    target = Path(str(record.get("path") or ""))
    if not str(target):
        return None
    if record.get("existed"):
        content = record.get("content")
        if not isinstance(content, str):
            return None
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(base64.b64decode(content))
    else:
        target.unlink(missing_ok=True)
    remaining = records[:-1]
    file = checkpoints_file(home, session)
    write_private(file, "".join(json.dumps(item) + "\n" for item in remaining))
    return record


__all__ = ["CHECKPOINT_TOOLS", "checkpoints_file", "read_all", "restore_last", "snapshot"]
