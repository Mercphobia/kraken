"""Append-only, hash-chained record log: one NDJSON file per session.

The chain is the point. A log you cannot verify is a log you have to trust, and
"trust" is not a property a file can have. `verify` reports the index of the
first record that fails, because "journal is broken" cannot be acted on while
"record 42 was edited" can.
"""

from __future__ import annotations

import fcntl
import hashlib
import json
import os
import secrets
import threading
from dataclasses import dataclass
from pathlib import Path

from kraken.clock import Clock, SystemClock

JSONScalar = str | int | float | bool | None
JSONValue = JSONScalar | list["JSONValue"] | dict[str, "JSONValue"]
Payload = dict[str, JSONValue]

GENESIS = "0" * 64
READ_ERROR = "journal line is not valid JSON"

_counter_lock = threading.Lock()
_counter_millis = -1
_counter_value = 0


class JournalError(RuntimeError):
    """The chain cannot be read or continued without losing history.

    `line` is the 1-based line the reader stopped at, when the failure came
    from reading one. Callers that report a broken record need the index, and
    parsing the number back out of a message is how the two drift apart.
    """

    def __init__(self, message: str, line: int | None = None) -> None:
        super().__init__(message)
        self.line = line


def new_id(millis: int | None = None) -> str:
    """Sortable id: {timestamp_ms:013X}{counter:04X}{random:11}.

    The counter is not decoration. Fifty ids created inside one millisecond sort
    randomly without it, which makes "sortable" a claim rather than a fact.
    Order is guaranteed inside one millisecond only; a wall clock that steps
    backwards produces a smaller timestamp, and the counter is reset with it.
    """
    global _counter_millis, _counter_value

    if millis is None:
        millis = SystemClock().now_ms()

    with _counter_lock:
        if millis != _counter_millis:
            _counter_millis = millis
            _counter_value = 0
        else:
            _counter_value += 1
            # 0xFFFF is the largest value the 4-hex counter field can hold.
            if _counter_value > 0xFFFF:
                # Silently wrapping would break the ordering guarantee the
                # counter exists for, so the overflow is an error.
                raise JournalError("journal: more than 65536 ids in one millisecond")
        counter = _counter_value

    # 6 bytes of hex is 12 characters; the id keeps 11 so the symbol stays
    # 28 characters, which is what the shape test pins.
    tail = secrets.token_hex(6)[:11]
    return f"{millis:013X}{counter:04X}{tail}"


@dataclass(frozen=True)
class Record:
    id: str
    kind: str
    session: str
    time: str
    seq: int
    payload: Payload
    prev: str
    hash: str

    def body(self) -> dict[str, JSONValue]:
        return {
            "id": self.id,
            "kind": self.kind,
            "session": self.session,
            "time": self.time,
            "seq": self.seq,
            "payload": self.payload,
            "prev": self.prev,
        }


class Journal:
    def __init__(self, path: Path, clock: Clock, session: str | None = None) -> None:
        self.path = Path(path)
        self.clock = clock
        self.session = session or self.path.stem
        # Serializes appends inside this process for this file. Cross-process
        # safety comes from an exclusive flock around read-head + write, because
        # a cache alone cannot see another process' append.
        self._lock = threading.Lock()

    def canonical(self, value: dict[str, JSONValue]) -> str:
        return json.dumps(value, sort_keys=True, separators=(",", ":"))

    def read_all(self) -> list[Record]:
        if not self.path.exists():
            return []
        records: list[Record] = []
        with self.path.open("r", encoding="utf-8") as handle:
            for number, line in enumerate(handle, 1):
                stripped = line.rstrip("\n")
                if not stripped:
                    continue
                records.append(self._parse(stripped, number))
        return records

    def _parse(self, line: str, number: int) -> Record:
        try:
            raw = json.loads(line)
        except json.JSONDecodeError as error:
            # A truncated line means a crash mid-write. Skipping it would turn a
            # corrupt record into a shorter history that still passes verify.
            raise JournalError(
                f"journal {self.path}: line {number} truncated ({READ_ERROR})", line=number
            ) from error
        try:
            return Record(
                id=raw["id"],
                kind=raw["kind"],
                session=raw["session"],
                time=raw["time"],
                seq=raw["seq"],
                payload=raw["payload"],
                prev=raw["prev"],
                hash=raw["hash"],
            )
        except (KeyError, TypeError) as error:
            raise JournalError(
                f"journal {self.path}: line {number} missing fields ({error})", line=number
            ) from error

    @property
    def head(self) -> str:
        """The last record's hash, read from the file every time.

        A cached head that is only seeded at construction forks the chain as
        soon as a second writer exists. Reading is one short file; a wrong
        chain is unrecoverable.
        """
        records = self.read_all()
        return records[-1].hash if records else GENESIS

    def append(self, kind: str, payload: Payload | None = None) -> Record:
        with self._lock:
            return self._append_locked(kind, payload)

    def _append_locked(self, kind: str, payload: Payload | None) -> Record:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        # flock serializes writers from other processes too; O_APPEND alone
        # keeps bytes from colliding but cannot stop two writers from reading
        # the same head and forking the chain.
        descriptor = os.open(self.path, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o644)
        try:
            fcntl.flock(descriptor, fcntl.LOCK_EX)
            try:
                records = self.read_all()
                if records:
                    intact, broken_at = self.verify()
                    if not intact:
                        raise JournalError(
                            f"journal {self.path}: refusing to extend a broken chain "
                            f"(broken at record {broken_at})"
                        )
                previous = records[-1].hash if records else GENESIS
                sequence = records[-1].seq + 1 if records else 0

                body = {
                    "id": new_id(self.clock.now_ms()),
                    "kind": kind,
                    "session": self.session,
                    "time": self.clock.now(),
                    "seq": sequence,
                    "payload": payload if payload is not None else {},
                    "prev": previous,
                }
                digest = hashlib.sha256(self.canonical(body).encode("utf-8")).hexdigest()
                record = Record(hash=digest, **body)
                self._write_exact(descriptor, self.canonical({**body, "hash": digest}) + "\n")
                os.fsync(descriptor)
                return record
            finally:
                fcntl.flock(descriptor, fcntl.LOCK_UN)
        finally:
            os.close(descriptor)

    def _write_exact(self, descriptor: int, text: str) -> None:
        data = text.encode("utf-8")
        written = os.write(descriptor, data)
        # A short write means the tail of the line never reached the file. That
        # is exactly the silent data loss the append path exists to prevent.
        if written != len(data):
            raise JournalError(f"journal {self.path}: wrote {written} of {len(data)} bytes")

    def verify(self) -> tuple[bool, int]:
        """Check the chain and return the index of the first bad record.

        A line the reader cannot parse is a broken record, not a crash: the
        doctor and `verify` exist to report a corrupt journal, and a traceback
        reports nothing an operator can act on.
        """
        try:
            records = self.read_all()
        except JournalError as error:
            return (False, max(0, (error.line or 1) - 1))
        previous = GENESIS
        for index, record in enumerate(records):
            expected = hashlib.sha256(self.canonical(record.body()).encode("utf-8")).hexdigest()
            if record.hash != expected or record.prev != previous:
                return (False, index)
            previous = record.hash
        return (True, -1)
