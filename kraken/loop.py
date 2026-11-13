"""The agent loop: prompt, model, tool, result, repeat.

Three rules shape this file.

A failed turn is recorded as failed, with its reason. There is no silent retry,
because a retry nobody can see is a second turn wearing the first one's name.

The budget is checked every iteration, not once at the start. A turn that only
checks up front spends it all and discovers the overrun in the answer.

A repeated tool call is surfaced to the model with `repeated: true` and a count,
and three identical calls in one turn end the turn with `loop_detected`. Blocking
silently teaches the model nothing and burns the budget anyway.
"""

from __future__ import annotations

import json
import time
from dataclasses import dataclass, field
from typing import Callable

from kraken.clock import Clock
from kraken.context import build as build_context
from kraken.journal import Journal, Payload, new_id
from kraken.provider import Provider, ProviderError, Reply, ToolCall


class Budget:
    """Per-turn ceilings. Every field is checked before each model call."""

    def __init__(self, max_tokens: int, max_tool_calls: int, max_wall_s: int) -> None:
        self.max_tokens = max_tokens
        self.max_tool_calls = max_tool_calls
        self.max_wall_s = max_wall_s
        self.tokens = 0
        self.tool_calls = 0
        self.started_ms = 0

    def start(self, now_ms: int) -> None:
        self.started_ms = now_ms
        self.tokens = 0
        self.tool_calls = 0

    def exceeded(self, now_ms: int) -> str | None:
        """Return the reason the budget is spent, or None while it is not."""
        if self.tokens >= self.max_tokens:
            return "tokens"
        if self.tool_calls >= self.max_tool_calls:
            return "tool_calls"
        if now_ms - self.started_ms >= self.max_wall_s * 1000:
            return "wall_s"
        return None


Execution = Callable[[ToolCall], "ToolOutcome"]


@dataclass
class ToolOutcome:
    """One tool result, already rendered as text for the model."""

    ok: bool
    text: str
    ms: int = 0


@dataclass
class TurnResult:
    turn: str
    answer: str
    reason: str = "stop"
    tool_calls: int = 0
    tokens: int = 0


@dataclass
class Loop:
    journal: Journal
    provider: Provider
    clock: Clock
    execute: Execution
    budget: Budget
    tools: list[dict[str, object]] = field(default_factory=list)
    system: str = ""
    # Called once per turn when present. A prompt rebuilt between the model
    # calls of one turn shifts the frame under the model mid-task.
    prompt_builder: Callable[[], str] | None = None

    def run(
        self,
        prompt: str,
        messages: list[dict[str, object]] | None = None,
        parent_turn: str | None = None,
    ) -> TurnResult:
        """Run one turn to completion and close it with exactly one turn.end.

        `parent_turn` is the assigner's turn id for a delegated turn, or None
        for a turn the user started. It is recorded on turn.start, which is what
        the lineage walk reads.
        """
        started_ms = self.clock.now_ms()
        self.budget.start(started_ms)
        turn = new_id(started_ms)
        history: list[dict[str, object]] = [dict(message) for message in (messages or [])]
        history.append({"role": "user", "content": prompt})

        self.journal.append("turn.start", {"turn": turn, "parent_turn": parent_turn})
        # Context is built once per turn from the system prompt in force when the
        # turn began; joining the turn later must not change it.
        # Built once, here, and reused for every request in this turn.
        system = self.prompt_builder() if self.prompt_builder is not None else self.system
        seen_calls: dict[str, int] = {}
        answer = ""
        reason = "stop"

        try:
            while True:
                spent = self.budget.exceeded(self.clock.now_ms())
                if spent is not None:
                    reason = "budget"
                    self.journal.append("budget.exhausted", {"kind": spent, "turn": turn})
                    break

                context = build_context(history, self.tools, system)
                try:
                    reply = self.provider.request(context.as_messages(), context.tools)
                except ProviderError as error:
                    # The provider's own words go to the journal unedited. Adding
                    # a "sorry" around them is a filter with extra steps.
                    self.journal.append(
                        "provider.error",
                        {"message": str(error), "body": error.body, "turn": turn},
                    )
                    reason = "provider_error"
                    answer = str(error)
                    break

                self.budget.tokens += reply.usage.total_tokens
                if not reply.tool_calls:
                    answer = reply.text
                    break

                history.append(_assistant_message(reply))
                for call in reply.tool_calls:
                    signature = _signature(call)
                    count = seen_calls.get(signature, 0) + 1
                    seen_calls[signature] = count
                    if count >= 3:
                        self.journal.append(
                            "tool.repeated",
                            {"name": call.name, "count": count, "turn": turn},
                        )
                        reason = "loop_detected"
                        break

                    self.budget.tool_calls += 1
                    self.journal.append(
                        "tool.call",
                        {"name": call.name, "call_id": call.id, "arguments": call.arguments},
                    )
                    outcome = self.execute(call)
                    record: Payload = {
                        "call_id": call.id,
                        "ok": outcome.ok,
                        "text": outcome.text,
                        "ms": outcome.ms,
                    }
                    if count > 1:
                        record["repeated"] = True
                        outcome_text = (
                            f"{outcome.text}\n\n[repeated call: {call.name} with identical "
                            f"arguments, occurrence {count} in this turn]"
                        )
                    else:
                        outcome_text = outcome.text
                    self.journal.append("tool.result", record)
                    history.append(
                        {
                            "role": "tool",
                            "tool_call_id": call.id,
                            "content": outcome_text,
                        }
                    )
                if reason == "loop_detected":
                    break
        except BaseException as error:
            # A crashing tool must not leave a turn open forever: the journal
            # would then hold a turn with no end and no reason.
            self.journal.append(
                "turn.end",
                {"turn": turn, "answer": "", "reason": "aborted", "detail": str(error)},
            )
            raise

        elapsed = self.clock.now_ms() - started_ms
        self.journal.append(
            "turn.end",
            {
                "turn": turn,
                "answer": answer,
                "reason": reason,
                "ms": elapsed,
                "tokens": self.budget.tokens,
                "tool_calls": self.budget.tool_calls,
            },
        )
        return TurnResult(
            turn=turn,
            answer=answer,
            reason=reason,
            tool_calls=self.budget.tool_calls,
            tokens=self.budget.tokens,
        )


def _signature(call: ToolCall) -> str:
    return call.name + "\x00" + json.dumps(call.arguments, sort_keys=True, separators=(",", ":"))


def _assistant_message(reply: Reply) -> dict[str, object]:
    return {
        "role": "assistant",
        "content": reply.text,
        "tool_calls": [
            {
                "id": call.id,
                "type": "function",
                "function": {
                    "name": call.name,
                    "arguments": json.dumps(call.arguments, sort_keys=True),
                },
            }
            for call in reply.tool_calls
        ],
    }


def monotonic_ms() -> int:
    """Wall duration source for callers that time a tool themselves."""
    return int(time.monotonic() * 1000)
