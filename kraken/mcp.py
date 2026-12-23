"""MCP client: JSON-RPC 2.0 over a stdio subprocess, one connection per call.

Kraken's tool catalog is declared in Python; MCP tools come from another
process and cannot be declared ahead of time. Each configured server is
asked for its tools once at loop build (`tools/list`) and every later call
starts the server, does the handshake, calls `tools/call` and exits -- a
short-lived connection needs no lifecycle owner and cannot leak a child
process between turns. The trade is speed: stateful servers that expect to be
kept alive are slower here.

Config shape:

    [mcp.<name>]
    command = "npx -y @modelcontextprotocol/server-filesystem /tmp/ws"
    env = ["TOKEN_NAME=value"]        # optional
"""

from __future__ import annotations

import json
import os
import select
import subprocess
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


def list_tools(
    server: str, command: list[str], env_lines: tuple[str, ...] = ()
) -> list[McpTool]:
    session = _Session(server, command, env_lines)
    try:
        session.handshake()
        return _parse_tools(session.request("tools/list"))
    finally:
        session.close()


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
    """Run one MCP tool call; returns (ok, text). Raises McpError on protocol failure."""
    session = _Session(server, command, env_lines)
    try:
        session.handshake()
        result = session.request("tools/call", {"name": tool, "arguments": arguments}, timeout_s=120.0)
        text = _text_of(result)
        is_error = bool(isinstance(result, dict) and result.get("isError"))
        return (not is_error), text
    finally:
        session.close()


__all__ = ["HANDSHAKE_TIMEOUT_S", "McpError", "McpTool", "PROTOCOL_VERSION", "call_tool", "list_tools"]
