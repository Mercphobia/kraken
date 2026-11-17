"""Web tools (docs/06-tools.md, tier 2): fetch, extract, search.

The milestone's done criterion, as tests: offline, the web tools fail with
a clear `net` message naming the cause -- never a bare timeout or a stack
trace the model cannot act on. Success paths run against a local server
and canned pages, so the suite never depends on the real network.
"""

from __future__ import annotations

import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.error import URLError

import pytest

from kraken.web import WebError, extract_text, fetch_url, search


class _Page(BaseHTTPRequestHandler):
    def do_GET(self) -> None:  # noqa: N802 - the handler API names it
        body = b"<html><head><title>Hi</title></head><body><h1>Head</h1><p>Some text</p></body></html>"
        self.send_response(200)
        self.send_header("Content-Type", "text/html")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format: str, *args: object) -> None:
        pass


@pytest.fixture()
def server_url():
    server = HTTPServer(("127.0.0.1", 0), _Page)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{server.server_port}/page"
    server.shutdown()


def test_fetch_returns_the_body(server_url: str) -> None:
    assert "Some text" in fetch_url(server_url)


def test_extract_turns_html_into_readable_text(server_url: str) -> None:
    text = extract_text(server_url)
    assert "# Head" in text
    assert "Some text" in text
    assert "<p>" not in text


def test_offline_failure_is_a_net_message_with_the_cause() -> None:
    def dead_opener(url: str, timeout: float) -> bytes:
        raise URLError("Name or service not known")

    with pytest.raises(WebError) as caught:
        fetch_url("http://nonexistent.invalid/", opener=dead_opener)
    message = str(caught.value)
    assert message.startswith("net: ")
    assert "Name or service not known" in message


def test_timeout_failure_names_the_timeout() -> None:
    def slow_opener(url: str, timeout: float) -> bytes:
        raise TimeoutError("timed out")

    with pytest.raises(WebError) as caught:
        fetch_url("http://example.com/", opener=slow_opener)
    assert "net: " in str(caught.value)
    assert "timed out" in str(caught.value)


def test_search_parses_result_links() -> None:
    page = (
        '<a class="result__a" href="https://a.example/1">First result</a>'
        '<a class="result__a" href="https://b.example/2">Second result</a>'
    )

    def opener(url: str, timeout: float) -> bytes:
        assert "q=deploy+script" in url
        return page.encode()

    results = search("deploy script", opener=opener)
    assert results == [
        ("First result", "https://a.example/1"),
        ("Second result", "https://b.example/2"),
    ]
