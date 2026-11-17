"""Browser tool (docs/06-tools.md, tier 4): Chrome DevTools Protocol.

Tab operations are HTTP; evaluation is one WebSocket exchange. Both are
tested against fakes on localhost: an HTTP server for the /json endpoints
and a raw-socket server that performs the WebSocket handshake and answers
one Runtime.evaluate, the way Chrome would.
"""

from __future__ import annotations

import base64
import hashlib
import json
import socket
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from kraken.browser import BrowserClient, BrowserError, evaluate_expression

WS_GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"


class _DevTools(BaseHTTPRequestHandler):
    tabs = [{"id": "T1", "title": "Example", "url": "https://example.com/", "webSocketDebuggerUrl": ""}]

    def _send_json(self, payload: object) -> None:
        body = json.dumps(payload).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:  # noqa: N802
        if self.path == "/json/list":
            self._send_json(self.tabs)
        elif self.path.startswith("/json/close/"):
            self._send_json("Target is closing")
        else:
            self.send_response(404)
            self.end_headers()

    def do_PUT(self) -> None:  # noqa: N802
        if self.path.startswith("/json/new"):
            self._send_json({"id": "T2", "title": "", "url": "https://new.example/"})
        else:
            self.send_response(404)
            self.end_headers()

    def log_message(self, format: str, *args: object) -> None:
        pass


@pytest.fixture()
def cdp_url():
    server = HTTPServer(("127.0.0.1", 0), _DevTools)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_port}"
    server.shutdown()


def test_tabs_open_close(cdp_url: str) -> None:
    client = BrowserClient(cdp_url)
    tabs = client.tabs()
    assert tabs[0]["id"] == "T1"
    opened = client.open("https://new.example/")
    assert opened["id"] == "T2"
    client.close("T1")  # no error is the assertion


def test_unreachable_devtools_is_a_clear_error() -> None:
    client = BrowserClient("http://127.0.0.1:1", timeout_s=1.0)
    with pytest.raises(BrowserError) as caught:
        client.tabs()
    assert "browser: " in str(caught.value)


def _read_frame(conn: socket.socket) -> str:
    header = conn.recv(2)
    length = header[1] & 0x7F
    if length == 126:
        length = int.from_bytes(conn.recv(2), "big")
    mask = conn.recv(4)
    payload = b""
    while len(payload) < length:
        payload += conn.recv(length - len(payload))
    return bytes(byte ^ mask[i % 4] for i, byte in enumerate(payload)).decode()


def _send_frame(conn: socket.socket, text: str) -> None:
    payload = text.encode()
    header = bytes([0x81, len(payload)]) if len(payload) < 126 else bytes([0x81, 126]) + len(payload).to_bytes(2, "big")
    conn.sendall(header + payload)


@pytest.fixture()
def ws_url():
    listener = socket.socket()
    listener.bind(("127.0.0.1", 0))
    listener.listen(1)
    port = listener.getsockname()[1]

    def serve() -> None:
        conn, _ = listener.accept()
        request = b""
        while b"\r\n\r\n" not in request:
            request += conn.recv(4096)
        key = next(
            line.split(":", 1)[1].strip()
            for line in request.decode().splitlines()
            if line.lower().startswith("sec-websocket-key")
        )
        accept = base64.b64encode(hashlib.sha1((key + WS_GUID).encode()).digest()).decode()
        conn.sendall(
            (
                "HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\n"
                f"Connection: Upgrade\r\nSec-WebSocket-Accept: {accept}\r\n\r\n"
            ).encode()
        )
        message = json.loads(_read_frame(conn))
        assert message["method"] == "Runtime.evaluate"
        _send_frame(conn, json.dumps({"id": message["id"], "result": {"result": {"type": "number", "value": 42}}}))
        conn.close()
        listener.close()

    threading.Thread(target=serve, daemon=True).start()
    return f"ws://127.0.0.1:{port}/devtools/page/T1"


def test_evaluate_returns_the_value(ws_url: str) -> None:
    assert evaluate_expression(ws_url, "6 * 7") == 42
