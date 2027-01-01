"""The wire contract, parsed back from text the way a client would see it.

allow-non-ascii: the CJK and accented characters in the unicode test are the
payload under test, not prose. A wire layer that mangles them mangles names.

These tests deliberately never touch `Event.fields` directly for shape
assertions. They serialise, parse, and check keys -- because the bug docs/04-wire.md
describes is a client agreeing with itself about a shape the engine never sends.
"""

from __future__ import annotations

import json

import pytest

from kraken import wire


def roundtrip(evt: wire.Event) -> dict[str, object]:
    line = evt.to_json()
    assert "\n" not in line, "an event must be exactly one line"
    return json.loads(line)


def test_ready_carries_version_model_and_session() -> None:
    parsed = roundtrip(wire.ready("0.1.0", "gatekey-unlimited-deepseek-v4.1-flash", "s1"))
    assert parsed == {
        "t": "ready",
        "version": "0.1.0",
        "model": "gatekey-unlimited-deepseek-v4.1-flash",
        "session": "s1",
        "approval": "ask",
        "isolation": "none",
    }
    # The status line reads these; they are on the wire, not left for the
    # client to guess from a config it cannot see.
    explicit = roundtrip(wire.ready("0.1.0", "m", "s1", approval="auto", isolation="user"))
    assert explicit["approval"] == "auto"
    assert explicit["isolation"] == "user"


def test_turn_start_records_a_null_parent_for_a_user_turn() -> None:
    parsed = roundtrip(wire.turn_start("t1", "hello"))
    assert parsed["parent_turn"] is None
    assert parsed["turn"] == "t1"
    assert parsed["prompt"] == "hello"


def test_turn_start_records_the_assigners_turn_when_delegated() -> None:
    parsed = roundtrip(wire.turn_start("t2", "sub", parent_turn="t1"))
    assert parsed["parent_turn"] == "t1"


def test_tool_call_carries_everything_a_client_draws() -> None:
    parsed = roundtrip(wire.tool_call("t1", "c1", "shell", "ls -la", "exec"))
    assert parsed["t"] == "tool.call"
    assert parsed["call_id"] == "c1"
    assert parsed["name"] == "shell"
    assert parsed["summary"] == "ls -la"
    assert parsed["risk"] == "exec"


def test_tool_result_and_turn_end_are_distinguishable_by_key_not_guess() -> None:
    result = roundtrip(wire.tool_result("c1", True, "out", 42))
    end = roundtrip(wire.turn_end("t1", "answer", 1830))
    assert (result["t"], end["t"]) == ("tool.result", "turn.end")
    # A client that reads `text` for either will fail loudly here rather than
    # render an empty panel for one of them.
    assert "text" in result and "answer" in end


def test_delta_carries_an_optional_channel() -> None:
    thinking = roundtrip(wire.delta("t1", "weigh it", channel="reasoning"))
    assert thinking == {
        "t": "delta",
        "turn": "t1",
        "text": "weigh it",
        "channel": "reasoning",
    }
    plain = roundtrip(wire.delta("t1", "answer"))
    assert "channel" not in plain


def test_delta_preserves_unicode_and_does_not_escape_it() -> None:
    line = wire.delta("t1", "漢字 émoji 🐙").to_json()
    assert "漢字" in line, "ensure_ascii=False keeps the wire readable"
    assert roundtrip(wire.delta("t1", "漢字"))["text"] == "漢字"


def test_error_always_carries_where_and_fatal() -> None:
    parsed = roundtrip(wire.error("provider", "upstream 502", "detail", fatal=False))
    assert parsed["where"] == "provider"
    assert parsed["fatal"] is False


def test_slash_result_carries_stdout_as_a_string_not_an_object() -> None:
    # Rule 1. The payload is text; the client parses it. Serialising an object
    # here is how the "delete never worked but tests passed" bug happened.
    parsed = roundtrip(wire.slash_result(True, 0, stdout='[{"id":"s1"}]'))
    assert isinstance(parsed["stdout"], str)
    assert json.loads(parsed["stdout"]) == [{"id": "s1"}]


@pytest.mark.parametrize(
    "kind",
    ["prompt", "slash", "approval", "cancel", "shutdown"],
)
def test_every_client_kind_parses(kind: str) -> None:
    request = wire.parse_request(json.dumps({"t": kind, "x": 1}))
    assert request.t == kind
    assert request.fields == {"x": 1}


def test_unknown_request_kind_is_refused_with_the_name_in_the_message() -> None:
    with pytest.raises(wire.WireError) as caught:
        wire.parse_request('{"t":"promt"}')
    assert "promt" in str(caught.value)


def test_malformed_lines_are_refused_not_ignored() -> None:
    for line in ("", "   ", "not json", "[1,2]", '{"x":1}', '{"t":1}'):
        with pytest.raises(wire.WireError):
            wire.parse_request(line)


def test_an_event_never_contains_a_newline_even_with_embedded_text() -> None:
    # Multi-line tool output reaches the wire constantly. One event with a raw
    # newline desynchronises the whole stream.
    line = wire.tool_result("c1", True, "line one\nline two", 5).to_json()
    assert "\n" not in line
    assert json.loads(line)["text"] == "line one\nline two"


def test_budget_event_names_the_ceiling_it_reached() -> None:
    # `event()` takes `kind` as its own parameter, so building this event
    # through it raised TypeError at the moment a turn went over budget.
    parsed = roundtrip(wire.budget("tool_calls", 3, 3))
    assert parsed == {
        "t": "budget",
        "kind": "tool_calls",
        "count": 3,
        "limit": 3,
        "remaining": 0,
    }
    # Remaining is clamped at zero: a stop past the ceiling is still "none left",
    # never a negative number a status line would print as credit.
    assert roundtrip(wire.budget("tokens", 1200, 1000))["remaining"] == 0
    assert roundtrip(wire.budget("tokens", 120, 1000))["remaining"] == 880


def test_turn_end_carries_the_reason_that_stopped_it() -> None:
    # A client that keeps streaming text needs to know a cancelled turn's
    # fragment is not the answer; the default keeps old callers honest.
    default = json.loads(wire.turn_end("t1", "done", 12).to_json())
    assert default["reason"] == "stop"
    cancelled = json.loads(wire.turn_end("t1", "", 12, reason="cancelled").to_json())
    assert cancelled["reason"] == "cancelled"


def test_taint_event_names_the_tool_and_the_clear_carries_no_tool() -> None:
    tainted = json.loads(wire.taint(True, "fetch", "c3").to_json())
    assert tainted == {"t": "taint", "on": True, "tool": "fetch", "call_id": "c3"}
    cleared = json.loads(wire.taint(False).to_json())
    assert cleared["on"] is False
    assert cleared["tool"] == ""
    assert cleared["call_id"] == ""


def test_an_approval_request_names_the_timeout_the_engine_enforces() -> None:
    event = wire.approval_request("c1", "write x", "outside_workspace", timeout_s=300)
    assert event.fields["timeout_s"] == 300
    without = wire.approval_request("c1", "write x", "outside_workspace")
    assert "timeout_s" not in without.fields


def test_turn_end_reports_usage_only_when_there_is_some() -> None:
    plain = wire.turn_end("t1", "hi", 5)
    assert plain.fields == {"turn": "t1", "answer": "hi", "ms": 5, "reason": "stop"}
    rich = wire.turn_end(
        "t1",
        "hi",
        5,
        prompt_tokens=10,
        completion_tokens=3,
        cache_read_tokens=4,
        cache_write_tokens=1,
        tool_calls=2,
    )
    assert rich.fields["prompt_tokens"] == 10
    assert rich.fields["completion_tokens"] == 3
    assert rich.fields["cache_read_tokens"] == 4
    assert rich.fields["cache_write_tokens"] == 1
    assert rich.fields["tool_calls"] == 2


def test_ready_carries_cost_rates_only_when_set() -> None:
    plain = wire.ready("1.0", "m", "s1")
    assert "cost_input_per_m" not in plain.fields
    priced = wire.ready("1.0", "m", "s1", cost_input_per_m=3.0, cost_output_per_m=15.0)
    assert priced.fields["cost_input_per_m"] == 3.0
    assert priced.fields["cost_output_per_m"] == 15.0
