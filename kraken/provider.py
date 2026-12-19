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
import urllib.error
import urllib.request
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Protocol

from kraken.config import Config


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

    @property
    def total_tokens(self) -> int:
        return self.prompt_tokens + self.completion_tokens


@dataclass(frozen=True)
class Reply:
    text: str
    tool_calls: list[ToolCall] = field(default_factory=list)
    usage: Usage = field(default_factory=Usage)
    stop_reason: str = "stop"


@dataclass(frozen=True)
class CompletionRequest:
    """Everything a provider needs to know. No sink: deltas are return values."""

    messages: list[dict[str, object]]
    tools: list[dict[str, object]] = field(default_factory=list)


@dataclass(frozen=True)
class TextDelta:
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


ProviderEvent = TextDelta | ToolCallDelta | Usage | Stop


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

# KRAKEN_RECORD=<path> wraps the real provider so each HTTP exchange lands in a
# cassette file; KRAKEN_CASSETTE=<path> replays it with no network and no key.
RECORD_ENV = "KRAKEN_RECORD"
CASSETTE_ENV = "KRAKEN_CASSETTE"


class Provider(Protocol):
    """Implemented by OpenAIProvider, EchoProvider, and CassetteProvider."""

    def stream(self, req: CompletionRequest) -> Iterator[ProviderEvent]: ...


def collect(events: Iterable[ProviderEvent]) -> Reply:
    """Assemble a Reply from one stream. Pure: same events, same reply.

    A stream that ends without `Stop` raises. Treating the fragment as the
    answer would record a sentence the model never finished as history.
    """
    text: list[str] = []
    calls: dict[int, dict[str, str]] = {}
    usage = Usage()
    stop_reason: str | None = None

    for event in events:
        if isinstance(event, TextDelta):
            text.append(event.text)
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
                    last = str(message.get("content", ""))
                    break
            reply = Reply(text=last)
        yield from _reply_events(reply)


def _reply_events(reply: Reply) -> Iterator[ProviderEvent]:
    """A scripted reply as events. One piece: streaming is plumbing, not the test."""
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

    def __init__(self, config: Config, api_key: str, record: Path | None = None) -> None:
        self.base_url = str(config.get("provider.base_url") or "").rstrip("/")
        self.model = str(config.get("provider.model") or "")
        timeout = config.get("provider.timeout_s")
        self.timeout_s = timeout if isinstance(timeout, int) else 300
        self.streaming = bool(config.get("provider.stream"))
        self.api_key = api_key
        self.record = record

    def stream(self, req: CompletionRequest) -> Iterator[ProviderEvent]:
        body: dict[str, object] = {
            "model": self.model,
            "messages": req.messages,
            "stream": self.streaming,
        }
        if req.tools:
            body["tools"] = req.tools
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
        recorder = Recorder(self.record, body, self.api_key) if self.record is not None else None
        try:
            response = urllib.request.urlopen(request, timeout=self.timeout_s)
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

        with response:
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

        if recorder is not None:
            recorder.set_body(raw)
            recorder.write()
        try:
            payload = json.loads(raw)
        except json.JSONDecodeError as error:
            raise ProviderError(f"invalid JSON from provider: {raw[:500]}") from error
        yield from _reply_events(parse_completion(payload, raw))


def _feed(response: Iterable[bytes], recorder: "Recorder | None") -> Iterator[bytes]:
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
        self._exchanges = list(exchanges)
        self._next = 0
        self.seen: list[dict[str, object]] = []

    @classmethod
    def from_path(cls, path: Path) -> "CassetteProvider":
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
    cassette = env.get(CASSETTE_ENV, "")
    if cassette:
        return CassetteProvider.from_path(Path(cassette))
    env_name = str(config.get("provider.api_key_env") or "KRAKEN_API_KEY")
    api_key = env.get(env_name, "")
    if not api_key:
        raise ProviderError(
            f"provider needs {env_name} in the environment; "
            "set it, or set KRAKEN_PROVIDER=echo for a scripted provider"
        )
    record = env.get(RECORD_ENV, "")
    return OpenAIProvider(config, api_key, record=Path(record) if record else None)
