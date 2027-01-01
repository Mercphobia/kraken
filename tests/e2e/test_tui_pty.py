"""Frame mode on a real pseudo-terminal (docs/11-milestones.md, M4/M5).

The rest of the TUI suite tests pure functions with faked Caps. This test is
the one that lets the client believe it is on a terminal: a pty, TERM=xterm-256color,
LANG=C.UTF-8, a real engine behind `--stdio`. What it proves is the claim the
README's platform table carries: frame mode detects the tty, draws its frame
(escape sequences and all), takes a pasted prompt as input, gets the answer
back, and exits cleanly on Ctrl+C with an empty draft.

What it does not prove is a physical machine: a VPS or a phone has its own
quirks, and those rows stay unverified in the README until someone runs there.
"""

from __future__ import annotations

import fcntl
import os
import pty
import select
import struct
import subprocess
import sys
import termios
import time
from pathlib import Path

from tests._helpers import config_home

REPO = Path(__file__).resolve().parent.parent.parent
ROWS = 24
COLS = 80


def read_until(master: int, needle: bytes, timeout: float) -> bytes:
    """Read from the pty until `needle` shows up in what the client drew."""
    buffer = b""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if needle in buffer:
            return buffer
        ready, _, _ = select.select([master], [], [], 0.1)
        if not ready:
            continue
        try:
            data = os.read(master, 65536)
        except OSError:
            break
        if not data:
            break
        buffer += data
    return buffer


def test_frame_mode_runs_on_a_pseudo_terminal(tmp_path: Path) -> None:
    home = config_home(tmp_path / "kh")
    master, slave = pty.openpty()
    # why: a pty starts at 0x0; the client reads its size with `stty size`, and
    # a zero-width screen would make every layout question meaningless.
    fcntl.ioctl(slave, termios.TIOCSWINSZ, struct.pack("HHHH", ROWS, COLS, 0, 0))
    env = {
        **os.environ,
        "TERM": "xterm-256color",
        "LANG": "C.UTF-8",
        "LC_ALL": "C.UTF-8",
        "KRAKEN_HOME": str(home),
        "KRAKEN_PROVIDER": "echo",
        "KRAKEN_TEST_KEY": "test-key",
        # These tests pin the built-in frame painter on a real tty; Ink is the
        # default and has its own pty test below.
        "KRAKEN_TUI_RENDERER": "frame",
    }
    proc = subprocess.Popen(
        [
            "node",
            str(REPO / "tui" / "src" / "main.ts"),
            "--",
            sys.executable,
            "-m",
            "kraken.cli",
            "--stdio",
        ],
        stdin=slave,
        stdout=slave,
        stderr=slave,
        env=env,
        cwd=str(tmp_path),
        close_fds=True,
    )
    os.close(slave)
    try:
        # The status row is painted last (row 23 of 24), so its arrival means
        # the whole first frame is on the wire.
        opening = read_until(master, b"TAINTED", 15)
        if b"TAINTED" not in opening:
            opening += read_until(master, b"isolation none", 5)
        assert b"kraken" in opening, opening[-2000:]
        # Frame mode, not line mode: cursor addressing and the hidden cursor are
        # on the wire from the first paint.
        assert b"\x1b[" in opening, "frame mode must address the screen"
        assert b"\x1b[?1049h" in opening, "the frame runs on the alternate screen"
        assert b"approval ask" in opening, "the footer is part of the frame"
        assert b"isolation none" in opening

        # One write, many keys: a paste. The client has to split the chunk.
        os.write(master, b"hello from a pty\r")
        answered = read_until(master, b"hello from a pty", 15)
        assert b"hello from a pty" in answered, answered[-2000:]
        zoned = answered + read_until(master, b"\x1b]133;A\x07", 10)
        assert b"\x1b]133;A\x07" in zoned, "the prompt opens an OSC 133 zone"

        # Ctrl+C on an empty draft is the exit chord, and the client leaves
        # the alternate screen so the shell prompt is clean again.
        os.write(master, b"\x03")
        code = proc.wait(timeout=10)
        assert code == 0
        tail = read_until(master, b"\x1b[?1049l", 3)
        assert b"\x1b[?1049l" in tail, tail[-400:]
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait(timeout=5)
        os.close(master)


def test_a_resize_clears_and_repaints_the_frame(tmp_path: Path) -> None:
    """Termux shrinks the pty when the soft keyboard opens (and widens it when
    it closes). The client must notice SIGWINCH/`resize`, clear the stale
    frame and repaint at the new width instead of wrapping every row."""
    home = config_home(tmp_path / "kh")
    master, slave = pty.openpty()
    fcntl.ioctl(slave, termios.TIOCSWINSZ, struct.pack("HHHH", ROWS, COLS, 0, 0))
    env = {
        **os.environ,
        "TERM": "xterm-256color",
        "LANG": "C.UTF-8",
        "LC_ALL": "C.UTF-8",
        "KRAKEN_HOME": str(home),
        "KRAKEN_PROVIDER": "echo",
        "KRAKEN_TEST_KEY": "test-key",
        # These tests pin the built-in frame painter on a real tty; Ink is the
        # default and has its own pty test below.
        "KRAKEN_TUI_RENDERER": "frame",
    }
    def give_ctty() -> None:
        # A real controlling terminal: the kernel sends SIGWINCH to the
        # foreground process group when the window size changes, which is what
        # Node turns into the stream's "resize" event.
        os.setsid()
        fcntl.ioctl(0, termios.TIOCSCTTY, 0)

    proc = subprocess.Popen(
        [
            "node",
            str(REPO / "tui" / "src" / "main.ts"),
            "--",
            sys.executable,
            "-m",
            "kraken.cli",
            "--stdio",
        ],
        stdin=slave,
        stdout=slave,
        stderr=slave,
        env=env,
        cwd=str(tmp_path),
        close_fds=True,
        preexec_fn=give_ctty,
    )
    os.close(slave)
    try:
        opening = read_until(master, b"isolation:", 20)
        assert b"isolation:" in opening, opening[-2000:]
        # A narrow phone-shaped terminal: 46 columns instead of 80.
        fcntl.ioctl(master, termios.TIOCSWINSZ, struct.pack("HHHH", 30, 46, 0, 0))
        repaint = read_until(master, b"\x1b[2J", 10)
        assert b"\x1b[2J" in repaint, repaint[-2000:]
        os.write(master, b"\x03")
        assert proc.wait(timeout=10) == 0
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait(timeout=5)
        os.close(master)


def test_ink_mode_runs_on_a_pseudo_terminal(tmp_path: Path) -> None:
    """Ink is the default renderer (KRAKEN_TUI_RENDERER unset): the client
    enters the alternate screen, paints its Ink tree, takes a pasted prompt
    and leaves cleanly on Ctrl+C."""
    home = config_home(tmp_path / "kh")
    master, slave = pty.openpty()
    fcntl.ioctl(slave, termios.TIOCSWINSZ, struct.pack("HHHH", ROWS, COLS, 0, 0))
    env = {
        **os.environ,
        "TERM": "xterm-256color",
        "LANG": "C.UTF-8",
        "LC_ALL": "C.UTF-8",
        "KRAKEN_HOME": str(home),
        "KRAKEN_PROVIDER": "echo",
        "KRAKEN_TEST_KEY": "test-key",
    }
    env.pop("KRAKEN_TUI_RENDERER", None)
    proc = subprocess.Popen(
        [
            "node",
            str(REPO / "tui" / "src" / "main.ts"),
            "--",
            sys.executable,
            "-m",
            "kraken.cli",
            "--stdio",
        ],
        stdin=slave,
        stdout=slave,
        stderr=slave,
        env=env,
        cwd=str(tmp_path),
        close_fds=True,
    )
    os.close(slave)
    try:
        opening = read_until(master, b"kraken", 15)
        assert b"kraken" in opening, opening[-2000:]
        assert b"\x1b[?1049h" in opening, "the frame runs on the alternate screen"
        os.write(master, b"hello from ink\r")
        answered = read_until(master, b"hello from ink", 15)
        assert b"hello from ink" in answered, answered[-2000:]
        zoned = answered + read_until(master, b"\x1b]133;A\x07", 10)
        assert b"\x1b]133;A\x07" in zoned, "the prompt opens an OSC 133 zone"
        os.write(master, b"\x03")
        code = proc.wait(timeout=10)
        assert code == 0
        tail = read_until(master, b"\x1b[?1049l", 3)
        assert b"\x1b[?1049l" in tail, tail[-400:]
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait(timeout=5)
        os.close(master)
