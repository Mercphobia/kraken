"""Browser control over the Chrome DevTools Protocol (docs/06-tools.md).

Tab operations are plain HTTP against the DevTools endpoint. Evaluation
needs a WebSocket, and the client here is the smallest honest one: one
request, one reply, client frames masked as the protocol requires,
fragmented replies reassembled -- a large result arrives in pieces, and
reading only the first piece would return a truncated lie.
"""

from __future__ import annotations

import base64
import json
import os
import socket
import urllib.error
import urllib.request
from urllib.parse import quote, urlparse

# why: 10 seconds for a local DevTools endpoint is generous; a browser that
# has not answered by then is not going to.
DEFAULT_TIMEOUT_S = 10.0

_WS_GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"


class BrowserError(RuntimeError):
    """A DevTools failure, worded with its cause."""


class BrowserClient:
    def __init__(self, base_url: str = "http://127.0.0.1:9222", timeout_s: float = DEFAULT_TIMEOUT_S) -> None:
        self._base = base_url.rstrip("/")
        self._timeout = timeout_s

    def _http(self, path: str, method: str = "GET") -> object:
        request = urllib.request.Request(self._base + path, method=method)
        try:
            with urllib.request.urlopen(request, timeout=self._timeout) as response:
                return json.loads(response.read().decode("utf-8"))
        except (urllib.error.URLError, OSError) as error:
            reason = getattr(error, "reason", error)
            raise BrowserError(
                f"browser: cannot reach DevTools at {self._base}: {reason}"
            ) from error

    def tabs(self) -> list[dict[str, object]]:
        result = self._http("/json/list")
        return result if isinstance(result, list) else []

    def open(self, url: str) -> dict[str, object]:
        result = self._http(f"/json/new?{quote(url, safe='')}", method="PUT")
        return result if isinstance(result, dict) else {}

    def close(self, tab_id: str) -> None:
        self._http(f"/json/close/{tab_id}")

    def evaluate(self, tab: dict[str, object], expression: str) -> object:
        ws_url = tab.get("webSocketDebuggerUrl")
        if not isinstance(ws_url, str) or not ws_url:
            raise BrowserError(f"browser: tab {tab.get('id')!r} has no debugger socket")
        return evaluate_expression(ws_url, expression, timeout_s=self._timeout)


def _send_frame(conn: socket.socket, text: str) -> None:
    payload = text.encode("utf-8")
    mask = os.urandom(4)
    header = bytearray([0x81])
    if len(payload) < 126:
        header.append(0x80 | len(payload))
    elif len(payload) < 65536:
        header.append(0x80 | 126)
        header.extend(len(payload).to_bytes(2, "big"))
    else:
        header.append(0x80 | 127)
        header.extend(len(payload).to_bytes(8, "big"))
    masked = bytes(byte ^ mask[i % 4] for i, byte in enumerate(payload))
    conn.sendall(bytes(header) + mask + masked)


def _recv_exact(conn: socket.socket, count: int) -> bytes:
    data = b""
    while len(data) < count:
        chunk = conn.recv(count - len(data))
        if not chunk:
            raise BrowserError("browser: the debugger socket closed mid-reply")
        data += chunk
    return data


def _recv_message(conn: socket.socket) -> str:
    parts: list[bytes] = []
    while True:
        first, second = _recv_exact(conn, 2)
        fin = bool(first & 0x80)
        opcode = first & 0x0F
        length = second & 0x7F
        if length == 126:
            length = int.from_bytes(_recv_exact(conn, 2), "big")
        elif length == 127:
            length = int.from_bytes(_recv_exact(conn, 8), "big")
        mask = _recv_exact(conn, 4) if second & 0x80 else None
        payload = _recv_exact(conn, length) if length else b""
        if mask is not None:
            payload = bytes(byte ^ mask[i % 4] for i, byte in enumerate(payload))
        if opcode == 9:  # ping: answer, keep waiting for the real reply
            _send_frame(conn, "")
            continue
        if opcode in (1, 2, 0):
            parts.append(payload)
            if fin:
                return b"".join(parts).decode("utf-8", errors="replace")


def evaluate_expression(ws_url: str, expression: str, timeout_s: float = DEFAULT_TIMEOUT_S) -> object:
    """One Runtime.evaluate over a fresh socket: send, read one reply, close."""
    parsed = urlparse(ws_url)
    host = parsed.hostname or "127.0.0.1"
    port = parsed.port or 80
    path = parsed.path or "/"
    try:
        conn = socket.create_connection((host, port), timeout=timeout_s)
    except OSError as error:
        raise BrowserError(f"browser: cannot connect to {ws_url}: {error}") from error
    try:
        key = base64.b64encode(os.urandom(16)).decode()
        handshake = (
            f"GET {path} HTTP/1.1\r\nHost: {host}:{port}\r\nUpgrade: websocket\r\n"
            f"Connection: Upgrade\r\nSec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n\r\n"
        )
        conn.sendall(handshake.encode())
        response = b""
        while b"\r\n\r\n" not in response:
            chunk = conn.recv(4096)
            if not chunk:
                raise BrowserError("browser: the debugger socket closed during handshake")
            response += chunk
        if b" 101 " not in response.split(b"\r\n", 1)[0]:
            raise BrowserError(f"browser: handshake refused: {response[:80]!r}")
        _send_frame(
            conn,
            json.dumps(
                {
                    "id": 1,
                    "method": "Runtime.evaluate",
                    "params": {"expression": expression, "returnByValue": True},
                }
            ),
        )
        reply = json.loads(_recv_message(conn))
    finally:
        conn.close()
    result = reply.get("result", {})
    if "exceptionDetails" in result:
        raise BrowserError(f"browser: evaluation failed: {result['exceptionDetails']}")
    inner = result.get("result", {}) if isinstance(result, dict) else {}
    if isinstance(inner, dict) and "value" in inner:
        return inner["value"]
    return inner.get("description") if isinstance(inner, dict) else None
