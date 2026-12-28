"""HTTP and SQLite tools: the Python tier-2 power tools."""

from __future__ import annotations

import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

from kraken.harness import run
from kraken.tools import by_name


def test_http_tool_sends_method_headers_and_body(tmp_path: Path) -> None:
    seen: dict[str, object] = {}

    class _Echo(BaseHTTPRequestHandler):
        def do_POST(self) -> None:  # noqa: N802 - handler API
            length = int(self.headers.get("Content-Length", "0"))
            body = self.rfile.read(length).decode("utf-8")
            seen.update(
                {
                    "method": "POST",
                    "path": self.path,
                    "token": self.headers.get("X-Token"),
                    "body": body,
                }
            )
            payload = b"echo-ok"
            self.send_response(201)
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

        def log_message(self, format: str, *args: object) -> None:
            pass

    server = HTTPServer(("127.0.0.1", 0), _Echo)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        result = run.run_tool(
            by_name("http"),
            {
                "url": f"http://127.0.0.1:{server.server_port}/echo",
                "method": "POST",
                "headers": {"X-Token": "abc"},
                "body": "payload",
            },
            home=tmp_path,
        )
    finally:
        server.shutdown()
    assert result.ok is True
    assert "HTTP 201" in result.text and "echo-ok" in result.text
    assert seen == {"method": "POST", "path": "/echo", "token": "abc", "body": "payload"}


def test_sqlite_tool_creates_writes_and_reads(tmp_path: Path) -> None:
    create = run.run_tool(
        by_name("sqlite"),
        {"path": "data.db", "query": "create table notes (id integer, body text)"},
        home=tmp_path,
        cwd=tmp_path,
    )
    assert create.ok is True
    insert = run.run_tool(
        by_name("sqlite"),
        {
            "path": "data.db",
            "query": "insert into notes (id, body) values (?, ?)",
            "params": [1, "hello"],
        },
        home=tmp_path,
        cwd=tmp_path,
    )
    assert insert.ok is True
    select = run.run_tool(
        by_name("sqlite"),
        {"path": "data.db", "query": "select id, body from notes where id = ?", "params": [1]},
        home=tmp_path,
        cwd=tmp_path,
    )
    assert select.ok is True
    assert "id\tbody" in select.text and "1\thello" in select.text
