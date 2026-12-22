"""Small key-value store for facts that are not history.

Pin hashes, the last session pointer, schema version. Not a database: anything
that needs a query belongs in the journal instead. Every write goes through a
temp file, is fsynced, and is then moved with `os.replace`, so a process dying
mid-write leaves the previous version intact rather than a half file.

`get` cannot distinguish a missing key from a stored `null`, so it does not try:
`contains` answers presence, `get` answers value. One return type, one meaning.
"""

from __future__ import annotations

from kraken.private import ensure_private_dir

import fcntl
import json
import os
from pathlib import Path

Value = str | int | float | bool | None | list["Value"] | dict[str, "Value"]

# Non-standard JSON (NaN, Infinity) round-trips in Python and fails on every
# strict reader, so it is refused at the door rather than at the consumer.
# Passed as keyword arguments rather than **unpacked, because a dict literal
# widening to bool breaks static type checking for no gain.
STRICT_JSON_ALLOW_NAN = False


class Store:
    def __init__(self, path: Path) -> None:
        self.path = Path(path)

    def _load(self) -> dict[str, Value]:
        if not self.path.exists():
            return {}
        text = self.path.read_text(encoding="utf-8")
        try:
            data = json.loads(text)
        except json.JSONDecodeError as error:
            # Returning {} here would read a corrupt store as "nothing was ever
            # stored", which is a different and much worse fact.
            raise ValueError(f"store {self.path}: not valid JSON ({error.msg})") from error
        if not isinstance(data, dict):
            raise ValueError(f"store {self.path}: top level must be an object")
        return data

    def contains(self, key: str) -> bool:
        return key in self._load()

    def get(self, key: str) -> Value:
        return self._load().get(key)

    def set(self, key: str, value: Value) -> None:
        """Read-modify-write under an exclusive lock plus fsync plus replace.

        A plain load-then-replace loses one of two concurrent updates; the lock
        is what makes "set" mean "set" when two writers share the file.
        """
        ensure_private_dir(self.path.parent)
        lock_path = self.path.with_suffix(self.path.suffix + ".lock")
        lock = os.open(lock_path, os.O_WRONLY | os.O_CREAT, 0o600)
        try:
            fcntl.flock(lock, fcntl.LOCK_EX)
            data = self._load()
            data[key] = value
            encoded = (
                json.dumps(data, sort_keys=True, indent=2, allow_nan=STRICT_JSON_ALLOW_NAN) + "\n"
            )
            temporary = self.path.with_suffix(self.path.suffix + ".tmp")
            fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                os.fchmod(handle.fileno(), 0o600)
                handle.write(encoded)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temporary, self.path)
            directory = os.open(self.path.parent, os.O_RDONLY)
            try:
                # Without this the rename can survive a power loss while the
                # bytes it points at do not.
                os.fsync(directory)
            finally:
                os.close(directory)
        finally:
            fcntl.flock(lock, fcntl.LOCK_UN)
            os.close(lock)
