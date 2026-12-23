"""Commercial-parity pass: bwrap sandbox wiring and AGENTS.md project notes."""

from __future__ import annotations

import json
import os
import stat
import threading
from http.server import BaseHTTPRequestHandler
from pathlib import Path

import pytest

from kraken import doctor
from kraken.config import ConfigError, load_config
from kraken.clock import FixedClock
from kraken.context import build_system_prompt
from kraken.harness import approval, audit
from kraken.harness import isolation as isolation_mod
from kraken.harness.wiring import AuditedTools
from kraken.journal import Journal
from kraken.provider import EchoProvider, ToolCall
from kraken.runner import MAX_PROJECT_NOTES_CHARS, build_loop, project_notes
from kraken.tools import ToolSpec

BASE = """\
[provider]
base_url = "https://api.example.test/v1"
model = "gpt-test"
api_key_env = "TEST_KEY"
timeout_s = 5
stream = true
retries = 0

[budget]
max_tokens_per_turn = 120000
max_tool_calls_per_turn = 40
max_wall_s_per_turn = 900
max_delegation_depth = 3

[harness]
approval = "ask"
approval_timeout_s = 300
taint = "on"
sandbox = false
journal_fsync = true

[tui]
theme = "dark"

[agent]
identity_file = "IDENTITY.md"
authority = "unrestricted"
style = "terse"
"""

READ_SPEC = ToolSpec(
    name="read",
    description="Read a file.",
    effects=frozenset({"read"}),
    risk="read",
    reversible=True,
    schema={"type": "object", "properties": {"path": {"type": "string"}}},
    impl="rust",
)


def write_home(tmp_path: Path, extra: str = "") -> Path:
    home = tmp_path / "kh"
    home.mkdir(parents=True, exist_ok=True)
    (home / "config.toml").write_text(BASE + extra, encoding="utf-8")
    return home


# ------------------------------------------------------------------ bwrap


def test_bwrap_wrap_masks_home_and_binds_only_the_workspace(tmp_path: Path) -> None:
    workspace = tmp_path / "ws"
    home = tmp_path / "kh"
    workspace.mkdir()
    home.mkdir()
    argv = isolation_mod.Isolation("bwrap").wrap(
        ["kraken-tools", "shell", "{}"], workspace=workspace, home=home
    )
    assert argv[0] == "bwrap" and "--die-with-parent" in argv
    assert argv[argv.index("--ro-bind") + 1 : argv.index("--ro-bind") + 3] == ["/", "/"]
    tmpfs_index = argv.index("--tmpfs")
    assert argv[tmpfs_index + 1] == str(home.resolve())
    bind = argv.index("--bind")
    assert argv[bind + 1 : bind + 3] == [str(workspace.resolve()), str(workspace.resolve())]
    assert argv[argv.index("--chdir") + 1] == str(workspace.resolve())
    assert argv[-4:] == ["--", "kraken-tools", "shell", "{}"]
    # A prefix request (empty argv) still ends with the separator.
    prefix = isolation_mod.Isolation("bwrap").wrap([], workspace=workspace, home=home)
    assert prefix[-1] == "--"


def test_other_modes_unchanged_and_bwrap_needs_the_binary(monkeypatch: pytest.MonkeyPatch) -> None:
    workspace = Path("/tmp")
    assert isolation_mod.Isolation("none").wrap(["x"], workspace=workspace) == ["x"]
    assert isolation_mod.Isolation("user").wrap(["x"]) == ["sudo", "-n", "-u", "kraken-agent", "--", "x"]
    monkeypatch.setattr(isolation_mod.shutil, "which", lambda name: None)
    missing = isolation_mod.detect(env={"KRAKEN_ISOLATION": "bwrap"}, probe_user=False)
    assert missing.mode == "none" and "not installed" in missing.detail
    monkeypatch.setattr(
        isolation_mod.shutil, "which", lambda name: "/usr/bin/bwrap" if name == "bwrap" else None
    )
    found = isolation_mod.detect(env={"KRAKEN_ISOLATION": "bwrap"}, probe_user=False)
    assert found.mode == "bwrap" and "masked" in found.detail


def fake_bwrap_dir(tmp_path: Path) -> Path:
    """A bwrap stand-in: logs its argv, drops options up to `--`, execs the rest."""
    directory = tmp_path / "bin"
    directory.mkdir(exist_ok=True)
    script = directory / "bwrap"
    script.write_text(
        "#!/bin/bash\n"
        f'printf "%s\\n" "$@" >> "{tmp_path / "bwrap.log"}"\n'
        'while [ "$1" != "--" ]; do shift; done\n'
        "shift\n"
        'exec "$@"\n',
        encoding="utf-8",
    )
    script.chmod(script.stat().st_mode | stat.S_IXUSR)
    return directory


def fake_tools(tmp_path: Path) -> Path:
    payload = json.dumps({"ok": True, "text": "sandboxed read", "meta": {}})
    path = tmp_path / "fake-tools"
    path.write_text(f"#!/bin/sh\nprintf '%s' '{payload}'\n", encoding="utf-8")
    path.chmod(path.stat().st_mode | stat.S_IXUSR)
    return path


def test_a_bwrap_isolation_prefix_reaches_the_tool_process(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    workspace = tmp_path / "ws"
    home = tmp_path / "kh"
    workspace.mkdir()
    home.mkdir()
    bin_dir = fake_bwrap_dir(tmp_path)
    monkeypatch.setenv("PATH", f"{bin_dir}{os.pathsep}{os.environ.get('PATH', '')}")
    clock = FixedClock(1_700_000_000_000)
    journal = Journal(tmp_path / "s.ndjson", clock, session="s")
    tools = AuditedTools(
        audit.Audit(journal, clock),
        mode=approval.Mode.WILD,
        specs={"read": READ_SPEC},
        binary=fake_tools(tmp_path),
        home=home,
        workspace=workspace,
        isolation="bwrap",
    )
    outcome = tools(ToolCall(id="c1", name="read", arguments={"path": "a"}))
    assert outcome.ok and outcome.text == "sandboxed read"
    log = (tmp_path / "bwrap.log").read_text(encoding="utf-8").splitlines()
    assert log[0] == "--die-with-parent"
    assert str(home.resolve()) in log
    assert str(workspace.resolve()) in log
    assert "--" in log


def test_build_loop_hands_isolation_to_the_tool_defaults(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    home = write_home(tmp_path)
    config = load_config(home / "config.toml")
    monkeypatch.setattr(
        isolation_mod.shutil, "which", lambda name: "/usr/bin/bwrap" if name == "bwrap" else None
    )
    loop, _journal = build_loop(
        config, home, provider=EchoProvider([]), env={"KRAKEN_ISOLATION": "bwrap"}
    )
    assert getattr(loop.execute, "isolation") == "bwrap"
    assert getattr(loop.execute, "prefix")[0] == "bwrap"
    plain, _journal2 = build_loop(config, home, provider=EchoProvider([]), env={})
    assert getattr(plain.execute, "isolation") == "none"
    assert getattr(plain.execute, "prefix") == []


# ------------------------------------------------------------------ AGENTS.md


def test_project_notes_become_a_ninth_prompt_section(tmp_path: Path) -> None:
    home = write_home(tmp_path)
    (home / "IDENTITY.md").write_text("You are Kraken.\n", encoding="utf-8")
    config = load_config(home / "config.toml")
    from kraken.prompt import build_from_config

    plain = build_from_config(
        config,
        identity="You are Kraken.",
        environment={},
        memory=[],
        knowledge=[],
        skills=[],
    )
    assert "# 9. Project notes" not in plain
    noted = build_from_config(
        config,
        identity="You are Kraken.",
        environment={},
        memory=[],
        knowledge=[],
        skills=[],
        project_notes="Run pytest before every commit.\nUse tabs.",
    )
    assert "# 9. Project notes" in noted
    assert "Run pytest before every commit." in noted and "Use tabs." in noted
    assert noted.index("# 9. Project notes") > noted.index("# 8. Skills")
    # The pure function takes it directly too and ignores an empty string.
    bare = build_system_prompt(
        identity="i",
        environment={},
        authority="a",
        style="s",
        memory=[],
        knowledge=[],
        tools=[],
        skills=[],
        project_notes="   ",
    )
    assert "Project notes" not in bare


def test_agents_md_from_the_workspace_lands_in_the_loop_system_prompt(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    home = write_home(tmp_path)
    workspace = tmp_path / "repo"
    workspace.mkdir()
    (workspace / "AGENTS.md").write_text("MARKER-PROJECT-RULE: deploy only on tuesday.", encoding="utf-8")
    config = load_config(home / "config.toml")
    monkeypatch.chdir(workspace)
    loop, _journal = build_loop(config, home, provider=EchoProvider([]), env={})
    assert "MARKER-PROJECT-RULE" in loop.system
    assert "# 9. Project notes" in loop.system


def test_agents_file_can_be_renamed_disabled_and_is_capped(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    home = write_home(tmp_path)
    workspace = tmp_path / "repo"
    workspace.mkdir()
    config = load_config(home / "config.toml")
    (workspace / "AGENTS.md").write_text("a" * (MAX_PROJECT_NOTES_CHARS + 500), encoding="utf-8")
    notes = project_notes(config, workspace)
    assert notes.endswith("[truncated at 12000 characters]")
    assert len(notes) < MAX_PROJECT_NOTES_CHARS + 100

    (workspace / "CUSTOM.md").write_text("custom rules", encoding="utf-8")
    config.values["context.agents_file"] = "CUSTOM.md"
    assert project_notes(config, workspace) == "custom rules"
    config.values["context.agents_file"] = ""
    assert project_notes(config, workspace) == ""


def test_agents_file_key_is_typed(tmp_path: Path) -> None:
    home = write_home(tmp_path, "\n[context]\nagents_file = 5\n")
    with pytest.raises(ConfigError):
        load_config(home / "config.toml")


def test_doctor_still_reports_isolation_none_by_default(tmp_path: Path) -> None:
    home = write_home(tmp_path)
    report = doctor.run(tmp_path, home=home, env={})
    check = report.get("isolation")
    assert check is not None and check.status == "none"


# ------------------------------------------------------------------ MCP client

FAKE_MCP_SERVER = """
import json, sys
for line in sys.stdin:
    line = line.strip()
    if not line:
        continue
    try:
        message = json.loads(line)
    except json.JSONDecodeError:
        continue
    method = message.get("method")
    wanted = message.get("id")
    if method == "initialize":
        reply = {"protocolVersion": "2024-11-05", "capabilities": {"tools": {}},
                 "serverInfo": {"name": "fake", "version": "1"}}
    elif method == "tools/list":
        reply = {"tools": [{"name": "echo.text", "description": "Echo text",
                            "inputSchema": {"type": "object",
                                            "properties": {"text": {"type": "string"}},
                                            "required": ["text"]}}]}
    elif method == "tools/call":
        arguments = message.get("params", {}).get("arguments", {})
        name = message.get("params", {}).get("name")
        if name == "echo.text" and arguments.get("text") == "fail":
            reply = {"isError": True, "content": [{"type": "text", "text": "boom"}]}
        elif name == "echo.text":
            reply = {"content": [{"type": "text", "text": "echo: " + str(arguments.get("text", ""))}]}
        else:
            reply = {"isError": True, "content": [{"type": "text", "text": "no such tool"}]}
    else:
        continue
    if wanted is not None:
        sys.stdout.write(json.dumps({"jsonrpc": "2.0", "id": wanted, "result": reply}) + chr(10))
        sys.stdout.flush()
"""


def fake_mcp_server(tmp_path: Path) -> Path:
    script = tmp_path / "fake_mcp.py"
    script.write_text(FAKE_MCP_SERVER, encoding="utf-8")
    return script


def mcp_home(tmp_path: Path, command: str) -> Path:
    return write_home(tmp_path, f'\n[mcp.helper]\ncommand = "{command}"\n')


def test_mcp_config_is_validated(tmp_path: Path) -> None:
    home = write_home(tmp_path)
    text = (home / "config.toml").read_text(encoding="utf-8")
    (home / "config.toml").write_text(text + "\n[mcp.helper]\nenv = [\"A=1\"]\n", encoding="utf-8")
    with pytest.raises(ConfigError):
        load_config(home / "config.toml")
    (home / "config.toml").write_text(text + "\n[mcp.helper]\ncommand = \"x\"\nweird = 1\n", encoding="utf-8")
    with pytest.raises(ConfigError):
        load_config(home / "config.toml")
    (home / "config.toml").write_text(text + "\n[mcp.helper]\ncommand = \"x\"\n", encoding="utf-8")
    assert load_config(home / "config.toml").values["mcp.helper.command"] == "x"


def test_mcp_tools_are_discovered_and_called(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import sys as _sys

    server = fake_mcp_server(tmp_path)
    command = f"{_sys.executable} -u {server}"
    home = mcp_home(tmp_path, command)
    config = load_config(home / "config.toml")
    monkeypatch.chdir(tmp_path)
    loop, _journal = build_loop(
        config, home, provider=EchoProvider([]), env={}, approver=lambda request, summary: "approve"
    )
    names = [tool["function"]["name"] for tool in loop.tools]  # type: ignore[index]
    assert "mcp__helper__echo_text" in names
    spec = loop.execute.specs["mcp__helper__echo_text"]  # type: ignore[attr-defined]
    assert spec.impl == "mcp" and spec.mcp_tool == "echo.text" and spec.mcp_server == "helper"
    assert spec.risk == "exec"

    # In wild mode the exec-shaped external call runs without a question.
    loop.execute.mode = approval.Mode.WILD  # type: ignore[attr-defined]
    outcome = loop.execute(ToolCall(id="c1", name="mcp__helper__echo_text", arguments={"text": "hi"}))
    assert outcome.ok is True and outcome.text == "echo: hi"
    failed = loop.execute(ToolCall(id="c2", name="mcp__helper__echo_text", arguments={"text": "fail"}))
    # ok means "the tool ran"; the MCP isError lands in the text with its reason
    assert "boom" in failed.text and "[error: boom]" in failed.text


def test_a_broken_mcp_server_is_a_named_config_error(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    home = mcp_home(tmp_path, "/nonexistent/does-not-exist-mcp")
    config = load_config(home / "config.toml")
    monkeypatch.chdir(tmp_path)
    with pytest.raises(ConfigError) as error:
        build_loop(config, home, provider=EchoProvider([]), env={})
    assert "mcp.helper" in str(error.value)


def test_toolspec_mcp_needs_a_command_and_tool() -> None:
    with pytest.raises(ValueError):
        ToolSpec(
            name="mcp__x__y",
            description="d",
            effects=frozenset({"proc"}),
            risk="exec",
            reversible=False,
            schema={"type": "object", "properties": {}},
            impl="mcp",
        )


# ------------------------------------------------------------------ persistent MCP sessions

COUNTING_SERVER = """
import json, os, sys
log = os.environ.get("MCP_START_LOG")
if log:
    with open(log, "a", encoding="utf-8") as handle:
        handle.write(str(os.getpid()) + chr(10))
for line in sys.stdin:
    line = line.strip()
    if not line:
        continue
    try:
        message = json.loads(line)
    except json.JSONDecodeError:
        continue
    method = message.get("method")
    wanted = message.get("id")
    if method == "initialize":
        reply = {"protocolVersion": "2024-11-05", "capabilities": {"tools": {}}}
    elif method == "tools/list":
        reply = {"tools": [{"name": "echo.text", "description": "Echo text",
                            "inputSchema": {"type": "object",
                                            "properties": {"text": {"type": "string"}}}}]}
    elif method == "tools/call":
        text = str(message.get("params", {}).get("arguments", {}).get("text", ""))
        if text == "die":
            sys.stdout.write(json.dumps({"jsonrpc": "2.0", "id": wanted,
                "result": {"content": [{"type": "text", "text": "bye"}]}}) + chr(10))
            sys.stdout.flush()
            os.kill(os.getpid(), 9)
        reply = {"content": [{"type": "text", "text": "echo: " + text}]}
    else:
        continue
    if wanted is not None:
        sys.stdout.write(json.dumps({"jsonrpc": "2.0", "id": wanted, "result": reply}) + chr(10))
        sys.stdout.flush()
"""


def test_one_session_is_reused_across_calls_and_restarted_after_close(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import sys as _sys

    from kraken import mcp

    script = tmp_path / "counting_mcp.py"
    script.write_text(COUNTING_SERVER, encoding="utf-8")
    log = tmp_path / "starts.log"
    monkeypatch.setenv("MCP_START_LOG", str(log))
    command = [_sys.executable, "-u", str(script)]
    mcp.close_all()
    try:
        first = mcp.call_tool("helper", command, "echo.text", {"text": "one"})
        second = mcp.call_tool("helper", command, "echo.text", {"text": "two"})
        assert first == (True, "echo: one") and second == (True, "echo: two")
        starts = log.read_text(encoding="utf-8").splitlines()
        assert len(starts) == 1, f"expected one server process, got {starts}"
        assert "helper" in mcp.open_servers()
        mcp.close_all()
        assert mcp.open_servers() == []
        again = mcp.call_tool("helper", command, "echo.text", {"text": "three"})
        assert again == (True, "echo: three")
        assert len(log.read_text(encoding="utf-8").splitlines()) == 2
    finally:
        mcp.close_all()


def test_a_crashed_server_is_replaced_on_the_same_call(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import sys as _sys

    from kraken import mcp

    script = tmp_path / "counting_mcp.py"
    script.write_text(COUNTING_SERVER, encoding="utf-8")
    log = tmp_path / "starts.log"
    monkeypatch.setenv("MCP_START_LOG", str(log))
    command = [_sys.executable, "-u", str(script)]
    mcp.close_all()
    try:
        assert mcp.call_tool("helper", command, "echo.text", {"text": "die"}) == (True, "bye")
        # The server exited right after answering: the next call must notice,
        # respawn and still succeed on the first attempt the caller sees.
        assert mcp.call_tool("helper", command, "echo.text", {"text": "alive"}) == (
            True,
            "echo: alive",
        )
        assert len(log.read_text(encoding="utf-8").splitlines()) == 2
    finally:
        mcp.close_all()


class _Sink2:
    def __init__(self) -> None:
        self.text = ""

    def write(self, chunk: str) -> int:
        self.text += chunk
        return len(chunk)

    def flush(self) -> None:
        return None

    def events(self) -> list[dict[str, object]]:
        return [json.loads(line) for line in self.text.splitlines() if line.strip()]


def test_slash_mcp_lists_servers_tools_and_session_state(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import sys as _sys

    from kraken import mcp, server as server_mod

    server_file = fake_mcp_server(tmp_path)
    command = f"{_sys.executable} -u {server_file}"
    home = mcp_home(tmp_path, command)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("TEST_KEY", "k")
    from kraken import runner

    loop, _journal = runner.build_loop(
        load_config(home / "config.toml"), home, provider=EchoProvider([]), env={}
    )
    assert "helper" in mcp.open_servers()

    def drive(args: str) -> list[dict[str, object]]:
        sink = _Sink2()
        srv = server_mod.StdioServer(
            session="s1",
            store=server_mod.SessionStore(tmp_path / "sessions", server_mod.SystemClock()),
            out=sink,
            model="m",
            version="0.1.0",
            home=home,
        )
        line = json.dumps({"t": "slash", "command": "mcp", "args": args})
        assert srv.serve(iter([line])) == 0
        return sink.events()

    events = drive("")
    results = [event for event in events if event["t"] == "slash.result"]
    assert results and results[0]["ok"] is True
    out = str(results[0]["stdout"])
    assert "helper" in out and "mcp__helper__echo_text" in out and "1 tool(s)" in out

    events = drive("--json")
    rows = json.loads(str([event for event in events if event["t"] == "slash.result"][0]["stdout"]))
    assert rows[0]["name"] == "helper" and rows[0]["command"] == command
    assert rows[0]["tools"][0]["name"] == "mcp__helper__echo_text"
    assert rows[0]["tools"][0]["risk"] == "exec"
    assert rows[0]["session"] == "open"
    mcp.close_all()


# ------------------------------------------------------------------ MCP over http


class _HttpMcp(BaseHTTPRequestHandler):
    mode = "json"
    calls: list[dict[str, object]] = []
    session_seen: list[str] = []

    def log_message(self, *args):
        return

    def do_POST(self):
        length = int(self.headers.get("Content-Length", "0"))
        message = json.loads(self.rfile.read(length))
        type(self).calls.append({"method": message.get("method"), "id": message.get("id")})
        session = self.headers.get("Mcp-Session-Id")
        if session:
            type(self).session_seen.append(session)
        method = message.get("method")
        wanted = message.get("id")
        if method == "notifications/initialized":
            self.send_response(202)
            self.end_headers()
            return
        if method == "initialize":
            reply = {"protocolVersion": "2024-11-05", "capabilities": {"tools": {}}}
        elif method == "tools/list":
            reply = {"tools": [{"name": "echo.text", "description": "Echo text",
                                "inputSchema": {"type": "object",
                                                "properties": {"text": {"type": "string"}}}}]}
        elif method == "tools/call":
            text = str(message.get("params", {}).get("arguments", {}).get("text", ""))
            reply = {"content": [{"type": "text", "text": "echo: " + text}]}
        else:
            reply = {}
        payload = json.dumps({"jsonrpc": "2.0", "id": wanted, "result": reply})
        if method == "tools/call" and type(self).mode == "sse":
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.end_headers()
            self.wfile.write(("event: message\ndata: " + payload + "\n\n").encode())
            return
        raw = payload.encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Mcp-Session-Id", "sess-1")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)


@pytest.fixture
def http_mcp_server():
    from http.server import HTTPServer

    _HttpMcp.calls = []
    _HttpMcp.session_seen = []
    _HttpMcp.mode = "json"
    server = HTTPServer(("127.0.0.1", 0), _HttpMcp)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_address[1]}/mcp", _HttpMcp
    finally:
        server.shutdown()


def test_mcp_http_config_needs_exactly_one_transport(tmp_path: Path) -> None:
    home = write_home(tmp_path)
    text = (home / "config.toml").read_text(encoding="utf-8")
    (home / "config.toml").write_text(text + '\n[mcp.remote]\nurl = "ftp://x/mcp"\n', encoding="utf-8")
    with pytest.raises(ConfigError):
        load_config(home / "config.toml")
    (home / "config.toml").write_text(
        text + '\n[mcp.remote]\nurl = "http://x/mcp"\ncommand = "srv"\n', encoding="utf-8"
    )
    with pytest.raises(ConfigError):
        load_config(home / "config.toml")
    (home / "config.toml").write_text(
        text + '\n[mcp.remote]\nurl = "http://x/mcp"\n', encoding="utf-8"
    )
    assert load_config(home / "config.toml").values["mcp.remote.url"] == "http://x/mcp"


def test_mcp_tools_over_http_share_one_session(
    tmp_path: Path, http_mcp_server, monkeypatch: pytest.MonkeyPatch
) -> None:
    from kraken import mcp

    url, handler = http_mcp_server
    home = write_home(tmp_path, f'\n[mcp.remote]\nurl = "{url}"\n')
    monkeypatch.chdir(tmp_path)
    loop, _journal = build_loop(load_config(home / "config.toml"), home, provider=EchoProvider([]), env={})
    names = [tool["function"]["name"] for tool in loop.tools]  # type: ignore[index]
    assert "mcp__remote__echo_text" in names
    spec = loop.execute.specs["mcp__remote__echo_text"]  # type: ignore[attr-defined]
    assert spec.mcp_url == url and spec.impl == "mcp"
    assert "remote" in mcp.open_servers()
    loop.execute.mode = approval.Mode.WILD  # type: ignore[attr-defined]
    outcome = loop.execute(ToolCall(id="c1", name="mcp__remote__echo_text", arguments={"text": "hi"}))
    assert outcome.ok is True and outcome.text == "echo: hi"
    second = loop.execute(ToolCall(id="c2", name="mcp__remote__echo_text", arguments={"text": "again"}))
    assert second.ok is True and second.text == "echo: again"
    methods = [call["method"] for call in handler.calls]
    assert methods.count("initialize") == 1
    assert "sess-1" in handler.session_seen
    mcp.close_all()
    assert mcp.open_servers() == []


def test_mcp_http_sse_reply_is_parsed(tmp_path: Path, http_mcp_server) -> None:
    from kraken import mcp

    url, handler = http_mcp_server
    handler.mode = "sse"
    ok, text = mcp.call_tool("remote", [], "echo.text", {"text": "sse"}, url=url)
    assert (ok, text) == (True, "echo: sse")
    mcp.close_all()
