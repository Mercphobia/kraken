"""Provider interface and the two implementations M1 needs.

One interface, because the loop must not care whether the reply came from a
model or from a test double. EchoProvider exists so a full turn can run with no
API key and no network, which is what makes the loop testable at all.
"""

from __future__ import annotations

import http.client
import json
import urllib.error
import urllib.request
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass, field
from typing import Protocol

from kraken.config import Config


@dataclass(frozen=True)
class ToolCall:
    id: str
    name: str
    arguments: dict[str, object]


@dataclass(frozen=True)
class Usage:
    prompt_tokens: int = 0
    completion_tokens: int = 0

    @property
    def total_tokens(self) -> int:
        return self.prompt_tokens + self.completion_tokens


@dataclass(frozen=True)
class Reply:
    text: str
    tool_calls: list[ToolCall] = field(default_factory=list)
    usage: Usage = field(default_factory=Usage)
    stop_reason: str = "stop"


class ProviderError(RuntimeError):
    """Carries the provider's own words. Nothing is rewritten on the way out."""

    def __init__(self, message: str, status: int | None = None, body: str = "") -> None:
        super().__init__(message)
        self.status = status
        self.body = body


# A streamed text fragment. The engine passes this down so the client sees the
# answer as it arrives; the assembled Reply is still what the journal records.
DeltaSink = Callable[[str], None]

# Transport failures that belong in the journal as provider.error rather than a
# traceback: a timeout, a reset, a truncated body. Named once so opening the
# response, reading it, and reading a stream all agree on what transport is.
_TRANSPORT_ERRORS = (TimeoutError, ConnectionError, http.client.HTTPException, OSError)


class Provider(Protocol):
    def request(
        self,
        messages: list[dict[str, object]],
        tools: list[dict[str, object]] = ...,
        on_delta: DeltaSink | None = None,
    ) -> Reply: ...


class EchoProvider:
    """Answers by echoing the last user message, or by emitting scripted calls.

    Scripted replies let a test drive a multi-step turn without pretending a
    model exists. When the script runs out it falls back to echo, so a test that
    under-scripts still terminates.
    """

    def __init__(self, script: list[Reply] | None = None) -> None:
        self.script: list[Reply] = list(script or [])
        self.seen: list[list[dict[str, object]]] = []

    def request(
        self,
        messages: list[dict[str, object]],
        tools: list[dict[str, object]] | None = None,
        on_delta: DeltaSink | None = None,
    ) -> Reply:
        self.seen.append([dict(message) for message in messages])
        if self.script:
            reply = self.script.pop(0)
        else:
            last = ""
            for message in reversed(messages):
                if message.get("role") == "user":
                    last = str(message.get("content", ""))
                    break
            reply = Reply(text=last)
        if on_delta is not None and reply.text:
            # The scripted provider streams in one piece. Streaming exists to
            # prove the plumbing end to end; splitting here would only make
            # the tests' expected chunks harder to read.
            on_delta(reply.text)
        return reply


class OpenAIProvider:
    """OpenAI-compatible chat completions over urllib.

    No retry. The plan says a retry is a decision, so it is made by the caller
    and recorded, not buried here. The prompt is sent byte for byte: no prefix,
    no rewriting, no refusal repair.
    """

    def __init__(self, config: Config, api_key: str) -> None:
        self.base_url = str(config.get("provider.base_url") or "").rstrip("/")
        self.model = str(config.get("provider.model") or "")
        timeout = config.get("provider.timeout_s")
        self.timeout_s = timeout if isinstance(timeout, int) else 300
        self.stream = bool(config.get("provider.stream"))
        self.api_key = api_key

    def request(
        self,
        messages: list[dict[str, object]],
        tools: list[dict[str, object]] | None = None,
        on_delta: DeltaSink | None = None,
    ) -> Reply:
        # Stream only when someone is listening. A delegated turn or `kraken
        # run` has no sink, and asking for SSE there would add work without
        # changing the reply.
        streaming = self.stream and on_delta is not None
        body: dict[str, object] = {
            "model": self.model,
            "messages": messages,
            "stream": streaming,
        }
        if tools:
            body["tools"] = tools
        encoded = json.dumps(body).encode("utf-8")
        request = urllib.request.Request(
            f"{self.base_url}/chat/completions",
            data=encoded,
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {self.api_key}",
            },
            method="POST",
        )
        try:
            response = urllib.request.urlopen(request, timeout=self.timeout_s)
        except urllib.error.HTTPError as error:
            detail = error.read().decode("utf-8", errors="replace")
            raise ProviderError(
                f"HTTP {error.code}: {detail}", status=error.code, body=detail
            ) from error
        except urllib.error.URLError as error:
            raise ProviderError(f"transport: {error.reason}") from error
        except _TRANSPORT_ERRORS as error:
            # A timeout, a reset, a truncated body: all routine transport
            # failures. They belong in the journal as provider.error, not in a
            # traceback that loses the turn.
            raise ProviderError(f"transport: {error}") from error

        with response:
            if on_delta is not None and self.stream:
                # _read_stream wraps its own transport reads. A delta-sink
                # error is the client's failure, so the stream is consumed
                # outside the handler above and that error passes through.
                return _read_stream(response, on_delta)
            try:
                raw = response.read().decode("utf-8", errors="strict")
            except _TRANSPORT_ERRORS as error:
                raise ProviderError(f"transport: {error}") from error
            except UnicodeDecodeError as error:
                raise ProviderError(f"transport: provider body is not UTF-8: {error}") from error

        try:
            payload = json.loads(raw)
        except json.JSONDecodeError as error:
            raise ProviderError(f"invalid JSON from provider: {raw[:500]}") from error
        return parse_completion(payload, raw)


def _read_stream(response: Iterable[bytes], on_delta: DeltaSink) -> Reply:
    """Read one SSE completion and assemble the same Reply a full body gives.

    The stream is transport, not the record: text is forwarded as it arrives
    and also accumulated, and `parse_completion` validates the assembled shape
    so a stream and a plain reply cannot disagree about what a tool call is.
    """
    text: list[str] = []
    calls: dict[int, dict[str, str]] = {}
    usage: dict[str, object] = {}
    stop_reason = "stop"
    finished = False
    last_chunk = ""

    for raw_line in _transport_lines(response):
        try:
            line = raw_line.decode("utf-8")
        except UnicodeDecodeError as error:
            raise ProviderError(f"stream is not UTF-8: {error}") from error
        line = line.rstrip("\r\n")
        if not line or line.startswith(":"):
            # A blank line separates events; a colon line is a comment or
            # keep-alive. Neither carries a choice.
            continue
        if not line.startswith("data:"):
            continue
        data = line[len("data:") :].strip()
        if data == "[DONE]":
            finished = True
            break
        last_chunk = data
        try:
            chunk = json.loads(data)
        except json.JSONDecodeError as error:
            raise ProviderError(f"stream chunk is not JSON: {data[:500]}") from error
        if not isinstance(chunk, dict):
            raise ProviderError(f"stream chunk is not an object: {data[:500]}")
        if isinstance(chunk.get("usage"), dict):
            usage = chunk["usage"]
        choices = chunk.get("choices")
        if not isinstance(choices, list) or not choices:
            continue
        first = choices[0]
        if not isinstance(first, dict):
            raise ProviderError(f"stream choice is not an object: {data[:500]}")
        delta = first.get("delta")
        if isinstance(delta, dict):
            content = delta.get("content")
            if isinstance(content, str) and content:
                text.append(content)
                on_delta(content)
            fragments = delta.get("tool_calls")
            if isinstance(fragments, list):
                for fragment in fragments:
                    _merge_call_fragment(calls, fragment)
        reason = first.get("finish_reason")
        if isinstance(reason, str):
            stop_reason = reason
            finished = True

    if not finished:
        # A connection that closes before the finish is a failed turn. Treating
        # the fragment as the answer would record a sentence the model never
        # finished as history.
        raise ProviderError(f"stream ended before the completion finished: {last_chunk[:500]}")

    payload = {
        "choices": [
            {
                "message": {
                    "content": "".join(text),
                    "tool_calls": [
                        {
                            "id": entry["id"],
                            "type": "function",
                            "function": {
                                "name": entry["name"],
                                "arguments": entry["arguments"],
                            },
                        }
                        for _, entry in sorted(calls.items())
                    ],
                },
                "finish_reason": stop_reason,
            }
        ],
        "usage": usage,
    }
    return parse_completion(payload, last_chunk)


def _transport_lines(response: Iterable[bytes]) -> Iterator[bytes]:
    """Yield lines, turning a broken transport into a ProviderError.

    Only reading the response is wrapped. An error raised by the delta sink
    is the client's failure, not the provider's, and must not be recorded
    against the model.
    """
    iterator = iter(response)
    while True:
        try:
            yield next(iterator)
        except StopIteration:
            return
        except _TRANSPORT_ERRORS as error:
            raise ProviderError(f"transport: {error}") from error


def _merge_call_fragment(calls: dict[int, dict[str, str]], fragment: object) -> None:
    """Fold one tool-call fragment into the call it belongs to.

    OpenAI sends the id and name once and splits `arguments` across chunks; the
    call only exists as the concatenation. Index is the join key.
    """
    if not isinstance(fragment, dict):
        raise ProviderError("stream tool call is not an object")
    index = fragment.get("index", 0)
    if isinstance(index, bool) or not isinstance(index, int):
        raise ProviderError("stream tool call has no integer index")
    entry = calls.setdefault(index, {"id": "", "name": "", "arguments": ""})
    identifier = fragment.get("id")
    if isinstance(identifier, str) and identifier:
        entry["id"] = identifier
    function = fragment.get("function")
    if isinstance(function, dict):
        name = function.get("name")
        if isinstance(name, str) and name:
            entry["name"] = name
        arguments = function.get("arguments")
        if isinstance(arguments, str):
            entry["arguments"] += arguments


def parse_completion(payload: object, raw: str = "") -> Reply:
    """Read one non-streaming completion. Unknown shapes are an error, not a guess."""
    if not isinstance(payload, dict):
        # `[]`, `"oops"`, `null`: valid JSON, not a completion. Calling `.get`
        # on it raised AttributeError instead of naming the provider's answer.
        raise ProviderError(f"provider response is not an object: {raw[:500]}")
    choices = payload.get("choices")
    if not isinstance(choices, list) or not choices:
        raise ProviderError(f"provider returned no choices: {raw[:500]}")
    first = choices[0]
    if not isinstance(first, dict):
        raise ProviderError("provider choice is not an object")
    message = first.get("message")
    if not isinstance(message, dict):
        # A provider that answers with `text` instead of `message` is a different
        # API; guessing here would hide that.
        raise ProviderError("provider choice has no message object")

    text = message.get("content")
    if text is None:
        text = ""
    if not isinstance(text, str):
        raise ProviderError("provider message content is not a string")

    calls: list[ToolCall] = []
    raw_calls = message.get("tool_calls")
    if isinstance(raw_calls, list):
        for index, raw_call in enumerate(raw_calls):
            if not isinstance(raw_call, dict):
                raise ProviderError("tool call is not an object")
            function = raw_call.get("function")
            if not isinstance(function, dict):
                raise ProviderError("tool call has no function object")
            arguments = function.get("arguments")
            if isinstance(arguments, str):
                try:
                    parsed = json.loads(arguments) if arguments.strip() else {}
                except json.JSONDecodeError as error:
                    # Sending back an empty dict would run the tool with
                    # arguments nobody wrote.
                    raise ProviderError(
                        f"tool call {index} arguments are not JSON: {arguments[:200]}"
                    ) from error
            elif isinstance(arguments, dict):
                parsed = arguments
            elif arguments is None:
                parsed = {}
            else:
                raise ProviderError("tool call arguments are neither string nor object")
            if not isinstance(parsed, dict):
                raise ProviderError("tool call arguments are not an object")
            calls.append(
                ToolCall(
                    id=str(raw_call.get("id") or f"call_{index}"),
                    name=str(function.get("name") or ""),
                    arguments=parsed,
                )
            )

    usage_raw = payload.get("usage")
    usage = Usage()
    if isinstance(usage_raw, dict):
        prompt = usage_raw.get("prompt_tokens")
        completion = usage_raw.get("completion_tokens")
        usage = Usage(
            prompt_tokens=prompt if isinstance(prompt, int) else 0,
            completion_tokens=completion if isinstance(completion, int) else 0,
        )

    stop_reason = first.get("finish_reason")
    return Reply(
        text=text,
        tool_calls=calls,
        usage=usage,
        stop_reason=stop_reason if isinstance(stop_reason, str) else "stop",
    )


def build_provider(config: Config, env: dict[str, str]) -> Provider:
    """Echo only when asked for it by name, HTTP otherwise.

    The choice is explicit (`KRAKEN_PROVIDER=echo`) rather than "no key, so
    guess echo": a misconfigured deployment that silently echoed the user's own
    prompt back would look like a model that agrees with everything.
    """
    if env.get("KRAKEN_PROVIDER", "") == "echo":
        return EchoProvider()
    env_name = str(config.get("provider.api_key_env") or "KRAKEN_API_KEY")
    api_key = env.get(env_name, "")
    if not api_key:
        raise ProviderError(
            f"provider needs {env_name} in the environment; "
            "set it, or set KRAKEN_PROVIDER=echo for a scripted provider"
        )
    return OpenAIProvider(config, api_key)
