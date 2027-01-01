"""JSON-RPC gateway (kraken/tui_gateway): Hermes-shaped TUI protocol.

The gateway translates between JSON-RPC (requests with ids, answers,
notifications, server->client requests) and the stdio wire server that owns
the engine. These tests drive it the way a client would.
"""

from __future__ import annotations

import io
import base64
import json
import queue
import threading
import time
from pathlib import Path
from typing import Callable, Iterator

from _helpers import config_home
from kraken.clock import SystemClock
from kraken.config import load_config
from kraken.provider import EchoProvider, Reply, ToolCall
from kraken.session import SessionStore
from kraken.tui_gateway.server import Gateway


def _gateway(tmp_path: Path, script: list[Reply] | None = None) -> tuple[Gateway, io.StringIO]:
    home = config_home(tmp_path / "kh")
    out = io.StringIO()
    store = SessionStore(home / "sessions", SystemClock())
    gateway = Gateway(
        session="s1",
        store=store,
        out=out,
        version="0.1.0",
        home=home,
        provider=EchoProvider(script),
        config=load_config(home / "config.toml"),
    )
    return gateway, out


def _messages(out: io.StringIO) -> list[dict[str, object]]:
    messages: list[dict[str, object]] = []
    for line in out.getvalue().splitlines():
        if line.strip() == "":
            continue
        try:
            message = json.loads(line)
        except json.JSONDecodeError:
            continue  # a half-written line while the writer is mid-frame
        if isinstance(message, dict):
            messages.append(message)
    return messages


def _wait_for(out: io.StringIO, predicate: Callable[[dict[str, object]], bool]) -> dict[str, object]:
    deadline = time.monotonic() + 10.0
    while time.monotonic() < deadline:
        for message in _messages(out):
            if predicate(message):
                return message
        time.sleep(0.02)
    raise AssertionError("message not seen: " + out.getvalue())


def _iter_lines(inbox: "queue.Queue[str | None]") -> Iterator[str]:
    while True:
        line = inbox.get()
        if line is None:
            return
        yield line


def test_gateway_answers_rpc_requests_and_streams_notifications(tmp_path: Path) -> None:
    gateway, out = _gateway(tmp_path)
    lines = [
        json.dumps({"id": "1", "method": "session.info", "params": {}}),
        json.dumps({"id": "2", "method": "commands.catalog"}),
        json.dumps({"id": "3", "method": "prompt.send", "params": {"text": "halo"}}),
        json.dumps({"id": "4", "method": "slash.exec", "params": {"command": "verify", "args": ""}}),
        json.dumps({"id": "5", "method": "shutdown"}),
    ]
    assert gateway.serve(iter(lines)) == 0

    messages = _messages(out)
    responses = {
        str(message["id"]): message for message in messages if "id" in message and ("result" in message or "error" in message)
    }
    assert responses["1"]["result"]["session"] == "s1"
    assert responses["1"]["result"]["model"] == "test-model"
    pairs = responses["2"]["result"]["pairs"]
    assert ["verify", "check the journal chain and anchor"] in pairs
    assert responses["3"]["result"] == {"accepted": True}
    assert responses["4"]["result"]["ok"] is True
    assert "chain intact" in str(responses["4"]["result"]["stdout"])
    assert responses["5"]["result"] == {"ok": True}

    events = [message["event"] for message in messages if "event" in message]
    assert "message.start" in events
    assert "message.delta" in events
    assert "message.complete" in events
    delta = next(message for message in messages if message.get("event") == "message.delta")
    assert "halo" in str(delta["payload"]["text"])


def test_gateway_marks_reasoning_deltas_with_the_thinking_channel(tmp_path: Path) -> None:
    script = [Reply(text="answer", reasoning="why")]
    gateway, out = _gateway(tmp_path, script)
    lines = [
        json.dumps({"id": "1", "method": "prompt.send", "params": {"text": "q"}}),
        json.dumps({"id": "2", "method": "shutdown"}),
    ]
    assert gateway.serve(iter(lines)) == 0
    messages = _messages(out)
    thinking = [message for message in messages if message.get("event") == "thinking.delta"]
    assert thinking and thinking[0]["payload"]["text"] == "why"


def test_gateway_turns_a_blocking_approval_into_a_server_request(tmp_path: Path) -> None:
    target = tmp_path / "g.txt"
    script = [
        Reply(
            text="",
            tool_calls=[
                ToolCall(
                    id="c1",
                    name="write",
                    arguments={"path": str(target), "content": "from gateway"},
                )
            ],
        )
    ]
    gateway, out = _gateway(tmp_path, script)
    inbox: "queue.Queue[str | None]" = queue.Queue()
    thread = threading.Thread(target=gateway.serve, args=(_iter_lines(inbox),), daemon=True)
    thread.start()
    inbox.put(json.dumps({"id": "1", "method": "prompt.send", "params": {"text": "write it"}}))
    request = _wait_for(out, lambda message: message.get("method") == "approval")
    assert isinstance(request.get("id"), str) and str(request["id"]).startswith("srv-")
    inbox.put(json.dumps({"id": request["id"], "result": {"intent": "approve"}}))
    completed = _wait_for(out, lambda message: message.get("event") == "message.complete")
    assert completed["payload"]["reason"] in ("stop", "budget")
    inbox.put(json.dumps({"id": "2", "method": "shutdown"}))
    inbox.put(None)
    thread.join(timeout=10)
    assert target.read_text(encoding="utf-8") == "from gateway"


def test_gateway_creates_and_activates_sessions_and_replays_events(tmp_path: Path) -> None:
    gateway, out = _gateway(tmp_path)
    lines = [
        json.dumps({"id": "1", "method": "session.active"}),
        json.dumps({"id": "2", "method": "session.create"}),
        json.dumps({"id": "3", "method": "session.active"}),
        json.dumps({"id": "4", "method": "session.activate", "params": {"session_id": "s1"}}),
        json.dumps({"id": "5", "method": "session.active"}),
        json.dumps({"id": "6", "method": "events.since", "params": {"seq": 0}}),
        json.dumps({"id": "7", "method": "shutdown"}),
    ]
    assert gateway.serve(iter(lines)) == 0
    responses = {
        str(message["id"]): message
        for message in _messages(out)
        if "id" in message and "result" in message
    }
    assert responses["1"]["result"]["session_id"] == "s1"
    created = responses["2"]["result"]["session_id"]
    assert created != "s1"
    assert responses["3"]["result"]["session_id"] == created
    assert responses["4"]["result"]["session_id"] == "s1"
    assert responses["5"]["result"]["session_id"] == "s1"
    replay = responses["6"]["result"]
    frames = replay["events"]
    assert replay["seq"] >= 1 and len(frames) >= 2
    names = [frame["event"] for frame in frames]
    assert "session.switched" in names and "session.info" in names
    seqs = [frame["seq"] for frame in frames]
    assert seqs == sorted(seqs) and len(set(seqs)) == len(seqs)


def test_gateway_catalog_includes_installed_skills(tmp_path: Path) -> None:
    home = config_home(tmp_path / "kh")
    skill_dir = home / "skills" / "demo"
    skill_dir.mkdir(parents=True)
    (skill_dir / "SKILL.md").write_text(
        "---\nname: demo\ndescription: Does demo things\n---\nbody\n", encoding="utf-8"
    )
    out = io.StringIO()
    store = SessionStore(home / "sessions", SystemClock())
    gateway = Gateway(
        session="s1",
        store=store,
        out=out,
        version="0.1.0",
        home=home,
        provider=EchoProvider(),
        config=load_config(home / "config.toml"),
    )
    lines = [
        json.dumps({"id": "1", "method": "commands.catalog"}),
        json.dumps({"id": "2", "method": "shutdown"}),
    ]
    assert gateway.serve(iter(lines)) == 0
    catalog = next(message for message in _messages(out) if message.get("id") == "1")
    assert ["skill:demo", "Does demo things"] in catalog["result"]["pairs"]


def test_gateway_turns_a_clarify_question_into_a_server_request(tmp_path: Path) -> None:
    script = [
        Reply(
            text="",
            tool_calls=[
                ToolCall(
                    id="c9",
                    name="clarify",
                    arguments={"question": "Which env?", "choices": ["dev", "prod"]},
                )
            ],
        ),
        Reply(text="done"),
    ]
    gateway, out = _gateway(tmp_path, script)
    inbox: "queue.Queue[str | None]" = queue.Queue()
    thread = threading.Thread(target=gateway.serve, args=(_iter_lines(inbox),), daemon=True)
    thread.start()
    inbox.put(json.dumps({"id": "1", "method": "prompt.send", "params": {"text": "deploy"}}))
    request = _wait_for(out, lambda message: message.get("method") == "clarify")
    params = request.get("params")
    assert isinstance(params, dict)
    assert params["question"] == "Which env?"
    assert params["choices"] == ["dev", "prod"]
    inbox.put(json.dumps({"id": request["id"], "result": {"answer": "prod"}}))
    completed = _wait_for(out, lambda message: message.get("event") == "message.complete")
    assert completed["payload"]["reason"] in ("stop", "budget")
    tools = [
        message for message in _messages(out) if message.get("event") == "tool.complete"
    ]
    assert tools and "prod" in str(tools[0]["payload"]["text"])
    inbox.put(json.dumps({"id": "2", "method": "shutdown"}))
    inbox.put(None)
    thread.join(timeout=10)


def test_gateway_refuses_unknown_methods_and_bad_params(tmp_path: Path) -> None:
    gateway, out = _gateway(tmp_path)
    lines = [
        json.dumps({"id": "1", "method": "nope"}),
        json.dumps({"id": "2", "method": "prompt.send", "params": {}}),
        json.dumps({"id": "3", "method": "slash.exec", "params": {"args": ""}}),
        "not json",
        json.dumps({"id": "4", "method": "shutdown"}),
    ]
    assert gateway.serve(iter(lines)) == 0
    messages = _messages(out)
    errors = {
        str(message["id"]): message["error"]
        for message in messages
        if "id" in message and "error" in message
    }
    assert errors["1"]["code"] == -32601
    assert errors["2"]["code"] == -32602
    assert errors["3"]["code"] == -32602
PNG_1X1 = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg=="
)


def test_gateway_prompt_with_an_image_reaches_the_image_loader(tmp_path: Path) -> None:
    shot = tmp_path / "shot.png"
    shot.write_bytes(PNG_1X1)
    gateway, out = _gateway(tmp_path)
    lines = [
        json.dumps(
            {
                "id": "1",
                "method": "prompt.send",
                "params": {"text": "what is this", "images": [str(shot)]},
            }
        ),
        json.dumps({"id": "2", "method": "shutdown"}),
    ]
    assert gateway.serve(iter(lines)) == 0
    events = _messages(out)
    completed = [m for m in events if m.get("event") == "message.complete"]
    assert completed, events
    assert str(completed[-1]["payload"].get("answer")).strip() != ""


def test_gateway_prompt_with_a_bad_image_reports_it(tmp_path: Path) -> None:
    gateway, out = _gateway(tmp_path)
    lines = [
        json.dumps(
            {
                "id": "1",
                "method": "prompt.send",
                "params": {"text": "look", "images": ["/nonexistent/nope.png"]},
            }
        ),
        json.dumps({"id": "2", "method": "shutdown"}),
    ]
    assert gateway.serve(iter(lines)) == 0
    errors = [m for m in _messages(out) if m.get("event") == "error"]
    assert any("nope.png" in str(m["payload"]) for m in errors), errors


def test_gateway_catalog_lists_workspace_prompt_templates(
    tmp_path: Path, monkeypatch
) -> None:
    commands = tmp_path / ".kraken" / "commands"
    commands.mkdir(parents=True)
    (commands / "review.md").write_text("review the diff", encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    gateway, out = _gateway(tmp_path)
    lines = [
        json.dumps({"id": "1", "method": "commands.catalog"}),
        json.dumps({"id": "2", "method": "shutdown"}),
    ]
    assert gateway.serve(iter(lines)) == 0
    catalog = next(message for message in _messages(out) if message.get("id") == "1")
    assert ["review", "prompt template"] in catalog["result"]["pairs"]
