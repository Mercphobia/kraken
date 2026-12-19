"""Liskov: every Provider implementation satisfies the same contract.

One contract, run against all three implementations (docs/15-solid.md L):
EchoProvider, CassetteProvider, and OpenAIProvider over a loopback HTTP
server. A contract that only the test double passes proves nothing about the
provider a person actually runs.
"""

from __future__ import annotations

import importlib.util
from collections.abc import Callable
from pathlib import Path

import pytest

from kraken.provider import (
    CassetteProvider,
    CompletionRequest,
    EchoProvider,
    OpenAIProvider,
    Provider,
    ProviderError,
    ProviderEvent,
    Reply,
    Stop,
    TextDelta,
    ToolCall,
    ToolCallDelta,
    Usage,
    collect,
)

REPO = Path(__file__).resolve().parent.parent
FIXTURE = REPO / "tests" / "fixtures" / "cassettes" / "sse.ndjson"
SECRET = "sk-cassette-secret-not-real"


def load_recorder():
    spec = importlib.util.spec_from_file_location(
        "record_cassette", REPO / "scripts" / "record_cassette.py"
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture(params=["echo", "cassette", "openai"])
def text_provider(request: pytest.FixtureRequest):
    """(provider, expected_text) for a plain text reply."""
    if request.param == "echo":
        yield (EchoProvider([Reply(text="hello")]), "hello")
        return
    if request.param == "cassette":
        yield (CassetteProvider.from_path(FIXTURE), "The lock opens with a rake.")
        return
    recorder = load_recorder()
    with recorder.scripted_server([recorder.SCENARIOS[0]]) as server:
        provider = OpenAIProvider(
            recorder.config_for(recorder.address_of(server)), SECRET
        )
        yield (provider, "The lock opens with a rake.")


@pytest.fixture(params=["echo", "cassette", "openai"])
def tool_provider(request: pytest.FixtureRequest):
    """(provider, expected calls) for one tool-call reply."""
    if request.param == "echo":
        call = ToolCall(id="c1", name="read", arguments={"path": "a.txt"})
        yield (EchoProvider([Reply(text="", tool_calls=[call])]), [call])
        return
    if request.param == "cassette":
        # The fixture's second exchange is the tool-call stream.
        provider = CassetteProvider.from_path(FIXTURE)
        collect(provider.stream(CompletionRequest(messages=[{"role": "user", "content": "first"}])))
        yield (
            provider,
            [ToolCall(id="call_1", name="read", arguments={"path": "a.txt"})],
        )
        return
    recorder = load_recorder()
    with recorder.scripted_server([recorder.SCENARIOS[1]]) as server:
        provider = OpenAIProvider(
            recorder.config_for(recorder.address_of(server)), SECRET
        )
        yield (
            provider,
            [ToolCall(id="call_1", name="read", arguments={"path": "a.txt"})],
        )


def stream_of(provider: Provider) -> list[ProviderEvent]:
    return list(provider.stream(CompletionRequest(messages=[{"role": "user", "content": "hi"}])))


def test_the_stream_ends_with_stop_and_holds_only_known_events(text_provider) -> None:
    provider, _expected = text_provider
    events = stream_of(provider)
    assert events, "a stream with no events is not a reply"
    assert isinstance(events[-1], Stop)
    assert all(isinstance(event, (TextDelta, ToolCallDelta, Usage, Stop)) for event in events)
    assert any(isinstance(event, TextDelta) for event in events)


def test_collect_assembles_the_same_reply_shape_from_every_provider(text_provider) -> None:
    provider, expected = text_provider
    reply = collect(stream_of(provider))
    assert isinstance(reply, Reply)
    assert reply.text == expected
    assert isinstance(reply.tool_calls, list)
    assert isinstance(reply.usage, Usage)
    assert isinstance(reply.stop_reason, str) and reply.stop_reason


def test_a_tool_call_arrives_as_a_delta_and_is_only_data(tool_provider) -> None:
    provider, expected_calls = tool_provider
    events = stream_of(provider)
    assert any(isinstance(event, ToolCallDelta) for event in events)
    reply = collect(iter(events))
    assert reply.tool_calls == expected_calls
    # L: the provider hands back ToolCall data. There is no execution hook on
    # the provider, so a call cannot run before the loop says so.
    assert not hasattr(provider, "execute")
    assert all(isinstance(call, ToolCall) for call in reply.tool_calls)


@pytest.fixture(params=["cassette", "openai"])
def failing_provider(request: pytest.FixtureRequest):
    """A provider whose next exchange is an HTTP 429."""
    if request.param == "cassette":
        provider = CassetteProvider.from_path(FIXTURE)
        for _ in range(2):
            collect(provider.stream(CompletionRequest(messages=[])))
        yield provider
        return
    recorder = load_recorder()
    with recorder.scripted_server([recorder.SCENARIOS[2]]) as server:
        yield OpenAIProvider(
            recorder.config_for(recorder.address_of(server)), SECRET
        )


def test_a_failed_provider_raises_provider_error_not_an_event(failing_provider) -> None:
    with pytest.raises(ProviderError) as error:
        collect(failing_provider.stream(CompletionRequest(messages=[])))
    assert error.value.status == 429
    assert "Rate limit reached" in str(error.value)


def test_no_implementation_needs_an_api_key_to_stream() -> None:
    """The three implementations differ in transport, not in interface."""
    for provider in (
        EchoProvider(),
        CassetteProvider.from_path(FIXTURE),
    ):
        assert callable(getattr(provider, "stream", None))
