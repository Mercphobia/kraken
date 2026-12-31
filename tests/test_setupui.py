"""The setup screen: wizard state, rendering, and a real pseudo-terminal run.

`Wizard` is the whole model -- keys in, styled lines out -- so the flow is
tested without a terminal. The last test is the one that lets the screen
believe it is on a terminal: a pty, the real CLI, keystrokes typed as bytes,
and the config that lands on disk as proof.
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

import pytest

from kraken import setupui
from kraken.config import load_config
from kraken.setupui import STEP_APPROVAL, STEP_CONFIRM, STEP_KEY, STEP_MODEL, STEP_PROVIDER, STEP_URL, UNICODE, Wizard, provider_rows

REPO = Path(__file__).resolve().parent.parent


def make_wizard(tmp_path: Path, **kwargs) -> Wizard:
    rows = provider_rows(tmp_path / "kh", {"OPENROUTER_API_KEY": "sk-x"})
    return Wizard(rows, **kwargs)


def text_of(wizard: Wizard, width: int = 90, height: int = 30) -> str:
    return "\n".join(line for line, _style in wizard.render(width, height, UNICODE))


def test_default_cursor_sits_on_openai_and_opens_the_model_step(tmp_path: Path) -> None:
    wizard = make_wizard(tmp_path)
    assert wizard.current() is not None and wizard.current()["name"] == "openai"
    wizard.handle("enter")
    assert wizard.step == STEP_MODEL
    assert wizard.selected is not None and wizard.selected["name"] == "openai"


def test_typing_filters_the_roster_and_enter_picks(tmp_path: Path) -> None:
    wizard = make_wizard(tmp_path)
    for char in "anthro":
        wizard.handle(char)
    # minimax and tencent-tokenplan also match: their base_url says /anthropic
    names = [row["name"] for row in wizard.filtered()]
    assert names[0] == "anthropic" and len(names) >= 2
    assert wizard.handle("enter") == "redraw"
    assert wizard.selected is not None and wizard.selected["name"] == "anthropic"
    assert wizard.step == STEP_MODEL


def test_backspace_widens_the_filter_and_arrows_wrap(tmp_path: Path) -> None:
    wizard = make_wizard(tmp_path)
    for char in "zzz":
        wizard.handle(char)
    assert wizard.filtered() == []
    wizard.handle("enter")
    assert "no provider matches" in wizard.error
    for _ in range(3):
        wizard.handle("backspace")
    assert len(wizard.filtered()) == len(wizard.rows)
    wizard.handle("up")
    assert wizard.index == len(wizard.rows) - 1


def test_model_is_required_before_the_key_step(tmp_path: Path) -> None:
    wizard = make_wizard(tmp_path)
    wizard.handle("enter")  # openai
    assert wizard.step == STEP_MODEL
    wizard.handle("enter")  # empty model
    assert wizard.error == "model is required" and wizard.step == STEP_MODEL
    for char in "gpt-test":
        wizard.handle(char)
    wizard.handle("enter")
    assert wizard.step == STEP_KEY


def test_the_key_is_masked_and_skippable(tmp_path: Path) -> None:
    wizard = make_wizard(tmp_path)
    wizard.handle("enter")
    for char in "m1":
        wizard.handle(char)
    wizard.handle("enter")
    assert wizard.step == STEP_KEY
    for char in "sk-abc":
        wizard.handle(char)
    screen = text_of(wizard)
    assert "sk-abc" not in screen
    assert "******" in screen

    wizard.handle("backspace")
    wizard.handle("backspace")
    wizard.handle("backspace")
    wizard.handle("backspace")
    wizard.handle("backspace")
    wizard.handle("backspace")
    wizard.handle("enter")
    assert wizard.step == STEP_APPROVAL
    assert wizard.result()["api_key"] is None


def test_an_oauth_provider_skips_the_key_step_and_says_so(tmp_path: Path) -> None:
    wizard = make_wizard(tmp_path)
    for char in "nous":
        wizard.handle(char)
    wizard.handle("enter")
    assert wizard.selected is not None and wizard.selected["name"] == "nous"
    screen = text_of(wizard)
    assert "kraken auth login nous" in screen
    for char in "hermes-4":
        wizard.handle(char)
    wizard.handle("enter")
    assert wizard.step == STEP_APPROVAL
    result = wizard.result()
    assert result["preset"] == "nous" and result["api_key"] is None


def test_approval_toggles_and_esc_walks_back(tmp_path: Path) -> None:
    wizard = make_wizard(tmp_path)
    wizard.handle("enter")
    for char in "m":
        wizard.handle(char)
    wizard.handle("enter")
    wizard.handle("enter")  # skip key
    assert wizard.step == STEP_APPROVAL
    wizard.handle("right")
    assert wizard.approval == "auto"
    wizard.handle("space")
    assert wizard.approval == "wild"
    wizard.handle("space")
    assert wizard.approval == "plan"
    wizard.handle("space")
    assert wizard.approval == "ask"
    wizard.handle("esc")
    assert wizard.step == STEP_KEY
    wizard.handle("esc")
    assert wizard.step == STEP_MODEL
    wizard.handle("esc")
    assert wizard.step == STEP_PROVIDER


def test_confirm_writes_only_on_enter_and_backs_out_on_esc(tmp_path: Path) -> None:
    wizard = make_wizard(tmp_path)
    wizard.handle("enter")
    for char in "claude-x":
        wizard.handle(char)
    wizard.handle("enter")
    wizard.handle("enter")  # skip key
    wizard.handle("right")  # auto
    wizard.handle("enter")  # confirm
    assert wizard.step == STEP_CONFIRM
    screen = text_of(wizard)
    assert "summary" in screen and "claude-x" in screen and "openai" in screen
    wizard.handle("esc")
    assert wizard.step == STEP_APPROVAL and wizard.handle("enter") == "redraw"
    wizard.handle("enter")
    assert wizard.handle("enter") == "done"


def test_custom_endpoint_asks_for_the_url_first(tmp_path: Path) -> None:
    wizard = make_wizard(tmp_path)
    for char in "custom":
        wizard.handle(char)
    wizard.handle("enter")
    assert wizard.current() is not None and wizard.current()["name"] == "custom"
    wizard.handle("enter")
    assert wizard.step == STEP_URL
    for char in "ftp://nope":
        wizard.handle(char)
    wizard.handle("enter")
    assert "http://" in wizard.error and wizard.step == STEP_URL
    for _ in range(len("ftp://nope")):
        wizard.handle("backspace")
    for char in "http://127.0.0.1:9/v1":
        wizard.handle(char)
    wizard.handle("enter")
    assert wizard.step == STEP_MODEL
    for char in "local-model":
        wizard.handle(char)
    wizard.handle("enter")
    wizard.handle("enter")  # key
    wizard.handle("enter")  # approval
    wizard.handle("enter")  # confirm
    result = wizard.result()
    assert result["preset"] is None
    assert result["base_url"] == "http://127.0.0.1:9/v1"
    assert result["api_key_env"] is None or result["api_key_env"] == ""
    assert result["model"] == "local-model"


def test_escape_at_the_first_step_cancels(tmp_path: Path) -> None:
    wizard = make_wizard(tmp_path)
    assert wizard.handle("esc") == "cancel"
    assert wizard.handle("ctrl-c") == "cancel"


def test_the_screen_shows_steps_roster_state_and_marks(tmp_path: Path) -> None:
    wizard = make_wizard(tmp_path)
    for char in "openrouter":
        wizard.handle(char)
    lines = wizard.render(96, 30, UNICODE)
    screen = "\n".join(line for line, _style in lines)
    assert "KRAKEN SETUP" in screen
    assert "[1 provider]" in screen
    assert "filter: openrouter" in screen
    assert "key set" in screen  # OPENROUTER_API_KEY came from the fake env
    assert any(style == "sel" for _line, style in lines)
    widths = {len(line) for line, _style in lines}
    assert widths == {68}, "every line is framed to the same width"


def test_glyphs_fall_back_to_ascii_on_a_dumb_terminal(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("TERM", "dumb")
    assert setupui.glyphs() == setupui.ASCII


# ------------------------------------------------------------------ pty run

ROWS, COLS = 32, 100


def read_until(master: int, needle: bytes, timeout: float) -> bytes:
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


def spawn(tmp_path: Path, home: Path):
    master, slave = pty.openpty()
    fcntl.ioctl(slave, termios.TIOCSWINSZ, struct.pack("HHHH", ROWS, COLS, 0, 0))
    env = {
        **os.environ,
        "TERM": "xterm-256color",
        "LANG": "C.UTF-8",
        "LC_ALL": "C.UTF-8",
        "KRAKEN_HOME": str(home),
    }
    proc = subprocess.Popen(
        [sys.executable, "-m", "kraken.cli", "--home", str(home), "setup"],
        stdin=slave,
        stdout=slave,
        stderr=slave,
        env=env,
        cwd=REPO,
        close_fds=True,
    )
    os.close(slave)
    return proc, master


def test_the_setup_screen_runs_on_a_pseudo_terminal(tmp_path: Path) -> None:
    home = tmp_path / "kh"
    proc, master = spawn(tmp_path, home)
    try:
        first = read_until(master, b"KRAKEN SETUP", 10.0)
        assert b"KRAKEN SETUP" in first
        assert b"\x1b[?1049h" in first, "the wizard takes the alternate screen"

        os.write(master, b"openrouter")
        read_until(master, b"filter: openrouter", 10.0)
        os.write(master, b"\r")
        read_until(master, b"model", 10.0)
        os.write(master, b"deepseek/deepseek-chat\r")
        read_until(master, b"sk-", 2.0)
        os.write(master, b"sk-or-v1-typedkey\r")  # stored in secrets.env
        read_until(master, b"approval mode", 10.0)
        os.write(master, b"\r")
        read_until(master, b"summary", 10.0)
        os.write(master, b"\r")

        deadline = time.monotonic() + 20.0
        out = b""
        while time.monotonic() < deadline and proc.poll() is None:
            ready, _, _ = select.select([master], [], [], 0.1)
            if ready:
                try:
                    out += os.read(master, 65536)
                except OSError:
                    break
        proc.wait(timeout=10)
        assert proc.returncode == 0
    finally:
        if proc.poll() is None:
            proc.kill()
        os.close(master)

    assert b"\x1b[?1049l" in out, "the wizard leaves the alternate screen"
    assert b"setup cancelled" not in out
    config = load_config(home / "config.toml")
    assert config.get("provider.name") == "openrouter"
    assert config.get("providers.openrouter.model") == "deepseek/deepseek-chat"
    from kraken import secrets

    assert secrets.load(home).get("OPENROUTER_API_KEY") == "sk-or-v1-typedkey"


def test_the_screen_replaces_an_existing_config_and_keeps_a_backup(tmp_path: Path) -> None:
    home = tmp_path / "kh"
    home.mkdir()
    (home / "config.toml").write_text('[provider]\nname = "kiro"\n', encoding="utf-8")
    proc, master = spawn(tmp_path, home)
    try:
        read_until(master, b"KRAKEN SETUP", 10.0)

        os.write(master, b"openrouter")
        read_until(master, b"filter: openrouter", 10.0)
        os.write(master, b"\r")
        read_until(master, b"model", 10.0)
        os.write(master, b"deepseek/deepseek-chat\r")
        read_until(master, b"sk-", 2.0)
        os.write(master, b"sk-replacement\r")
        read_until(master, b"approval mode", 10.0)
        os.write(master, b"\r")
        read_until(master, b"summary", 10.0)
        os.write(master, b"\r")

        deadline = time.monotonic() + 20.0
        out = b""
        while time.monotonic() < deadline and proc.poll() is None:
            ready, _, _ = select.select([master], [], [], 0.1)
            if ready:
                try:
                    out += os.read(master, 65536)
                except OSError:
                    break
        proc.wait(timeout=10)
        assert proc.returncode == 0
    finally:
        if proc.poll() is None:
            proc.kill()
        os.close(master)

    config = load_config(home / "config.toml")
    assert config.get("provider.name") == "openrouter"
    assert config.get("providers.openrouter.model") == "deepseek/deepseek-chat"
    backup = home / "config.toml.bak"
    assert backup.read_text(encoding="utf-8") == '[provider]\nname = "kiro"\n'
    assert b"config.toml.bak" in out, "the report names the backup"


def test_escape_on_the_first_step_cancels_without_writing(tmp_path: Path) -> None:
    home = tmp_path / "kh"
    proc, master = spawn(tmp_path, home)
    try:
        read_until(master, b"KRAKEN SETUP", 10.0)
        os.write(master, b"\x1b")
        out = b""
        deadline = time.monotonic() + 10.0
        while time.monotonic() < deadline and proc.poll() is None:
            ready, _, _ = select.select([master], [], [], 0.1)
            if ready:
                try:
                    out += os.read(master, 65536)
                except OSError:
                    break
        proc.wait(timeout=10)
        assert proc.returncode == 1
    finally:
        if proc.poll() is None:
            proc.kill()
        os.close(master)
    assert b"setup cancelled" in out
    assert not (home / "config.toml").exists()


def test_after_an_oauth_preset_the_screen_offers_the_login(tmp_path: Path) -> None:
    import io

    from kraken import oauth, setupui as ui

    calls: list[str] = []
    original = oauth.login
    oauth.login = lambda home, name, **kwargs: calls.append(name) or {"access_token": "t"}  # type: ignore[assignment]
    try:
        declined = io.StringIO("n\n")
        out = io.StringIO()
        assert ui.offer_login(tmp_path, "nous", declined, out) is False
        assert calls == []
        assert "sign in to nous now" in out.getvalue()

        accepted = io.StringIO("y\n")
        out = io.StringIO()
        assert ui.offer_login(tmp_path, "nous", accepted, out) is True
        assert calls == ["nous"]
        assert out.getvalue().count("sign in to nous now") == 1
    finally:
        oauth.login = original


def test_a_narrow_window_gets_a_compact_wizard_that_fits(tmp_path: Path) -> None:
    from kraken.setupui import Wizard, provider_rows

    wizard = Wizard(provider_rows(tmp_path / "kh", {}), preset="openai")
    lines = wizard.render(46, 22)
    texts = [text for text, _style in lines]
    assert len(lines) <= 22, "a frame taller than the window clips its bottom"
    assert any("step 1/6 provider" in text for text in texts), texts[:5]
    assert any("filter" in text and "esc quit" in text for text in texts), texts[-3:]
    assert all(len(text) <= 46 for text in texts), [text for text in texts if len(text) > 46]


def test_the_filtered_list_keeps_the_cursor_row_visible(tmp_path: Path) -> None:
    from kraken.setupui import Wizard, provider_rows

    rows = provider_rows(tmp_path / "kh", {})
    wizard = Wizard(rows, preset="openai")  # cursor near the end of 45 rows
    assert wizard.index > 10
    wizard.query = "openai"
    lines = wizard.render(46, 22)
    texts = [text for text, _style in lines]
    assert any("openai" in text and "key missing" in text for text in texts), texts


def test_the_setup_screen_repaints_after_a_resize(tmp_path: Path) -> None:
    home = tmp_path / "kh"
    proc, master = spawn(tmp_path, home)
    try:
        opening = read_until(master, b"KRAKEN SETUP", 10.0)
        assert b"KRAKEN SETUP" in opening
        # A phone-shaped window: the wizard must notice the new size while it
        # waits for a key (the soft keyboard does this at any moment) and draw
        # the compact frame instead of the clipped wide one.
        fcntl.ioctl(master, termios.TIOCSWINSZ, struct.pack("HHHH", 22, 46, 0, 0))
        repaint = read_until(master, b"step 1/6 provider", 5.0)
        assert b"step 1/6 provider" in repaint, repaint[-600:]
        os.write(master, b"\x1b")
        assert proc.wait(timeout=10) == 1
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait(timeout=5)
        os.close(master)


def test_kiro_and_muse_prefill_the_model_step_with_their_default(tmp_path: Path) -> None:
    rows = provider_rows(tmp_path / "kh", {})
    kiro = Wizard(rows, preset="kiro")
    kiro.handle("enter")
    assert kiro.step == STEP_MODEL
    assert kiro.model == "claude-sonnet-4.5"
    screen = text_of(kiro)
    assert "default claude-sonnet-4.5" in screen
    kiro.handle("enter")  # the default is kept without typing
    assert kiro.step == STEP_APPROVAL  # oauth skips the key step

    muse = Wizard(rows, preset="muse")
    muse.handle("enter")
    assert muse.model == "muse-spark-1.3"


class _Sink:
    def __init__(self) -> None:
        self.text = ""

    def write(self, chunk: str) -> int:
        self.text += chunk
        return len(chunk)

    def flush(self) -> None:
        return None


def test_ctrl_c_during_the_sign_in_offer_is_not_a_traceback(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import io

    from kraken import oauth

    def interrupted(home, name, *, output=None, options=None):
        raise KeyboardInterrupt

    monkeypatch.setattr(oauth, "login", interrupted)
    sink = _Sink()
    source = io.StringIO("y\nBuilderId\n")
    result = setupui.offer_login(tmp_path / "kh", "kiro", source, sink)
    assert result is False
    assert "sign-in cancelled" in sink.text
    assert "kraken auth login kiro --login-provider BuilderId" in sink.text


def test_the_model_step_lists_known_models_and_arrows_pick_one(tmp_path: Path) -> None:
    rows = provider_rows(tmp_path / "kh", {})
    wizard = Wizard(rows, preset="kiro")
    wizard.handle("enter")
    screen = text_of(wizard)
    assert "claude-sonnet-4.6" in screen and "claude-opus-4.5" in screen and "auto" in screen
    wizard.handle("down")
    assert wizard.model == "claude-sonnet-4.6"
    wizard.handle("up")
    assert wizard.model == "claude-sonnet-4.5"
    wizard.handle("enter")
    assert wizard.step == STEP_APPROVAL

    muse = Wizard(rows, preset="muse")
    muse.handle("enter")
    assert "muse-wonder-1.0" in text_of(muse)
    muse.handle("down")
    assert muse.model == "muse-spark-1.1"
    # the 46-column phone screen still fits every row
    assert len(muse.render(46, 22)) <= 22
