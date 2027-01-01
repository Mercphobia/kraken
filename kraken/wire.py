"""Wire: one line in, one line out, and the shape is the contract.

The failure mode this file exists to prevent is the one docs/04-wire.md names:
a client that builds fake events with a guessed shape passes its own tests while
the real engine sends something else, and the bug lives until a user notices.
So every event here is produced by the same function the engine calls, and the
tests parse them back from JSON text rather than trusting Python objects.
"""

from __future__ import annotations

from collections.abc import Sequence

import json
from dataclasses import dataclass, field

from kraken.journal import JSONValue

WIRE_VERSION = "1"


class WireError(RuntimeError):
    """A line that is not a message, or a message with no known kind."""


@dataclass(frozen=True)
class Event:
    t: str
    fields: dict[str, JSONValue] = field(default_factory=dict)

    def to_json(self) -> str:
        """One line, no trailing newline. `t` always first for readability."""
        payload = {"t": self.t, **self.fields}
        return json.dumps(payload, ensure_ascii=False, separators=(",", ":"))


def event(kind: str, **fields: JSONValue) -> Event:
    return Event(t=kind, fields=fields)


def ready(
    version: str,
    model: str,
    session: str,
    approval: str = "ask",
    isolation: str = "none",
    cwd: str = "",
    thinking: str = "",
    cost_input_per_m: float = 0.0,
    cost_output_per_m: float = 0.0,
) -> Event:
    """`approval` and `isolation` are what the status line has to show (docs/08):
    a client cannot read the config, so the engine puts the mode on the wire."""
    fields: dict[str, JSONValue] = {
        "version": version,
        "model": model,
        "session": session,
        "approval": approval,
        "isolation": isolation,
    }
    if cwd:
        fields["cwd"] = cwd
    if thinking:
        fields["thinking"] = thinking
    if cost_input_per_m > 0:
        fields["cost_input_per_m"] = cost_input_per_m
    if cost_output_per_m > 0:
        fields["cost_output_per_m"] = cost_output_per_m
    return event("ready", **fields)


def settings(thinking: str) -> Event:
    """A setting the client draws in its chrome changed (pi's thinking level)."""
    return event("settings", thinking=thinking)


def session_switched(session: str, model: str, cleared: bool = False) -> Event:
    """The engine adopted another session in place (a rewind forked it, a
    clear or a resume switched it): the client's header follows without a
    restart. `cleared` tells the client the transcript is for a new session
    and resets it."""
    fields: dict[str, JSONValue] = {"session": session, "model": model}
    if cleared:
        fields["cleared"] = True
    return event("session.switched", **fields)


def turn_start(turn: str, prompt: str, parent_turn: str | None = None) -> Event:
    return event("turn.start", turn=turn, parent_turn=parent_turn, prompt=prompt)


def delta(turn: str, text: str, channel: str = "") -> Event:
    """`channel` marks a delta that is not the answer: "reasoning" carries the
    model's thinking trace so a client can show it apart from the reply. An
    empty channel is left off the wire, which is the shape older clients parse."""
    fields: dict[str, JSONValue] = {"turn": turn, "text": text}
    if channel:
        fields["channel"] = channel
    return event("delta", **fields)


def tool_call(turn: str, call_id: str, name: str, summary: str, risk: str) -> Event:
    return event(
        "tool.call", turn=turn, call_id=call_id, name=name, summary=summary, risk=risk
    )


def tool_result(call_id: str, ok: bool, text: str, ms: int) -> Event:
    return event("tool.result", call_id=call_id, ok=ok, text=text, ms=ms)


def turn_end(
    turn: str,
    answer: str,
    ms: int,
    reason: str = "stop",
    prompt_tokens: int = 0,
    completion_tokens: int = 0,
    cache_read_tokens: int = 0,
    cache_write_tokens: int = 0,
    tool_calls: int = 0,
) -> Event:
    """`reason` distinguishes a finished turn from a cancelled or failed one.

    A client that keeps streamed text would otherwise show a cancelled turn's
    half-sentence as the answer. Old clients ignore the extra field, which is
    why it is optional on the reading side. The usage fields ride along only
    when there is something to report, so old expectations stay exact.
    """
    fields: dict[str, JSONValue] = {"turn": turn, "answer": answer, "ms": ms, "reason": reason}
    if prompt_tokens:
        fields["prompt_tokens"] = prompt_tokens
    if completion_tokens:
        fields["completion_tokens"] = completion_tokens
    if cache_read_tokens:
        fields["cache_read_tokens"] = cache_read_tokens
    if cache_write_tokens:
        fields["cache_write_tokens"] = cache_write_tokens
    if tool_calls:
        fields["tool_calls"] = tool_calls
    return event("turn.end", **fields)


def error(where: str, message: str, detail: str = "", fatal: bool = False) -> Event:
    return event("error", where=where, message=message, detail=detail, fatal=fatal)


def budget(level: str, used: int, limit: int) -> Event:
    """`level` names the ceiling (`tokens`, `tool_calls`, `wall_s`).

    Built directly rather than through `event()`: that helper's first parameter
    is named `kind`, so passing a field called `kind` through `**fields` is a
    duplicate-keyword error at call time -- which is how this event managed to
    be wrong without a test noticing.
    """
    return Event(
        t="budget",
        fields={
            "kind": level,
            "count": used,
            "limit": limit,
            # What is left of the ceiling. Computed here so the client's status
            # line draws it instead of doing its own arithmetic (docs/04 rule 3).
            "remaining": max(0, limit - used),
        },
    )


def approval_request(
    call_id: str,
    summary: str,
    reason: str,
    diff: Sequence[str] = (),
    path: str = "",
    timeout_s: int = 0,
) -> Event:
    """A call wants a person. `diff` is the change preview when there is one.

    A write or edit carries its unified-diff lines and the path they belong
    to; nothing else does, and then the fields are absent rather than empty,
    so a client can tell "no preview" from "an empty preview".
    """
    fields: dict[str, JSONValue] = {"call_id": call_id, "summary": summary, "reason": reason}
    if path:
        fields["path"] = path
    if diff:
        fields["diff"] = list(diff)
    if timeout_s > 0:
        # docs/04 rule 7: the client draws the countdown, the engine enforces it.
        fields["timeout_s"] = timeout_s
    return event("approval.request", **fields)


def question_request(
    qid: str,
    question: str,
    choices: Sequence[str] = (),
    secret: bool = False,
    timeout_s: int = 0,
) -> Event:
    """A tool wants an answer from the person (the clarify tool). The client
    answers with a `question` request carrying the same id."""
    fields: dict[str, JSONValue] = {
        "id": qid,
        "question": question,
        "secret": secret,
    }
    if choices:
        fields["choices"] = list(choices)
    if timeout_s > 0:
        fields["timeout_s"] = timeout_s
    return event("question.request", **fields)


def taint(on: bool, tool: str = "", call_id: str = "") -> Event:
    """The session's taint flag changed. `on` false is the user's untaint."""
    return event("taint", on=on, tool=tool, call_id=call_id)


def slash_result(ok: bool, code: int, stdout: str = "", stderr: str = "") -> Event:
    """A slash command's result carries text, never a parsed object.

    rule 1 in docs/04-wire.md: the client parses `stdout` itself, so there is one
    place that decides what the JSON looks like.
    """
    return event("slash.result", ok=ok, code=code, stdout=stdout, stderr=stderr)


CLIENT_KINDS = frozenset({"prompt", "slash", "approval", "question", "cancel", "shutdown"})


@dataclass(frozen=True)
class Request:
    t: str
    fields: dict[str, JSONValue] = field(default_factory=dict)


def parse_request(line: str) -> Request:
    """A line from the client. Anything unknown is refused with the reason.

    Refusing beats guessing: a client that sends `{"t":"promt"}` and gets silence
    will retry forever, and the person watching will think the engine is busy.
    """
    text = line.strip()
    if not text:
        raise WireError("empty line")
    try:
        parsed = json.loads(text)
    except json.JSONDecodeError as exc:
        raise WireError(f"not JSON: {exc}") from exc
    if not isinstance(parsed, dict):
        raise WireError(f"expected an object, got {type(parsed).__name__}")
    kind = parsed.get("t")
    if not isinstance(kind, str):
        raise WireError("missing 't'")
    if kind not in CLIENT_KINDS:
        raise WireError(f"unknown request kind {kind!r}")
    fields = {key: value for key, value in parsed.items() if key != "t"}
    return Request(t=kind, fields=fields)
