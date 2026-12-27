"""MCP server mode: expose Kraken's tool catalog over JSON-RPC on stdio.

Other MCP clients can spawn ``kraken mcp-serve`` and list/call tools. A tool
call runs through the same audited harness as the loop -- journal, workspace
path guard, risk rules -- and approvals are denied because an MCP client has
no person attached; read-only tools work, exec tools return ``isError``.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import IO

from kraken import __version__
from kraken.clock import SystemClock
from kraken.config import Config, ConfigError, load_config
from kraken.harness import wiring
from kraken.journal import new_id
from kraken.mcp import PROTOCOL_VERSION
from kraken.provider import EchoProvider, ToolCall
from kraken.runner import build_loop
from kraken.session import SessionStore
from kraken.tools import CATALOG


def _deny(request: object, summary: str) -> str:
    return "deny"


def _config(home: Path) -> Config:
    try:
        return load_config(home / "config.toml")
    except ConfigError:
        return Config()


def _reply(value: object) -> str:
    return json.dumps(value, ensure_ascii=False)


def serve(
    stdin: IO[str],
    stdout: IO[str],
    *,
    home: Path,
    cwd: Path | None = None,
    mode: str = "ask",
) -> int:
    """Run from the workspace so relative paths resolve like a normal turn."""
    workspace = Path(cwd) if cwd is not None else Path.cwd()
    previous = Path.cwd()
    os.chdir(workspace)
    try:
        return _serve_in(stdin, stdout, home=Path(home), cwd=workspace, mode=mode)
    finally:
        os.chdir(previous)


def _serve_in(
    stdin: IO[str],
    stdout: IO[str],
    *,
    home: Path,
    cwd: Path | None = None,
    mode: str = "ask",
) -> int:
    """Run the MCP stdio loop until stdin closes; returns 0 on clean EOF."""
    workspace = Path(cwd) if cwd is not None else Path.cwd()
    clock = SystemClock()
    store = SessionStore(Path(home) / "sessions", clock)
    session = store.create(cwd=str(workspace))
    config = _config(Path(home))
    loop, _journal = build_loop(
        config,
        Path(home),
        EchoProvider(),
        approver=_deny,
        session=session,
        env={},
    )

    for line in stdin:
        line = line.strip()
        if not line:
            continue
        try:
            request = json.loads(line)
        except json.JSONDecodeError:
            continue
        if not isinstance(request, dict):
            continue
        wanted = request.get("id")
        method = request.get("method")
        params = request.get("params")
        if not isinstance(params, dict):
            params = {}
        if not isinstance(method, str):
            continue
        if wanted is None:
            # Notification (notifications/initialized etc.): no reply.
            continue
        try:
            if method == "initialize":
                result: object = {
                    "protocolVersion": PROTOCOL_VERSION,
                    "capabilities": {"tools": {}},
                    "serverInfo": {"name": "kraken", "version": __version__},
                }
            elif method == "ping":
                result = {}
            elif method == "tools/list":
                result = {
                    "tools": [
                        {
                            "name": spec.name,
                            "description": spec.description,
                            "inputSchema": spec.schema,
                        }
                        for spec in CATALOG
                    ]
                }
            elif method == "tools/call":
                name = params.get("name")
                arguments = params.get("arguments")
                if not isinstance(name, str) or not isinstance(arguments, dict):
                    raise ValueError("tools/call needs name and object arguments")
                outcome = loop.execute(
                    ToolCall(id=new_id(clock.now_ms()), name=name, arguments=arguments)
                )
                result = {
                    "content": [{"type": "text", "text": outcome.text}],
                    "isError": not outcome.ok,
                }
            else:
                stdout.write(
                    _reply(
                        {
                            "jsonrpc": "2.0",
                            "id": wanted,
                            "error": {"code": -32601, "message": f"method not found: {method}"},
                        }
                    )
                    + "\n"
                )
                stdout.flush()
                continue
            stdout.write(_reply({"jsonrpc": "2.0", "id": wanted, "result": result}) + "\n")
            stdout.flush()
        except Exception as error:  # noqa: BLE001 - one bad request must not close the pipe
            stdout.write(
                _reply(
                    {
                        "jsonrpc": "2.0",
                        "id": wanted,
                        "error": {"code": -32603, "message": str(error)},
                    }
                )
                + "\n"
            )
            stdout.flush()
    return 0
