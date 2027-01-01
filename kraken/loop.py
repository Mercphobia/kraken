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

import hashlib
import json
import time
from dataclasses import dataclass, field
from typing import Callable, Iterator, cast

from kraken.clock import Clock
from kraken.context import (
    KEEP_RECENT,
    build as build_context,
    compact,
    estimate_tokens,
    needs_compaction,
)
from kraken.hooks import EventBus
from kraken.journal import Journal, new_id
from kraken.provider import (
    CompletionRequest,
    Provider,
    ProviderError,
    ProviderEvent,
    Reply,
    TextDelta,
    ThinkingDelta,
    ToolCall,
    Usage,
    collect,
)


def _provider_name(provider: object) -> str:
    """A name for the journal: the configured one when the provider has it."""
    name = getattr(provider, "name", None)
    return name if isinstance(name, str) and name else type(provider).__name__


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
    # Machine-readable side channel (tool_search names the tools it found).
    # The model sees `text`; the loop reads `meta`.
    meta: dict[str, object] = field(default_factory=dict)


@dataclass
class TurnResult:
    turn: str
    answer: str
    reason: str = "stop"
    tool_calls: int = 0
    tokens: int = 0
    # Which ceiling ended the turn when `reason == "budget"`: tokens,
    # tool_calls, or wall_s. The wire says which limit was hit so a client
    # does not report a token overrun for a tool-call stop.
    budget_kind: str = ""
    # The turn's own messages -- the prompt, the assistant's calls, the tool
    # results, the answer -- so a caller that keeps a conversation across turns
    # can hand them back as `messages=` on the next run (docs/05: one session,
    # one conversation). After a compaction this is the compacted form.
    history: list[dict[str, object]] = field(default_factory=list)
    # Token usage summed over every model call in the turn: the prompt /
    # completion / cache split the footer reports (pi's up/down/read/write).
    usage: Usage = field(default_factory=Usage)


@dataclass
class Loop:
    journal: Journal
    provider: Provider
    clock: Clock
    execute: Execution
    budget: Budget
    tools: list[dict[str, object]] = field(default_factory=list)
    system: str = ""
    # Where streamed text fragments go. None means the provider answers in one
    # piece; the journal always gets the assembled answer from turn.end.
    delta_sink: Callable[[str], None] | None = None
    # pi's thinking level, handed to the provider as reasoning effort ("" is
    # the endpoint's default; the server sets it from /thinking).
    reasoning_effort: str = ""
    # Where the model's reasoning fragments go, when the endpoint sends them.
    # Separate from delta_sink so a client can show the trace without mixing
    # it into the answer text.
    thinking_sink: Callable[[str], None] | None = None
    # Cancel is a flag checked at the same points as the budget, not a signal
    # that kills the process: the turn still closes with a reason in the
    # journal, so history has no turn hanging open.
    cancelled: Callable[[], bool] | None = None
    # Called once per turn when present. A prompt rebuilt between the model
    # calls of one turn shifts the frame under the model mid-task.
    prompt_builder: Callable[[], str] | None = None
    # How many times a provider error is retried inside one turn. 0 means a
    # failed turn is final; every retry is recorded as `provider.retry`.
    retries: int = 0
    # Providers to try, in order, when the active one fails before any text
    # was streamed (docs/05). A failover is recorded as `provider.fallback`.
    fallbacks: list[Provider] = field(default_factory=list)
    # The window compaction has to stay ahead of, in tokens. 0 turns compaction
    # off: a caller that was handed no window number did not ask for it.
    window_tokens: int = 0
    # Whether the session has read data from outside the machine. A summary
    # built from a tainted history is wrapped like the tainted result it came
    # from, so compaction does not launder provenance.
    tainted: Callable[[], bool] | None = None
    # How many times the same (call, result) pair may repeat in one turn before
    # the turn ends as loop_detected (harness.repeat_limit, default 3).
    repeat_limit: int = 3
    # Concurrent read-only tool calls in one assistant message; 0 or 1 keeps
    # strictly sequential order (harness.parallel_tools).
    parallel_workers: int = 0
    # Called once after turn.end with the finished TurnResult (hooks.after_turn).
    # The attention is observational: the callback must not raise.
    post_turn: Callable[[TurnResult], None] | None = None
    # Named lifecycle events (docs/22): observational only, never a decision.
    # None keeps a loop built without a bus silent.
    bus: EventBus | None = None

    def _cancelled(self) -> bool:
        return self.cancelled is not None and self.cancelled()

    def _emit(self, event: str, payload: dict[str, object]) -> None:
        """Emit one lifecycle event; a failing hook never breaks a turn."""
        if self.bus is None:
            return
        try:
            self.bus.emit(event, {"session": self.journal.session, **payload})
        except Exception:  # noqa: BLE001 - observation must not stop the turn
            return

    def _discover_tools(self, outcome: ToolOutcome) -> None:
        """Append tools a `tool_search` result named to the wire list.

        The model can only call what is on the wire; discovery adds each
        matched declaration once, so a second search for the same name is a
        no-op and the tool list stays in a stable order.
        """
        from kraken.tools import by_name

        names = outcome.meta.get("tools") if outcome.meta else None
        if not isinstance(names, (list, tuple)):
            return
        known: set[str] = set()
        for tool in self.tools:
            function = tool.get("function") if isinstance(tool, dict) else None
            if isinstance(function, dict):
                name = function.get("name")
                if isinstance(name, str):
                    known.add(name)
        for name in names:
            if not isinstance(name, str) or not name or name in known:
                continue
            try:
                spec = by_name(name)
            except KeyError:
                continue
            self.tools.append(spec.wire())
            known.add(name)

    def run(
        self,
        prompt: str,
        messages: list[dict[str, object]] | None = None,
        parent_turn: str | None = None,
        turn: str | None = None,
        images: list[str] | None = None,
    ) -> TurnResult:
        """Run one turn to completion and close it with exactly one turn.end.

        `parent_turn` is the assigner's turn id for a delegated turn, or None
        for a turn the user started. It is recorded on turn.start, which is what
        the lineage walk reads. `turn` lets a caller that already announced the
        turn id use the same one in the journal; it defaults to a fresh id.
        """
        started_ms = self.clock.now_ms()
        self.budget.start(started_ms)
        usage = Usage()
        turn = turn or new_id(started_ms)
        interrupted = recover_interrupted(self.journal)
        history: list[dict[str, object]] = [dict(message) for message in (messages or [])]
        if interrupted:
            history.append(_assistant_message(Reply(text="", tool_calls=interrupted)))
            history.extend(
                {
                    "role": "tool",
                    "tool_call_id": call.id,
                    "content": (
                        "[error: interrupted] previous tool outcome is unknown; "
                        "inspect side effects before retrying"
                    ),
                }
                for call in interrupted
            )
        content: object = prompt
        if images:
            from kraken import images as images_mod

            content = images_mod.content_parts(prompt, list(images))
        history.append({"role": "user", "content": content})

        self.journal.append(
            "turn.start",
            {"turn": turn, "parent_turn": parent_turn, "prompt": prompt},
        )
        self._emit(
            "UserPromptSubmit",
            {"turn": turn, "parent_turn": parent_turn, "prompt": prompt},
        )
        # Context is built once per turn from the system prompt in force when the
        # turn began; joining the turn later must not change it.
        # Built once, here, and reused for every request in this turn.
        system = self.prompt_builder() if self.prompt_builder is not None else self.system
        seen_calls: dict[str, int] = {}
        seen_results: dict[str, int] = {}
        recent_results: list[str] = []
        answer = ""
        reason = "stop"
        budget_kind = ""

        try:
            while True:
                if self._cancelled():
                    reason = "cancelled"
                    self.journal.append("turn.cancelled", {"turn": turn})
                    break
                spent = self.budget.exceeded(self.clock.now_ms())
                if spent is not None:
                    reason = "budget"
                    budget_kind = spent
                    self.journal.append("budget.exhausted", {"kind": spent, "turn": turn})
                    break

                history = self._maybe_compact(history, system, turn)
                context = build_context(history, self.tools, system)
                request = CompletionRequest(
                    messages=context.as_messages(),
                    tools=context.tools,
                    reasoning_effort=self.reasoning_effort,
                )
                chain = [self.provider, *self.fallbacks]
                index = 0
                attempt = 0
                while True:
                    # Text that already reached the client cannot be unsaid: a
                    # retry after a fragment would print the answer twice.
                    streamed = {"text": False}

                    def sink(chunk: str, seen: dict[str, bool] = streamed) -> None:
                        seen["text"] = True
                        if self.delta_sink is not None:
                            self.delta_sink(chunk)

                    try:
                        reply = collect(
                            _forward(
                                chain[index].stream(request),
                                sink if self.delta_sink is not None else None,
                                self.thinking_sink,
                            )
                        )
                        break
                    except ProviderError as error:
                        if self._cancelled():
                            # A cancel closed the socket under this read: the
                            # turn is cancelled, not a provider failure. No
                            # retry, no fallback, no provider.error record.
                            reason = "cancelled"
                            self.journal.append("turn.cancelled", {"turn": turn})
                            break
                        limit = getattr(chain[index], "retries", None)
                        if not isinstance(limit, int):
                            limit = self.retries
                        if limit > attempt and not streamed["text"]:
                            attempt += 1
                            self.journal.append(
                                "provider.retry",
                                {
                                    "attempt": attempt,
                                    "turn": turn,
                                    "provider": _provider_name(chain[index]),
                                    "message": str(error),
                                    "status": error.status,
                                    "body": error.body,
                                },
                            )
                            continue
                        # Failover before giving up: only when nothing was
                        # streamed (a half-printed answer cannot be retracted)
                        # and another provider is configured. The switch is
                        # kept for the rest of the session, so a dead primary
                        # is not dialled again on every turn.
                        if not streamed["text"] and index + 1 < len(chain):
                            self.journal.append(
                                "provider.fallback",
                                {
                                    "from": _provider_name(chain[index]),
                                    "to": _provider_name(chain[index + 1]),
                                    "reason": str(error),
                                    "status": error.status,
                                    "turn": turn,
                                },
                            )
                            index += 1
                            attempt = 0
                            self.provider = chain[index]
                            self.fallbacks = chain[index + 1 :]
                            continue
                        # The provider's own words go to the journal unedited.
                        # Adding a "sorry" around them is a filter with steps.
                        self.journal.append(
                            "provider.error",
                            {
                                "provider": _provider_name(chain[index]),
                                "message": str(error),
                                "body": error.body,
                                "turn": turn,
                            },
                        )
                        reason = "provider_error"
                        answer = str(error)
                        break
                if reason in ("provider_error", "cancelled"):
                    break

                self.budget.tokens += reply.usage.total_tokens
                usage = Usage(
                    prompt_tokens=usage.prompt_tokens + reply.usage.prompt_tokens,
                    completion_tokens=usage.completion_tokens + reply.usage.completion_tokens,
                    cache_read_tokens=usage.cache_read_tokens + reply.usage.cache_read_tokens,
                    cache_write_tokens=usage.cache_write_tokens + reply.usage.cache_write_tokens,
                )
                # A cancel that arrived while the model was answering is
                # still honoured before the answer becomes history or a tool
                # runs: the person asked to stop, not to stop after the next
                # side effect.
                if self._cancelled():
                    reason = "cancelled"
                    self.journal.append("turn.cancelled", {"turn": turn})
                    break
                if not reply.tool_calls:
                    answer = reply.text
                    # The answer is part of the conversation this turn hands
                    # back (TurnResult.history): the next prompt has to see it.
                    if reply.text:
                        history.append({"role": "assistant", "content": reply.text})
                    break

                history.append(_assistant_message(reply))
                for batch in self._batches(list(reply.tool_calls)):
                    if self._cancelled():
                        reason = "cancelled"
                        self.journal.append("turn.cancelled", {"turn": turn})
                        break
                    if len(batch) == 1:
                        outcomes = [self.execute(batch[0])]
                    else:
                        outcomes = self._execute_parallel(batch)
                    for call, outcome in zip(batch, outcomes):
                        if self._cancelled():
                            reason = "cancelled"
                            self.journal.append("turn.cancelled", {"turn": turn})
                            break
                        if call.name == "tool_search" and outcome.ok:
                            self._discover_tools(outcome)
                        signature = _signature(call)
                        count = seen_calls.get(signature, 0) + 1
                        seen_calls[signature] = count

                        self.budget.tool_calls += 1
                        # The call record belongs to the harness (docs/15-solid.md:
                        # loop decides order, harness writes what happened). Writing
                        # it here as well put two `tool.call` records in the journal
                        # for one call, and the second one lacked the risk field --
                        # so a replay could not tell which record was the real one.
                        #
                        # Loop detection is keyed on (args, result hash): an
                        # identical call that returns a different answer is
                        # progress, and an alternating A,B,A,B is a loop even
                        # though no single call repeats three times.
                        result_key = signature + "\x00" + hashlib.sha256(
                            outcome.text.encode("utf-8", "replace")
                        ).hexdigest()
                        same = seen_results.get(result_key, 0) + 1
                        seen_results[result_key] = same
                        recent_results.append(result_key)
                        if same >= max(1, self.repeat_limit):
                            self.journal.append(
                                "tool.repeated",
                                {"name": call.name, "count": same, "turn": turn},
                            )
                            reason = "loop_detected"
                            break
                        if (
                            len(recent_results) >= 4
                            and recent_results[-4] == recent_results[-2]
                            and recent_results[-3] == recent_results[-1]
                            and recent_results[-4] != recent_results[-3]
                        ):
                            self.journal.append(
                                "tool.repeated",
                                {"name": call.name, "turn": turn, "pattern": "abab"},
                            )
                            reason = "loop_detected"
                            break
                        if count > 1:
                            outcome_text = (
                                f"{outcome.text}\n\n[repeated call: {call.name} with identical "
                                f"arguments, occurrence {count} in this turn]"
                            )
                        else:
                            outcome_text = outcome.text
                        history.append(
                            {
                                "role": "tool",
                                "tool_call_id": call.id,
                                "content": outcome_text,
                            }
                        )
                    if reason in ("loop_detected", "cancelled"):
                        break
                if reason == "loop_detected":
                    break
                if reason == "cancelled":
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
                "prompt_tokens": usage.prompt_tokens,
                "completion_tokens": usage.completion_tokens,
                "cache_read_tokens": usage.cache_read_tokens,
                "cache_write_tokens": usage.cache_write_tokens,
            },
        )
        stop_event = (
            "Interrupt"
            if reason == "cancelled"
            else "Stop"
            if reason == "stop"
            else "StopFailure"
        )
        self._emit(
            stop_event,
            {
                "turn": turn,
                "reason": reason,
                "tokens": self.budget.tokens,
                "tool_calls": self.budget.tool_calls,
                "ms": elapsed,
            },
        )
        result = TurnResult(
            turn=turn,
            answer=answer,
            reason=reason,
            tool_calls=self.budget.tool_calls,
            tokens=self.budget.tokens,
            budget_kind=budget_kind,
            history=[dict(message) for message in history],
            usage=usage,
        )
        if self.post_turn is not None:
            self.post_turn(result)
        return result


    def _batches(self, calls: list[ToolCall]) -> list[list[ToolCall]]:
        """Group consecutive read-only calls for parallel execution when enabled.

        A call that is not batchable stays in its own one-call batch, in the
        original order, so the sequential path is byte-for-byte the old one.
        """
        if self.parallel_workers < 2 or len(calls) < 2:
            return [[call] for call in calls]
        can = getattr(self.execute, "batchable", None)
        if not callable(can):
            return [[call] for call in calls]
        batches: list[list[ToolCall]] = []
        run: list[ToolCall] = []
        for call in calls:
            if can(call):
                run.append(call)
                continue
            if run:
                batches.append(run)
                run = []
            batches.append([call])
        if run:
            batches.append(run)
        return batches

    def _execute_parallel(self, batch: list[ToolCall]) -> list[ToolOutcome]:
        runner = getattr(self.execute, "execute_many", None)
        if not callable(runner):
            return [self.execute(call) for call in batch]
        results: list[ToolOutcome] = runner(batch, workers=self.parallel_workers)
        return results

    def _maybe_compact(
        self,
        history: list[dict[str, object]],
        system: str,
        turn: str,
    ) -> list[dict[str, object]]:
        """Compact the history once it passes 80% of the window.

        The raw messages stay in the journal; what the model sees next is a
        structured digest plus the newest exchange. The record carries the
        estimate before and after so a shrinking context is auditable.
        """
        if self.window_tokens <= 0 or len(history) <= KEEP_RECENT + 1:
            return history
        before = estimate_tokens(history, system, self.tools)
        if not needs_compaction(before, self.window_tokens):
            return history
        tainted = bool(self.tainted()) if self.tainted is not None else False
        self._emit("PreCompact", {"turn": turn, "before": before, "tainted": tainted})
        compacted, _summary = compact(history, tainted=tainted)
        after = estimate_tokens(compacted, system, self.tools)
        self.journal.append(
            "context.compact",
            {
                "turn": turn,
                "before": before,
                "after": after,
                "dropped": len(history) - KEEP_RECENT,
                "tainted": tainted,
            },
        )
        self._emit("PostCompact", {"turn": turn, "before": before, "after": after})
        return compacted


def recover_interrupted(journal: Journal) -> list[ToolCall]:
    """Close calls whose outcome was lost with the process that ran them."""
    pending: dict[str, ToolCall] = {}
    for record in journal.read_all():
        call_id = record.payload.get("call_id")
        if not isinstance(call_id, str):
            continue
        if record.kind == "tool.call":
            name = record.payload.get("name")
            arguments = record.payload.get("arguments")
            pending[call_id] = ToolCall(
                id=call_id,
                name=name if isinstance(name, str) else "unknown",
                arguments=cast(dict[str, object], arguments)
                if isinstance(arguments, dict)
                else {},
            )
        elif record.kind in {"tool.result", "tool.error", "tool.skipped"}:
            pending.pop(call_id, None)
    interrupted = list(pending.values())
    for call in interrupted:
        journal.append(
            "tool.error",
            {
                "call_id": call.id,
                "name": call.name,
                "class": "interrupted",
                "error": "interrupted",
            },
        )
    return interrupted


def _forward(
    events: Iterator[ProviderEvent],
    sink: Callable[[str], None] | None,
    thinking_sink: Callable[[str], None] | None = None,
) -> Iterator[ProviderEvent]:
    """Pass text deltas to the client while the stream is read for the reply.

    The journal records the assembled answer from `collect`; the sink only sees
    what has arrived so far. A sink that fails is the client's error and is not
    caught here -- journaling it as a provider failure would put the model's
    name on a bug it did not cause.

    Reasoning fragments take the same path to `thinking_sink` so the client can
    show the trace on its own channel instead of inside the answer.
    """
    for event in events:
        if isinstance(event, TextDelta):
            if sink is not None:
                sink(event.text)
        elif isinstance(event, ThinkingDelta):
            if thinking_sink is not None:
                thinking_sink(event.text)
        yield event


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
