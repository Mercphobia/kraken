"""MCP server mode over stdio: initialize, list tools, call a read tool."""

from __future__ import annotations

import json
from io import StringIO
from pathlib import Path

from _helpers import config_home
from kraken.mcpserver import serve


def _rpc(request_id: int, method: str, params: dict[str, object] | None = None) -> str:
    return json.dumps({"jsonrpc": "2.0", "id": request_id, "method": method, "params": params or {}})


def test_mcp_serve_lists_tools_and_calls_a_read_tool(tmp_path: Path) -> None:
    workspace = tmp_path / "ws"
    workspace.mkdir()
    (workspace / "note.txt").write_text("hello mcp\n", encoding="utf-8")
    requests = "\n".join(
        [
            _rpc(1, "initialize"),
            json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"}),
            _rpc(2, "tools/list"),
            _rpc(3, "tools/call", {"name": "read", "arguments": {"path": "note.txt"}}),
            _rpc(4, "nope/method"),
        ]
    )
    out = StringIO()
    assert serve(StringIO(requests), out, home=config_home(tmp_path / "home"), cwd=workspace) == 0
    replies = [json.loads(line) for line in out.getvalue().splitlines() if line.strip()]
    assert [row["id"] for row in replies] == [1, 2, 3, 4]
    assert replies[0]["result"]["serverInfo"]["name"] == "kraken"
    names = {tool["name"] for tool in replies[1]["result"]["tools"]}
    assert {"read", "write", "shell", "apply_patch"} <= names
    assert replies[2]["result"]["isError"] is False
    assert "hello mcp" in replies[2]["result"]["content"][0]["text"]
    assert replies[3]["error"]["code"] == -32601


def test_mcp_serve_denies_an_exec_call(tmp_path: Path) -> None:
    workspace = tmp_path / "ws"
    workspace.mkdir()
    request = _rpc(1, "tools/call", {"name": "shell", "arguments": {"cmd": "touch nope"}})
    out = StringIO()
    serve(StringIO(request), out, home=config_home(tmp_path / "home"), cwd=workspace)
    reply = json.loads(out.getvalue().splitlines()[0])
    assert reply["result"]["isError"] is True
    assert not (workspace / "nope").exists()
