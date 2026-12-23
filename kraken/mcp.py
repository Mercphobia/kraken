"""MCP client: JSON-RPC 2.0 over a stdio subprocess, one pooled session per server.

Kraken's tool catalog is declared in Python; MCP tools come from another
process and cannot be declared ahead of time. Each configured server is
asked for its tools once at loop build (`tools/list`); the connection taken
then is kept in a module-level pool and reused for every later `tools/call`,
so a stateful server keeps its state and pays the handshake once. Requests on
one session are serialized by a lock (JSON-RPC ids on one pipe cannot be
interleaved without a demultiplexer); a dead or broken session is dropped and
the call is retried once on a fresh process. `close_all()` (also registered
with atexit) ends every pooled child.

Config shape:

    [mcp.<name>]
    command = "npx -y @modelcontextprotocol/server-filesystem /tmp/ws"
    env = ["TOKEN_NAME=value"]        # optional
"""

from __future__ import annotations

import atexit
import json
import os
import select
import subprocess
import threading
import time
from dataclasses import dataclass

# why: the revision this client implements; MCP servers negotiate down from it.
PROTOCOL_VERSION = "2024-11-05"
# why: a server that cannot answer the handshake in 20s is broken, not slow.
HANDSHAKE_TIMEOUT_S = 20.0


class McpError(RuntimeError):
    """The server could not be started, or answered with an error."""


@dataclass(frozen=True)
class McpTool:
    name: str
    description: str
    schema: dict[str, object]


class _Session:
    """One spawned server process and the line-JSON framing over its pipes."""

    def __init__(self, server: str, command: list[str], env_lines: tuple[str, ...]) -> None:
        if not command:
            raise McpError(f"mcp {server}: empty command")
        environment = dict(os.environ)
        for line in env_lines:
            key, _, value = line.partition("=")
            if key.strip():
                environment[key.strip()] = value
        try:
            self._process = subprocess.Popen(
                command,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                text=True,
                env=environment,
            )
        except OSError as error:
            raise McpError(f"mcp {server}: cannot start {command[0]!r}: {error}") from error
        self._next_id = 0
        self.server = server
        # One request at a time per pipe: a reply for id N arriving while
        # another thread waits for N+1 would be dropped by the other reader.
        self._lock = threading.Lock()

    def alive(self) -> bool:
        return self._process.poll() is None

    def close(self) -> None:
        process = self._process
        try:
            if process.stdin is not None:
                process.stdin.close()
        except OSError:
            pass
        try:
            process.wait(timeout=2)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(timeout=2)

    def notify(self, method: str, params: dict[str, object] | None = None) -> None:
        self._send({"jsonrpc": "2.0", "method": method, **({"params": params} if params else {})})

    def request(
        self, method: str, params: dict[str, object] | None = None, timeout_s: float = HANDSHAKE_TIMEOUT_S
    ) -> object:
        with self._lock:
            self._next_id += 1
            wanted = self._next_id
            self._send({"jsonrpc": "2.0", "id": wanted, "method": method, "params": params or {}})
            deadline = time.monotonic() + timeout_s
            stdout = self._process.stdout
            if stdout is None:
                raise McpError(f"mcp {self.server}: no stdout pipe")
            while True:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise McpError(f"mcp {self.server}: no answer to {method} in {timeout_s:.0f}s")
                ready, _, _ = select.select([stdout], [], [], remaining)
                if not ready:
                    continue
                line = stdout.readline()
                if line == "":
                    raise McpError(f"mcp {self.server}: server closed the pipe during {method}")
                try:
                    message = json.loads(line)
                except json.JSONDecodeError:
                    continue  # a log line on stdout is noise; the protocol is JSON-RPC
                if not isinstance(message, dict) or message.get("id") != wanted:
                    continue  # notification or unrelated reply
                if "error" in message:
                    raise McpError(f"mcp {self.server}: {method} failed: {message['error']}")
                return message.get("result")

    def _send(self, message: dict[str, object]) -> None:
        stdin = self._process.stdin
        if stdin is None:
            raise McpError(f"mcp {self.server}: no stdin pipe")
        try:
            stdin.write(json.dumps(message) + "\n")
            stdin.flush()
        except (BrokenPipeError, OSError) as error:
            raise McpError(f"mcp {self.server}: write failed: {error}") from error

    def handshake(self) -> None:
        self.request(
            "initialize",
            {
                "protocolVersion": PROTOCOL_VERSION,
                "capabilities": {},
                "clientInfo": {"name": "kraken", "version": "1"},
            },
        )
        self.notify("notifications/initialized")


def _schema_of(raw: object) -> dict[str, object]:
    """The tool's inputSchema, defaulted to an empty object schema."""
    if isinstance(raw, dict) and raw.get("type") == "object":
        return raw
    return {"type": "object", "properties": {}}


def _parse_tools(result: object) -> list[McpTool]:
    tools: list[McpTool] = []
    raw_tools = result.get("tools") if isinstance(result, dict) else None
    if not isinstance(raw_tools, list):
        return tools
    for raw in raw_tools:
        if not isinstance(raw, dict):
            continue
        name = str(raw.get("name") or "")
        if not name:
            continue
        tools.append(
            McpTool(
                name=name,
                description=str(raw.get("description") or f"{name} (mcp)"),
                schema=_schema_of(raw.get("inputSchema")),
            )
        )
    return tools


_POOL: dict[tuple[str, tuple[str, ...], tuple[str, ...]], _Session] = {}
_POOL_LOCK = threading.Lock()


def _key(
    server: str, command: list[str], env_lines: tuple[str, ...]
) -> tuple[str, tuple[str, ...], tuple[str, ...]]:
    return (server, tuple(command), tuple(env_lines))


def _session_for(server: str, command: list[str], env_lines: tuple[str, ...]) -> _Session:
    """The pooled session for a server, spawned and handshaken on first use."""
    key = _key(server, command, env_lines)
    with _POOL_LOCK:
        session = _POOL.get(key)
        if session is not None and not session.alive():
            _POOL.pop(key, None)
            session.close()
            session = None
        if session is None:
            session = _Session(server, list(command), tuple(env_lines))
            try:
                session.handshake()
            except McpError:
                session.close()
                raise
            _POOL[key] = session
        return session


def _drop(server: str, command: list[str], env_lines: tuple[str, ...]) -> None:
    with _POOL_LOCK:
        session = _POOL.pop(_key(server, command, env_lines), None)
    if session is not None:
        session.close()


def close_all() -> None:
    """Close every pooled server process (atexit calls this too)."""
    with _POOL_LOCK:
        sessions = list(_POOL.values())
        _POOL.clear()
    for session in sessions:
        session.close()


atexit.register(close_all)


def open_servers() -> list[str]:
    """Names of servers with a live pooled session, for the /mcp panel."""
    with _POOL_LOCK:
        return sorted(name for (name, _, _), session in _POOL.items() if session.alive())


def list_tools(
    server: str, command: list[str], env_lines: tuple[str, ...] = ()
) -> list[McpTool]:
    session = _session_for(server, command, env_lines)
    try:
        return _parse_tools(session.request("tools/list"))
    except McpError:
        _drop(server, command, env_lines)
        raise


def _text_of(result: object) -> str:
    """The content blocks joined as text; non-text blocks keep their type."""
    if not isinstance(result, dict):
        return ""
    content = result.get("content")
    if not isinstance(content, list):
        return json.dumps(result) if result else ""
    parts: list[str] = []
    for block in content:
        if not isinstance(block, dict):
            continue
        if block.get("type") == "text":
            parts.append(str(block.get("text") or ""))
        elif block.get("type") == "resource":
            resource = block.get("resource") or {}
            if isinstance(resource, dict):
                parts.append(str(resource.get("text") or resource.get("uri") or ""))
        else:
            parts.append(json.dumps(block))
    return "\n".join(part for part in parts if part)


def call_tool(
    server: str,
    command: list[str],
    tool: str,
    arguments: dict[str, object],
    env_lines: tuple[str, ...] = (),
) -> tuple[bool, str]:
    """Run one MCP tool call on the pooled session; returns (ok, text).

    A protocol failure drops the session and retries once on a fresh process:
    servers that crashed between turns are common enough that one retry is
    worth the second spawn. Raises McpError when the retry fails too.
    """
    last_error: McpError | None = None
    for attempt in (0, 1):
        try:
            session = _session_for(server, command, env_lines)
            result = session.request(
                "tools/call", {"name": tool, "arguments": arguments}, timeout_s=120.0
            )
            text = _text_of(result)
            is_error = bool(isinstance(result, dict) and result.get("isError"))
            return (not is_error), text
        except McpError as error:
            last_error = error
            _drop(server, command, env_lines)
            if attempt == 1:
                break
    raise last_error if last_error is not None else McpError(f"mcp {server}: call failed")


__all__ = [
    "HANDSHAKE_TIMEOUT_S",
    "McpError",
    "McpTool",
    "PROTOCOL_VERSION",
    "call_tool",
    "close_all",
    "list_tools",
    "open_servers",
]
