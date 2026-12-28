"""Background processes (docs/06-tools.md, tier 4).

The registry records what the engine started: id, pid, command, and the
log its output goes to. A process the engine did not start is not in the
registry and cannot be managed through here -- this tool manages the
engine's own children, not the machine's process table. Liveness is
checked by signal 0; an exit code is known exactly only for children this
process can still reap, and the status says which case it is rather than
inventing a code.
"""

from __future__ import annotations

import os
import pty
import signal
import subprocess
import threading
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import cast

from kraken.journal import new_id
from kraken.store import Store, Value


@dataclass(frozen=True)
class ProcessEntry:
    id: str
    pid: int
    cmd: str
    log: str

    def to_dict(self) -> dict[str, object]:
        return {"id": self.id, "pid": self.pid, "cmd": self.cmd, "log": self.log}

    @staticmethod
    def from_dict(data: Mapping[str, object]) -> "ProcessEntry":
        return ProcessEntry(
            id=str(data["id"]),
            pid=int(str(data["pid"])),
            cmd=str(data["cmd"]),
            log=str(data["log"]),
        )


@dataclass(frozen=True)
class ProcessStatus:
    state: str  # "running" | "exited"
    exit_code: int | None


class ProcessRegistry:
    def __init__(self, home: Path) -> None:
        self._home = Path(home)
        self._store = Store(self._home / "processes.json")
        self._handles: dict[str, subprocess.Popen[bytes]] = {}
        self._ptys: dict[str, int] = {}
        self._counter = 0

    def _entries(self) -> list[ProcessEntry]:
        raw = self._store.get("processes")
        return (
            [ProcessEntry.from_dict(item) for item in raw if isinstance(item, dict)]
            if isinstance(raw, list)
            else []
        )

    def _save(self, entries: list[ProcessEntry]) -> None:
        self._store.set("processes", cast(Value, [entry.to_dict() for entry in entries]))

    def entries(self) -> list[ProcessEntry]:
        return self._entries()

    def get(self, entry_id: str) -> ProcessEntry:
        for entry in self._entries():
            if entry.id == entry_id:
                return entry
        raise KeyError(f"process: unknown entry {entry_id!r}")

    def start(
        self,
        cmd: str,
        cwd: str | None = None,
        *,
        interactive: bool = False,
        pty_mode: bool = False,
    ) -> ProcessEntry:
        self._counter += 1
        entry_id = f"{new_id()}-{self._counter}"
        log_dir = self._home / "process-logs"
        log_dir.mkdir(parents=True, exist_ok=True)
        log_path = log_dir / f"{entry_id}.log"
        if pty_mode:
            master, slave = pty.openpty()
            try:
                process = subprocess.Popen(
                    cmd,
                    shell=True,
                    cwd=cwd,
                    stdin=slave,
                    stdout=slave,
                    stderr=slave,
                    start_new_session=True,
                    close_fds=True,
                )
            except Exception:
                os.close(master)
                raise
            finally:
                os.close(slave)
            self._ptys[entry_id] = master
            threading.Thread(
                target=self._pump_pty, args=(master, log_path), daemon=True
            ).start()
        else:
            log_handle = log_path.open("ab")
            try:
                process = subprocess.Popen(
                    cmd,
                    shell=True,
                    cwd=cwd,
                    stdin=subprocess.PIPE if interactive else None,
                    stdout=log_handle,
                    stderr=subprocess.STDOUT,
                    start_new_session=True,
                )
            finally:
                log_handle.close()
        entry = ProcessEntry(id=entry_id, pid=process.pid, cmd=cmd, log=str(log_path))
        self._handles[entry_id] = process
        self._save([*self._entries(), entry])
        return entry

    @staticmethod
    def _pump_pty(master: int, log_path: Path) -> None:
        with log_path.open("ab") as log_handle:
            while True:
                try:
                    chunk = os.read(master, 4096)
                except OSError:
                    break
                if not chunk:
                    break
                log_handle.write(chunk)
                log_handle.flush()
        try:
            os.close(master)
        except OSError:
            pass

    def status(self, entry_id: str) -> ProcessStatus:
        entry = self.get(entry_id)
        handle = self._handles.get(entry_id)
        if handle is not None:
            code = handle.poll()
            return ProcessStatus("running", None) if code is None else ProcessStatus("exited", code)
        try:
            os.kill(entry.pid, 0)
        except ProcessLookupError:
            return ProcessStatus("exited", None)
        except PermissionError:
            return ProcessStatus("running", None)
        return ProcessStatus("running", None)

    def send(self, entry_id: str, data: str, *, newline: bool = True) -> None:
        """Write one line to a process started with interactive=True or pty=True."""
        self.get(entry_id)
        payload = (data + ("\n" if newline else "")).encode("utf-8")
        master = self._ptys.get(entry_id)
        if master is not None:
            try:
                os.write(master, payload)
            except OSError as error:
                raise ValueError(f"process {entry_id!r} pty is closed: {error}") from error
            return
        handle = self._handles.get(entry_id)
        if handle is None or handle.stdin is None:
            raise ValueError(
                f"process {entry_id!r} has no writable stdin; start it with interactive=true"
            )
        handle.stdin.write(payload)
        handle.stdin.flush()

    def log_tail(self, entry_id: str, max_bytes: int = 32_768) -> str:
        entry = self.get(entry_id)
        path = Path(entry.log)
        if not path.exists():
            return ""
        with path.open("rb") as handle:
            handle.seek(0, os.SEEK_END)
            size = handle.tell()
            handle.seek(max(0, size - max(1, max_bytes)))
            return handle.read().decode("utf-8", errors="replace")

    def kill(self, entry_id: str) -> ProcessEntry:
        entry = self.get(entry_id)
        # The child leads its own process group (start_new_session), so the
        # group signal reaches anything it spawned as well.
        try:
            os.killpg(entry.pid, signal.SIGTERM)
        except (ProcessLookupError, PermissionError):
            try:
                os.kill(entry.pid, signal.SIGTERM)
            except ProcessLookupError:
                pass
        handle = self._handles.get(entry_id)
        if handle is not None:
            try:
                handle.wait(timeout=5)
            except subprocess.TimeoutExpired:
                handle.kill()
        master = self._ptys.pop(entry_id, None)
        if master is not None:
            try:
                os.close(master)
            except OSError:
                pass
        return entry
