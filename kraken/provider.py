"""Provider interface: one stream of events, and `collect` to assemble it.

The interface is `stream(req) -> Iterator[Event]` (docs/05-engine.md,
docs/15-solid.md L). `collect` is the only place that turns events into a
Reply, so every implementation is held to the same contract by the same
function: a stream that never yields `Stop` is a failure, not a shorter answer.

EchoProvider exists so a full turn can run with no API key and no network,
which is what makes the loop testable at all.
"""

from __future__ import annotations

import http.client
import json
import threading
import urllib.error
import urllib.request
from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Protocol

from kraken.config import Config, ConfigError
from kraken import net
from kraken.images import data_url
from kraken.provider_presets import PRESETS


@dataclass(frozen=True)
class ToolCall:
    id: str
    name: str
    arguments: dict[str, object]


@dataclass(frozen=True)
class Usage:
    """Token counts, both as a streamed event and as `Reply.usage`."""

    prompt_tokens: int = 0
    completion_tokens: int = 0
    # Anthropic prompt caching: tokens read from / written to the cache. They
    # are part of the request the model saw, so the budget counts them too.
    cache_read_tokens: int = 0
    cache_write_tokens: int = 0

    @property
    def total_tokens(self) -> int:
        return (
            self.prompt_tokens
            + self.completion_tokens
            + self.cache_read_tokens
            + self.cache_write_tokens
        )


@dataclass(frozen=True)
class Reply:
    text: str
    tool_calls: list[ToolCall] = field(default_factory=list)
    usage: Usage = field(default_factory=Usage)
    stop_reason: str = "stop"
    # The reasoning trace an endpoint sent beside the answer (reasoning_content
    # / thinking blocks). Never folded into `text`: a client may show it
    # collapsed, but it is not the reply.
    reasoning: str = ""


@dataclass(frozen=True)
class CompletionRequest:
    """Everything a provider needs to know. No sink: deltas are return values."""

    messages: list[dict[str, object]]
    tools: list[dict[str, object]] = field(default_factory=list)
    # Reasoning effort for the request ("" = the endpoint's default). The
    # OpenAI-compatible and Responses providers pass it through as
    # `reasoning_effort` / `reasoning.effort`; pi's off/minimal/low/medium/
    # high levels map onto it. Anthropic thinking budgets are not wired.
    reasoning_effort: str = ""


@dataclass(frozen=True)
class TextDelta:
    text: str


@dataclass(frozen=True)
class ThinkingDelta:
    """One fragment of the model's reasoning trace, when the wire carries it
    (OpenAI-compatible `reasoning_content`, Anthropic `thinking_delta`)."""

    text: str


@dataclass(frozen=True)
class ToolCallDelta:
    """One fragment of a tool call. Arguments are a string prefix, not JSON yet."""

    index: int
    id: str = ""
    name: str = ""
    arguments: str = ""


@dataclass(frozen=True)
class Stop:
    """End of a completion. Every stream yields exactly one, last."""

    reason: str = "stop"


ProviderEvent = TextDelta | ThinkingDelta | ToolCallDelta | Usage | Stop


class ProviderError(RuntimeError):
    """Carries the provider's own words. Nothing is rewritten on the way out."""

    def __init__(self, message: str, status: int | None = None, body: str = "") -> None:
        super().__init__(message)
        self.status = status
        self.body = body


# Transport failures that belong in the journal as provider.error rather than a
# traceback: a timeout, a reset, a truncated body. Named once so opening the
# response, reading it, and reading a stream all agree on what transport is.
_TRANSPORT_ERRORS = (TimeoutError, ConnectionError, http.client.HTTPException, OSError)

# Responses being read right now. A cancel arrives on the server's reader
# thread while the turn thread sits inside a blocking read; closing the
# response is the only way to stop that read before the socket timeout, and
# it unwinds the stream as a ProviderError that the loop reports as the
# cancelled turn it is.
_INFLIGHT: set[object] = set()
_INFLIGHT_LOCK = threading.Lock()


def _inflight_add(response: object) -> None:
    with _INFLIGHT_LOCK:
        _INFLIGHT.add(response)


def _inflight_discard(response: object) -> None:
    with _INFLIGHT_LOCK:
        _INFLIGHT.discard(response)


@contextmanager
def _tracked(response: object) -> Iterator[object]:
    """Register a response so a cancel can close it under a blocked read."""
    _inflight_add(response)
    try:
        yield response
    finally:
        _inflight_discard(response)


def abort_inflight() -> int:
    """Close every response currently being read; returns how many."""
    with _INFLIGHT_LOCK:
        current = list(_INFLIGHT)
    for response in current:
        close = getattr(response, "close", None)
        if callable(close):
            try:
                close()
            except Exception:  # noqa: BLE001 - closing is best effort
                pass
    return len(current)

# KRAKEN_RECORD=<path> wraps the real provider so each HTTP exchange lands in a
# cassette file; KRAKEN_CASSETTE=<path> replays it with no network and no key.
RECORD_ENV = "KRAKEN_RECORD"
CASSETTE_ENV = "KRAKEN_CASSETTE"
# KRAKEN_MODEL=<name> swaps the active provider's model for this run only; the
# slash /model does the same for the rest of a session.
MODEL_ENV = "KRAKEN_MODEL"


@dataclass(frozen=True)
class ProviderSpec:
    """One resolved backend: what was configured, with defaults applied.

    `[provider]` contributes the base values; a named `[providers.<name>]`
    table overrides them for the one it names. Fallbacks carry their own
    base_url/model/api_key_env and inherit only timeout/stream/retries.
    """

    name: str
    kind: str
    base_url: str
    model: str
    api_key_env: str
    timeout_s: int = 300
    stream: bool = True
    retries: int = 0
    # "api_key": the key comes from env/<home>/secrets.env; "oauth": from the
    # token cache written by `kraken auth login <name>`.
    auth: str = "api_key"
    # Extra request headers as "Name: value" lines (provider.headers or
    # providers.<name>.headers); a provider's own value wins over the default.
    headers: tuple[str, ...] = ()
    # Anthropic prompt caching: cache_control on the system prompt and tools.
    prompt_cache: bool = True


def _pick_provider_value(
    config: Config,
    entry: str,
    preset: dict[str, object],
    index: int,
    key: str,
    default: object = None,
) -> object:
    """One resolved field: table key, then preset, then [provider], then default."""
    value: object = config.get(f"providers.{entry}.{key}")
    if value is None and key in ("base_url", "api_key_env", "kind", "auth"):
        value = preset.get(key)
    if value is None and key == "headers":
        value = preset.get("headers")
    if value is None and (
        index == 0 or key in ("timeout_s", "stream", "retries", "headers", "prompt_cache")
    ):
        value = config.get(f"provider.{key}")
    return default if value is None else value


def resolve_specs(config: Config, active: str | None = None) -> list[ProviderSpec]:
    """The provider chain: the active backend followed by its fallbacks."""
    fallbacks_raw = config.get("provider.fallbacks")
    fallback_names = (
        [str(name) for name in fallbacks_raw] if isinstance(fallbacks_raw, list) else []
    )
    name = active or str(config.get("provider.name") or "default")
    if name != "default" and not any(
        dotted.startswith(f"providers.{name}.") for dotted in config.values
    ):
        raise ConfigError(f"config: provider {name!r} has no [providers.{name}] table")
    names = [name] + [other for other in fallback_names if other != name]
    specs: list[ProviderSpec] = []
    for index, entry in enumerate(names):
        preset_name = config.get(f"providers.{entry}.preset")
        preset: dict[str, object] = (
            PRESETS.get(str(preset_name), {}) if isinstance(preset_name, str) else {}
        )
        headers = _pick_provider_value(config, entry, preset, index, "headers", [])
        header_items = headers if isinstance(headers, list) else []
        specs.append(
            ProviderSpec(
                name=entry,
                kind=str(_pick_provider_value(config, entry, preset, index, "kind", "openai")),
                base_url=str(
                    _pick_provider_value(config, entry, preset, index, "base_url", "")
                ).rstrip("/"),
                model=str(_pick_provider_value(config, entry, preset, index, "model", "")),
                api_key_env=str(
                    _pick_provider_value(config, entry, preset, index, "api_key_env", "")
                ),
                timeout_s=int(
                    str(_pick_provider_value(config, entry, preset, index, "timeout_s", 300))
                ),
                stream=bool(_pick_provider_value(config, entry, preset, index, "stream", True)),
                retries=int(
                    str(_pick_provider_value(config, entry, preset, index, "retries", 0))
                ),
                auth=str(_pick_provider_value(config, entry, preset, index, "auth", "api_key")),
                headers=tuple(str(item) for item in header_items),
                prompt_cache=bool(
                    _pick_provider_value(config, entry, preset, index, "prompt_cache", True)
                ),
            )
        )
    return specs


class Provider(Protocol):
    """Implemented by OpenAIProvider, AnthropicProvider, EchoProvider, CassetteProvider."""

    kind: str
    base_url: str
    model: str
    streaming: bool

    def stream(self, req: CompletionRequest) -> Iterator[ProviderEvent]: ...


def collect(events: Iterable[ProviderEvent]) -> Reply:
    """Assemble a Reply from one stream. Pure: same events, same reply.

    A stream that ends without `Stop` raises. Treating the fragment as the
    answer would record a sentence the model never finished as history.
    """
    text: list[str] = []
    thinking: list[str] = []
    calls: dict[int, dict[str, str]] = {}
    usage = Usage()
    stop_reason: str | None = None

    for event in events:
        if isinstance(event, TextDelta):
            text.append(event.text)
        elif isinstance(event, ThinkingDelta):
            thinking.append(event.text)
        elif isinstance(event, ToolCallDelta):
            _merge_call_fragment(calls, event)
        elif isinstance(event, Usage):
            usage = event
        elif isinstance(event, Stop):
            stop_reason = event.reason
        else:
            raise ProviderError(f"unknown provider event: {event!r}")

    if stop_reason is None:
        partial = "".join(text)[:500]
        raise ProviderError(f"stream ended before the completion finished: {partial}")
    return Reply(
        text="".join(text),
        tool_calls=_assemble_calls(calls),
        usage=usage,
        stop_reason=stop_reason,
        reasoning="".join(thinking),
    )


def _merge_call_fragment(calls: dict[int, dict[str, str]], fragment: ToolCallDelta) -> None:
    """Fold one fragment into the call it belongs to.

    OpenAI sends the id and name once and splits `arguments` across chunks; the
    call only exists as the concatenation. Index is the join key.
    """
    entry = calls.setdefault(fragment.index, {"id": "", "name": "", "arguments": ""})
    if fragment.id:
        entry["id"] = fragment.id
    if fragment.name:
        entry["name"] = fragment.name
    entry["arguments"] += fragment.arguments


def _assemble_calls(calls: dict[int, dict[str, str]]) -> list[ToolCall]:
    assembled: list[ToolCall] = []
    for index, entry in sorted(calls.items()):
        assembled.append(
            ToolCall(
                id=entry["id"] or f"call_{index}",
                name=entry["name"],
                arguments=_parse_arguments(index, entry["arguments"]),
            )
        )
    return assembled


def _parse_arguments(index: int, arguments: str) -> dict[str, object]:
    """Parse one tool's arguments string; refuse rather than run an empty dict."""
    try:
        parsed = json.loads(arguments) if arguments.strip() else {}
    except json.JSONDecodeError as error:
        # Sending back an empty dict would run the tool with arguments nobody
        # wrote.
        raise ProviderError(
            f"tool call {index} arguments are not JSON: {arguments[:200]}"
        ) from error
    if not isinstance(parsed, dict):
        raise ProviderError("tool call arguments are not an object")
    return parsed


class EchoProvider:
    """Answers by echoing the last user message, or by emitting scripted calls.

    Scripted replies let a test drive a multi-step turn without pretending a
    model exists. When the script runs out it falls back to echo, so a test that
    under-scripts still terminates.
    """

    def __init__(self, script: list[Reply] | None = None) -> None:
        self.kind = "echo"
        self.base_url = ""
        self.model = "echo"
        self.streaming = False
        self.script: list[Reply] = list(script or [])
        self.seen: list[list[dict[str, object]]] = []

    def stream(self, req: CompletionRequest) -> Iterator[ProviderEvent]:
        self.seen.append([dict(message) for message in req.messages])
        if self.script:
            reply = self.script.pop(0)
        else:
            last = ""
            for message in reversed(req.messages):
                if message.get("role") == "user":
                    raw_content = message.get("content", "")
                    if isinstance(raw_content, list):
                        last = " ".join(
                            str(part.get("text") or "")
                            for part in raw_content
                            if isinstance(part, dict) and part.get("type") == "text"
                        )
                    else:
                        last = str(raw_content)
                    break
            reply = Reply(text=last)
        yield from _reply_events(reply)


def _reply_events(reply: Reply) -> Iterator[ProviderEvent]:
    """A scripted reply as events. One piece: streaming is plumbing, not the test."""
    # A non-streaming answer carries its reasoning on the Reply; yielding it as
    # a ThinkingDelta puts it on the same path a streamed trace takes, so the
    # client and the loop treat both the same.
    if reply.reasoning:
        yield ThinkingDelta(reply.reasoning)
    if reply.text:
        yield TextDelta(reply.text)
    for index, call in enumerate(reply.tool_calls):
        yield ToolCallDelta(
            index=index,
            id=call.id,
            name=call.name,
            arguments=json.dumps(call.arguments, sort_keys=True),
        )
    yield reply.usage
    yield Stop(reply.stop_reason)


class OpenAIProvider:
    """OpenAI-compatible chat completions over urllib.

    No retry. The plan says a retry is a decision, so it is made by the caller
    and recorded, not buried here. The prompt is sent byte for byte: no prefix,
    no rewriting, no refusal repair.
    """

    def __init__(
        self, config: Config | ProviderSpec, api_key: str, record: Path | None = None
    ) -> None:
        spec = config if isinstance(config, ProviderSpec) else resolve_specs(config)[0]
        self.name = spec.name
        self.kind = spec.kind
        self.base_url = spec.base_url.rstrip("/")
        self.model = spec.model
        self.timeout_s = spec.timeout_s
        self.streaming = spec.stream
        self.retries = spec.retries
        self.api_key = api_key
        self.record = record
        self.headers = header_pairs(spec.headers)

    def stream(self, req: CompletionRequest) -> Iterator[ProviderEvent]:
        body: dict[str, object] = {
            "model": self.model,
            "messages": _openai_messages(req.messages),
            "stream": self.streaming,
        }
        if req.tools:
            body["tools"] = req.tools
        if req.reasoning_effort:
            body["reasoning_effort"] = req.reasoning_effort
        encoded = json.dumps(body).encode("utf-8")
        request = urllib.request.Request(
            f"{self.base_url}/chat/completions",
            data=encoded,
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {self.api_key}",
                **self.headers,
            },
            method="POST",
        )
        recorder = Recorder(self.record, body, self.api_key) if self.record is not None else None
        try:
            response = net.open_url(request, self.timeout_s)
        except urllib.error.HTTPError as error:
            detail = error.read().decode("utf-8", errors="replace")
            if recorder is not None:
                recorder.set_error(error.code, detail)
                recorder.write()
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
        except Exception as error:
            # Anything else the network stack raises on the way to a response
            # (a TLS quirk, a Termux ssl ValueError out of the handshake):
            # still transport, still a ProviderError, never a traceback that
            # dies out of stream().
            raise ProviderError(f"transport: {type(error).__name__}: {error}") from error

        with _tracked(response):
            if self.streaming:
                # _sse_events wraps its own transport reads. A delta-sink error
                # is the client's failure, so the stream is consumed outside the
                # handler above and that error passes through.
                try:
                    yield from _sse_events(_feed(response, recorder))
                except ProviderError:
                    # A stream that broke mid-way is still the bytes that came
                    # over the wire; recording it lets the failure be replayed.
                    if recorder is not None:
                        recorder.write()
                    raise
                if recorder is not None:
                    recorder.write()
                return
            try:
                raw = response.read().decode("utf-8", errors="strict")
            except _TRANSPORT_ERRORS as error:
                raise ProviderError(f"transport: {error}") from error
            except UnicodeDecodeError as error:
                raise ProviderError(f"transport: provider body is not UTF-8: {error}") from error
            except Exception as error:
                raise ProviderError(
                    f"transport: {type(error).__name__}: {error}"
                ) from error

        if recorder is not None:
            recorder.set_body(raw)
            recorder.write()
        try:
            payload = json.loads(raw)
        except json.JSONDecodeError as error:
            raise ProviderError(f"invalid JSON from provider: {raw[:500]}") from error
        yield from _reply_events(parse_completion(payload, raw))


def _feed(response: Iterable[bytes], recorder: Recorder | None) -> Iterator[bytes]:
    """Yield response lines unchanged, noting each one the recorder sees."""
    iterator = iter(response)
    while True:
        try:
            raw = next(iterator)
        except StopIteration:
            return
        if recorder is not None:
            recorder.add_line(raw)
        yield raw


class Recorder:
    """One redacted HTTP exchange on its way to a cassette file.

    The Authorization header is never written; the exact API key value is
    replaced by [REDACTED] wherever it appears, request body included. A
    cassette that leaks the key is worse than no cassette.
    """

    def __init__(self, path: Path, request: dict[str, object], secret: str) -> None:
        self.path = Path(path)
        self.request = request
        self.secret = secret
        self.lines: list[str] = []
        self.body: str | None = None
        self.error: tuple[int, str] | None = None

    def _clean(self, text: str) -> str:
        return text.replace(self.secret, "[REDACTED]") if self.secret else text

    def add_line(self, raw: bytes) -> None:
        self.lines.append(self._clean(raw.decode("utf-8", errors="replace")))

    def set_body(self, raw: str) -> None:
        self.body = self._clean(raw)

    def set_error(self, status: int, body: str) -> None:
        self.error = (status, self._clean(body))

    def write(self) -> None:
        exchange: dict[str, object] = {"request": {"body": _redact(self.request, self.secret)}}
        if self.error is not None:
            exchange["error"] = {"status": self.error[0], "body": self.error[1]}
        elif self.body is not None:
            exchange["streaming"] = False
            exchange["body"] = self.body
        else:
            exchange["streaming"] = True
            exchange["lines"] = list(self.lines)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(exchange, ensure_ascii=False, sort_keys=True) + "\n")


def _redact(value: object, secret: str) -> object:
    """Replace the known secret in every string inside a JSON-shaped tree."""
    if isinstance(value, str):
        return value.replace(secret, "[REDACTED]") if secret else value
    if isinstance(value, list):
        return [_redact(item, secret) for item in value]
    if isinstance(value, dict):
        return {str(key): _redact(item, secret) for key, item in value.items()}
    return value


class CassetteProvider:
    """Replay recorded HTTP exchanges through the real parser.

    The cassette stores the response lines the SSE reader saw, so replaying it
    runs `_sse_events` and `parse_completion` on the same bytes the live
    provider produced. A vendor quirk that breaks live breaks here too, and an
    HTTP error replayed from the cassette raises the same ProviderError.
    """

    def __init__(self, exchanges: list[dict[str, object]]) -> None:
        self.kind = "cassette"
        self.base_url = ""
        self.model = "cassette"
        self.streaming = False
        self._exchanges = list(exchanges)
        self._next = 0
        self.seen: list[dict[str, object]] = []

    @classmethod
    def from_path(cls, path: Path) -> CassetteProvider:
        exchanges: list[dict[str, object]] = []
        text = Path(path).read_text(encoding="utf-8")
        for number, line in enumerate(text.splitlines(), 1):
            if not line.strip():
                continue
            try:
                parsed = json.loads(line)
            except json.JSONDecodeError as error:
                raise ProviderError(
                    f"cassette {path} line {number} is not JSON: {error}"
                ) from error
            if not isinstance(parsed, dict):
                raise ProviderError(f"cassette {path} line {number} is not an object")
            exchanges.append(parsed)
        return cls(exchanges)

    def stream(self, req: CompletionRequest) -> Iterator[ProviderEvent]:
        self.seen.append({"messages": req.messages, "tools": req.tools})
        if self._next >= len(self._exchanges):
            raise ProviderError(f"cassette exhausted after {self._next} exchange(s)")
        exchange = self._exchanges[self._next]
        self._next += 1
        error = exchange.get("error")
        if isinstance(error, dict):
            raw_status = error.get("status")
            raw_body = error.get("body")
            status = raw_status if isinstance(raw_status, int) else 0
            body_text = raw_body if isinstance(raw_body, str) else ""
            raise ProviderError(f"HTTP {status}: {body_text}", status=status, body=body_text)
        if exchange.get("streaming"):
            lines = exchange.get("lines")
            if not isinstance(lines, list) or not all(isinstance(line, str) for line in lines):
                raise ProviderError("cassette exchange has no lines list")
            yield from _sse_events([line.encode("utf-8") for line in lines])
            return
        body = exchange.get("body")
        if not isinstance(body, str):
            raise ProviderError("cassette exchange has neither lines nor a body")
        try:
            payload = json.loads(body)
        except json.JSONDecodeError as error:
            raise ProviderError(f"invalid JSON from cassette: {body[:500]}") from error
        yield from _reply_events(parse_completion(payload, body))


def _sse_events(response: Iterable[bytes]) -> Iterator[ProviderEvent]:
    """Read one SSE completion and emit its events as they arrive.

    `finish_reason` and `[DONE]` are the only signals that a stream finished:
    an empty delta at the end is normal and does not mean done.
    """
    stop_reason: str | None = None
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
            yield _usage_from(chunk["usage"])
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
                yield TextDelta(content)
            thinking = delta.get("reasoning_content")
            if not isinstance(thinking, str):
                thinking = delta.get("reasoning")
            if isinstance(thinking, str) and thinking:
                yield ThinkingDelta(thinking)
            fragments = delta.get("tool_calls")
            if isinstance(fragments, list):
                for fragment in fragments:
                    yield _call_fragment(fragment)
        reason = first.get("finish_reason")
        if isinstance(reason, str):
            stop_reason = reason
            finished = True

    if not finished:
        raise ProviderError(f"stream ended before the completion finished: {last_chunk[:500]}")
    yield Stop(stop_reason if stop_reason is not None else "stop")


def _transport_lines(response: Iterable[bytes]) -> Iterator[bytes]:
    """Yield lines, turning a broken transport into a ProviderError.

    Only reading the response is wrapped. An error raised by the caller while
    consuming an event is the client's failure, not the provider's, and must not
    be recorded against the model.
    """
    iterator = iter(response)
    while True:
        try:
            yield next(iterator)
        except StopIteration:
            return
        except _TRANSPORT_ERRORS as error:
            raise ProviderError(f"transport: {error}") from error


def _call_fragment(fragment: object) -> ToolCallDelta:
    """One streamed fragment as a ToolCallDelta, refusing a non-integer index."""
    if not isinstance(fragment, dict):
        raise ProviderError("stream tool call is not an object")
    index = fragment.get("index", 0)
    if isinstance(index, bool) or not isinstance(index, int):
        raise ProviderError("stream tool call has no integer index")
    identifier = fragment.get("id")
    name = ""
    arguments = ""
    function = fragment.get("function")
    if isinstance(function, dict):
        raw_name = function.get("name")
        if isinstance(raw_name, str):
            name = raw_name
        raw_arguments = function.get("arguments")
        if isinstance(raw_arguments, str):
            arguments = raw_arguments
    return ToolCallDelta(
        index=index,
        id=identifier if isinstance(identifier, str) else "",
        name=name,
        arguments=arguments,
    )


def _usage_from(raw: dict[str, object]) -> Usage:
    prompt = raw.get("prompt_tokens")
    completion = raw.get("completion_tokens")
    return Usage(
        prompt_tokens=prompt if isinstance(prompt, int) else 0,
        completion_tokens=completion if isinstance(completion, int) else 0,
    )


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
                parsed = _parse_arguments(index, arguments)
            elif isinstance(arguments, dict):
                parsed = arguments
            elif arguments is None:
                parsed = {}
            else:
                raise ProviderError("tool call arguments are neither string nor object")
            calls.append(
                ToolCall(
                    id=str(raw_call.get("id") or f"call_{index}"),
                    name=str(function.get("name") or ""),
                    arguments=parsed,
                )
            )

    usage_raw = payload.get("usage")
    usage = _usage_from(usage_raw) if isinstance(usage_raw, dict) else Usage()

    reasoning_raw = message.get("reasoning_content")
    reasoning = reasoning_raw if isinstance(reasoning_raw, str) else ""

    stop_reason = first.get("finish_reason")
    return Reply(
        text=text,
        tool_calls=calls,
        usage=usage,
        stop_reason=stop_reason if isinstance(stop_reason, str) else "stop",
        reasoning=reasoning,
    )


ANTHROPIC_VERSION = "2023-06-01"
# Anthropic requires max_tokens on every request. The loop's own token budget
# (budget.max_tokens_per_turn) is the real ceiling; this is the per-reply cap.
ANTHROPIC_MAX_TOKENS = 8192
_ANTHROPIC_STOP = {
    "end_turn": "stop",
    "stop_sequence": "stop",
    "tool_use": "tool_calls",
    "max_tokens": "length",
}


def _as_provider_error(error: Exception) -> ProviderError:
    if isinstance(error, ProviderError):
        return error
    if isinstance(error, urllib.error.HTTPError):
        detail = error.read().decode("utf-8", errors="replace")
        return ProviderError(f"HTTP {error.code}: {detail}", status=error.code, body=detail)
    if isinstance(error, urllib.error.URLError):
        return ProviderError(f"transport: {error.reason}")
    return ProviderError(f"transport: {error}")


def _openai_content(content: object) -> object:
    """A parts list (text + image) -> OpenAI chat content blocks; strings pass."""
    if not isinstance(content, list):
        return content
    out: list[dict[str, object]] = []
    for part in content:
        if not isinstance(part, dict):
            continue
        if part.get("type") == "image":
            out.append({"type": "image_url", "image_url": {"url": data_url(part)}})
        elif part.get("type") == "text":
            out.append({"type": "text", "text": str(part.get("text") or "")})
    return out


def _openai_messages(messages: list[dict[str, object]]) -> list[dict[str, object]]:
    out: list[dict[str, object]] = []
    for message in messages:
        item = dict(message)
        item["content"] = _openai_content(message.get("content"))
        out.append(item)
    return out


def _anthropic_messages(
    messages: list[dict[str, object]],
) -> tuple[str, list[dict[str, object]]]:
    """OpenAI-shaped history -> (system string, Anthropic messages).

    Anthropic rules this maps onto: the system prompt is a top-level string;
    roles alternate; tool results are `tool_result` blocks inside a user
    message; assistant tool calls are `tool_use` blocks. Consecutive blocks
    for one role are merged, which is what a multi-tool loop produces.
    """
    system_parts: list[str] = []
    out: list[dict[str, object]] = []

    def push(role: str, blocks: list[dict[str, object]]) -> None:
        if out and out[-1]["role"] == role:
            previous = out[-1]["content"]
            if isinstance(previous, list):
                out[-1]["content"] = [*previous, *blocks]
                return
        out.append({"role": role, "content": blocks})

    for message in messages:
        role = message.get("role")
        if role == "system":
            system_parts.append(str(message.get("content") or ""))
        elif role == "assistant":
            blocks: list[dict[str, object]] = []
            text = str(message.get("content") or "")
            if text:
                blocks.append({"type": "text", "text": text})
            raw_calls = message.get("tool_calls")
            for call in raw_calls if isinstance(raw_calls, list) else []:
                if not isinstance(call, dict):
                    continue
                function = call.get("function") or {}
                raw_args = function.get("arguments") if isinstance(function, dict) else "{}"
                try:
                    args = json.loads(raw_args) if isinstance(raw_args, str) else raw_args
                except json.JSONDecodeError:
                    args = {}
                if not isinstance(args, dict):
                    args = {}
                blocks.append(
                    {
                        "type": "tool_use",
                        "id": str(call.get("id") or ""),
                        "name": str(function.get("name") or "") if isinstance(function, dict) else "",
                        "input": args,
                    }
                )
            push("assistant", blocks or [{"type": "text", "text": ""}])
        elif role == "tool":
            blocks = [
                {
                    "type": "tool_result",
                    "tool_use_id": str(message.get("tool_call_id") or ""),
                    "content": str(message.get("content") or ""),
                }
            ]
            push("user", blocks)
        else:
            content = message.get("content")
            if isinstance(content, list):
                blocks = []
                for part in content:
                    if not isinstance(part, dict):
                        continue
                    if part.get("type") == "image":
                        blocks.append(
                            {
                                "type": "image",
                                "source": {
                                    "type": "base64",
                                    "media_type": str(part.get("media_type") or ""),
                                    "data": str(part.get("data") or ""),
                                },
                            }
                        )
                    elif part.get("type") == "text":
                        blocks.append({"type": "text", "text": str(part.get("text") or "")})
                push("user", blocks or [{"type": "text", "text": ""}])
            else:
                text = content if isinstance(content, str) else json.dumps(content)
                push("user", [{"type": "text", "text": text}])
    return "\n\n".join(part for part in system_parts if part), out


def _anthropic_tools(tools: list[dict[str, object]]) -> list[dict[str, object]]:
    """OpenAI function tools -> Anthropic tool definitions (input_schema)."""
    out: list[dict[str, object]] = []
    for tool in tools:
        if tool.get("type") != "function":
            continue
        function = tool.get("function") or {}
        if not isinstance(function, dict):
            continue
        out.append(
            {
                "name": str(function.get("name") or ""),
                "description": str(function.get("description") or ""),
                "input_schema": function.get("parameters")
                or {"type": "object", "properties": {}},
            }
        )
    return out


def _anthropic_usage(raw: object) -> Usage:
    usage = raw if isinstance(raw, dict) else {}
    return Usage(
        prompt_tokens=int(usage.get("input_tokens") or 0),
        completion_tokens=int(usage.get("output_tokens") or 0),
        cache_read_tokens=int(usage.get("cache_read_input_tokens") or 0),
        cache_write_tokens=int(usage.get("cache_creation_input_tokens") or 0),
    )


def _anthropic_reply(payload: object, raw: str = "") -> Reply:
    if not isinstance(payload, dict):
        raise ProviderError(f"provider answer is not an object: {raw[:200]}")
    content = payload.get("content")
    if not isinstance(content, list):
        raise ProviderError(f"provider answer has no content list: {raw[:200]}")
    texts: list[str] = []
    thinking: list[str] = []
    calls: list[ToolCall] = []
    for index, block in enumerate(content):
        if not isinstance(block, dict):
            continue
        if block.get("type") == "text":
            texts.append(str(block.get("text") or ""))
        elif block.get("type") == "thinking":
            thinking.append(str(block.get("thinking") or ""))
        elif block.get("type") == "tool_use":
            raw_input = block.get("input")
            calls.append(
                ToolCall(
                    id=str(block.get("id") or f"call_{index}"),
                    name=str(block.get("name") or ""),
                    arguments=raw_input if isinstance(raw_input, dict) else {},
                )
            )
    usage = _anthropic_usage(payload.get("usage"))
    stop_reason = str(payload.get("stop_reason") or "end_turn")
    return Reply(
        text="".join(texts),
        tool_calls=calls,
        usage=usage,
        stop_reason=_ANTHROPIC_STOP.get(stop_reason, "stop"),
        reasoning="".join(thinking),
    )


def _anthropic_stream(lines: Iterable[bytes]) -> Iterator[ProviderEvent]:
    """Anthropic SSE -> the same events the loop already assembles."""
    prompt_tokens = 0
    completion_tokens = 0
    cache_read = 0
    cache_write = 0
    stop_reason = "end_turn"
    for raw in lines:
        line = raw.decode("utf-8", errors="replace").strip() if isinstance(raw, bytes) else str(raw).strip()
        if not line.startswith("data:"):
            continue
        data = line[5:].strip()
        if not data:
            continue
        try:
            payload = json.loads(data)
        except json.JSONDecodeError as error:
            raise ProviderError(f"invalid SSE line from provider: {line[:200]}") from error
        if not isinstance(payload, dict):
            continue
        kind = payload.get("type")
        if kind == "message_start":
            message = payload.get("message") or {}
            usage = message.get("usage") if isinstance(message, dict) else {}
            if isinstance(usage, dict):
                prompt_tokens = int(usage.get("input_tokens") or 0)
                completion_tokens = int(usage.get("output_tokens") or 0)
                cache_read = int(usage.get("cache_read_input_tokens") or 0)
                cache_write = int(usage.get("cache_creation_input_tokens") or 0)
        elif kind == "content_block_start":
            index = int(payload.get("index") or 0)
            block = payload.get("content_block") or {}
            if isinstance(block, dict) and block.get("type") == "tool_use":
                yield ToolCallDelta(
                    index=index,
                    id=str(block.get("id") or ""),
                    name=str(block.get("name") or ""),
                )
        elif kind == "content_block_delta":
            index = int(payload.get("index") or 0)
            delta = payload.get("delta") or {}
            if not isinstance(delta, dict):
                continue
            if delta.get("type") == "text_delta":
                yield TextDelta(str(delta.get("text") or ""))
            elif delta.get("type") == "thinking_delta":
                yield ThinkingDelta(str(delta.get("thinking") or ""))
            elif delta.get("type") == "input_json_delta":
                yield ToolCallDelta(index=index, arguments=str(delta.get("partial_json") or ""))
        elif kind == "message_delta":
            delta = payload.get("delta") or {}
            if isinstance(delta, dict) and delta.get("stop_reason"):
                stop_reason = str(delta["stop_reason"])
            usage = payload.get("usage") or {}
            if isinstance(usage, dict):
                if "output_tokens" in usage:
                    completion_tokens = int(usage.get("output_tokens") or 0)
                if "input_tokens" in usage:
                    prompt_tokens = int(usage.get("input_tokens") or 0)
                if "cache_read_input_tokens" in usage:
                    cache_read = int(usage.get("cache_read_input_tokens") or 0)
                if "cache_creation_input_tokens" in usage:
                    cache_write = int(usage.get("cache_creation_input_tokens") or 0)
        elif kind == "message_stop":
            yield Usage(
                prompt_tokens=prompt_tokens,
                completion_tokens=completion_tokens,
                cache_read_tokens=cache_read,
                cache_write_tokens=cache_write,
            )
            yield Stop(_ANTHROPIC_STOP.get(stop_reason, "stop"))
            return
        elif kind == "error":
            stream_error = payload.get("error") or {}
            if isinstance(stream_error, dict):
                raise ProviderError(
                    f"stream error: {stream_error.get('type', 'error')}: "
                    f"{stream_error.get('message', '')}"
                )
            raise ProviderError(f"stream error: {payload}")
    raise ProviderError("stream ended before the completion finished: ")


class AnthropicProvider:
    """Anthropic Messages API (POST {base_url}/messages), streaming or not.

    Differences from OpenAI that this class absorbs: system is a top-level
    string, tool calls are `tool_use` blocks (`input_json_delta` fragments on
    the wire), tool results are `tool_result` blocks in a user message, and
    the auth header is `x-api-key` plus `anthropic-version`.
    """

    def __init__(
        self, config: Config | ProviderSpec, api_key: str, record: Path | None = None
    ) -> None:
        spec = config if isinstance(config, ProviderSpec) else resolve_specs(config)[0]
        self.name = spec.name
        self.kind = "anthropic"
        self.base_url = spec.base_url.rstrip("/")
        self.model = spec.model
        self.timeout_s = spec.timeout_s
        self.streaming = spec.stream
        self.retries = spec.retries
        self.api_key = api_key
        self.record = record
        self.headers = header_pairs(spec.headers)
        self.prompt_cache = spec.prompt_cache

    def stream(self, req: CompletionRequest) -> Iterator[ProviderEvent]:
        system, messages = _anthropic_messages(req.messages)
        body: dict[str, object] = {
            "model": self.model,
            "max_tokens": ANTHROPIC_MAX_TOKENS,
            "messages": messages,
            "stream": self.streaming,
        }
        if system:
            if self.prompt_cache:
                # One breakpoint on the system prompt: the large stable block
                # (authority, rules, skills catalog) is cached across turns.
                body["system"] = [
                    {
                        "type": "text",
                        "text": system,
                        "cache_control": {"type": "ephemeral"},
                    }
                ]
            else:
                body["system"] = system
        if req.tools:
            tools = _anthropic_tools(req.tools)
            if self.prompt_cache and tools:
                # The tool table is the other stable block; marking its last
                # entry caches the whole prefix up to there.
                tools[-1] = {**tools[-1], "cache_control": {"type": "ephemeral"}}
            body["tools"] = tools
        encoded = json.dumps(body).encode("utf-8")
        request = urllib.request.Request(
            f"{self.base_url}/messages",
            data=encoded,
            headers={
                "Content-Type": "application/json",
                "x-api-key": self.api_key,
                "anthropic-version": ANTHROPIC_VERSION,
                **self.headers,
            },
            method="POST",
        )
        recorder = Recorder(self.record, body, self.api_key) if self.record is not None else None
        try:
            response = net.open_url(request, self.timeout_s)
        except urllib.error.HTTPError as error:
            detail = error.read().decode("utf-8", errors="replace")
            if recorder is not None:
                recorder.set_error(error.code, detail)
                recorder.write()
            raise ProviderError(
                f"HTTP {error.code}: {detail}", status=error.code, body=detail
            ) from error
        except (urllib.error.URLError, *_TRANSPORT_ERRORS) as error:
            raise _as_provider_error(error) from error
        except Exception as error:
            raise ProviderError(f"transport: {type(error).__name__}: {error}") from error

        with _tracked(response):
            if self.streaming:
                try:
                    yield from _anthropic_stream(_feed(response, recorder))
                except ProviderError:
                    if recorder is not None:
                        recorder.write()
                    raise
                if recorder is not None:
                    recorder.write()
                return
            try:
                raw = response.read().decode("utf-8", errors="strict")
            except _TRANSPORT_ERRORS as error:
                raise ProviderError(f"transport: {error}") from error
            except UnicodeDecodeError as error:
                raise ProviderError(f"transport: provider body is not UTF-8: {error}") from error
            except Exception as error:
                raise ProviderError(
                    f"transport: {type(error).__name__}: {error}"
                ) from error

        if recorder is not None:
            recorder.set_body(raw)
            recorder.write()
        try:
            payload = json.loads(raw)
        except json.JSONDecodeError as error:
            raise ProviderError(f"invalid JSON from provider: {raw[:500]}") from error
        yield from _reply_events(_anthropic_reply(payload, raw))


# ------------------------------------------------------------------ responses


def _responses_input(messages: list[dict[str, object]]) -> list[dict[str, object]]:
    """Chat messages -> Responses `input` items.

    The Responses wire has no `tool_calls` field on an assistant message:
    calls ride as separate `function_call` items and tool output as
    `function_call_output` items keyed by call_id.
    """
    items: list[dict[str, object]] = []
    for message in messages:
        role = str(message.get("role") or "user")
        content = message.get("content")
        text = (
            content
            if isinstance(content, str)
            else ("" if content is None else json.dumps(content))
        )
        if role == "tool":
            items.append(
                {
                    "type": "function_call_output",
                    "call_id": str(message.get("tool_call_id") or message.get("call_id") or ""),
                    "output": text,
                }
            )
            continue
        if role == "assistant":
            calls = message.get("tool_calls") or []
            if text or not calls:
                items.append({"role": "assistant", "content": text})
            if isinstance(calls, list):
                for call in calls:
                    if not isinstance(call, dict):
                        continue
                    function = call.get("function") or {}
                    if not isinstance(function, dict):
                        function = {}
                    items.append(
                        {
                            "type": "function_call",
                            "call_id": str(call.get("id") or ""),
                            "name": str(function.get("name") or ""),
                            "arguments": str(function.get("arguments") or "{}"),
                        }
                    )
            continue
        if isinstance(content, list):
            blocks: list[dict[str, object]] = []
            for part in content:
                if not isinstance(part, dict):
                    continue
                if part.get("type") == "image":
                    blocks.append({"type": "input_image", "image_url": data_url(part)})
                elif part.get("type") == "text":
                    blocks.append({"type": "input_text", "text": str(part.get("text") or "")})
            items.append({"role": role, "content": blocks})
            continue
        items.append({"role": role, "content": text})
    return items


def _responses_tools(tools: list[dict[str, object]]) -> list[dict[str, object]]:
    """Chat `tools` ([{type: function, function: {...}}]) -> flat Responses tools."""
    converted: list[dict[str, object]] = []
    for tool in tools:
        function = tool.get("function") if isinstance(tool, dict) else None
        if isinstance(tool, dict) and isinstance(function, dict):
            converted.append(
                {
                    "type": "function",
                    "name": str(function.get("name") or ""),
                    "description": str(function.get("description") or ""),
                    "parameters": function.get("parameters")
                    or {"type": "object", "properties": {}},
                }
            )
        elif isinstance(tool, dict):
            converted.append(tool)
    return converted


def _responses_usage(raw: object) -> Usage:
    usage = raw if isinstance(raw, dict) else {}
    return Usage(
        prompt_tokens=int(usage.get("input_tokens") or 0),
        completion_tokens=int(usage.get("output_tokens") or 0),
    )


def _responses_reply(payload: object, raw: str = "") -> Reply:
    if not isinstance(payload, dict):
        raise ProviderError(f"unexpected Responses body from provider: {raw[:500]}")
    texts: list[str] = []
    calls: list[ToolCall] = []
    output = payload.get("output")
    if isinstance(output, list):
        for item in output:
            if not isinstance(item, dict):
                continue
            kind = item.get("type")
            if kind == "message":
                for block in item.get("content") or []:
                    if isinstance(block, dict) and block.get("type") in ("output_text", "text"):
                        texts.append(str(block.get("text") or ""))
            elif kind == "function_call":
                arguments: dict[str, object] = {}
                try:
                    loaded = json.loads(str(item.get("arguments") or "{}"))
                except json.JSONDecodeError:
                    loaded = {}
                if isinstance(loaded, dict):
                    arguments = loaded
                calls.append(
                    ToolCall(
                        id=str(item.get("call_id") or item.get("id") or ""),
                        name=str(item.get("name") or ""),
                        arguments=arguments,
                    )
                )
    if not texts and isinstance(payload.get("output_text"), str):
        texts.append(payload["output_text"])
    incomplete = payload.get("status") == "incomplete"
    return Reply(
        text="".join(texts),
        tool_calls=calls,
        usage=_responses_usage(payload.get("usage")),
        stop_reason="tool_calls" if calls else ("length" if incomplete else "stop"),
    )


def _responses_stream(lines: Iterable[bytes]) -> Iterator[ProviderEvent]:
    """Responses SSE events -> the loop's TextDelta/ToolCallDelta events."""
    names: dict[int, tuple[str, str]] = {}
    args_seen: set[int] = set()
    saw_call = False
    for raw in lines:
        line = (
            raw.decode("utf-8", errors="replace").strip()
            if isinstance(raw, bytes)
            else str(raw).strip()
        )
        if not line.startswith("data:"):
            continue
        data = line[5:].strip()
        if not data or data == "[DONE]":
            continue
        try:
            payload = json.loads(data)
        except json.JSONDecodeError as error:
            raise ProviderError(f"invalid SSE line from provider: {line[:200]}") from error
        if not isinstance(payload, dict):
            continue
        kind = payload.get("type")
        if kind == "response.output_text.delta":
            yield TextDelta(str(payload.get("delta") or ""))
        elif kind in ("response.reasoning_summary_text.delta", "response.reasoning_text.delta"):
            yield ThinkingDelta(str(payload.get("delta") or ""))
        elif kind == "response.output_item.added":
            item = payload.get("item") or {}
            if isinstance(item, dict) and item.get("type") == "function_call":
                index = int(payload.get("output_index") or 0)
                call_id = str(item.get("call_id") or item.get("id") or "")
                name = str(item.get("name") or "")
                names[index] = (call_id, name)
                saw_call = True
                yield ToolCallDelta(index=index, id=call_id, name=name, arguments="")
        elif kind == "response.function_call_arguments.delta":
            index = int(payload.get("output_index") or 0)
            args_seen.add(index)
            call_id, name = names.get(index, ("", ""))
            yield ToolCallDelta(
                index=index, id=call_id, name=name, arguments=str(payload.get("delta") or "")
            )
        elif kind == "response.output_item.done":
            item = payload.get("item") or {}
            if isinstance(item, dict) and item.get("type") == "function_call":
                index = int(payload.get("output_index") or 0)
                saw_call = True
                if index not in args_seen:
                    known_id, known_name = names.get(index, ("", ""))
                    yield ToolCallDelta(
                        index=index,
                        id=str(item.get("call_id") or item.get("id") or known_id),
                        name=str(item.get("name") or known_name),
                        arguments=str(item.get("arguments") or "{}"),
                    )
        elif kind == "response.completed":
            response = payload.get("response") or {}
            if not isinstance(response, dict):
                response = {}
            yield _responses_usage(response.get("usage"))
            incomplete = response.get("status") == "incomplete"
            yield Stop("tool_calls" if saw_call else ("length" if incomplete else "stop"))
            return
        elif kind in ("response.failed", "error"):
            response_error = payload.get("error") or {}
            if isinstance(response_error, dict):
                detail = str(
                    response_error.get("message") or response_error.get("code") or response_error
                )
            else:
                detail = str(response_error or payload)
            raise ProviderError(f"stream error: {detail}")
    raise ProviderError("stream ended before the completion finished: ")


class ResponsesProvider:
    """OpenAI Responses wire (POST {base_url}/responses), streaming or not.

    Kiro's runtime speaks this one and wants `origin` plus the `profileArn`
    from the login in the body, which is what `extra_body` carries; a plain
    OpenAI Responses endpoint leaves it empty.
    """

    def __init__(
        self,
        config: Config | ProviderSpec,
        api_key: str,
        record: Path | None = None,
        extra_body: dict[str, object] | None = None,
    ) -> None:
        spec = config if isinstance(config, ProviderSpec) else resolve_specs(config)[0]
        self.name = spec.name
        self.kind = "responses"
        self.base_url = spec.base_url.rstrip("/")
        self.model = spec.model
        self.timeout_s = spec.timeout_s
        self.streaming = spec.stream
        self.retries = spec.retries
        self.api_key = api_key
        self.record = record
        self.headers = header_pairs(spec.headers)
        self.extra_body = dict(extra_body or {})

    def stream(self, req: CompletionRequest) -> Iterator[ProviderEvent]:
        body: dict[str, object] = {
            "model": self.model,
            "input": _responses_input(req.messages),
            "stream": self.streaming,
        }
        if req.tools:
            body["tools"] = _responses_tools(req.tools)
        if req.reasoning_effort:
            body["reasoning"] = {"effort": req.reasoning_effort}
        body.update(self.extra_body)
        encoded = json.dumps(body).encode("utf-8")
        request = urllib.request.Request(
            f"{self.base_url}/responses",
            data=encoded,
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {self.api_key}",
                **self.headers,
            },
            method="POST",
        )
        recorder = Recorder(self.record, body, self.api_key) if self.record is not None else None
        try:
            response = net.open_url(request, self.timeout_s)
        except urllib.error.HTTPError as error:
            detail = error.read().decode("utf-8", errors="replace")
            if recorder is not None:
                recorder.set_error(error.code, detail)
                recorder.write()
            raise ProviderError(
                f"HTTP {error.code}: {detail}", status=error.code, body=detail
            ) from error
        except (urllib.error.URLError, *_TRANSPORT_ERRORS) as error:
            raise _as_provider_error(error) from error
        except Exception as error:
            raise ProviderError(f"transport: {type(error).__name__}: {error}") from error

        with _tracked(response):
            if self.streaming:
                try:
                    yield from _responses_stream(_feed(response, recorder))
                except ProviderError:
                    if recorder is not None:
                        recorder.write()
                    raise
                if recorder is not None:
                    recorder.write()
                return
            try:
                raw = response.read().decode("utf-8", errors="strict")
            except _TRANSPORT_ERRORS as error:
                raise ProviderError(f"transport: {error}") from error
            except UnicodeDecodeError as error:
                raise ProviderError(f"transport: provider body is not UTF-8: {error}") from error
            except Exception as error:
                raise ProviderError(
                    f"transport: {type(error).__name__}: {error}"
                ) from error

        if recorder is not None:
            recorder.set_body(raw)
            recorder.write()
        try:
            payload = json.loads(raw)
        except json.JSONDecodeError as error:
            raise ProviderError(f"invalid JSON from provider: {raw[:500]}") from error
        yield from _reply_events(_responses_reply(payload, raw))


def header_pairs(lines: Iterable[str]) -> dict[str, str]:
    """Parse "Name: value" lines into request headers (last one wins)."""
    pairs: dict[str, str] = {}
    for line in lines:
        name, _, value = line.partition(":")
        if name.strip() and value.strip():
            pairs[name.strip()] = value.strip()
    return pairs


def _provider_key(spec: ProviderSpec, env: dict[str, str], home: Path | None) -> str:
    """The credential for one provider: oauth token, env value, or stored secret."""
    if spec.auth == "oauth":
        from kraken.oauth import OAuthError, access_token

        if home is None:
            raise ProviderError(
                f"provider {spec.name} uses oauth and needs a home to read its token; "
                f"run `kraken auth login {spec.name}`"
            )
        try:
            token = access_token(home, spec.name)
        except OAuthError as error:
            raise ProviderError(f"provider {spec.name}: {error}") from error
        if not token:
            raise ProviderError(
                f"provider {spec.name} has no oauth access token; run `kraken auth login {spec.name}`"
            )
        return token
    api_key = env.get(spec.api_key_env, "")
    if not api_key and home is not None:
        from kraken.secrets import load as load_secrets

        api_key = load_secrets(home).get(spec.api_key_env, "")
    if not api_key:
        raise ProviderError(
            f"provider {spec.name} needs {spec.api_key_env} in the environment; "
            "set it, or set KRAKEN_PROVIDER=echo for a scripted provider"
        )
    return api_key


def build_chain(config: Config, env: dict[str, str], home: Path | None = None) -> list[Provider]:
    """Every configured provider, active first, built and ready.

    `KRAKEN_PROVIDER=<name>` picks a [providers.<name>] table, `echo` gives
    the scripted provider, `KRAKEN_CASSETTE` replays a recording. The key
    comes from the provider's own api_key_env (environment, then
    `<home>/secrets.env`) or, when `auth = "oauth"`, from the token cache
    `kraken auth login` wrote. A missing credential is named in the error
    rather than guessed at (echo stays opt-in).
    """
    override = env.get("KRAKEN_PROVIDER", "")
    if override == "echo":
        return [EchoProvider()]
    cassette = env.get(CASSETTE_ENV, "")
    if cassette:
        return [CassetteProvider.from_path(Path(cassette))]
    specs = resolve_specs(config, active=override or None)
    model_override = env.get(MODEL_ENV, "").strip()
    if model_override and specs:
        specs = [replace(specs[0], model=model_override), *specs[1:]]
    record = env.get(RECORD_ENV, "")
    providers: list[Provider] = []
    for spec in specs:
        api_key = _provider_key(spec, env, home)
        target = Path(record) if record else None
        if spec.kind == "responses":
            extra: dict[str, object] = {}
            if "kiro.dev" in spec.base_url:
                # Kiro's runtime wants the client identity and the profile the
                # login produced; both ride in the body, not in a header.
                extra["origin"] = "KIRO_CLI"
                if home is not None:
                    from kraken.oauth import profile_arn

                    arn = profile_arn(home, spec.name)
                    if arn:
                        extra["profileArn"] = arn
            providers.append(ResponsesProvider(spec, api_key, record=target, extra_body=extra))
        elif spec.kind == "anthropic":
            providers.append(AnthropicProvider(spec, api_key, record=target))
        else:
            providers.append(OpenAIProvider(spec, api_key, record=target))
    return providers


def build_provider(config: Config, env: dict[str, str], home: Path | None = None) -> Provider:
    """The active provider (the chain's head); build_chain returns the rest."""
    return build_chain(config, env, home=home)[0]
