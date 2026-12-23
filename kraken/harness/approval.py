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
from typing import Sequence

from kraken.tools import ToolSpec

SECRET_MARKERS = ("key", "token", "secret", "password", "credential")

# The fixed vocabulary for `approval.request.reason`. A client renders it, so a
# free-form string would put a sentence there nobody agreed on.
REASONS = (
    "irreversible",
    "outside_workspace",
    "destructive",
    "internal_host",
    "tainted",
    "control_file",
)


class Mode(str, Enum):
    ASK = "ask"
    AUTO = "auto"
    # No question is ever asked: the yolo switch, under this project's own
    # name. Taint and control-file prompts are skipped too, which is the
    # whole point; the decision still says "wild" in the journal so the
    # choice is visible afterwards.
    WILD = "wild"
    # Plan mode: read-only tools run, anything with an effect is skipped with
    # reason "plan_mode" instead of asked -- the model plans, a person switches
    # the mode when the plan is accepted.
    PLAN = "plan"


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
        if self.reason in ("approved", "allow_rule"):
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


def matches_allow(request: Request, allow: Sequence[str]) -> bool:
    """An exact match between an operator-written rule and the command string.

    Only `exec` calls with a string `cmd` can match. `git status; rm x` is not
    `git status`, so it keeps asking; a rule never refuses anything, it only
    removes the question for that exact command.
    """
    command = request.arguments.get("cmd")
    if not isinstance(command, str):
        return False
    return command in allow


def approval_reason(
    request: Request,
    mode: Mode,
    inside_workspace: bool,
    *,
    tainted: bool = False,
    control_file: bool = False,
    allow: Sequence[str] = (),
) -> str | None:
    """Why a person must be asked, or None when the call may run.

    The table from the harness plan, and nothing beyond it:

        read         -> no
        write        -> only outside the workspace
        net          -> only to an internal host
        exec         -> only when it cannot be undone
        destructive  -> always

    `tainted` and `control_file` are not skipped by `auto`: a session that read
    data from outside this machine, and a write to a file the engine owns, ask
    even when the operator asked not to be. `wild` skips every prompt,
    including those two -- the operator said no questions.
    """
    if mode is Mode.WILD:
        return None
    if mode is Mode.PLAN:
        return None if request.tool.risk == "read" else "plan_mode"
    if tainted:
        return "tainted"
    if control_file:
        return "control_file"
    if mode is Mode.AUTO:
        return None

    risk = request.tool.risk
    if risk == "read":
        return None
    if risk == "destructive":
        return "destructive"
    if risk == "write":
        return None if inside_workspace else "outside_workspace"
    if risk == "net":
        return "internal_host" if _targets_internal_host(request.arguments) else None
    if risk == "exec":
        if request.tool.reversible:
            return None
        if matches_allow(request, allow):
            return None
        return "irreversible"
    # An unknown risk is a declaration bug, and running it silently would be
    # the wrong direction to guess in.
    return "unknown_risk"


def needs_approval(
    request: Request,
    mode: Mode,
    inside_workspace: bool,
    *,
    tainted: bool = False,
    control_file: bool = False,
    allow: Sequence[str] = (),
) -> bool:
    """Whether this call must be confirmed before it runs."""
    return (
        approval_reason(
            request,
            mode,
            inside_workspace,
            tainted=tainted,
            control_file=control_file,
            allow=allow,
        )
        is not None
    )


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
    if answer == "timeout":
        # The wait ran out. Recorded apart from `no_answer` because the journal
        # has to say whether a person stayed silent or the socket went quiet.
        return Decision(request.call_id, False, "timeout")
    return Decision(request.call_id, False, "unrecognised_answer")
