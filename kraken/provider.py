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


class Provider(Protocol):
    def request(
        self, messages: list[dict[str, object]], tools: list[dict[str, object]] = ...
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
        self, messages: list[dict[str, object]], tools: list[dict[str, object]] | None = None
    ) -> Reply:
        self.seen.append([dict(message) for message in messages])
        if self.script:
            return self.script.pop(0)
        last = ""
        for message in reversed(messages):
            if message.get("role") == "user":
                last = str(message.get("content", ""))
                break
        return Reply(text=last)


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
        self.api_key = api_key

    def request(
        self, messages: list[dict[str, object]], tools: list[dict[str, object]] | None = None
    ) -> Reply:
        body: dict[str, object] = {"model": self.model, "messages": messages, "stream": False}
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
            with urllib.request.urlopen(request, timeout=self.timeout_s) as response:
                raw = response.read().decode("utf-8", errors="strict")
        except urllib.error.HTTPError as error:
            detail = error.read().decode("utf-8", errors="replace")
            raise ProviderError(
                f"HTTP {error.code}: {detail}", status=error.code, body=detail
            ) from error
        except urllib.error.URLError as error:
            raise ProviderError(f"transport: {error.reason}") from error
        except (TimeoutError, ConnectionError, http.client.HTTPException, OSError) as error:
            # A timeout, a reset, a truncated body: all routine transport
            # failures. They belong in the journal as provider.error, not in a
            # traceback that loses the turn.
            raise ProviderError(f"transport: {error}") from error
        except UnicodeDecodeError as error:
            raise ProviderError(f"transport: provider body is not UTF-8: {error}") from error

        try:
            payload = json.loads(raw)
        except json.JSONDecodeError as error:
            raise ProviderError(f"invalid JSON from provider: {raw[:500]}") from error
        return parse_completion(payload, raw)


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
