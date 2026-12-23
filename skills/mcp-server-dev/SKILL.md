---
name: mcp-server-dev
description: Build and test an MCP server (stdio or HTTP)
---

# MCP server development

## Skeleton (Python, stdio)

```python
import json, sys

def reply(wanted, result):
    sys.stdout.write(json.dumps({"jsonrpc": "2.0", "id": wanted, "result": result}) + "\n")
    sys.stdout.flush()

for line in sys.stdin:
    msg = json.loads(line)
    method, wanted = msg.get("method"), msg.get("id")
    if method == "initialize":
        reply(wanted, {"protocolVersion": "2024-11-05", "capabilities": {"tools": {}},
                       "serverInfo": {"name": "demo", "version": "1"}})
    elif method == "tools/list":
        reply(wanted, {"tools": [{"name": "echo", "description": "Echo text",
                                  "inputSchema": {"type": "object",
                                  "properties": {"text": {"type": "string"}}}}]})
    elif method == "tools/call":
        args = msg.get("params", {}).get("arguments", {})
        reply(wanted, {"content": [{"type": "text", "text": str(args.get("text", ""))}]})
```

- Answer every request with the same id; notifications (no id) get no reply.
- Write nothing but JSON to stdout: logs go to stderr.
- Errors: JSON-RPC `{"error": {"code": -32602, "message": "..."}}`, or for a tool
  failure `{"isError": true, "content": [...]}` inside the result.

## Protocol checklist

1. `initialize` -> capabilities + serverInfo; then `notifications/initialized`.
2. `tools/list` -> `tools[]` with `name`, `description`, `inputSchema` (JSON Schema,
   `type: "object"`).
3. `tools/call` with `{name, arguments}` -> `content[]` blocks; set `isError`.
4. Optional: resources (`resources/list`, `resources/read`), prompts
   (`prompts/list`, `prompts/get`), pagination cursors.
5. Streamable HTTP: POST JSON-RPC to one URL; answer `application/json` or an
   SSE stream (`text/event-stream`); honour the `Mcp-Session-Id` header.

## Test it

- Feed hand-written JSON lines on stdin and assert on stdout lines, or use the
  MCP Inspector / `npx @modelcontextprotocol/inspector <cmd>`.
- Register it in kraken: `[mcp.demo] command = "python3 -u server.py"`, then
  `/mcp` shows the discovered tools as `mcp__demo__echo`.

## Output

A server that passes initialize/list/call against a scripted client, with the
exact JSON exchanges shown and the tool descriptions a model can pick from.

## Harness

- Load with `skill_view`; the prompt lists only name and description.
- Tools this skill names: `read`, `write`, `list`.
- Writes inside the workspace run directly; writes outside it and to engine-
  owned files ask first.
- Done means the Output section above is filled from real command output, not
  summarised.
