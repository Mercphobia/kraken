"""JSON-RPC gateway for the TUI (Hermes tui_gateway shape).

Hermes separates its terminal client from the engine with a JSON-RPC
gateway: the client sends requests with ids and gets answers, events flow as
notifications, and a blocking prompt (approval) is a server-to-client
request the client answers by id. This module does the same on top of
Kraken's stdio wire server: StdioServer stays the engine, and this layer
translates between the two protocols.

Client -> server requests (id, method, params) -> response (id, result | error)
  session.info      {}                       -> ready payload (session, model, ...)
  session.list      {}                       -> {sessions: [ids]}
  commands.catalog  {}                       -> {pairs: [[name, description], ...]}
  prompt.send       {text, images?}          -> {accepted: true}
  slash.exec        {command, args}          -> {ok, code, stdout, stderr}
  cancel            {}                       -> {ok: true}
  shutdown          {}                       -> {ok: true}

Server -> client notifications: {"event": name, "payload": {...}}
  session.info, message.start, message.delta, thinking.delta, tool.start,
  tool.complete, message.complete, error, budget, taint, session.switched,
  slash.result (only when no slash.exec is waiting)

Server -> client request (blocking): {"id": "srv-N", "method": "approval",
  "params": {...}}; the client answers {"id": "srv-N", "result": {"intent"}}.
"""

from __future__ import annotations

import json
import queue
import sys
import threading
from pathlib import Path
from typing import IO, Iterable, Iterator, cast

from kraken.config import Config
from kraken.provider import Provider
from kraken.server import StdioServer
from kraken.session import SessionStore

# stdio wire event name -> gateway notification name (Hermes vocabulary)
_EVENT_NAMES: dict[str, str] = {
    "ready": "session.info",
    "turn.start": "message.start",
    "tool.call": "tool.start",
    "tool.result": "tool.complete",
    "turn.end": "message.complete",
    "error": "error",
    "budget": "budget",
    "taint": "taint",
    "slash.result": "slash.result",
    "session.switched": "session.switched",
}

# why: the slash surface the engine answers is an if-chain in server._slash;
# this table mirrors it for `commands.catalog` (name, one-line description).
_COMMANDS: tuple[tuple[str, str], ...] = (
    ("sessions", "list sessions"),
    ("knowledge", "learned claims (--all, --retract <id>)"),
    ("identity", "show the pinned identity"),
    ("replay", "summary of this session's journal"),
    ("recall", "search past sessions' journals: recall <query>"),
    ("find", "search this session's journal: find <query>"),
    ("todo", "task list: todo [list|add <text>|done <id>|clear]"),
    ("compact", "window, threshold, compaction count"),
    ("verify", "check the journal chain and anchor"),
    ("usage", "tokens and tool calls (--json)"),
    ("doctor", "platform, config, provider, harness"),
    ("config", "resolved config, no secrets"),
    ("untaint", "clear the taint flag"),
    ("rename", "name this session: rename <name>"),
    ("delete", "tombstone a session: delete <session>"),
    ("anchor", "is the journal head signed?"),
    ("shell", "run a command: shell <cmd>"),
    ("files", "pick a workspace file into the draft"),
    ("providers", "provider chain: list|presets|add|remove"),
    ("provider", "switch active provider: provider <name>"),
    ("mcp", "list MCP servers and their tools"),
    ("allow", "allow an exact shell command: allow <cmd>"),
    ("mode", "approval mode: mode ask|auto|wild|plan"),
    ("image", "attach an image: image <path> [prompt]"),
    ("undo", "restore the newest checkpoint"),
    ("init", "write the workspace AGENTS.md skeleton"),
    ("model", "switch model: pick from the list or model <name>"),
    ("theme", "switch theme: theme ungu|laut|api|toxic|pink"),
    ("tools", "tools the harness exposes in this session"),
    ("agents", "delegated child turns in this session"),
    ("rewind", "fork back to an earlier turn: rewind [turns]"),
    ("clear", "start a fresh session in place"),
    ("resume", "switch to a saved session: resume <session>"),
    ("skills", "installed skills (kraken skills install)"),
    ("plugins", "installed plugins"),
    ("commands", "list custom commands in .kraken/commands/"),
    ("map", "workspace file map with symbols"),
    ("git", "git status or diff: git status|diff [--staged]"),
    ("worktree", "session worktrees: list|create <id>|remove <id>"),
)


class _EventSink:
    """File-like sink StdioServer writes its wire lines into. Each line is
    parsed back and handed to the gateway's translator."""

    def __init__(self, gateway: Gateway) -> None:
        self._gateway = gateway

    def write(self, data: str) -> int:
        for line in data.splitlines():
            if line.strip():
                self._gateway._on_wire(line)
        return len(data)

    def flush(self) -> None:
        pass


class Gateway:
    """JSON-RPC front for one stdio wire session."""

    def __init__(
        self,
        session: str,
        store: SessionStore,
        out: IO[str],
        model: str = "",
        version: str = "0.0.0",
        home: Path | None = None,
        provider: Provider | None = None,
        config: Config | None = None,
    ) -> None:
        self._out = out
        self._write_lock = threading.Lock()
        self._inbox: queue.Queue[str | None] = queue.Queue()
        self._slash_waiters: queue.Queue[queue.Queue[dict[str, object]]] = queue.Queue()
        self._ready: dict[str, object] | None = None
        self._ready_waiters: list[queue.Queue[dict[str, object]]] = []
        # server request id -> approval call_id (for the client's response)
        self._approvals: dict[str, str] = {}
        self._next_request = 0
        self._closed = False
        self._started = False
        self._sink = _EventSink(self)
        self.engine = StdioServer(
            session=session,
            store=store,
            out=cast(IO[str], self._sink),
            model=model,
            version=version,
            home=home,
            provider=provider,
            config=config,
        )
        self._thread = threading.Thread(target=self._run_engine, daemon=True)

    # -- engine side ---------------------------------------------------

    def _run_engine(self) -> None:
        self.engine.serve(self._engine_lines())

    def _engine_lines(self) -> Iterator[str]:
        while True:
            line = self._inbox.get()
            if line is None:
                return
            yield line

    def _feed(self, message: dict[str, object]) -> None:
        """One stdio wire request line into the engine's request loop."""
        self._inbox.put(json.dumps(message))

    def _on_wire(self, line: str) -> None:
        """Translate one stdio wire event into gateway messages."""
        try:
            event = json.loads(line)
        except json.JSONDecodeError:
            return
        if not isinstance(event, dict):
            return
        kind = event.get("t")
        if not isinstance(kind, str):
            return
        if kind == "ready":
            self._ready = dict(event)
            while self._ready_waiters:
                self._ready_waiters.pop(0).put(self._ready)
            self._notify("session.info", _without_t(event))
            return
        if kind == "slash.result":
            try:
                waiter = self._slash_waiters.get_nowait()
            except queue.Empty:
                self._notify("slash.result", _without_t(event))
                return
            waiter.put(event)
            return
        if kind == "approval.request":
            # A blocking prompt becomes a server->client request the client
            # answers by id; the engine keeps waiting on its own inbox.
            self._next_request += 1
            rid = f"srv-{self._next_request}"
            call_id = event.get("call_id")
            self._approvals[rid] = call_id if isinstance(call_id, str) else ""
            self._write({"id": rid, "method": "approval", "params": _without_t(event)})
            return
        if kind == "delta":
            payload = _without_t(event)
            name = "thinking.delta" if event.get("channel") == "reasoning" else "message.delta"
            self._notify(name, payload)
            return
        name = _EVENT_NAMES.get(kind, kind)
        self._notify(name, _without_t(event))

    # -- client side ---------------------------------------------------

    def _write(self, message: dict[str, object]) -> None:
        with self._write_lock:
            self._out.write(json.dumps(message) + "\n")
            self._out.flush()

    def _notify(self, name: str, payload: dict[str, object]) -> None:
        self._write({"event": name, "payload": payload})

    def _reply(self, rid: object, result: dict[str, object]) -> None:
        self._write({"id": rid, "result": result})

    def _fail(self, rid: object, code: int, message: str) -> None:
        self._write({"id": rid, "error": {"code": code, "message": message}})

    def _on_client_response(self, message: dict[str, object]) -> None:
        rid = str(message.get("id") or "")
        call_id = self._approvals.pop(rid, None)
        if call_id is None:
            return
        result = message.get("result")
        intent = "deny"
        if isinstance(result, dict):
            raw = result.get("intent")
            if isinstance(raw, str) and raw in ("approve", "deny", "session", "always"):
                intent = raw
        self._feed({"t": "approval", "call_id": call_id, "intent": intent})

    def _session_info(self) -> dict[str, object]:
        if self._ready is None:
            waiter: queue.Queue[dict[str, object]] = queue.Queue()
            self._ready_waiters.append(waiter)
            try:
                self._ready = waiter.get(timeout=10.0)
            except queue.Empty:
                return {"ready": False}
        return _without_t(self._ready)

    def _handle_request(self, message: dict[str, object]) -> None:
        rid = message.get("id")
        method = message.get("method")
        params = message.get("params")
        args: dict[str, object] = params if isinstance(params, dict) else {}
        if not isinstance(method, str):
            self._fail(rid, -32600, "method must be a string")
            return
        if method == "session.info":
            self._reply(rid, self._session_info())
            return
        if method == "session.list":
            rows = self.engine.store.rows()
            self._reply(rid, {"sessions": [str(row.get("id")) for row in rows]})
            return
        if method == "commands.catalog":
            self._reply(rid, {"pairs": [[name, description] for name, description in _COMMANDS]})
            return
        if method == "prompt.send":
            text = args.get("text")
            if not isinstance(text, str) or text == "":
                self._fail(rid, -32602, "prompt.send: text is required")
                return
            request: dict[str, object] = {"t": "prompt", "text": text}
            images = args.get("images")
            if isinstance(images, list) and all(isinstance(item, str) for item in images):
                request["images"] = images
            self._feed(request)
            self._reply(rid, {"accepted": True})
            return
        if method == "slash.exec":
            command = args.get("command")
            command_args = args.get("args", "")
            if not isinstance(command, str) or command == "" or not isinstance(command_args, str):
                self._fail(rid, -32602, "slash.exec: command and args (string) are required")
                return
            waiter: queue.Queue[dict[str, object]] = queue.Queue()
            self._slash_waiters.put(waiter)
            self._feed({"t": "slash", "command": command, "args": command_args})
            try:
                event = waiter.get(timeout=30.0)
            except queue.Empty:
                self._fail(rid, -32000, f"slash {command!r} did not answer in time")
                return
            code = event.get("code")
            self._reply(
                rid,
                {
                    "ok": bool(event.get("ok")),
                    "code": code if isinstance(code, int) else 0,
                    "stdout": str(event.get("stdout") or ""),
                    "stderr": str(event.get("stderr") or ""),
                },
            )
            return
        if method == "cancel":
            self._feed({"t": "cancel"})
            self._reply(rid, {"ok": True})
            return
        if method == "shutdown":
            self._feed({"t": "shutdown"})
            # Close the engine's request loop and wait for it to stop, so the
            # in-flight turn's events are written before the shutdown answer.
            self._inbox.put(None)
            self._thread.join(timeout=30.0)
            self._closed = True
            self._reply(rid, {"ok": True})
            return
        self._fail(rid, -32601, f"unknown method {method!r}")

    def serve(self, lines: Iterable[str]) -> int:
        """Read client messages until shutdown or EOF. A frame without a
        method is the client's answer to a server->client request."""
        if not self._started:
            self._started = True
            self._thread.start()
        for raw in lines:
            text = raw.strip()
            if text == "":
                continue
            try:
                message = json.loads(text)
            except json.JSONDecodeError:
                self._notify(
                    "error", {"where": "gateway", "message": "invalid JSON", "fatal": False}
                )
                continue
            if not isinstance(message, dict):
                continue
            if "method" not in message:
                self._on_client_response(message)
                continue
            self._handle_request(message)
            if self._closed:
                break
        # Closing the engine's request loop: the generator ends and the
        # server's reader stops on EOF the same way a closed stdin would.
        self._inbox.put(None)
        return 0


def _without_t(event: dict[str, object]) -> dict[str, object]:
    return {key: value for key, value in event.items() if key != "t"}


def main(argv: list[str] | None = None) -> int:
    from kraken import __version__
    from kraken.clock import SystemClock
    from kraken.config import config_home
    from kraken.session import SESSION_ID, SessionStore

    args = list(sys.argv[1:] if argv is None else argv)
    session = "stdio"
    home = config_home()
    for index, value in enumerate(args):
        if value == "--session" and index + 1 < len(args):
            session = args[index + 1]
        if value == "--home" and index + 1 < len(args):
            home = Path(args[index + 1])
    if not SESSION_ID.match(session):
        print(f"gateway: invalid session id {session!r}", file=sys.stderr)
        return 2
    store = SessionStore(home / "sessions", SystemClock())
    gateway = Gateway(session=session, store=store, out=sys.stdout, version=__version__, home=home)
    return gateway.serve(sys.stdin)
