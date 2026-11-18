"""Provider tests: the two implementations and the wire-reading rules.

No network here. `parse_completion` is tested against literal provider payloads,
which is the part that actually breaks: a provider that answers with `text`
instead of `message` is a different API, and guessing would hide it.
"""

from __future__ import annotations

import http.client
import json
import urllib.request
from pathlib import Path

import pytest

from kraken.config import Config, load_config
from kraken.provider import (
    EchoProvider,
    OpenAIProvider,
    ProviderError,
    Reply,
    ToolCall,
    Usage,
    build_provider,
    parse_completion,
)


def test_echo_returns_the_last_user_message() -> None:
    provider = EchoProvider()
    reply = provider.request(
        [{"role": "user", "content": "first"}, {"role": "user", "content": "second"}]
    )
    assert reply.text == "second"
    assert reply.usage.total_tokens == 0


def test_echo_ignores_tool_messages_when_looking_for_the_prompt() -> None:
    provider = EchoProvider()
    reply = provider.request(
        [
            {"role": "user", "content": "prompt"},
            {"role": "assistant", "content": ""},
            {"role": "tool", "content": "tool output"},
        ]
    )
    assert reply.text == "prompt"


def test_echo_script_is_consumed_in_order_then_falls_back() -> None:
    provider = EchoProvider([Reply(text="one"), Reply(text="two")])
    assert provider.request([]).text == "one"
    assert provider.request([]).text == "two"
    assert provider.request([{"role": "user", "content": "fallback"}]).text == "fallback"


def test_echo_records_what_it_was_sent() -> None:
    provider = EchoProvider()
    messages = [{"role": "user", "content": "hi"}]
    provider.request(messages)
    messages[0]["content"] = "mutated"
    # The provider must see a copy; otherwise a caller's later edit rewrites
    # what the test believes was sent.
    assert provider.seen[0][0]["content"] == "hi"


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
    path = tmp_path / "config.yaml"
    path.write_text(body, encoding="utf-8")
    return path


MINIMAL = (
    "provider:\n"
    "  base_url: https://example.test/v1\n"
    "  model: test-model\n"
    "  api_key_env: KRAKEN_API_KEY\n"
    "  timeout_s: 300\n"
    "  stream: false\n"
    "budget:\n"
    "  max_tokens_per_turn: 1000\n"
    "  max_tool_calls_per_turn: 10\n"
    "  max_wall_s_per_turn: 60\n"
    "harness:\n"
    "  approval: ask\n"
    "  sandbox: false\n"
    "  journal_fsync: true\n"
    "tui:\n"
    "  theme: dark\n"
)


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

    monkeypatch.setattr(urllib.request, "urlopen", fail)
    with pytest.raises(ProviderError) as error:
        provider.request([{"role": "user", "content": "hi"}])
    assert str(error.value).startswith("transport: ")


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

    monkeypatch.setattr(urllib.request, "urlopen", lambda *_args, **_kwargs: Body())
    with pytest.raises(ProviderError) as error:
        provider.request([{"role": "user", "content": "hi"}])
    assert "not UTF-8" in str(error.value)
