# allow-non-ascii: box drawing and marks for the setup wizard screen, with an
# ASCII fallback when the terminal or locale cannot show them (same rule as
# tui/src/glyphs.ts).
"""The interactive `kraken setup` screen: a five-step wizard over the roster.

Pure parts (state, key handling, rendering to styled lines) live on `Wizard`
so they are tested without a terminal; the thin `run()` at the bottom is the
only code that touches raw mode, the alternate screen and stdout. The plain
line-prompt flow stays available with `kraken setup --plain` and for piped
output, where a screen would be noise.

Steps: 1 provider (filterable roster with key state) -> 2 model -> 3 api key
(masked, skipped for oauth providers) -> 4 approval -> 5 confirm.
"""

from __future__ import annotations

import os
import select
import sys
import termios
import tty
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Protocol, TypedDict

from kraken import oauth, secrets
from kraken.provider_presets import PRESETS, preset_rows


class RowData(TypedDict, total=False):
    name: str
    kind: str
    base_url: str
    api_key_env: str
    auth: str
    state: str
    model: str
    models: list[str]


class RowCall(Protocol):
    def __call__(self, text: str, kind: str = "") -> None: ...

STEPS = ("provider", "endpoint", "model", "api key", "approval", "confirm")
STEP_PROVIDER, STEP_URL, STEP_MODEL, STEP_KEY, STEP_APPROVAL, STEP_CONFIRM = range(6)

UNICODE = {
    "tl": "╭", "tr": "╮", "bl": "╰", "br": "╯", "h": "─", "v": "│",
    "mark": "▸", "check": "✓", "dot": "·", "arrow": "→", "key_off": "○",
    "key_on": "●",
    "mascot1": "    ▄██████▄",
    "mascot2": "  ▄██████████▄",
    "mascot3": "  ███  ██  ███",
    "mascot4": "  ▀██████████▀",
    "mascot5": " ▄█▀██▀██▀██▀█▄",
    "mascot6": " ▀ ▄█ █▀▀█ █▄ ▀",
}
ASCII = {
    "tl": "+", "tr": "+", "bl": "+", "br": "+", "h": "-", "v": "|",
    "mark": ">", "check": "*", "dot": ".", "arrow": "->", "key_off": "o",
    "key_on": "@",
    "mascot1": "  [####]  ",
    "mascot2": "##########",
    "mascot3": "## ##  ##",
    "mascot4": "##########",
    "mascot5": "# # ## # #",
    "mascot6": " #  # ## #",
}


def glyphs() -> dict[str, str]:
    """Unicode when the locale can carry it, ASCII for TERM=dumb or C locale."""
    encoding = (sys.stdout.encoding or "").lower()
    term = os.environ.get("TERM", "")
    if term == "dumb" or "utf" not in encoding:
        return ASCII
    return UNICODE


def provider_rows(home: Path, env: dict[str, str]) -> list[RowData]:
    """The roster with each entry's credential state, trailing custom row."""
    stored = secrets.load(home)
    rows: list[RowData] = []
    for row in preset_rows():
        preset_entry = PRESETS[row["name"]]
        auth = str(preset_entry.get("auth", "api_key"))
        if auth == "oauth":
            state = "oauth ok" if oauth.read_tokens(home, row["name"]) else "oauth login"
        elif env.get(row["api_key_env"]) or stored.get(row["api_key_env"]):
            state = "key set"
        else:
            state = "key missing"
        raw_models = preset_entry.get("models")
        models = [str(item) for item in raw_models] if isinstance(raw_models, list) else []
        rows.append(
            {
                "name": row["name"],
                "kind": row["kind"],
                "base_url": row["base_url"],
                "api_key_env": row["api_key_env"],
                "auth": auth,
                "state": state,
                "model": str(preset_entry.get("model", "")),
                "models": models,
            }
        )
    rows.append(
        {
            "name": "custom",
            "kind": "openai",
            "base_url": "(your own endpoint)",
            "api_key_env": "KRAKEN_API_KEY",
            "auth": "api_key",
            "state": "manual",
            "model": "",
            "models": [],
        }
    )
    return rows


class Wizard:
    """State machine for the setup screen; no I/O in here."""

    def __init__(
        self,
        rows: list[RowData],
        *,
        preset: str | None = None,
        model: str | None = None,
        api_key_env: str | None = None,
        approval: str | None = None,
        api_key: str | None = None,
    ) -> None:
        self.rows = rows
        self.step = STEP_PROVIDER
        self.query = ""
        self.index = 0
        self.model = (model or "").strip()
        # The model a preset brought with it: picking a provider prefills the
        # model step with this default (kiro, muse), and switching providers
        # replaces only a model that is still that default.
        self.default_model = ""
        self.models: list[str] = []
        self.api_key = (api_key or "").strip()
        self.api_key_env_flag = (api_key_env or "").strip()
        self.base_url = ""
        self.approval = approval if approval in ("ask", "auto", "wild", "plan") else "ask"
        self.error = ""
        self.selected: RowData | None = None
        # Default cursor: the named preset, else the familiar `openai` row.
        wanted = preset or "openai"
        for position, row in enumerate(rows):
            if row["name"] == wanted:
                self.index = position
                break

    # -- navigation -----------------------------------------------------

    def filtered(self) -> list[RowData]:
        query = self.query.strip().lower()
        if not query:
            return self.rows
        return [
            row
            for row in self.rows
            if query in row["name"].lower()
            or query in row["base_url"].lower()
            or query in row["kind"].lower()
        ]

    def current(self) -> RowData | None:
        visible = self.filtered()
        if not visible:
            return None
        return visible[self.index % len(visible)]

    def uses_oauth(self) -> bool:
        return bool(self.selected and self.selected.get("auth") == "oauth")

    def is_custom(self) -> bool:
        return bool(self.selected and self.selected.get("name") == "custom")

    def result(self) -> dict[str, str | None]:
        """What run_setup needs; preset is None for the custom endpoint."""
        row = self.selected or {}
        name = row.get("name", "custom")
        return {
            "preset": None if name == "custom" else name,
            "base_url": self.base_url if name == "custom" else None,
            "model": self.model,
            "api_key_env": self.api_key_env_flag or None,
            "api_key": None if self.uses_oauth() or not self.api_key else self.api_key,
            "approval": self.approval,
        }

    # -- keys -----------------------------------------------------------

    def handle(self, key: str) -> str:
        """Apply one key token; returns 'redraw', 'done' or 'cancel'."""
        self.error = ""
        if key == "ctrl-c":
            return "cancel"
        if self.step == STEP_PROVIDER:
            return self._key_provider(key)
        if self.step == STEP_URL:
            return self._key_url(key)
        if self.step == STEP_MODEL:
            return self._key_text(key, "model", next_step=STEP_KEY if not self.uses_oauth() else STEP_APPROVAL)
        if self.step == STEP_KEY:
            return self._key_text(key, "api_key", next_step=STEP_APPROVAL)
        if self.step == STEP_APPROVAL:
            return self._key_approval(key)
        return self._key_confirm(key)

    def _key_provider(self, key: str) -> str:
        visible = self.filtered()
        if key == "esc":
            return "cancel"
        if key == "up" and visible:
            self.index = (self.index - 1) % len(visible)
        elif key == "down" and visible:
            self.index = (self.index + 1) % len(visible)
        elif key == "backspace":
            if self.query:
                self.query = self.query[:-1]
                self.index = 0
        elif key == "enter":
            row = self.current()
            if row is None:
                self.error = "no provider matches that filter"
            else:
                self.selected = row
                self.models = [str(item) for item in (row.get("models") or [])]
                preset_model = str(row.get("model") or "")
                if preset_model and (not self.model.strip() or self.model == self.default_model):
                    self.model = preset_model
                self.default_model = preset_model
                self.step = STEP_URL if row.get("name") == "custom" else STEP_MODEL
                self.index = 0
        elif len(key) == 1 and key.isprintable():
            self.query += key
            self.index = 0
        return "redraw"

    def _key_url(self, key: str) -> str:
        if key == "esc":
            self.step = STEP_PROVIDER
            self.error = ""
            return "redraw"
        if key == "enter":
            text = self.base_url.strip()
            if not text.startswith(("http://", "https://")):
                self.error = "base_url must start with http:// or https://"
                return "redraw"
            self.base_url = text
            self.step = STEP_MODEL
            return "redraw"
        if key == "backspace":
            self.base_url = self.base_url[:-1]
            return "redraw"
        if key == "space":
            self.base_url += " "
            return "redraw"
        if len(key) == 1 and key.isprintable():
            self.base_url += key
        return "redraw"

    def _cycle_model(self, step: int) -> None:
        if not self.models:
            return
        if self.model in self.models:
            index = (self.models.index(self.model) + step) % len(self.models)
            self.model = self.models[index]
        else:
            self.model = self.models[0] if step > 0 else self.models[-1]

    def _key_text(self, key: str, field: str, *, next_step: int) -> str:
        if field == "model" and self.models and key in ("up", "down"):
            self._cycle_model(-1 if key == "up" else 1)
            return "redraw"
        if key == "esc":
            if self.step == STEP_KEY:
                self.step = STEP_MODEL
            elif self.is_custom() and self.step == STEP_MODEL:
                self.step = STEP_URL
            else:
                self.step = STEP_PROVIDER
            self.error = ""
            return "redraw"
        if key == "enter":
            if field == "model" and not self.model.strip() and getattr(self, "models", None):
                self.model = self.models[0]
            if field == "model" and not self.model.strip():
                self.error = "model is required"
                return "redraw"
            self.step = next_step
            return "redraw"
        if key == "backspace":
            setattr(self, field, getattr(self, field)[:-1])
            return "redraw"
        if key == "space":
            setattr(self, field, getattr(self, field) + " ")
            return "redraw"
        if len(key) == 1 and key.isprintable():
            setattr(self, field, getattr(self, field) + key)
        return "redraw"

    def _key_approval(self, key: str) -> str:
        if key == "esc":
            self.step = STEP_KEY if not self.uses_oauth() else STEP_MODEL
            return "redraw"
        if key in ("left", "right", "space", "tab"):
            cycle = ("ask", "auto", "wild", "plan")
            self.approval = cycle[(cycle.index(self.approval) + 1) % len(cycle)]
        elif key == "enter":
            self.step = STEP_CONFIRM
        return "redraw"

    def _key_confirm(self, key: str) -> str:
        if key == "esc":
            self.step = STEP_APPROVAL
            return "redraw"
        if key == "enter":
            return "done"
        return "redraw"

    # -- rendering ------------------------------------------------------

    def render(self, width: int, height: int, style: dict[str, str] | None = None) -> list[tuple[str, str]]:
        """Styled text lines: (text, style) where style is '', dim, title, sel, ok, err."""
        g = dict(UNICODE)
        for name, value in (style or {}).items():
            if name in g:
                g[name] = value
        frame_w = max(44, min(width, 68))
        inner = frame_w - 4
        out: list[tuple[str, str]] = []

        def raw_line(text: str, kind: str = "") -> None:
            out.append((text, kind))

        def bar(left: str, right: str) -> None:
            raw_line(left + g["h"] * (frame_w - 2) + right, "dim")

        def row(text: str, kind: str = "") -> None:
            body = text[:inner].ljust(inner)
            out.append((f"{g['v']} {body} {g['v']}", kind))

        def centered(text: str, kind: str = "") -> None:
            pad = max(0, (inner - len(text)) // 2)
            row(" " * pad + text, kind)

        bar(g["tl"], g["tr"])
        show_mascot = inner >= 56 and height >= 24
        if show_mascot:
            for index in range(1, 7):
                centered(g[f"mascot{index}"], f"mascot{index}")
            row("")
        centered("KRAKEN SETUP", "title")
        bar("├", "┤")

        if inner < 56:
            # A phone column cannot hold the six-step strip; name the step.
            step_line = f"step {self.step + 1}/{len(STEPS)} {STEPS[self.step]}"
        else:
            names = STEPS if inner >= 68 else ("provider", "url", "model", "key", "approval", "confirm")
            step_line = " ".join(
                f"[{index + 1} {name}]" if index == self.step else f" {index + 1} {name} "
                for index, name in enumerate(names)
            )
        centered(step_line, "dim")
        row("", "")

        if self.step == STEP_PROVIDER:
            self._render_provider(row, inner, height - (7 if show_mascot else 0), g)
        elif self.step == STEP_URL:
            self._render_url(row)
        elif self.step == STEP_MODEL:
            self._render_model(row, g)
        elif self.step == STEP_KEY:
            self._render_key(row, g)
        elif self.step == STEP_APPROVAL:
            self._render_approval(row, g)
        else:
            self._render_confirm(row, g)

        if self.error:
            row("")
            row(f"! {self.error}", "err")
        row("")
        hint = self._hint(g, inner)
        row(hint, "dim")
        bar(g["bl"], g["br"])
        return out

    def _hint(self, g: dict[str, str], inner: int = 80) -> str:
        short = inner < 50
        if self.step == STEP_PROVIDER:
            if short:
                return f"filter {g['dot']} move {g['dot']} enter pick {g['dot']} esc quit"
            return f"type to filter {g['dot']} up/down move {g['dot']} {g['arrow']} enter: pick {g['dot']} esc: quit"
        if self.step == STEP_MODEL and self.models:
            if short:
                return f"up/down pick {g['dot']} enter next {g['dot']} esc back"
            return f"up/down pick {g['dot']} enter accepts {g['dot']} type to edit {g['dot']} esc: back"
        if self.step in (STEP_URL, STEP_MODEL, STEP_KEY):
            if short:
                return f"edit {g['dot']} enter next {g['dot']} esc back"
            return f"type to edit {g['dot']} {g['arrow']} enter: next {g['dot']} esc: back"
        if self.step == STEP_APPROVAL:
            if short:
                return f"space toggle {g['dot']} enter next {g['dot']} esc back"
            return f"left/right or space: toggle {g['dot']} {g['arrow']} enter: next {g['dot']} esc: back"
        if short:
            return f"enter write config {g['dot']} esc back"
        return f"{g['arrow']} enter: write config {g['dot']} esc: back"

    def _render_provider(self, row: RowCall, inner: int, height: int, g: dict[str, str]) -> None:
        visible = self.filtered()
        # The cursor is modulo the filtered list: index 43 with one match is
        # row 0, not row 43. The viewport follows that cursor, never past the
        # end (a filtered list used to render blank rows this way).
        cursor = self.index % len(visible) if visible else 0
        # header/footer use ~13 rows; an error line takes two more
        window = max(3, height - 13 - (2 if self.error else 0))
        start = 0 if cursor < window else cursor - window + 1
        shown = visible[start : start + window]
        row(f"filter: {self.query or '(all)'}")
        row("")
        if not visible:
            row("  (nothing matches)", "dim")
        wide = inner >= 72
        base_w = max(12, inner - 20 - 9 - 13 - 8) if wide else 0
        for offset, entry in enumerate(shown):
            position = start + offset
            selected = position == cursor if visible else False
            marker = g["mark"] if selected else " "
            if wide:
                cols = (
                    f"{entry['name']:<20} {entry['kind']:<9} "
                    f"{entry['base_url'][:base_w]:<{base_w}} {entry['state']:<13}"
                )
            elif inner >= 56:
                cols = f"{entry['name']:<20} {entry['kind']:<9} {entry['state']}"
            else:
                cols = f"{entry['name']:<20} {entry['state']}"
            style = "sel" if selected else ("dim" if entry["name"] == "custom" else "")
            row(f"{marker} {cols}", style)
        row("")
        if self.query.strip():
            count_line = f"{len(visible)} of {len(self.rows)} providers {g['dot']} {cursor + 1}/{len(visible) or 1}"
        else:
            count_line = f"{len(visible)} providers {g['dot']} {cursor + 1}/{len(visible) or 1}"
        row(count_line, "dim")

    def _render_url(self, row: RowCall) -> None:
        row("endpoint")
        row("")
        row("base_url of your OpenAI-compatible or Anthropic server")
        row(f"> {self.base_url}_", "accent")
        row("")
        row("e.g. http://127.0.0.1:11434/v1 or https://api.example.com/v1", "dim")

    def _render_model(self, row: RowCall, g: dict[str, str]) -> None:
        entry = self.selected or {}
        row(f"provider  {entry.get('name', 'custom')}", "dim")
        row(f"base_url  {entry.get('base_url', '')}", "dim")
        if self.uses_oauth():
            row(f"auth      oauth {g['dot']} sign in after setup: kraken auth login {entry.get('name', '')}", "dim")
        row("")
        row("model")
        row(f"> {self.model}_", "accent")
        row("")
        models = [str(item) for item in (entry.get("models") or [])]
        default = str(entry.get("model") or "")
        if models:
            for option in models:
                chosen = option == self.model
                mark = g["key_on"] if chosen else g["key_off"]
                row(f"{mark} {option}", "sel" if chosen else "dim")
            row("")
            if default:
                row(f"default {default} {g['arrow']} enter keeps it, up/down picks another", "dim")
        elif default:
            row(f"default {default} {g['arrow']} enter keeps it, or type another model id", "dim")
        else:
            row("the catalog carries no default model: type the model id", "dim")

    def _render_key(self, row: RowCall, g: dict[str, str]) -> None:
        entry = self.selected or {}
        row(f"env var   {self.api_key_env_flag or entry.get('api_key_env', '')}", "dim")
        row("")
        row("api key (stored in <home>/secrets.env, never in config.toml)")
        masked = "*" * len(self.api_key)
        row(f"> {masked}_", "accent")
        row("")
        row("blank = skip (then `export <name>=...` yourself) " + g["dot"] + " paste with right click", "dim")

    def _render_approval(self, row: RowCall, g: dict[str, str]) -> None:
        row("approval mode")
        row("")
        for option in ("ask", "auto", "wild", "plan"):
            chosen = option == self.approval
            mark = g["key_on"] if chosen else g["key_off"]
            label = {
                "ask": "confirm what cannot be undone",
                "auto": "run it, still journaled",
                "wild": "never ask (the yolo switch)",
                "plan": "read-only: plan first, act later",
            }[option]
            row(f"{mark} {option:<5} {label}", "sel" if chosen else "dim")

    def _render_confirm(self, row: RowCall, g: dict[str, str]) -> None:
        entry = self.selected or {}
        name = entry.get("name", "custom")
        row("summary")
        row("")
        row(f"provider  {name} ({entry.get('kind', 'openai')})")
        if name != "custom":
            row(f"preset    {name}")
        base_url = self.base_url if name == "custom" else entry.get("base_url", "")
        row(f"base_url  {base_url}")
        row(f"model     {self.model}")
        if self.uses_oauth():
            row(f"auth      oauth ({g['arrow']} kraken auth login {name})")
        else:
            env_name = self.api_key_env_flag or entry.get("api_key_env", "")
            stored = "will be stored in secrets.env" if self.api_key else "not stored (export it yourself)"
            row(f"api key   {env_name} {g['dot']} {stored}")
        row(f"approval  {self.approval}")
        row("")
        row("enter writes config.toml, IDENTITY.md and the skill pack", "dim")


# ------------------------------------------------------------------ terminal


@contextmanager
def _raw(stream) -> Iterator[None]:
    fd = stream.fileno()
    saved = termios.tcgetattr(fd)
    tty.setraw(fd)
    try:
        yield
    finally:
        termios.tcsetattr(fd, termios.TCSADRAIN, saved)


def read_key(stream, timeout: float | None = None) -> str:
    """One key token: multi-byte escapes collapse to names like 'up'.

    With `timeout` seconds set, an idle stream returns "" instead of blocking:
    the wizard uses that to notice a window resize (the phone's soft keyboard
    changes the pty size at any moment) and repaint before reading more keys.
    """
    fd = stream.fileno()
    if timeout is not None:
        ready, _, _ = select.select([fd], [], [], timeout)
        if not ready:
            return ""
    first = os.read(fd, 1)
    if not first:
        return "ctrl-c"
    if first in (b"\r", b"\n"):
        return "enter"
    if first in (b"\x7f", b"\x08"):
        return "backspace"
    if first == b"\x03":
        return "ctrl-c"
    if first == b"\x04":
        return "ctrl-c"
    if first == b" ":
        return "space"
    if first == b"\t":
        return "tab"
    if first == b"\x1b":
        ready, _, _ = select.select([fd], [], [], 0.05)
        if not ready:
            return "esc"
        tail = os.read(fd, 1)
        if tail in (b"[", b"O"):
            ready, _, _ = select.select([fd], [], [], 0.05)
            if not ready:
                return "esc"
            code = os.read(fd, 1)
            return {
                b"A": "up",
                b"B": "down",
                b"C": "right",
                b"D": "left",
                b"H": "home",
                b"F": "end",
            }.get(code, "")
        return "esc"
    # a pasted multi-byte character can arrive in pieces; decode a whole one
    buffer = first
    while True:
        try:
            return buffer.decode("utf-8")
        except UnicodeDecodeError:
            ready, _, _ = select.select([fd], [], [], 0.05)
            if not ready:
                return ""
            buffer += os.read(fd, 1)


_SETUP_THEMES: dict[str, tuple[int, list[int]]] = {
    "ungu": (114, [129, 135, 141, 147, 141, 135]),
    "laut": (114, [21, 27, 33, 39, 45, 51]),
    "api": (114, [196, 202, 208, 214, 220, 226]),
    "toxic": (114, [22, 28, 34, 40, 46, 82]),
    "pink": (114, [161, 162, 198, 205, 212, 219]),
}
_SETUP_ALIASES = {"purple": "ungu", "ocean": "laut", "ember": "api", "forest": "toxic"}


def _style(text: str, style: str) -> str:
    name = os.environ.get("KRAKEN_THEME", "toxic").strip().lower()
    name = _SETUP_ALIASES.get(name, name)
    accent, mascot_colors = _SETUP_THEMES.get(name, _SETUP_THEMES["toxic"])
    codes = {
        "dim": "\x1b[2;38;5;245m",
        "title": f"\x1b[1;38;5;{accent}m",
        "sel": "\x1b[1;38;5;255;48;5;239m",
        "accent": f"\x1b[38;5;{accent}m",
        "ok": "\x1b[38;5;114m",
        "err": "\x1b[38;5;203m",
    }
    for index in range(1, 7):
        codes[f"mascot{index}"] = f"\x1b[1;38;5;{mascot_colors[index - 1]}m"
    code = codes.get(style, "")
    return f"{code}{text}\x1b[0m" if code else text


def draw(lines: list[tuple[str, str]], out, width: int | None = None) -> None:
    out.write("\x1b[H")
    # Keep the narrow wizard centered on a wide terminal instead of pinned to
    # the left edge; `width` is the terminal width when the caller knows it.
    frame_w = max((len(line) for line, _style in lines), default=0)
    pad = max(0, (width - frame_w) // 2) if width is not None else 0
    # No newline after the last line: on a frame as tall as the window that
    # newline scrolls the screen by one row and pushes the header off the top.
    last = len(lines) - 1
    for index, (text, style) in enumerate(lines):
        out.write(" " * pad + _style(text, style) + "\x1b[K")
        if index < last:
            # CR LF: a row exactly as wide as the terminal sets the pending
            # wrap flag, and a bare LF would then cost an extra blank row.
            out.write("\r\n")
    out.write("\x1b[J")
    out.flush()


def run(
    home: Path,
    *,
    preset: str | None = None,
    model: str | None = None,
    api_key_env: str | None = None,
    approval: str | None = None,
    api_key: str | None = None,
    stdin=None,
    stdout=None,
) -> int:
    """Drive the wizard on a real terminal; returns the CLI exit code."""
    from kraken.setup import run_setup

    source = stdin if stdin is not None else sys.stdin
    sink = stdout if stdout is not None else sys.stdout
    rows = provider_rows(home, dict(os.environ))
    wizard = Wizard(
        rows,
        preset=preset,
        model=model,
        api_key_env=api_key_env,
        approval=approval,
        api_key=api_key,
    )
    palette = {key: value for key, value in glyphs().items()}
    sink.write("\x1b[?1049h\x1b[?25l")
    sink.flush()
    verdict = "redraw"

    def size_now() -> tuple[int, int]:
        try:
            size = os.get_terminal_size(sink.fileno() if hasattr(sink, "fileno") else 1)
            return (size.columns, size.lines)
        except OSError:
            return (80, 24)

    try:
        with _raw(source):
            finished = False
            while not finished:
                width, height = size_now()
                draw(wizard.render(width, height, palette), sink, width)
                # Wait for a key while watching the window size: on a phone the
                # soft keyboard resizes the pty at any moment, and a frame
                # drawn for the old height would leave its bottom cut off.
                while not finished:
                    key = read_key(source, timeout=0.2)
                    if size_now() != (width, height):
                        break  # repaint for the new size before reading more
                    if key == "":
                        continue
                    verdict = wizard.handle(key)
                    if verdict in ("done", "cancel"):
                        finished = True
                        break
                    break  # redraw for the new state
    finally:
        sink.write("\x1b[0m\x1b[?25h\x1b[?1049l")
        sink.flush()

    if verdict == "cancel":
        sink.write("setup cancelled; nothing was written\n")
        sink.flush()
        return 1

    answer = wizard.result()
    try:
        report = run_setup(
            home,
            base_url=answer["base_url"],
            model=answer["model"],
            api_key_env=answer["api_key_env"],
            approval=answer["approval"],
            preset=answer["preset"],
            api_key=answer["api_key"],
            overwrite_config=True,
        )
    except (ValueError, OSError) as error:
        sink.write(f"{error}\n")
        sink.flush()
        return 2
    _print_report(report, sink)
    preset_name = report.get("preset")
    raw_api = report.get("api_key")
    api: dict[str, object] = raw_api if isinstance(raw_api, dict) else {}
    if api.get("status") == "oauth" and isinstance(preset_name, str) and preset_name:
        offer_login(home, preset_name, source, sink)
    return 0


def offer_login(home: Path, name: str, source, sink) -> bool:
    """After an oauth preset is written, offer the device-code sign-in.

    Answers n (or anything but y/yes) and returns False; a login that fails
    prints the OAuthError and returns False -- setup already succeeded, so
    this is a follow-up, not a failure the exit code should carry.
    """
    from kraken import oauth

    sink.write(f"sign in to {name} now with a device code? [y/N]: ")
    sink.flush()
    try:
        answer = source.readline()
    except OSError:
        answer = ""
    if answer.strip().lower() not in ("y", "yes"):
        return False
    options: dict[str, str] | None = None
    try:
        if name == "kiro":
            # Kiro signs in with Google, Github or AWS Builder ID (the last one
            # through AWS SSO-OIDC rather than Kiro's own device endpoint).
            sink.write("sign in with which provider (Google/Github/BuilderId) [Google]: ")
            sink.flush()
            try:
                choice = source.readline().strip()
            except OSError:
                choice = ""
            if choice:
                options = {"login_provider": choice}
        oauth.login(
            home,
            name,
            output=lambda line: (sink.write(line + "\n"), sink.flush()),
            options=options,
        )
    except KeyboardInterrupt:
        # Ctrl+C while waiting for the browser is not an error: setup already
        # wrote the config, so say the one command that finishes the sign-in
        # later instead of a traceback.
        hint = f"kraken auth login {name}"
        if options and options.get("login_provider"):
            hint += f" --login-provider {options['login_provider']}"
        sink.write(f"\nsign-in cancelled; run it later: {hint}\n")
        sink.flush()
        return False
    except oauth.OAuthError as error:
        sink.write(f"{error}\n")
        sink.flush()
        return False
    return True


def _print_report(report: dict[str, object], sink) -> None:
    """The closing card: a rule, the title with a check, then one dim line per fact.

    Shared by the wizard screen and the flag-driven `kraken setup`, so both
    end the same way the installer ends (rule, mark, lines, rule).
    """
    raw_values = report.get("values")
    values: dict[str, object] = raw_values if isinstance(raw_values, dict) else {}
    lines: list[str] = [f"config:   {report['config']} {report['config_path']}"]
    backup = str(report.get("backup") or "")
    if backup:
        lines.append(f"backup:   {backup}")
        lines.append(f"          restore with: cp {backup} {report['config_path']}")
    raw_api = report.get("api_key")
    api: dict[str, object] = raw_api if isinstance(raw_api, dict) else {}
    if api.get("status") == "stored":
        lines.append(f"api key:  stored in {api['file']} ({api['env']}, {api['masked']})")
    elif api.get("status") == "oauth":
        lines.append(f"auth:     oauth (run: {api.get('hint')})")
    elif api.get("status") == "skipped":
        lines.append(f"api key:  not stored (export {api.get('env')}=... or pass --api-key)")
    if report.get("preset"):
        lines.append(
            f"provider: {report['preset']} (preset; model {values.get('model', '')}, "
            f"key {values.get('api_key_env', '')})"
        )
    lines.append(f"identity: {report['identity']} {report['identity_path']}")
    raw_skills = report.get("skills")
    skills_report: dict[str, object] = raw_skills if isinstance(raw_skills, dict) else {}
    if skills_report:
        lines.append(
            f"skills:   {skills_report['written']} written, {skills_report['kept']} kept"
        )
    if report["config"] == "written":
        lines.append("")
        lines.append("next:")
        if api.get("status") == "oauth":
            lines.append(f"  {api.get('hint')}")
        elif api.get("status") != "stored":
            lines.append(f"  export {values.get('api_key_env', 'KRAKEN_API_KEY')}=...")
        lines.append("  kraken doctor")
        lines.append('  kraken run "hello"')
        lines.append("  kraken-tui")
    encoding = (getattr(sink, "encoding", "") or "").lower()
    mark = "\u2713" if "utf" in encoding and os.environ.get("TERM", "") != "dumb" else "ok"
    width = 66
    rule = "-" * width
    sink.write(f"\n{rule}\n  {mark} kraken setup: {report['config']}\n")
    for line in lines:
        sink.write(f"    {line}\n" if line else "\n")
    sink.write(f"{rule}\n")
    sink.flush()


__all__ = [
    "ASCII",
    "STEPS",
    "UNICODE",
    "Wizard",
    "draw",
    "glyphs",
    "offer_login",
    "provider_rows",
    "read_key",
    "run",
]
