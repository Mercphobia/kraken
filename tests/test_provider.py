"""Provider tests: the interface, the implementations, and the wire-reading rules.

One interface: `stream(req) -> Iterator[ProviderEvent]`, assembled by `collect`.
No network here. `parse_completion` is tested against literal provider payloads,
which is the part that actually breaks: a provider that answers with `text`
instead of `message` is a different API, and guessing would hide it.
"""

from __future__ import annotations

import http.client
import json
import threading
import urllib.error
import urllib.request
from collections.abc import Iterator
from pathlib import Path

import pytest

from kraken.config import load_config
from kraken import net as kraken_net
from kraken.provider import (
    CompletionRequest,
    EchoProvider,
    OpenAIProvider,
    Provider,
    ProviderError,
    ProviderEvent,
    Reply,
    Stop,
    TextDelta,
    ThinkingDelta,
    ToolCall,
    ToolCallDelta,
    Usage,
    build_provider,
    collect,
    parse_completion,
)


def events_of(
    provider: Provider, messages: list[dict[str, object]]
) -> list[ProviderEvent]:
    return list(provider.stream(CompletionRequest(messages=messages)))


def reply_of(provider: Provider, messages: list[dict[str, object]]) -> Reply:
    return collect(provider.stream(CompletionRequest(messages=messages)))


def test_echo_streams_the_last_user_message_and_a_stop() -> None:
    provider = EchoProvider()
    events = events_of(
        provider, [{"role": "user", "content": "first"}, {"role": "user", "content": "second"}]
    )
    reply = collect(events)
    assert reply.text == "second"
    assert reply.usage.total_tokens == 0
    assert events[-1] == Stop("stop")


def test_echo_ignores_tool_messages_when_looking_for_the_prompt() -> None:
    provider = EchoProvider()
    reply = reply_of(
        provider,
        [
            {"role": "user", "content": "prompt"},
            {"role": "assistant", "content": ""},
            {"role": "tool", "content": "tool output"},
        ],
    )
    assert reply.text == "prompt"


def test_echo_script_is_consumed_in_order_then_falls_back() -> None:
    provider = EchoProvider([Reply(text="one"), Reply(text="two")])
    assert reply_of(provider, []).text == "one"
    assert reply_of(provider, []).text == "two"
    assert reply_of(provider, [{"role": "user", "content": "fallback"}]).text == "fallback"


def test_echo_records_what_it_was_sent() -> None:
    provider = EchoProvider()
    messages = [{"role": "user", "content": "hi"}]
    reply_of(provider, messages)
    messages[0]["content"] = "mutated"
    # The provider must see a copy; otherwise a caller's later edit rewrites
    # what the test believes was sent.
    assert provider.seen[0][0]["content"] == "hi"


def test_echo_tool_calls_arrive_as_deltas_that_collect_assembles() -> None:
    provider = EchoProvider(
        [Reply(text="", tool_calls=[ToolCall(id="c1", name="read", arguments={"path": "a"})])]
    )
    events = events_of(provider, [])
    assert any(isinstance(event, ToolCallDelta) for event in events)
    reply = collect(events)
    assert reply.tool_calls == [ToolCall(id="c1", name="read", arguments={"path": "a"})]


def test_collect_refuses_a_stream_without_a_stop() -> None:
    # A stream that just ends is a dropped connection, not a shorter answer.
    with pytest.raises(ProviderError) as error:
        collect([TextDelta("half")])
    assert "before the completion finished" in str(error.value)


def test_collect_refuses_an_unknown_event() -> None:
    with pytest.raises(ProviderError) as error:
        collect([object(), Stop("stop")])  # type: ignore[list-item]  # the point: a foreign event is refused, not guessed
    assert "unknown provider event" in str(error.value)


def test_parse_minimal_completion() -> None:
    reply = parse_completion({"choices": [{"message": {"content": "hello"}}]})
    assert reply.text == "hello"
    assert reply.tool_calls == []
    assert reply.stop_reason == "stop"


def test_parse_null_content_is_an_empty_string_with_tool_calls() -> None:
    reply = parse_completion(
        {
            "choices": [
                {
                    "message": {
                        "content": None,
                        "tool_calls": [
                            {
                                "id": "c1",
                                "function": {"name": "read", "arguments": '{"path": "a"}'},
                            }
                        ],
                    },
                    "finish_reason": "tool_calls",
                }
            ],
            "usage": {"prompt_tokens": 11, "completion_tokens": 3},
        }
    )
    assert reply.text == ""
    assert reply.tool_calls == [ToolCall(id="c1", name="read", arguments={"path": "a"})]
    assert reply.usage == Usage(prompt_tokens=11, completion_tokens=3)
    assert reply.stop_reason == "tool_calls"


def test_parse_accepts_object_arguments_too() -> None:
    reply = parse_completion(
        {
            "choices": [
                {"message": {"content": "", "tool_calls": [
                    {"id": "c", "function": {"name": "n", "arguments": {"k": 1}}}
                ]}}
            ]
        }
    )
    assert reply.tool_calls[0].arguments == {"k": 1}


def test_empty_argument_string_means_no_arguments() -> None:
    reply = parse_completion(
        {"choices": [{"message": {"content": "", "tool_calls": [
            {"id": "c", "function": {"name": "n", "arguments": ""}}
        ]}}]}
    )
    assert reply.tool_calls[0].arguments == {}


def test_unparseable_tool_arguments_raise_instead_of_running_empty() -> None:
    # Sending {} back would run the tool with arguments nobody wrote.
    with pytest.raises(ProviderError) as error:
        parse_completion(
            {"choices": [{"message": {"content": "", "tool_calls": [
                {"id": "c", "function": {"name": "n", "arguments": "{not json"}}
            ]}}]}
        )
    assert "arguments" in str(error.value)


def test_no_choices_is_an_error_not_an_empty_reply() -> None:
    with pytest.raises(ProviderError) as error:
        parse_completion({"choices": []}, raw='{"choices": []}')
    assert "no choices" in str(error.value)


def test_text_shaped_provider_is_refused_rather_than_guessed() -> None:
    with pytest.raises(ProviderError) as error:
        parse_completion({"choices": [{"text": "hello"}]})
    assert "message" in str(error.value)


def test_non_string_content_is_refused() -> None:
    with pytest.raises(ProviderError):
        parse_completion({"choices": [{"message": {"content": ["a", "b"]}}]})


def test_usage_absent_defaults_to_zero() -> None:
    reply = parse_completion({"choices": [{"message": {"content": "x"}}]})
    assert reply.usage.total_tokens == 0


def write_config(tmp_path: Path, body: str) -> Path:
    path = tmp_path / "config.toml"
    path.write_text(body, encoding="utf-8")
    return path


MINIMAL = """\
[provider]
base_url = "https://example.test/v1"
model = "test-model"
api_key_env = "KRAKEN_API_KEY"
timeout_s = 300
stream = false

[budget]
max_tokens_per_turn = 1000
max_tool_calls_per_turn = 10
max_wall_s_per_turn = 60
max_delegation_depth = 3

[harness]
approval = "ask"
approval_timeout_s = 300
taint = "on"
sandbox = false
journal_fsync = true

[tui]
theme = "dark"

[agent]
identity_file = "IDENTITY.md"
authority = "act"
style = "plain"
"""


def test_build_provider_returns_echo_when_asked_explicitly(tmp_path: Path) -> None:
    config = load_config(write_config(tmp_path, MINIMAL))
    assert isinstance(build_provider(config, {"KRAKEN_PROVIDER": "echo"}), EchoProvider)


def test_no_key_without_the_echo_flag_is_an_error_not_echo(tmp_path: Path) -> None:
    # Silently echoing the prompt back looks like a model that agrees with
    # everything, which is the worst possible failure mode to miss.
    config = load_config(write_config(tmp_path, MINIMAL))
    with pytest.raises(ProviderError):
        build_provider(config, {})


def test_build_provider_without_a_key_names_the_variable(tmp_path: Path) -> None:
    config = load_config(write_config(tmp_path, MINIMAL))
    with pytest.raises(ProviderError) as error:
        build_provider(config, {})
    assert "KRAKEN_API_KEY" in str(error.value)


def test_build_provider_uses_the_configured_env_name(tmp_path: Path) -> None:
    config = load_config(write_config(tmp_path, MINIMAL))
    provided = build_provider(config, {"KRAKEN_API_KEY": "sk-test"})
    assert isinstance(provided, OpenAIProvider)
    assert provided.timeout_s == 300


def test_missing_key_never_falls_back_to_echo(tmp_path: Path) -> None:
    # A silent fallback would make a misconfigured deployment look like a
    # working one, with every answer echoed back to the user.
    config = load_config(write_config(tmp_path, MINIMAL))
    with pytest.raises(ProviderError):
        build_provider(config, {"OTHER": "value"})


def test_a_non_object_completion_is_named_not_crashed() -> None:
    # `[]`, `"oops"`, `null`: valid JSON, not a completion. Calling `.get` on
    # them raised AttributeError instead of naming the provider's answer.
    for payload in ([], "oops", None, 7):
        with pytest.raises(ProviderError) as error:
            parse_completion(payload)
        assert "not an object" in str(error.value)


@pytest.mark.parametrize(
    "failure",
    [
        TimeoutError("timed out"),
        ConnectionResetError("connection reset"),
        http.client.IncompleteRead(b"partial"),
    ],
)
def test_transport_failures_become_provider_errors(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, failure: BaseException
) -> None:
    # A timeout, a reset, a truncated body: routine transport failures belong in
    # the journal as provider.error, not in a traceback that loses the turn.
    config = load_config(write_config(tmp_path, MINIMAL))
    provider = OpenAIProvider(config, "sk-test")

    def fail(*_args: object, **_kwargs: object) -> object:
        raise failure

    monkeypatch.setattr(kraken_net, "open_url", fail)
    with pytest.raises(ProviderError) as error:
        reply_of(provider, [{"role": "user", "content": "hi"}])
    assert str(error.value).startswith("transport: ")


def test_an_unexpected_network_exception_is_still_a_transport_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # A TLS stack can raise types outside the transport tuple (Termux's ssl
    # raised a ValueError out of the handshake -- the traceback that killed
    # the engine). One unhandled type must not escape stream(): everything
    # the opener raises on the way to a response is transport.
    config = load_config(write_config(tmp_path, MINIMAL))
    provider = OpenAIProvider(config, "sk-test")

    def fail(*_args: object, **_kwargs: object) -> object:
        raise ValueError("bad handshake")

    monkeypatch.setattr(kraken_net, "open_url", fail)
    with pytest.raises(ProviderError) as error:
        reply_of(provider, [{"role": "user", "content": "hi"}])
    assert str(error.value).startswith("transport: ")
    assert "ValueError" in str(error.value)
    assert "bad handshake" in str(error.value)


def test_abort_inflight_closes_the_response_under_a_blocked_read(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # A cancel arrives on the server's reader thread while the turn thread is
    # inside response.read(): the only way to stop that read before the
    # timeout is to close the response, which unwinds it as a transport error.
    from kraken.provider import abort_inflight

    config = load_config(write_config(tmp_path, MINIMAL))
    provider = OpenAIProvider(config, "sk-test")
    started = threading.Event()
    closed = threading.Event()

    class Blocking:
        def __enter__(self) -> "Blocking":
            return self

        def __exit__(self, *_args: object) -> bool:
            return False

        def close(self) -> None:
            closed.set()

        def read(self) -> bytes:
            started.set()
            assert closed.wait(5), "abort_inflight never closed the response"
            raise ValueError("I/O operation on closed file")

    monkeypatch.setattr(kraken_net, "open_url", lambda *_a, **_k: Blocking())
    caught: list[BaseException] = []

    def consume() -> None:
        try:
            reply_of(provider, [{"role": "user", "content": "hi"}])
        except BaseException as error:  # noqa: BLE001 - recording what the thread raised
            caught.append(error)

    worker = threading.Thread(target=consume)
    worker.start()
    assert started.wait(5)
    assert abort_inflight() >= 1
    worker.join(5)
    assert caught and isinstance(caught[0], ProviderError)
    assert str(caught[0]).startswith("transport: ")


def test_a_body_that_is_not_utf8_is_a_transport_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config = load_config(write_config(tmp_path, MINIMAL))
    provider = OpenAIProvider(config, "sk-test")

    class Body:
        def __enter__(self) -> "Body":
            return self

        def __exit__(self, *_args: object) -> bool:
            return False

        def read(self) -> bytes:
            return b"\xff\xfe"

    monkeypatch.setattr(kraken_net, "open_url", lambda *_args, **_kwargs: Body())
    with pytest.raises(ProviderError) as error:
        reply_of(provider, [{"role": "user", "content": "hi"}])
    assert "not UTF-8" in str(error.value)


STREAMING = MINIMAL.replace("stream = false", "stream = true")


class StreamBody:
    """What urlopen returns for an SSE response: iterable lines, no read."""

    def __init__(self, lines: list[bytes]) -> None:
        self.lines = lines

    def __enter__(self) -> "StreamBody":
        return self

    def __exit__(self, *_args: object) -> bool:
        return False

    def __iter__(self) -> Iterator[bytes]:
        return iter(self.lines)


def stream_provider(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, lines: list[bytes]
) -> tuple[OpenAIProvider, dict[str, object]]:
    config = load_config(write_config(tmp_path, STREAMING))
    provider = OpenAIProvider(config, "sk-test")
    captured: dict[str, object] = {}

    def open_request(request: object, timeout: int | None = None) -> StreamBody:
        captured["body"] = json.loads(getattr(request, "data").decode("utf-8"))
        return StreamBody(lines)

    monkeypatch.setattr(kraken_net, "open_url", open_request)
    return provider, captured


def test_a_streamed_completion_is_deltas_and_one_full_reply(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    lines = [
        b'data: {"choices":[{"delta":{"role":"assistant","content":"Hel"}}]}\n',
        b"\n",
        b": keep-alive\n",
        b'data: {"choices":[{"delta":{"content":"lo"}}]}\n',
        b'data: {"choices":[{"delta":{},"finish_reason":"stop"}]}\n',
        b"data: [DONE]\n",
    ]
    provider, captured = stream_provider(tmp_path, monkeypatch, lines)
    events = events_of(provider, [{"role": "user", "content": "hi"}])
    reply = collect(events)

    assert captured["body"]["stream"] is True
    assert [event.text for event in events if isinstance(event, TextDelta)] == ["Hel", "lo"]
    assert reply.text == "Hello"
    assert reply.tool_calls == []
    assert events[-1] == Stop("stop")


def test_reasoning_deltas_are_collected_into_reply_reasoning(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # DeepSeek-style endpoints stream the thinking trace as `reasoning_content`
    # next to `content`; it must not be mistaken for answer text.
    lines = [
        b'data: {"choices":[{"delta":{"role":"assistant","reasoning_content":"plan "}}]}\n',
        b'data: {"choices":[{"delta":{"reasoning_content":"then answer"}}]}\n',
        b'data: {"choices":[{"delta":{"content":"the answer"}}]}\n',
        b'data: {"choices":[{"delta":{},"finish_reason":"stop"}]}\n',
        b"data: [DONE]\n",
    ]
    provider, _captured = stream_provider(tmp_path, monkeypatch, lines)
    events = events_of(provider, [{"role": "user", "content": "hi"}])
    reply = collect(events)

    assert [event.text for event in events if isinstance(event, ThinkingDelta)] == [
        "plan ",
        "then answer",
    ]
    assert [event.text for event in events if isinstance(event, TextDelta)] == ["the answer"]
    assert reply.reasoning == "plan then answer"
    assert reply.text == "the answer"


def test_parse_completion_keeps_reasoning_content_on_the_reply() -> None:
    reply = parse_completion(
        {
            "choices": [
                {
                    "message": {
                        "content": "answer",
                        "reasoning_content": "chain of thought",
                    }
                }
            ]
        }
    )
    assert reply.text == "answer"
    assert reply.reasoning == "chain of thought"


def test_a_non_streaming_reply_yields_its_reasoning_as_a_thinking_delta() -> None:
    from kraken.provider import _reply_events

    reply = parse_completion(
        {"choices": [{"message": {"content": "answer", "reasoning_content": "why"}}]}
    )
    events = list(_reply_events(reply))
    assert events[0] == ThinkingDelta("why")
    assert events[1] == TextDelta("answer")


def test_streamed_tool_call_fragments_are_assembled(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # OpenAI splits arguments across chunks, and the call only exists as the
    # concatenation. Treating each chunk as a call would run read twice.
    lines = [
        b'data: {"choices":[{"delta":{"tool_calls":[{"index":0,"id":"c1",'
        b'"function":{"name":"read","arguments":"{\\"pa"}}]}}]}\n',
        b'data: {"choices":[{"delta":{"tool_calls":[{"index":0,'
        b'"function":{"arguments":"th\\":\\"a.txt\\"}"}}]}}]}\n',
        b'data: {"choices":[{"delta":{},"finish_reason":"tool_calls"}]}\n',
        b"data: [DONE]\n",
    ]
    provider, _captured = stream_provider(tmp_path, monkeypatch, lines)

    reply = reply_of(provider, [{"role": "user", "content": "go"}])

    assert reply.tool_calls == [
        ToolCall(id="c1", name="read", arguments={"path": "a.txt"})
    ]
    assert reply.stop_reason == "tool_calls"


def test_a_stream_that_stops_before_the_finish_is_an_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # A dropped connection is a failed turn, not a shorter answer.
    lines = [b'data: {"choices":[{"delta":{"content":"half"}}]}\n']
    provider, _captured = stream_provider(tmp_path, monkeypatch, lines)
    with pytest.raises(ProviderError) as error:
        reply_of(provider, [{"role": "user", "content": "hi"}])
    assert "before the completion finished" in str(error.value)


def test_a_stream_chunk_that_is_not_json_names_the_chunk(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    lines = [b"data: {not json}\n"]
    provider, _captured = stream_provider(tmp_path, monkeypatch, lines)
    with pytest.raises(ProviderError) as error:
        reply_of(provider, [{"role": "user", "content": "hi"}])
    assert "{not json}" in str(error.value)


def test_without_streaming_the_same_events_are_emulated_from_the_whole_body(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # `provider.stream = false` is a server that cannot stream: the reply is
    # read whole and emitted at once, `doctor` reports `stream: emulated`.
    config = load_config(write_config(tmp_path, MINIMAL))
    provider = OpenAIProvider(config, "sk-test")
    captured: dict[str, object] = {}

    class Body:
        def __enter__(self) -> "Body":
            return self

        def __exit__(self, *_args: object) -> bool:
            return False

        def read(self) -> bytes:
            return b'{"choices":[{"message":{"content":"whole"}}]}'

    def open_request(request: object, timeout: int | None = None) -> Body:
        captured["body"] = json.loads(getattr(request, "data").decode("utf-8"))
        return Body()

    monkeypatch.setattr(kraken_net, "open_url", open_request)
    events = events_of(provider, [{"role": "user", "content": "hi"}])
    assert captured["body"]["stream"] is False
    assert [event.text for event in events if isinstance(event, TextDelta)] == ["whole"]
    assert events[-1] == Stop("stop")
    assert collect(events).text == "whole"


def test_an_http_error_carries_the_status_and_the_body_whole(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config = load_config(write_config(tmp_path, MINIMAL))
    provider = OpenAIProvider(config, "sk-test")

    def refuse(*_args: object, **_kwargs: object) -> object:
        raise urllib.error.HTTPError(
            "https://example.test/v1/chat/completions",
            429,
            "Too Many Requests",
            hdrs=None,  # type: ignore[arg-type]  # the test never reads headers
            fp=io_bytes(b'{"error":{"message":"I cannot help with that"}}'),
        )

    monkeypatch.setattr(kraken_net, "open_url", refuse)
    with pytest.raises(ProviderError) as error:
        reply_of(provider, [{"role": "user", "content": "hi"}])
    assert error.value.status == 429
    assert "I cannot help with that" in str(error.value)
    assert error.value.body == '{"error":{"message":"I cannot help with that"}}'


def io_bytes(data: bytes) -> object:
    import io

    return io.BytesIO(data)
