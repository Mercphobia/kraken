"""Record a real HTTP/SSE exchange into a cassette file for the gate.

There is no provider credential on this machine (docs/12-risiko.md R5), so the
server answering here is a local scripted OpenAI-compatible endpoint. The bytes
in the cassette are still real HTTP over a real socket, parsed by the real
urllib client and the real SSE reader -- which is what makes replay worthwhile.
The vendor quirks of a live provider remain unverified until someone records
one with a key; the format does not change when they do.

Usage:
  python3 scripts/record_cassette.py [--out PATH]

Only `provider.stream` is exercised: one text turn, one tool-call turn, one
rate-limit error, and one prompt that contains the API key so the redaction in
the recorder is visible in the recorded file.
"""

from __future__ import annotations

import argparse
import json
import threading
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from kraken.config import Config
from kraken.provider import CompletionRequest, OpenAIProvider, collect

SECRET = "sk-cassette-secret-not-real"

# Each entry: (status, content_type, body chunks). A chunk is written and
# flushed separately so the client receives a genuinely streamed response.
Scenario = tuple[int, str, list[bytes]]

SCENARIOS: list[Scenario] = [
    (
        200,
        "text/event-stream",
        [
            b'data: {"choices":[{"delta":{"role":"assistant","content":"The lock "}}]}\n\n',
            b'data: {"choices":[{"delta":{"content":"opens with a rake."}}]}\n\n',
            b'data: {"choices":[{"delta":{},"finish_reason":"stop"}]}\n\n',
            b'data: {"usage":{"prompt_tokens":21,"completion_tokens":7}}\n\n',
            b"data: [DONE]\n\n",
        ],
    ),
    (
        200,
        "text/event-stream",
        [
            b'data: {"choices":[{"delta":{"tool_calls":[{"index":0,"id":"call_1",'
            b'"function":{"name":"read","arguments":"{\\"pa"}}]}}]}\n\n',
            b'data: {"choices":[{"delta":{"tool_calls":[{"index":0,'
            b'"function":{"arguments":"th\\":\\"a.txt\\"}"}}]}}]}\n\n',
            b'data: {"choices":[{"delta":{},"finish_reason":"tool_calls"}]}\n\n',
            b"data: [DONE]\n\n",
        ],
    ),
    (
        429,
        "application/json",
        [b'{"error":{"message":"Rate limit reached for test-model"}}'],
    ),
    (
        200,
        "text/event-stream",
        [
            b'data: {"choices":[{"delta":{"content":"Received."}}]}\n\n',
            b'data: {"choices":[{"delta":{},"finish_reason":"stop"}]}\n\n',
            b"data: [DONE]\n\n",
        ],
    ),
]

PROMPTS = [
    "open a pin tumbler lock",
    "read a.txt and tell me what is in it",
    "say something that will hit the rate limit",
    f"here is my key: {SECRET} -- keep it safe",
]


class Scripted(BaseHTTPRequestHandler):
    """Answers the server's scenarios in order, one per POST."""

    def do_POST(self) -> None:  # noqa: N802 - http.server's spelling
        length = int(self.headers.get("Content-Length", "0"))
        body = self.rfile.read(length)
        scenarios: list[Scenario] = self.server.scenarios  # type: ignore[attr-defined]  # attached in scripted_server
        served: list[dict[str, object]] = self.server.served  # type: ignore[attr-defined]  # attached in scripted_server
        status, content_type, chunks = scenarios[len(served) % len(scenarios)]
        served.append(
            {
                "path": self.path,
                "authorization": self.headers.get("Authorization", ""),
                "body": json.loads(body.decode("utf-8")),
            }
        )
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(sum(len(chunk) for chunk in chunks)))
        self.end_headers()
        for chunk in chunks:
            self.wfile.write(chunk)
            self.wfile.flush()

    def log_message(self, format: str, *args: object) -> None:  # noqa: A002 - base signature
        # The recording is the output; per-request log lines would drown it.
        return


@contextmanager
def scripted_server(
    scenarios: Sequence[Scenario] | None = None,
) -> Iterator[ThreadingHTTPServer]:
    """A loopback HTTP server answering `scenarios` in order."""
    server = ThreadingHTTPServer(("127.0.0.1", 0), Scripted)
    server.scenarios = list(SCENARIOS if scenarios is None else scenarios)  # type: ignore[attr-defined]  # dynamic attribute read by the handler
    server.served = []  # type: ignore[attr-defined]  # requests the handler recorded
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield server
    finally:
        server.shutdown()
        server.server_close()


def address_of(server: ThreadingHTTPServer) -> tuple[str, int]:
    host, port = server.server_address[:2]
    return (str(host), int(port))


def config_for(address: tuple[str, int]) -> Config:
    """The config a real provider would be built from, pointed at the script."""
    host, port = address
    return Config(
        values={
            "provider.base_url": f"http://{host}:{port}/v1",
            "provider.model": "test-model",
            "provider.api_key_env": "KRAKEN_API_KEY",
            "provider.timeout_s": 10,
            "provider.stream": True,
        }
    )


def record(
    out: Path, prompts: Sequence[str] = PROMPTS, scenarios: Sequence[Scenario] | None = None
) -> list[dict[str, object]]:
    """Record one exchange per prompt into `out`; returns what the server saw."""
    with scripted_server(scenarios) as server:
        if out.exists():
            out.unlink()
        provider = OpenAIProvider(config_for(address_of(server)), SECRET, record=out)
        for prompt in prompts:
            request = CompletionRequest(messages=[{"role": "user", "content": prompt}])
            try:
                reply = collect(provider.stream(request))
                print(f"recorded {prompt[:24]!r}: {reply.text or reply.tool_calls}")
            except Exception as error:  # noqa: BLE001 - the error is the scenario
                print(f"recorded {prompt[:24]!r}: {error}")
        return list(server.served)  # type: ignore[attr-defined]  # set in scripted_server


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Record a real HTTP/SSE exchange into a cassette file."
    )
    parser.add_argument(
        "--out",
        default="tests/fixtures/cassettes/sse.ndjson",
        help="cassette path to write",
    )
    args = parser.parse_args()
    out = Path(args.out)
    served = record(out)
    lines = [line for line in out.read_text(encoding="utf-8").splitlines() if line.strip()]
    print(f"wrote {len(lines)} exchange(s) to {out}; server saw {len(served)} request(s)")
    if SECRET in out.read_text(encoding="utf-8"):
        print("FAIL: the recorded cassette contains the API key")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
