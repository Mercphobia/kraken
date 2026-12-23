"""Observational hooks: a command run after a turn or after a tool call.

Hooks here only listen. They run after the event is already journaled, their
output is discarded, a failure or timeout is noted as `hook.run` with
`ok: false`, and nothing they print can change a decision. A hook that could
veto an action would be a content filter with a shell attached -- the thing
docs/14 keeps out -- so this module has no "pre" half on purpose.

The event arrives as one JSON object on stdin, so a hook can be any program:
a logger line, a desktop notification, a copy into another store.
"""

from __future__ import annotations

import json
import subprocess
import time

# why: a hook is a side note, not part of the turn; ten seconds and it is
# recorded as failed and the engine moves on.
HOOK_TIMEOUT_S = 10.0


def run_hook(
    command: str,
    event: dict[str, object],
    journal,
    env: dict[str, str] | None = None,
) -> bool:
    """Run one hook command with the event on stdin; True when it exited 0."""
    if not command.strip():
        return False
    started = time.monotonic()
    ok = True
    try:
        finished = subprocess.run(
            command,
            shell=True,
            input=json.dumps(event, ensure_ascii=False) + "\n",
            text=True,
            capture_output=True,
            timeout=HOOK_TIMEOUT_S,
            env=env,
        )
        ok = finished.returncode == 0
    except subprocess.TimeoutExpired:
        ok = False
    except OSError:
        ok = False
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


__all__ = ["HOOK_TIMEOUT_S", "run_hook"]
