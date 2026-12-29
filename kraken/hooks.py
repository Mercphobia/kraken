"""Observational hooks: named lifecycle events, run around the event.

Hooks listen; they do not decide. A handler runs once the event is already
journaled (or while the decision is already made), its output is discarded,
and its exit code is recorded as `hook.run` with `ok: false` on failure -- and
then ignored. A hook that could veto an action would be a content filter with
a shell attached (docs/14 keeps that out), so no handler here returns a
decision and none can stop a call.

Event names follow the documented public lifecycle (UserPromptSubmit,
PreToolUse, PostToolUse, Stop, PreCompact, SubagentStart, ...) so a reader can
map one to another without guessing. "Pre" names mark where the observation
sits in the sequence, never a veto point.

The event arrives as one JSON object on stdin (command handler) or as the POST
body (http handler), so a handler can be any program or any endpoint.
"""

from __future__ import annotations

import json
import subprocess
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from typing import Iterable, Mapping

# why: a hook is a side note, not part of the turn; ten seconds and it is
# recorded as failed and the engine moves on.
HOOK_TIMEOUT_S = 10.0

EVENTS: tuple[str, ...] = (
    "SessionStart",
    "SessionEnd",
    "UserPromptSubmit",
    "PreToolUse",
    "PostToolUse",
    "PostToolUseFailure",
    "Stop",
    "StopFailure",
    "Interrupt",
    "PreCompact",
    "PostCompact",
    "SubagentStart",
    "SubagentStop",
    "WorktreeCreate",
    "WorktreeRemove",
    "PreModelSwitch",
    "PostModelSwitch",
    "Notification",
    "ConfigChange",
    "FileChanged",
)

# Old config keys and plugin fields keep working: `after_tool` is the
# observation after a tool ran, `after_turn` the one after a turn closed.
LEGACY_EVENTS: dict[str, str] = {"after_tool": "PostToolUse", "after_turn": "Stop"}


def canonical(event: str) -> str:
    """Map a legacy hook name to its lifecycle event; others pass through."""
    return LEGACY_EVENTS.get(event, event)


@dataclass(frozen=True)
class Handler:
    """One registered handler: a shell command or an HTTP endpoint."""

    event: str
    kind: str  # "command" | "http"
    target: str
    timeout_s: float = HOOK_TIMEOUT_S


def handlers_for(event: str, value: object) -> tuple[Handler, ...]:
    """Turn one config/plugin value (string or list of strings) into handlers."""
    name = canonical(event)
    if isinstance(value, str):
        raw: list[object] = [value]
    elif isinstance(value, (list, tuple)):
        raw = list(value)
    else:
        raw = []
    out: list[Handler] = []
    for item in raw:
        if not isinstance(item, str) or not item.strip():
            continue
        target = item.strip()
        kind = "http" if target.startswith(("http://", "https://")) else "command"
        out.append(Handler(event=name, kind=kind, target=target))
    return tuple(out)


def _run_command(handler: Handler, body: dict[str, object], env: Mapping[str, str] | None) -> bool:
    try:
        done = subprocess.run(
            handler.target,
            shell=True,
            input=json.dumps(body, ensure_ascii=False) + "\n",
            text=True,
            capture_output=True,
            timeout=handler.timeout_s,
            env=env,
        )
        return done.returncode == 0
    except (subprocess.TimeoutExpired, OSError):
        return False


def _post(handler: Handler, body: dict[str, object]) -> bool:
    data = json.dumps(body, ensure_ascii=False).encode("utf-8")
    request = urllib.request.Request(
        handler.target,
        data=data,
        method="POST",
        headers={"Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(request, timeout=handler.timeout_s) as response:
            return 200 <= response.status < 300
    except (urllib.error.URLError, OSError, ValueError):
        return False


class EventBus:
    """Runs the handlers registered for an event; never affects a decision."""

    def __init__(
        self,
        journal,
        handlers: Iterable[Handler] = (),
        env: Mapping[str, str] | None = None,
    ) -> None:
        self.journal = journal
        self.env = dict(env) if env is not None else None
        table: dict[str, list[Handler]] = {}
        for handler in handlers:
            table.setdefault(handler.event, []).append(handler)
        self._handlers = {name: tuple(items) for name, items in table.items()}

    def has(self, event: str) -> bool:
        return bool(self._handlers.get(canonical(event)))

    def emit(self, event: str, payload: Mapping[str, object] | None = None) -> None:
        """Run every handler for `event`; each result is a `hook.run` record.

        Handlers never change the payload or the outcome of the event; a
        failure is recorded and swallowed. An unknown event is a bug in the
        caller, not a hook's problem, so it is refused by name.
        """
        name = canonical(event)
        if name not in EVENTS:
            raise ValueError(f"hooks: unknown event {name!r}")
        for handler in self._handlers.get(name, ()):
            started = time.monotonic()
            body = {"event": name, **dict(payload or {})}
            if handler.kind == "command":
                ok = _run_command(handler, body, self.env)
            else:
                ok = _post(handler, body)
            ms = int((time.monotonic() - started) * 1000)
            self.journal.append(
                "hook.run",
                {"event": name, "kind": handler.kind, "ok": ok, "ms": ms},
            )


def bus_for(
    journal,
    *,
    config=None,
    home=None,
    env: Mapping[str, str] | None = None,
    extra: Iterable[Handler] = (),
) -> EventBus:
    """Assemble a bus from config (`hooks.<Event>`), plugins, and extras."""
    handlers: list[Handler] = list(extra)
    if config is not None:
        for event in EVENTS:
            handlers.extend(handlers_for(event, config.get(f"hooks.{event}")))
        for legacy, event in LEGACY_EVENTS.items():
            handlers.extend(handlers_for(event, config.get(f"hooks.{legacy}")))
    if home is not None:
        from kraken.plugins import hook_commands

        for event in EVENTS:
            for command in hook_commands(home, event):
                handlers.extend(handlers_for(event, command))
    return EventBus(journal, handlers, env=env)


def emit_event(
    bus: EventBus | None,
    event: str,
    payload: Mapping[str, object] | None = None,
) -> None:
    """Emit on a bus that may be None; observation never breaks a caller."""
    if bus is None:
        return
    try:
        bus.emit(event, payload)
    except Exception:  # noqa: BLE001 - observation is not a decision
        return


def run_hook(
    command: str,
    event: dict[str, object],
    journal,
    env: dict[str, str] | None = None,
) -> bool:
    """Run one legacy hook command with the event on stdin; True on exit 0."""
    if not command.strip():
        return False
    started = time.monotonic()
    ok = _run_command(
        Handler(event=str(event.get("event") or ""), kind="command", target=command),
        event,
        env,
    )
    ms = int((time.monotonic() - started) * 1000)
    journal.append(
        "hook.run",
        {
            "event": str(event.get("event") or ""),
            "ok": ok,
            "ms": ms,
        },
    )
    return ok


__all__ = [
    "EVENTS",
    "HOOK_TIMEOUT_S",
    "LEGACY_EVENTS",
    "EventBus",
    "Handler",
    "bus_for",
    "canonical",
    "emit_event",
    "handlers_for",
    "run_hook",
]
