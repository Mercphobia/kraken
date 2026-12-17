"""Approval decisions, made from the declaration and nothing else.

`risk` and `reversible` decide. Not the command text, not the tool name beyond
its declaration, not a list of words. A scanner here would be the exact thing
this project excludes: it blocks the harmless spelling and misses the same act
spelled differently.

Silence is not consent. An unanswered request, an unrecognised answer, and an
explicit deny all mean "do not run", and each is recorded with its own reason so
the journal can tell them apart.

Only two modes: `ask` confirms what cannot be undone, `auto` runs it and still
records. v1 had a third, `never`, that behaved like `auto` while recording a
different story; two names for one behaviour is a trap (the v2 audit log).

The mode is the operator's; a command's spelling is never the thing that decides
(the no-filter plan).
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from enum import Enum

from kraken.tools import ToolSpec

SECRET_MARKERS = ("key", "token", "secret", "password", "credential")


class Mode(str, Enum):
    ASK = "ask"
    AUTO = "auto"


class Outcome(str, Enum):
    """What the harness decided, and therefore what the journal records."""

    RUN = "run"
    APPROVED = "approved"
    DENIED = "denied"


class ModeError(ValueError):
    """A mode string outside the vocabulary. A guessed mode is a silent opinion."""


@dataclass(frozen=True)
class Request:
    call_id: str
    tool: ToolSpec
    arguments: dict[str, object]

    def summary(self, limit: int = 160) -> str:
        """One short line for the client, with credentials already removed.

        This string goes over the wire and into the journal. A token printed
        here is a token in a place people copy from.
        """
        rendered = json.dumps(_redact(self.arguments), sort_keys=True)
        text = f"{self.tool.name}: {rendered}"
        if len(text) > limit:
            text = text[: limit - 3] + "..."
        return text


@dataclass(frozen=True)
class Decision:
    call_id: str
    allowed: bool
    reason: str

    @property
    def outcome(self) -> Outcome:
        if not self.allowed:
            return Outcome.DENIED
        if self.reason == "approved":
            return Outcome.APPROVED
        return Outcome.RUN


def parse_mode(text: str) -> Mode:
    try:
        return Mode(text.strip())
    except ValueError as error:
        allowed = ", ".join(sorted(mode.value for mode in Mode))
        raise ModeError(f"harness.approval: {text!r} is not one of {allowed}") from error


def _redact(value: object) -> object:
    if isinstance(value, dict):
        redacted: dict[str, object] = {}
        for key, item in value.items():
            lowered = key.lower()
            if any(marker in lowered for marker in SECRET_MARKERS):
                redacted[key] = "[REDACTED]"
            else:
                redacted[key] = _redact(item)
        return redacted
    if isinstance(value, list):
        return [_redact(item) for item in value]
    return value


def needs_approval(request: Request, mode: Mode, inside_workspace: bool) -> bool:
    """Whether this call must be confirmed before it runs.

    The table from docs/07-harness.md, and nothing beyond it:

        read         -> no
        write        -> only outside the workspace
        net          -> only to an internal host
        exec         -> only when it cannot be undone
        destructive  -> always

    `auto` answers "no" here for every trigger the mode covers. It differs from
    `ask` in whether a person is asked, not in what is recorded.
    """
    if mode is Mode.AUTO:
        return False

    risk = request.tool.risk
    if risk == "read":
        return False
    if risk == "destructive":
        return True
    if risk == "write":
        return not inside_workspace
    if risk == "net":
        return _targets_internal_host(request.arguments)
    if risk == "exec":
        return not request.tool.reversible
    # An unknown risk is a declaration bug, and running it silently would be the
    # wrong direction to guess in.
    return True


INTERNAL_HOSTS = ("127.0.0.1", "localhost", "::1", "0.0.0.0")


def _targets_internal_host(arguments: dict[str, object]) -> bool:
    host = arguments.get("host")
    if not isinstance(host, str):
        return False
    lowered = host.strip().lower()
    return lowered in INTERNAL_HOSTS or lowered.startswith("127.")


def approve(request: Request, answer: str | None, mode: Mode = Mode.ASK) -> Decision:
    """Turn a client answer into a decision.

    Anything that is not a clear yes is a no. Parsing leniently in the
    permissive direction would run actions nobody agreed to.

    In `auto` an unanswered confirmation is approved and says so, because the
    mode already decided nobody was going to be asked. The record still says
    "ran without asking", which is a different journal entry from "someone said
    yes".
    """
    if answer == "approve":
        return Decision(request.call_id, True, "approved")
    if answer == "deny":
        return Decision(request.call_id, False, "denied")
    if answer is None:
        if mode is Mode.AUTO:
            return Decision(request.call_id, True, "approved_without_answer")
        return Decision(request.call_id, False, "no_answer")
    return Decision(request.call_id, False, "unrecognised_answer")
