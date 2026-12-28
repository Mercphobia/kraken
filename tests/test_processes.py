"""Process tool (docs/06-tools.md, tier 4): background processes the engine
started can be listed, polled, and killed. Processes it did not start are
not in the registry and are not the tool's business.
"""

from __future__ import annotations

import sys
import time
from pathlib import Path

from kraken.processes import ProcessRegistry


def wait_for(predicate, timeout_s: float = 5.0) -> bool:
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(0.05)
    return predicate()


def test_start_poll_kill(tmp_path: Path) -> None:
    registry = ProcessRegistry(tmp_path)
    entry = registry.start(f'"{sys.executable}" -c "import time; time.sleep(30)"')
    assert registry.status(entry.id).state == "running"
    assert [held.id for held in registry.entries()] == [entry.id]
    registry.kill(entry.id)
    assert wait_for(lambda: registry.status(entry.id).state != "running")


def test_a_finished_process_reports_its_exit_code(tmp_path: Path) -> None:
    registry = ProcessRegistry(tmp_path)
    entry = registry.start(f'"{sys.executable}" -c "pass"')
    assert wait_for(lambda: registry.status(entry.id).state == "exited")
    assert registry.status(entry.id).exit_code == 0


def test_output_lands_in_the_entry_log(tmp_path: Path) -> None:
    registry = ProcessRegistry(tmp_path)
    entry = registry.start(f'"{sys.executable}" -c "print(\'hello-log\')"')
    assert wait_for(lambda: registry.status(entry.id).state == "exited")
    assert "hello-log" in Path(entry.log).read_text(encoding="utf-8")


def test_pty_process_accepts_input_and_tails_log(tmp_path: Path) -> None:
    registry = ProcessRegistry(tmp_path)
    script = "import sys; print('ready', flush=True); line = sys.stdin.readline(); print('got', line.strip(), flush=True)"
    entry = registry.start(f'"{sys.executable}" -u -c "{script}"', pty_mode=True)
    assert wait_for(lambda: "ready" in registry.log_tail(entry.id))
    registry.send(entry.id, "hello")
    assert wait_for(lambda: registry.status(entry.id).state == "exited")
    assert "got hello" in registry.log_tail(entry.id)


def test_interactive_process_accepts_input_and_tails_log(tmp_path: Path) -> None:
    registry = ProcessRegistry(tmp_path)
    script = "import sys; line = sys.stdin.readline(); print('got', line.strip())"
    entry = registry.start(f'"{sys.executable}" -u -c "{script}"', interactive=True)
    registry.send(entry.id, "hello")
    assert wait_for(lambda: registry.status(entry.id).state == "exited")
    assert "got hello" in registry.log_tail(entry.id)
