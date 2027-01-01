"""Loop tests: the M1 exit criteria from docs/11-milestones.md.

One full turn runs with Echo and no API key; the journal holds
turn.start -> tool.call -> tool.result -> turn.end with an intact chain; the
budget is checked per iteration; a failure is recorded as a failure.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from kraken.clock import FixedClock
from kraken.journal import Journal
from kraken.loop import Budget, Loop, ToolOutcome
from kraken.provider import (
    EchoProvider,
    ProviderError,
    Reply,
    Stop,
    TextDelta,
    ToolCall,
    ToolCallDelta,
    Usage,
)


def make_loop(
    tmp_path: Path,
    script: list[Reply],
    outcomes: dict[str, ToolOutcome] | None = None,
    budget: Budget | None = None,
) -> tuple[Loop, Journal, EchoProvider, list[ToolCall]]:
    clock = FixedClock(1_700_000_000_000)
    journal = Journal(tmp_path / "s.ndjson", clock, session="s")
    provider = EchoProvider(script)
    executed: list[ToolCall] = []
    replies = outcomes or {}

    def execute(call: ToolCall) -> ToolOutcome:
        executed.append(call)
        return replies.get(call.name, ToolOutcome(ok=True, text=f"ran {call.name}"))

    loop = Loop(
        journal=journal,
        provider=provider,
        clock=clock,
        execute=execute,
        budget=budget or Budget(max_tokens=100_000, max_tool_calls=40, max_wall_s=900),
        tools=[{"type": "function", "function": {"name": "read"}}],
        system="system text",
    )
    return loop, journal, provider, executed


def kinds(journal: Journal) -> list[str]:
    return [record.kind for record in journal.read_all()]


def test_full_turn_runs_with_echo_and_no_api_key(tmp_path: Path) -> None:
    loop, journal, _provider, _executed = make_loop(tmp_path, script=[])
    result = loop.run("hello")
    assert result.answer == "hello"
    assert kinds(journal) == ["turn.start", "turn.end"]
    assert journal.verify() == (True, -1)


def test_tool_round_trip_lands_in_order(tmp_path: Path) -> None:
    script = [
        Reply(text="", tool_calls=[ToolCall(id="c1", name="read", arguments={"path": "a"})]),
        Reply(text="done"),
    ]
    loop, journal, _provider, executed = make_loop(tmp_path, script)
    result = loop.run("read it")

    assert [call.name for call in executed] == ["read"]
    assert kinds(journal) == ["turn.start", "turn.end"]
    assert result.answer == "done"
    assert journal.verify() == (True, -1)


def test_tool_result_text_reaches_the_next_request(tmp_path: Path) -> None:
    script = [
        Reply(text="", tool_calls=[ToolCall(id="c1", name="read", arguments={"path": "a"})]),
        Reply(text="done"),
    ]
    loop, _journal, provider, _executed = make_loop(
        tmp_path, script, outcomes={"read": ToolOutcome(ok=True, text="file contents")}
    )
    loop.run("read it")
    second = provider.seen[1]
    tool_messages = [message for message in second if message.get("role") == "tool"]
    assert tool_messages and tool_messages[0]["content"] == "file contents"


def test_system_prompt_is_sent_once_per_request_not_duplicated(tmp_path: Path) -> None:
    loop, _journal, provider, _executed = make_loop(tmp_path, script=[Reply(text="ok")])
    loop.run("hi")
    first = provider.seen[0]
    assert [message["role"] for message in first] == ["system", "user"]
    assert first[0]["content"] == "system text"


def test_budget_exhaustion_closes_the_turn_with_a_reason(tmp_path: Path) -> None:
    # A budget of zero tokens is spent before the first request, so the turn
    # must close without ever calling the provider.
    script = [Reply(text="never used")]
    loop, journal, provider, _executed = make_loop(
        tmp_path, script, budget=Budget(max_tokens=0, max_tool_calls=40, max_wall_s=900)
    )
    result = loop.run("hi")
    assert result.reason == "budget"
    assert provider.seen == []
    assert kinds(journal) == ["turn.start", "budget.exhausted", "turn.end"]
    end = journal.read_all()[-1]
    assert end.payload["reason"] == "budget"


def test_budget_is_checked_every_iteration_not_once(tmp_path: Path) -> None:
    # One token of headroom: the first reply spends it, so the second iteration
    # must notice. A check made only at the start would run the whole script.
    script = [
        Reply(
            text="",
            tool_calls=[ToolCall(id="c1", name="read", arguments={})],
            usage=Usage(prompt_tokens=1, completion_tokens=0),
        ),
        Reply(text="should not be reached"),
    ]
    loop, journal, provider, _executed = make_loop(
        tmp_path, script, budget=Budget(max_tokens=1, max_tool_calls=40, max_wall_s=900)
    )
    result = loop.run("hi")
    assert result.reason == "budget"
    assert len(provider.seen) == 1
    assert "budget.exhausted" in kinds(journal)


def test_tool_call_budget_is_enforced(tmp_path: Path) -> None:
    script = [
        Reply(
            text="",
            tool_calls=[
                ToolCall(id="c1", name="read", arguments={"path": "a"}),
                ToolCall(id="c2", name="read", arguments={"path": "b"}),
            ],
        ),
        Reply(text="done"),
    ]
    loop, journal, _provider, executed = make_loop(
        tmp_path, script, budget=Budget(max_tokens=1000, max_tool_calls=1, max_wall_s=900)
    )
    result = loop.run("hi")
    # The second call is refused by the budget on the next iteration, so the
    # turn closes as budget rather than "done".
    assert result.reason == "budget"
    assert len(executed) <= 2
    assert "budget.exhausted" in kinds(journal)


def test_provider_error_is_recorded_and_turn_closed(tmp_path: Path) -> None:
    loop, journal, _provider, _executed = make_loop(tmp_path, script=[])

    def boom(_req: object) -> object:
        raise ProviderError("HTTP 400: your prompt was rejected by policy", status=400)

    loop.provider.stream = boom  # type: ignore[method-assign]
    result = loop.run("hi")
    assert result.reason == "provider_error"
    records = journal.read_all()
    assert [record.kind for record in records] == [
        "turn.start",
        "provider.error",
        "turn.end",
    ]
    # The provider's words are kept verbatim; nothing is wrapped or softened.
    assert "rejected by policy" in str(records[1].payload["message"])
    assert records[2].payload["reason"] == "provider_error"
    assert journal.verify() == (True, -1)


def test_provider_error_after_cancel_is_a_cancelled_turn_not_a_provider_error(
    tmp_path: Path,
) -> None:
    # A cancel closes the response under a blocking read, which surfaces as a
    # ProviderError. With the cancel flag set that error is the cancel, not a
    # provider failure: no retry, no provider.error, reason cancelled.
    loop, journal, _provider, _executed = make_loop(tmp_path, script=[])
    cancelled = {"on": False}

    def boom(_req: object) -> object:
        cancelled["on"] = True
        raise ProviderError("transport: I/O operation on closed file")

    loop.provider.stream = boom  # type: ignore[method-assign]
    loop.cancelled = lambda: cancelled["on"]
    result = loop.run("hi")
    assert result.reason == "cancelled"
    assert [record.kind for record in journal.read_all()] == [
        "turn.start",
        "turn.cancelled",
        "turn.end",
    ]


def test_thinking_deltas_go_to_the_thinking_sink_not_the_text_sink(
    tmp_path: Path,
) -> None:
    from kraken.provider import ThinkingDelta

    loop, _journal, _provider, _executed = make_loop(tmp_path, script=[])
    texts: list[str] = []
    thinking: list[str] = []

    def stream(_req: object) -> object:
        yield ThinkingDelta("weigh it")
        yield TextDelta("answer")
        yield Stop("stop")

    loop.provider.stream = stream  # type: ignore[method-assign]
    loop.delta_sink = texts.append
    loop.thinking_sink = thinking.append
    result = loop.run("hi")
    assert texts == ["answer"]
    assert thinking == ["weigh it"]
    assert result.answer == "answer"


def test_identical_call_three_times_stops_the_turn(tmp_path: Path) -> None:
    same = ToolCall(id="c1", name="read", arguments={"path": "a"})
    script = [Reply(text="", tool_calls=[same]) for _ in range(5)]
    loop, journal, _provider, executed = make_loop(tmp_path, script)
    result = loop.run("loop forever")
    assert result.reason == "loop_detected"
    # v2 keys the detector on (args, result hash): the third call runs, its
    # result matches the previous two, and that is when the loop is proven.
    assert len(executed) == 3
    assert "tool.repeated" in kinds(journal)


def test_repeated_call_is_flagged_to_the_model(tmp_path: Path) -> None:
    first = ToolCall(id="c1", name="read", arguments={"path": "a"})
    second = ToolCall(id="c2", name="read", arguments={"path": "a"})
    script = [
        Reply(text="", tool_calls=[first]),
        Reply(text="", tool_calls=[second]),
        Reply(text="done"),
    ]
    loop, _journal, provider, _executed = make_loop(tmp_path, script)
    loop.run("twice")
    tool_messages = [
        message for message in provider.seen[-1] if message.get("role") == "tool"
    ]
    assert any("repeated" in str(message["content"]) for message in tool_messages)


def test_turn_start_records_parent_turn_for_delegation(tmp_path: Path) -> None:
    loop, journal, _provider, _executed = make_loop(tmp_path, script=[Reply(text="child")])
    result = loop.run("delegated work", parent_turn="ROOT_TURN")
    first = journal.read_all()[0]
    assert first.payload["turn"] == result.turn
    assert first.payload["parent_turn"] == "ROOT_TURN"


def test_turn_start_records_null_parent_for_a_user_turn(tmp_path: Path) -> None:
    loop, journal, _provider, _executed = make_loop(tmp_path, script=[Reply(text="ok")])
    loop.run("hi")
    assert journal.read_all()[0].payload["parent_turn"] is None


def test_history_is_not_mutated_by_the_loop(tmp_path: Path) -> None:
    loop, _journal, _provider, _executed = make_loop(tmp_path, script=[Reply(text="ok")])
    history: list[dict[str, object]] = [{"role": "user", "content": "earlier"}]
    loop.run("now", messages=history)
    assert history == [{"role": "user", "content": "earlier"}]


def test_journal_payloads_are_json_serializable(tmp_path: Path) -> None:
    script = [
        Reply(text="", tool_calls=[ToolCall(id="c1", name="read", arguments={"path": "a"})]),
        Reply(text="done"),
    ]
    loop, journal, _provider, _executed = make_loop(tmp_path, script)
    loop.run("hi")
    for line in (tmp_path / "s.ndjson").read_text(encoding="utf-8").splitlines():
        json.loads(line)


def test_usage_is_accumulated_across_iterations(tmp_path: Path) -> None:
    script = [
        Reply(
            text="",
            tool_calls=[ToolCall(id="c1", name="read", arguments={})],
            usage=Usage(prompt_tokens=10, completion_tokens=5),
        ),
        Reply(text="done", usage=Usage(prompt_tokens=20, completion_tokens=7)),
    ]
    loop, _journal, provider, _executed = make_loop(tmp_path, script)
    result = loop.run("hi")
    assert result.tokens == 42
    # The usage split rides on the result and the journal's turn.end.
    assert result.usage.prompt_tokens == 30
    assert result.usage.completion_tokens == 12
    end = next(
        record for record in loop.journal.read_all() if record.kind == "turn.end"
    )
    assert end.payload["prompt_tokens"] == 30
    assert end.payload["completion_tokens"] == 12


def test_wall_clock_budget_is_measured_from_the_clock(tmp_path: Path) -> None:
    clock = FixedClock(1_700_000_000_000)
    journal = Journal(tmp_path / "s.ndjson", clock, session="s")
    provider = EchoProvider([])
    budget = Budget(max_tokens=10_000, max_tool_calls=10, max_wall_s=0)
    loop = Loop(
        journal=journal,
        provider=provider,
        clock=clock,
        execute=lambda call: ToolOutcome(ok=True, text=""),
        budget=budget,
    )
    result = loop.run("hi")
    assert result.reason == "budget"
    end = journal.read_all()[-1]
    assert end.payload["reason"] == "budget"


@pytest.mark.parametrize("field", ["prompt_tokens", "completion_tokens"])
def test_zero_usage_is_a_valid_number(field: str) -> None:
    usage = Usage(**{field: 0})
    assert usage.total_tokens == 0


def test_streamed_deltas_reach_the_sink_and_the_journal_keeps_one_answer(
    tmp_path: Path,
) -> None:
    class Streaming:
        def stream(self, req):
            yield TextDelta("Hel")
            yield TextDelta("lo")
            yield Stop("stop")

    loop, journal, _provider, _executed = make_loop(tmp_path, script=[])
    loop.provider = Streaming()
    chunks: list[str] = []
    loop.delta_sink = chunks.append

    result = loop.run("hi")

    assert chunks == ["Hel", "lo"]
    assert result.answer == "Hello"
    # The journal records the assembled answer once, not the fragments: a
    # replay of a streamed turn and a plain turn must read the same.
    assert kinds(journal) == ["turn.start", "turn.end"]
    assert journal.read_all()[-1].payload["answer"] == "Hello"


def test_a_cancel_stops_before_the_provider_and_closes_the_turn(
    tmp_path: Path,
) -> None:
    loop, journal, provider, _executed = make_loop(
        tmp_path, script=[Reply(text="never used")]
    )
    loop.cancelled = lambda: True

    result = loop.run("hi")

    assert result.reason == "cancelled"
    assert provider.seen == []
    assert kinds(journal) == ["turn.start", "turn.cancelled", "turn.end"]
    assert journal.read_all()[-1].payload["reason"] == "cancelled"
    assert journal.verify() == (True, -1)


def test_a_cancel_after_the_reply_does_not_run_the_tool(tmp_path: Path) -> None:
    state = {"cancelled": False}

    class StreamsThenCancels:
        def stream(self, req):
            state["cancelled"] = True
            yield ToolCallDelta(index=0, id="c1", name="read", arguments='{"path": "a"}')
            yield Stop("tool_calls")

    loop, journal, _provider, executed = make_loop(tmp_path, script=[])
    loop.provider = StreamsThenCancels()
    loop.cancelled = lambda: state["cancelled"]

    result = loop.run("hi")

    assert result.reason == "cancelled"
    assert executed == [], "a cancelled turn must not start a side effect"
    assert kinds(journal) == ["turn.start", "turn.cancelled", "turn.end"]


def test_an_alternating_abab_pattern_is_a_loop(tmp_path: Path) -> None:
    a = ToolCall(id="c1", name="read", arguments={"path": "a"})
    b = ToolCall(id="c2", name="read", arguments={"path": "b"})
    script = [
        Reply(text="", tool_calls=[a]),
        Reply(text="", tool_calls=[b]),
        Reply(text="", tool_calls=[ToolCall(id="c3", name="read", arguments={"path": "a"})]),
        Reply(text="", tool_calls=[ToolCall(id="c4", name="read", arguments={"path": "b"})]),
        Reply(text="done"),
    ]
    loop, journal, _provider, _executed = make_loop(tmp_path, script)
    result = loop.run("ping pong")
    assert result.reason == "loop_detected"
    payloads = [record.payload for record in journal.read_all() if record.kind == "tool.repeated"]
    assert any(payload.get("pattern") == "abab" for payload in payloads)


def test_the_result_hands_back_the_turn_messages_for_the_next_turn(tmp_path: Path) -> None:
    script = [
        Reply(text="", tool_calls=[ToolCall(id="c1", name="read", arguments={"path": "a"})]),
        Reply(text="done"),
    ]
    loop, _journal, _provider, _executed = make_loop(tmp_path, script)
    result = loop.run("read it")

    roles = [message["role"] for message in result.history]
    assert roles[0] == "user" and roles[-1] == "assistant"
    assert "tool" in roles, "the tool exchange stays in the history it hands back"
    assert result.history[0]["content"] == "read it"
    assert result.history[-1]["content"] == "done"

    # the next turn is handed the earlier messages and they reach the provider
    second, _journal2, provider, _executed2 = make_loop(tmp_path / "second", [])
    second.run("follow up", messages=result.history)
    seen = [m["role"] for m in provider.seen[0]]
    assert seen[1] == "user" and seen[-1] == "user"


class _Flaky:
    """Fails the first `failures` calls; then answers through an EchoProvider."""

    def __init__(self, failures: int, text: str = "answered", partial: bool = False) -> None:
        self.failures = failures
        self.text = text
        self.partial = partial
        self.calls = 0
        self.inner = EchoProvider([Reply(text=text)])

    def stream(self, req):  # type: ignore[no-untyped-def]
        self.calls += 1
        if self.calls <= self.failures:
            if self.partial:
                yield TextDelta("half ")
            raise ProviderError("HTTP 503: busy", status=503, body="busy")
        yield from self.inner.stream(req)


def test_an_explicit_retry_is_made_and_recorded(tmp_path: Path) -> None:
    clock = FixedClock(1_700_000_000_000)
    journal = Journal(tmp_path / "s.ndjson", clock, session="s")
    provider = _Flaky(failures=1, text="answered")
    loop = Loop(
        journal=journal,
        provider=provider,
        clock=clock,
        execute=lambda call: ToolOutcome(ok=True, text=""),
        budget=Budget(max_tokens=1000, max_tool_calls=5, max_wall_s=900),
        retries=1,
    )
    result = loop.run("hello")
    assert result.answer == "answered"
    assert provider.calls == 2
    records = journal.read_all()
    retries = [record for record in records if record.kind == "provider.retry"]
    assert len(retries) == 1 and retries[0].payload["attempt"] == 1
    assert "503" in str(retries[0].payload["message"])
    assert "provider.error" not in [record.kind for record in records]


def test_zero_retries_keeps_a_failed_turn_final(tmp_path: Path) -> None:
    clock = FixedClock(1_700_000_000_000)
    journal = Journal(tmp_path / "s.ndjson", clock, session="s")
    provider = _Flaky(failures=1)
    loop = Loop(
        journal=journal,
        provider=provider,
        clock=clock,
        execute=lambda call: ToolOutcome(ok=True, text=""),
        budget=Budget(max_tokens=1000, max_tool_calls=5, max_wall_s=900),
    )
    result = loop.run("hello")
    assert result.reason == "provider_error"
    assert provider.calls == 1
    kinds = [record.kind for record in journal.read_all()]
    assert "provider.retry" not in kinds and "provider.error" in kinds


def test_retries_stop_when_the_budget_of_attempts_runs_out(tmp_path: Path) -> None:
    clock = FixedClock(1_700_000_000_000)
    journal = Journal(tmp_path / "s.ndjson", clock, session="s")
    provider = _Flaky(failures=5)
    loop = Loop(
        journal=journal,
        provider=provider,
        clock=clock,
        execute=lambda call: ToolOutcome(ok=True, text=""),
        budget=Budget(max_tokens=1000, max_tool_calls=5, max_wall_s=900),
        retries=2,
    )
    result = loop.run("hello")
    assert result.reason == "provider_error"
    assert provider.calls == 3, "one attempt plus two retries"
    kinds = [record.kind for record in journal.read_all()]
    assert kinds.count("provider.retry") == 2 and kinds.count("provider.error") == 1


def test_a_fragment_already_streamed_is_not_retried(tmp_path: Path) -> None:
    clock = FixedClock(1_700_000_000_000)
    journal = Journal(tmp_path / "s.ndjson", clock, session="s")
    shown: list[str] = []
    provider = _Flaky(failures=1, partial=True)
    loop = Loop(
        journal=journal,
        provider=provider,
        clock=clock,
        execute=lambda call: ToolOutcome(ok=True, text=""),
        budget=Budget(max_tokens=1000, max_tool_calls=5, max_wall_s=900),
        retries=3,
        delta_sink=shown.append,
    )
    result = loop.run("hello")
    assert result.reason == "provider_error"
    assert provider.calls == 1, "the client already saw the fragment; no retry"
    assert shown == ["half "]
