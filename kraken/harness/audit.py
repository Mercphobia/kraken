"""Audit: the journal entries that make a run reviewable afterwards.

The ordering rule is the important one. `tool.call` is written before the tool
runs, and a write that fails means the tool does not run. "If it is not recorded,
it did not happen" the other way round would let an unrecordable action proceed.

Credentials are redacted on the way in, so a token cannot reach the journal by
being passed as an argument. File contents and full output do not go in at all:
the journal is evidence, not a transcript.
"""

from __future__ import annotations

import time
from typing import Callable, Sequence, TypeVar, cast

from kraken.clock import Clock
from kraken.journal import JSONValue, Journal, Payload

SECRET_MARKERS = ("key", "token", "secret", "password", "credential")
REDACTED = "[REDACTED]"
# How much of a result summary is kept. Enough to recognise the output, not
# enough to make the journal a copy of it.
SUMMARY_LIMIT = 200
# The full text the model saw, capped at the tool contract's 32 KB. Resume and
# replay need exactly this, so a summary alone is not enough.
TEXT_LIMIT = 32_768

T = TypeVar("T")


def redact(value: object, secrets: Sequence[str] = ()) -> object:
    """Replace credential-shaped values, walking nested dicts and lists.

    Two layers. Matching by name is case-insensitive and by substring: `API_KEY`,
    `github_token` and `clientSecret` all qualify. Matching by value replaces
    the exact strings the operator configured as secrets wherever they appear,
    which is the only thing that catches a token inside a shell command string
    whose key is `cmd`.
    """
    if isinstance(value, dict):
        cleaned: dict[str, object] = {}
        for key, item in value.items():
            lowered = key.lower()
            if any(marker in lowered for marker in SECRET_MARKERS):
                cleaned[key] = REDACTED
            else:
                cleaned[key] = redact(item, secrets)
        # Every branch above returns JSON-serialisable data by construction:
        # str for a redacted value, and the same walk for everything else.
        return cast(Payload, cleaned)
    if isinstance(value, list):
        return [redact(item, secrets) for item in value]
    if isinstance(value, str) and secrets:
        return scrub(value, secrets)
    return value


def scrub(text: str, secrets: Sequence[str]) -> str:
    """Replace every exact configured secret value inside a string."""
    for secret in secrets:
        if secret and secret in text:
            text = text.replace(secret, REDACTED)
    return text


class Audit:
    """Every journal write the harness makes, in one place."""

    def __init__(self, journal: Journal, clock: Clock, secrets: Sequence[str] = ()) -> None:
        self.journal = journal
        self.clock = clock
        # Exact values the operator declared secret (`harness.redact_env` plus
        # the provider's API key variable). Empty in most tests.
        self.secrets = tuple(secret for secret in secrets if secret)

    def tool_call(
        self,
        call_id: str,
        name: str,
        arguments: dict[str, object],
        risk: str,
        body: Callable[[], T],
    ) -> T:
        """Record the call, then run it, then record the outcome.

        The call record is written first and a failure to write it propagates,
        so the tool never runs unrecorded.
        """
        self.journal.append(
            "tool.call",
            {
                "call_id": call_id,
                "name": name,
                "arguments": cast(Payload, redact(arguments, self.secrets)),
                "risk": risk,
            },
        )

        started = time.monotonic()
        try:
            text = body()
        except BaseException as error:
            elapsed = int((time.monotonic() - started) * 1000)
            self.journal.append(
                "tool.error",
                {
                    "call_id": call_id,
                    "class": type(error).__name__,
                    "message": str(error),
                    "ms": elapsed,
                },
            )
            raise

        elapsed = int((time.monotonic() - started) * 1000)
        rendered = "" if text is None else str(text)
        rendered = scrub(rendered, self.secrets)
        self.journal.append(
            "tool.result",
            {
                "call_id": call_id,
                "ok": True,
                "bytes": len(rendered.encode("utf-8")),
                "summary": rendered[:SUMMARY_LIMIT],
                "truncated_summary": len(rendered) > SUMMARY_LIMIT,
                "text": rendered[:TEXT_LIMIT],
                "ms": elapsed,
            },
        )
        return text

    def tool_call_record_note(
        self,
        call_id: str,
        name: str,
        arguments: dict[str, object],
        risk: str,
    ) -> None:
        """`tool.call`, with arguments redacted on the way in.

        `tool_call` wraps a body and times it; this one records the call a
        caller is about to make itself. Both write the same record so a replay
        reads one shapes whichever path produced it.
        """
        self.journal.append(
            "tool.call",
            {
                "call_id": call_id,
                "name": name,
                "arguments": cast(Payload, redact(arguments, self.secrets)),
                "risk": risk,
            },
        )

    def tool_result_note(
        self, call_id: str, name: str, ok: bool, text: str, ms: int = 0
    ) -> None:
        """`tool.result` with the text the model saw, so resume and replay read it back.

        `text` is capped at the tool contract's 32 KB; the summary stays as the
        one-line form clients render. `ms` is the measured duration of the call.
        """
        clean = scrub(text, self.secrets)
        self.journal.append(
            "tool.result",
            {
                "call_id": call_id,
                "name": name,
                "ok": ok,
                "bytes": len(clean.encode("utf-8")),
                "summary": clean[:SUMMARY_LIMIT],
                "truncated_summary": len(clean) > SUMMARY_LIMIT,
                "text": clean[:TEXT_LIMIT],
                "ms": ms,
            },
        )

    def approval_request(self, call_id: str, summary: str, reason: str) -> None:
        self.journal.append(
            "approval.request",
            {
                "call_id": call_id,
                # The summary reaches the client and this file, so credential
                # values must already be gone when it gets here.
                "summary": _redact_text(summary, self.secrets),
                "reason": reason,
            },
        )

    def approval_decision(self, call_id: str, allowed: bool, reason: str) -> None:
        self.journal.append(
            "approval.decision",
            {"call_id": call_id, "allowed": allowed, "reason": reason},
        )

    def budget_warning(self, kind: str, used: int, limit: int) -> None:
        self.journal.append("budget.warn", {"kind": kind, "used": used, "limit": limit})

    def budget_exhausted(self, kind: str, used: int, limit: int) -> None:
        self.journal.append(
            "budget.exhausted", {"kind": kind, "used": used, "limit": limit}
        )

    def tool_repeated(self, name: str, count: int) -> None:
        self.journal.append("tool.repeated", {"name": name, "count": count})


def _redact_text(text: str, secrets: Sequence[str] = ()) -> str:
    """Best-effort redaction of a rendered string.

    A summary is already built from redacted arguments by the approval layer;
    this is the second pass for callers that build a string directly. It removes
    the value after any credential-shaped `name=` / `name:` marker.
    """
    import re

    named = re.compile(
        r"\b([A-Za-z0-9_-]*(?:key|token|secret|password|credential)[A-Za-z0-9_-]*)"
        r"\s*[=:]\s*(\"[^\"]*\"|'[^']*'|\S+)",
        re.IGNORECASE,
    )
    text = named.sub(lambda match: f"{match.group(1)}={REDACTED}", text)
    # A bearer token has no key= name anywhere near it, so the named-value rule
    # above cannot see it. This one matches the credential shape instead.
    bearer = re.compile(r"\b(Bearer|Basic|Token)\s+[A-Za-z0-9._~+/-]+=*", re.IGNORECASE)
    text = bearer.sub(lambda match: f"{match.group(1)} {REDACTED}", text)
    return scrub(text, secrets)


def payload_kind(record: Payload) -> str | None:
    kind = record.get("kind")
    return kind if isinstance(kind, str) else None
