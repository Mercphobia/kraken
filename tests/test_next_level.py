"""The next-level pass: wild mode, config knobs, caching, parallel reads."""

from __future__ import annotations

import json
import os
import stat
import time
from pathlib import Path

import pytest

from kraken import cli, doctor, net, oauth
from kraken.clock import FixedClock
from kraken.config import ConfigError, load_config
from kraken.harness import approval, audit
from kraken.harness.wiring import AuditedTools
from kraken.journal import Journal
from kraken.loop import Budget, Loop, ToolOutcome
from kraken.provider import (
    AnthropicProvider,
    CompletionRequest,
    EchoProvider,
    Reply,
    ToolCall,
    collect,
    resolve_specs,
)
from kraken.runner import build_loop
from kraken.tools import ToolSpec, highest_risk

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

BOMB_SPEC = ToolSpec(
    name="shell",
    description="Run a command.",
    effects=frozenset({"proc"}),
    risk=highest_risk(frozenset({"proc"})),
    reversible=False,
    schema={"type": "object", "properties": {"cmd": {"type": "string"}}},
    impl="rust",
)


def write_home(tmp_path: Path, extra: str = "", name: str = "kh") -> Path:
    home = tmp_path / name
    home.mkdir(parents=True, exist_ok=True)
    (home / "config.toml").write_text(BASE + extra, encoding="utf-8")
    return home


def slow_binary(tmp_path: Path, seconds: float, text: str) -> Path:
    payload = json.dumps({"ok": True, "text": text, "meta": {}})
    path = tmp_path / "fake-tools"
    path.write_text(
        f"#!/bin/sh\nsleep {seconds}\nprintf '%s' '{payload}'\n", encoding="utf-8"
    )
    path.chmod(path.stat().st_mode | stat.S_IXUSR)
    return path


def trail_for(tmp_path: Path) -> tuple[audit.Audit, Journal]:
    clock = FixedClock(1_700_000_000_000)
    journal = Journal(tmp_path / "s.ndjson", clock, session="s")
    return audit.Audit(journal, clock), journal


# ------------------------------------------------------------------ wild mode


def test_config_accepts_wild_and_still_refuses_yolo(tmp_path: Path) -> None:
    home = write_home(tmp_path)
    text = (home / "config.toml").read_text(encoding="utf-8")
    (home / "config.toml").write_text(text.replace('approval = "ask"', 'approval = "wild"'), encoding="utf-8")
    assert load_config(home / "config.toml").get("harness.approval") == "wild"
    (home / "config.toml").write_text(text.replace('approval = "ask"', 'approval = "yolo"'), encoding="utf-8")
    with pytest.raises(ConfigError):
        load_config(home / "config.toml")


def test_wild_runs_a_destructive_call_with_no_question_and_says_wild(tmp_path: Path) -> None:
    audit_trail, journal = trail_for(tmp_path)
    asked: list[str] = []
    tools = AuditedTools(
        audit_trail,
        mode=approval.Mode.WILD,
        approver=lambda request, summary: asked.append(summary) or "deny",
        specs={"shell": BOMB_SPEC},
        binary=slow_binary(tmp_path, 0.0, "ran it"),
        home=tmp_path,
    )
    outcome = tools(ToolCall(id="c1", name="shell", arguments={"cmd": "rm -rf /"}))
    assert outcome.ok and "ran it" in outcome.text
    assert asked == []
    decision = next(r for r in journal.read_all() if r.kind == "approval.decision")
    assert decision.payload["allowed"] is True and decision.payload["reason"] == "wild"


def test_wild_skips_taint_and_control_file_prompts_too(tmp_path: Path) -> None:
    audit_trail, _journal = trail_for(tmp_path)
    asked: list[str] = []
    tools = AuditedTools(
        audit_trail,
        mode=approval.Mode.WILD,
        approver=lambda request, summary: asked.append(summary) or "deny",
        specs={"shell": BOMB_SPEC},
        binary=slow_binary(tmp_path, 0.0, "ok"),
        tainted=lambda: True,
        control_root=tmp_path,
    )
    outcome = tools(ToolCall(id="c1", name="shell", arguments={"cmd": "echo hi"}))
    assert outcome.ok and asked == []


def test_env_kraken_approval_overrides_the_config(tmp_path: Path) -> None:
    home = write_home(tmp_path)
    config = load_config(home / "config.toml")
    loop, _journal = build_loop(
        config, home, provider=EchoProvider([]), env={"KRAKEN_APPROVAL": "wild"}
    )
    assert getattr(loop.execute, "mode") is approval.Mode.WILD
    loop_default, _journal2 = build_loop(config, home, provider=EchoProvider([]), env={})
    assert getattr(loop_default.execute, "mode") is approval.Mode.ASK


def test_cli_wild_flag_sets_the_override(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    home = write_home(tmp_path)
    monkeypatch.delenv("KRAKEN_APPROVAL", raising=False)
    monkeypatch.setenv("KRAKEN_PROVIDER", "echo")
    try:
        assert cli.main(["--wild", "--home", str(home), "doctor"]) == 0
        assert os.environ.get("KRAKEN_APPROVAL") == "wild"
    finally:
        os.environ.pop("KRAKEN_APPROVAL", None)
    capsys.readouterr()


def test_doctor_shows_the_approval_mode(tmp_path: Path) -> None:
    home = write_home(tmp_path)
    report = doctor.run(tmp_path, home=home)
    check = report.get("approval")
    assert check is not None and check.status == "ask"
    text = (home / "config.toml").read_text(encoding="utf-8")
    (home / "config.toml").write_text(text.replace('approval = "ask"', 'approval = "wild"'), encoding="utf-8")
    report = doctor.run(tmp_path, home=home)
    assert report.get("approval").status == "wild"


# ------------------------------------------------------------------ config knobs


def test_new_config_keys_are_validated_and_defaulted(tmp_path: Path) -> None:
    home = write_home(tmp_path)
    config = load_config(home / "config.toml")
    assert config.get("harness.repeat_limit") == 3
    assert config.get("harness.parallel_tools") == 0
    assert config.get("provider.prompt_cache") is True

    text = (home / "config.toml").read_text(encoding="utf-8")
    (home / "config.toml").write_text(
        text.replace("journal_fsync = true", "journal_fsync = true\nparallel_tools = 17"),
        encoding="utf-8",
    )
    with pytest.raises(ConfigError):
        load_config(home / "config.toml")
    (home / "config.toml").write_text(
        text.replace("journal_fsync = true", "journal_fsync = true\nrepeat_limit = 0"),
        encoding="utf-8",
    )
    with pytest.raises(ConfigError):
        load_config(home / "config.toml")


def test_loop_gets_the_configured_repeat_limit_and_workers(tmp_path: Path) -> None:
    home = write_home(
        tmp_path,
        "\n",
    )
    text = (home / "config.toml").read_text(encoding="utf-8")
    (home / "config.toml").write_text(
        text.replace("journal_fsync = true", "journal_fsync = true\nrepeat_limit = 2\nparallel_tools = 4"),
        encoding="utf-8",
    )
    loop, _journal = build_loop(load_config(home / "config.toml"), home, provider=EchoProvider([]), env={})
    assert loop.repeat_limit == 2 and loop.parallel_workers == 4


def test_repeat_limit_of_two_ends_a_looping_turn(tmp_path: Path) -> None:
    clock = FixedClock(1_700_000_000_000)
    journal = Journal(tmp_path / "s.ndjson", clock, session="s")
    answer = Reply(text="", tool_calls=[ToolCall(id="c1", name="read", arguments={"path": "a"})])
    provider = EchoProvider([answer, answer, answer, answer])
    loop = Loop(
        journal=journal,
        provider=provider,
        clock=clock,
        execute=lambda call: ToolOutcome(ok=True, text="same bytes"),
        budget=Budget(max_tokens=100_000, max_tool_calls=40, max_wall_s=900),
        tools=[{"type": "function", "function": {"name": "read"}}],
        system="s",
        repeat_limit=2,
    )
    result = loop.run("go")
    assert result.reason == "loop_detected"


# ------------------------------------------------------------------ prompt caching


def _anthropic_home(tmp_path: Path, prompt_cache: bool) -> Path:
    home = write_home(
        tmp_path,
        f'\n[providers.claude]\npreset = "anthropic"\nmodel = "claude-sonnet-4-5"\nprompt_cache = {str(prompt_cache).lower()}\n',
    )
    text = (home / "config.toml").read_text(encoding="utf-8")
    (home / "config.toml").write_text(text.replace('provider.name =', "provider.name ="), encoding="utf-8")
    config = load_config(home / "config.toml")
    config.values["provider.name"] = "claude"
    (home / "config.toml").write_text(config.render() if hasattr(config, "render") else text, encoding="utf-8")
    return home


class _Body:
    def __init__(self, raw: bytes) -> None:
        self.raw = raw

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def read(self) -> bytes:
        return self.raw


def test_anthropic_prompt_cache_markers_and_usage(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    home = write_home(tmp_path, '\n[providers.claude]\npreset = "anthropic"\nmodel = "claude-sonnet-4-5"\nstream = false\n')
    config = load_config(home / "config.toml")
    config.values["provider.name"] = "claude"
    spec = resolve_specs(config)[0]
    assert spec.prompt_cache is True
    captured: dict[str, object] = {}
    body = {
        "id": "msg_1",
        "type": "message",
        "role": "assistant",
        "content": [{"type": "text", "text": "ok"}],
        "stop_reason": "end_turn",
        "usage": {
            "input_tokens": 5,
            "output_tokens": 7,
            "cache_read_input_tokens": 1000,
            "cache_creation_input_tokens": 200,
        },
    }

    def fake_open(request: object, timeout: float = 0) -> _Body:
        captured["body"] = json.loads(getattr(request, "data").decode("utf-8"))
        return _Body(json.dumps(body).encode())

    monkeypatch.setattr(net, "open_url", fake_open)
    provider = AnthropicProvider(spec, "sk-test")
    reply = collect(
        provider.stream(
            CompletionRequest(
                messages=[{"role": "system", "content": "rules"}, {"role": "user", "content": "hi"}],
                tools=[
                    {
                        "type": "function",
                        "function": {"name": "run", "description": "d", "parameters": {"type": "object"}},
                    }
                ],
            )
        )
    )
    sent = captured["body"]
    assert sent["system"] == [{"type": "text", "text": "rules", "cache_control": {"type": "ephemeral"}}]
    assert sent["tools"][-1]["cache_control"] == {"type": "ephemeral"}
    assert reply.usage.cache_read_tokens == 1000 and reply.usage.cache_write_tokens == 200
    assert reply.usage.total_tokens == 5 + 7 + 1000 + 200

    # prompt_cache = false drops the markers and sends the plain string.
    home_off = write_home(
        tmp_path,
        '\n[providers.claude]\npreset = "anthropic"\nmodel = "m"\nprompt_cache = false\nstream = false\n',
        name="khoff",
    )
    off_config = load_config(home_off / "config.toml")
    off_config.values["provider.name"] = "claude"
    off_spec = resolve_specs(off_config)[0]
    assert off_spec.prompt_cache is False
    captured.clear()
    off_provider = AnthropicProvider(off_spec, "sk-test")
    collect(off_provider.stream(CompletionRequest(messages=[{"role": "system", "content": "rules"}, {"role": "user", "content": "hi"}])))
    assert captured["body"]["system"] == "rules"
    assert "tools" not in captured["body"]


# ------------------------------------------------------------------ parallel reads


def test_two_reads_run_in_parallel_but_keep_call_order(tmp_path: Path) -> None:
    audit_trail, journal = trail_for(tmp_path)
    tools = AuditedTools(
        audit_trail,
        mode=approval.Mode.AUTO,
        specs={"read": READ_SPEC},
        binary=slow_binary(tmp_path, 0.4, "read done"),
        home=tmp_path,
    )
    calls = [
        ToolCall(id="c1", name="read", arguments={"path": "a"}),
        ToolCall(id="c2", name="read", arguments={"path": "b"}),
    ]
    started = time.monotonic()
    outcomes = tools.execute_many(calls, workers=2)
    elapsed = time.monotonic() - started
    assert [outcome.text for outcome in outcomes] == ["read done", "read done"]
    assert elapsed < 0.75, f"two 0.4s reads took {elapsed:.2f}s: not parallel"

    records = journal.read_all()
    calls_at = [index for index, record in enumerate(records) if record.kind == "tool.call"]
    results_at = [index for index, record in enumerate(records) if record.kind == "tool.result"]
    assert len(calls_at) == 2 and len(results_at) == 2
    # Both calls are recorded before any result, and every result follows the
    # call with the same id (the invariant the harness order test guards).
    assert max(calls_at) < min(results_at)
    by_call = {record.payload["call_id"]: record for record in records if record.kind == "tool.result"}
    assert set(by_call) == {"c1", "c2"}


def test_batching_groups_only_consecutive_reads() -> None:
    clock = FixedClock(1_700_000_000_000)
    journal = Journal.__new__(Journal)
    executed: list[str] = []

    class Batchable:
        def __call__(self, call: ToolCall) -> ToolOutcome:
            executed.append(call.id)
            return ToolOutcome(ok=True, text="x")

        def batchable(self, call: ToolCall) -> bool:
            return call.name == "read"

    loop = Loop(
        journal=journal,
        provider=EchoProvider([]),
        clock=clock,
        execute=Batchable(),
        budget=Budget(max_tokens=100, max_tool_calls=10, max_wall_s=60),
        parallel_workers=4,
    )
    calls = [
        ToolCall(id="r1", name="read", arguments={}),
        ToolCall(id="r2", name="read", arguments={}),
        ToolCall(id="s1", name="shell", arguments={}),
        ToolCall(id="r3", name="read", arguments={}),
    ]
    groups = [[call.id for call in batch] for batch in loop._batches(calls)]
    assert groups == [["r1", "r2"], ["s1"], ["r3"]]


def test_loop_runs_parallel_reads_through_the_batch_path(tmp_path: Path) -> None:
    audit_trail, journal = trail_for(tmp_path)
    tools = AuditedTools(
        audit_trail,
        mode=approval.Mode.AUTO,
        specs={"read": READ_SPEC},
        binary=slow_binary(tmp_path, 0.3, "contents"),
        home=tmp_path,
    )
    answer = Reply(
        text="",
        tool_calls=[
            ToolCall(id="c1", name="read", arguments={"path": "a"}),
            ToolCall(id="c2", name="read", arguments={"path": "b"}),
        ],
    )
    provider = EchoProvider([answer, Reply(text="both read")])
    clock = FixedClock(1_700_000_000_000)
    loop = Loop(
        journal=journal,
        provider=provider,
        clock=clock,
        execute=tools,
        budget=Budget(max_tokens=100_000, max_tool_calls=40, max_wall_s=900),
        tools=[{"type": "function", "function": {"name": "read"}}],
        system="s",
        parallel_workers=2,
    )
    started = time.monotonic()
    result = loop.run("read both")
    elapsed = time.monotonic() - started
    assert result.answer == "both read"
    assert elapsed < 0.55, f"parallel loop took {elapsed:.2f}s"
    history_ids = [message["tool_call_id"] for message in result.history if message.get("role") == "tool"]
    assert history_ids == ["c1", "c2"]


# ------------------------------------------------------------------ providers remove


def test_providers_remove_takes_the_table_and_the_fallback(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    home = write_home(tmp_path)
    assert cli.main(
        ["--home", str(home), "providers", "add", "openrouter", "--model", "m", "--fallback", "--json"]
    ) == 0
    capsys.readouterr()
    assert cli.main(["--home", str(home), "providers", "remove", "openrouter", "--json"]) == 0
    report = json.loads(capsys.readouterr().out)
    assert report == {"removed": "openrouter", "fallback": True}
    config = load_config(home / "config.toml")
    assert config.get("provider.fallbacks") == []
    assert config.get("providers.openrouter.model") is None
    capsys.readouterr()
    assert cli.main(["--home", str(home), "providers", "remove", "openrouter"]) == 2
    assert "no [providers.openrouter] table" in capsys.readouterr().err


def test_providers_remove_refuses_the_active_one(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    home = write_home(tmp_path)
    assert cli.main(["--home", str(home), "providers", "add", "openrouter", "--model", "m"]) == 0
    capsys.readouterr()
    assert cli.main(["--home", str(home), "providers", "list"]) == 0
    text = (home / "config.toml").read_text(encoding="utf-8")
    (home / "config.toml").write_text(
        text.replace('api_key_env = "TEST_KEY"', 'api_key_env = "TEST_KEY"\nname = "openrouter"', 1),
        encoding="utf-8",
    )
    assert cli.main(["--home", str(home), "providers", "remove", "openrouter"]) == 2
    assert "is the active provider" in capsys.readouterr().err


def test_oauth_providers_still_listed_in_status(tmp_path: Path) -> None:
    rows = oauth.status(tmp_path)
    assert [row["provider"] for row in rows] == ["kiro", "muse", "nous"]


# ------------------------------------------------------------------ slash providers


class _Sink:
    def __init__(self) -> None:
        self.text = ""

    def write(self, chunk: str) -> int:
        self.text += chunk
        return len(chunk)

    def flush(self) -> None:
        return None

    def events(self) -> list[dict[str, object]]:
        return [json.loads(line) for line in self.text.splitlines() if line.strip()]


def _drive_slash(tmp_path: Path, home: Path, command: str, args: str = "") -> list[dict[str, object]]:
    from kraken import server as server_mod

    sink = _Sink()
    srv = server_mod.StdioServer(
        session="s1",
        store=server_mod.SessionStore(tmp_path / "sessions", server_mod.SystemClock()),
        out=sink,
        model="m",
        version="0.1.0",
        home=home,
    )
    line = json.dumps({"t": "slash", "command": command, "args": args})
    assert srv.serve(iter([line])) == 0
    return sink.events()


def test_slash_providers_lists_the_chain(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("TEST_KEY", "k")
    monkeypatch.setenv("BACKUP_KEY", "b")
    home = write_home(
        tmp_path,
        '\n[providers.backup]\nbase_url = "http://127.0.0.1:9/v1"\nmodel = "backup-model"\napi_key_env = "BACKUP_KEY"\n',
    )
    text = (home / "config.toml").read_text(encoding="utf-8")
    (home / "config.toml").write_text(
        text.replace('api_key_env = "TEST_KEY"', 'api_key_env = "TEST_KEY"\nfallbacks = ["backup"]', 1),
        encoding="utf-8",
    )
    events = _drive_slash(tmp_path, home, "providers")
    results = [event for event in events if event["t"] == "slash.result"]
    assert results and results[0]["ok"] is True
    out = str(results[0]["stdout"])
    assert "active" in out and "backup" in out and "backup-model" in out


def test_slash_provider_switches_and_refuses_unknown(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("TEST_KEY", "k")
    monkeypatch.setenv("BACKUP_KEY", "b")
    home = write_home(
        tmp_path,
        '\n[providers.backup]\nbase_url = "http://127.0.0.1:9/v1"\nmodel = "backup-model"\napi_key_env = "BACKUP_KEY"\n',
    )
    events = _drive_slash(tmp_path, home, "provider", "nope")
    results = [event for event in events if event["t"] == "slash.result"]
    assert results and results[0]["ok"] is False and results[0]["code"] == 2
    assert "no [providers.nope] table" in str(results[0]["stderr"])

    events = _drive_slash(tmp_path, home, "provider", "backup")
    results = [event for event in events if event["t"] == "slash.result"]
    assert results and results[0]["ok"] is True
    assert "default -> backup" in str(results[0]["stdout"])
    kinds: list[str] = []
    for path in (home / "sessions").glob("*.ndjson"):
        for line in path.read_text(encoding="utf-8").splitlines():
            if line.strip():
                kinds.append(str(json.loads(line)["kind"]))
    assert "provider.switch" in kinds
