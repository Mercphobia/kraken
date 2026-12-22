"""Multi-provider: named [providers.<name>] tables, a fallback chain, Anthropic.

The config keeps the inline [provider] block working; named tables add
backends, `provider.name` picks the active one, `provider.fallbacks` lists
who is tried when the active one fails before any text was streamed. The
loop records `provider.fallback` and keeps the switch for the session.
"""

from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pytest

from kraken import cli
from kraken.config import ConfigError, load_config
from kraken.journal import Journal
from kraken.clock import FixedClock
from kraken.loop import Budget, Loop
from kraken.provider import (
    AnthropicProvider,
    CompletionRequest,
    ProviderError,
    Reply,
    TextDelta,
    build_chain,
    build_provider,
    resolve_specs,
)

BASE = """\
[provider]
base_url = "https://api.example.test/v1"
model = "gpt-test"
api_key_env = "TEST_KEY"
timeout_s = 60
stream = true
retries = 0

[budget]
max_tokens_per_turn = 100000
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
authority = "a"
style = "s"
"""


def write(tmp_path: Path, extra: str = "", base: str = BASE):
    home = tmp_path / "kh"
    home.mkdir(parents=True, exist_ok=True)
    (home / "config.toml").write_text(base + extra, encoding="utf-8")
    return load_config(home / "config.toml")


def loop_for(provider, fallbacks=None, journal=None):
    clock = FixedClock(1_700_000_000_000)
    journal = journal or Journal(tmp_path_journal(), clock, session="s")
    loop = Loop(
        journal=journal,
        provider=provider,
        clock=clock,
        execute=lambda call: None,  # type: ignore[arg-type,return-value]
        budget=Budget(100000, 40, 900),
        retries=0,
        fallbacks=list(fallbacks or []),
        system="sys",
    )
    return loop, journal


def tmp_path_journal() -> Path:
    import tempfile

    directory = Path(tempfile.mkdtemp(prefix="kraken-prov-"))
    return directory / "j.ndjson"


class FailingProvider:
    name = "primary"
    retries = 0

    def __init__(self, message: str = "boom", delta_first: bool = False) -> None:
        self.message = message
        self.delta_first = delta_first
        self.calls = 0

    def stream(self, req):
        self.calls += 1
        if self.delta_first:
            yield TextDelta("half an answer")
        raise ProviderError(self.message, status=503, body="upstream down")


class OkProvider:
    def __init__(self, name: str = "backup", text: str = "from backup") -> None:
        self.name = name
        self.text = text
        self.calls = 0

    def stream(self, req):
        self.calls += 1
        yield from _reply_events_for(Reply(text=self.text))


def _reply_events_for(reply: Reply):
    from kraken.provider import _reply_events

    return _reply_events(reply)


# ---------------------------------------------------------------- config


def test_named_provider_table_parses_and_resolves(tmp_path: Path) -> None:
    config = write(
        tmp_path,
        '''
[providers.backup]
base_url = "https://api.backup.test/v1"
model = "backup-model"
api_key_env = "BACKUP_KEY"
kind = "openai"

[providers.anthropic]
base_url = "https://api.anthropic.test"
model = "claude-test"
api_key_env = "ANTHROPIC_KEY"
kind = "anthropic"
stream = false
''',
    )
    # provider.name default is "default": the inline [provider] stays active
    specs = resolve_specs(config)
    assert [spec.name for spec in specs] == ["default"]
    assert specs[0].model == "gpt-test" and specs[0].timeout_s == 60

    # switching the active provider reads its table instead of [provider],
    # and fallbacks inherit only the call knobs
    config.values["provider.name"] = "anthropic"
    config.values["provider.fallbacks"] = ["backup"]
    specs = resolve_specs(config)
    assert [spec.name for spec in specs] == ["anthropic", "backup"]
    assert specs[0].kind == "anthropic" and specs[0].base_url == "https://api.anthropic.test"
    assert specs[0].stream is False and specs[0].timeout_s == 60
    assert specs[1].kind == "openai" and specs[1].model == "backup-model"
    assert specs[1].timeout_s == 60 and specs[1].stream is True


def test_missing_fallback_table_is_named(tmp_path: Path) -> None:
    with pytest.raises(ConfigError) as error:
        write(tmp_path, '\n[provider]\nname = "missing"\n', "{}\n")
    assert "providers.missing" in str(error.value) or "missing" in str(error.value)


def test_validation_refuses_broken_provider_tables(tmp_path: Path) -> None:
    cases = {
        "api_key refused": '''\n[providers.x]\nbase_url = "http://x"\nmodel = "m"\napi_key_env = "K"\napi_key = "sk-nope"\n''',
        "missing required": '''\n[providers.x]\nbase_url = "http://x"\nmodel = "m"\n''',
        "unknown key": '''\n[providers.x]\nbase_url = "http://x"\nmodel = "m"\napi_key_env = "K"\nmodel_name = "y"\n''',
        "bad kind": '''\n[providers.x]\nbase_url = "http://x"\nmodel = "m"\napi_key_env = "K"\nkind = "gemini"\n''',
        "fallback undefined": '''\n[provider]\nfallbacks = ["ghost"]\n''',
        "fallback is active": '''\n[provider]\nname = "x"\nfallbacks = ["x"]\n\n[providers.x]\nbase_url = "http://x"\nmodel = "m"\napi_key_env = "K"\n''',
        "duplicate fallback": '''\n[provider]\nfallbacks = ["y", "y"]\n\n[providers.y]\nbase_url = "http://y"\nmodel = "m"\napi_key_env = "K"\n''',
        "bad name": '''\n[providers.Bad Name]\nbase_url = "http://x"\nmodel = "m"\napi_key_env = "K"\n''',
    }
    for label, extra in cases.items():
        with pytest.raises(ConfigError, match="."):
            write(tmp_path / label.replace(" ", "_"), extra)


# ---------------------------------------------------------------- chain


def test_build_chain_orders_active_then_fallbacks_and_needs_each_key(tmp_path: Path) -> None:
    config = write(
        tmp_path,
        '''
[providers.backup]
base_url = "https://api.backup.test/v1"
model = "backup-model"
api_key_env = "BACKUP_KEY"
''',
    )
    config.values["provider.fallbacks"] = ["backup"]
    chain = build_chain(config, {"TEST_KEY": "a", "BACKUP_KEY": "b"})
    assert [provider.name for provider in chain] == ["default", "backup"]
    assert isinstance(chain[0], type(build_provider(config, {"TEST_KEY": "a", "BACKUP_KEY": "b"})))
    with pytest.raises(ProviderError) as error:
        build_chain(config, {"TEST_KEY": "a"})
    assert "BACKUP_KEY" in str(error.value)


def test_kraken_provider_env_selects_a_named_table(tmp_path: Path) -> None:
    config = write(
        tmp_path,
        '''
[providers.deepseek]
base_url = "https://api.deepseek.test/v1"
model = "deepseek-chat"
api_key_env = "DS_KEY"
''',
    )
    chain = build_chain(config, {"KRAKEN_PROVIDER": "deepseek", "DS_KEY": "x"})
    assert [provider.name for provider in chain] == ["deepseek"]
    assert chain[0].model == "deepseek-chat"
    with pytest.raises(ConfigError):
        build_chain(config, {"KRAKEN_PROVIDER": "nope", "DS_KEY": "x"})


# ---------------------------------------------------------------- fallback


def test_a_failing_primary_falls_back_and_the_switch_persists() -> None:
    primary = FailingProvider()
    backup = OkProvider()
    loop, journal = loop_for(primary, [backup])
    result = loop.run("hello")
    assert result.reason == "stop" and result.answer == "from backup"
    kinds = [record.kind for record in journal.read_all()]
    assert "provider.fallback" in kinds and "provider.error" not in kinds
    fallback = next(r for r in journal.read_all() if r.kind == "provider.fallback")
    assert fallback.payload["from"] == "primary" and fallback.payload["to"] == "backup"
    assert fallback.payload["status"] == 503

    # the next turn goes straight to the backup
    again = loop.run("again")
    assert again.answer == "from backup"
    assert primary.calls == 1 and backup.calls == 2
    assert loop.provider is backup and loop.fallbacks == []


def test_streamed_text_blocks_a_fallback() -> None:
    primary = FailingProvider(delta_first=True)
    backup = OkProvider()
    loop, journal = loop_for(primary, [backup])
    # A client is receiving the stream: the fragment already reached it.
    loop.delta_sink = lambda chunk: None
    result = loop.run("hello")
    assert result.reason == "provider_error"
    assert backup.calls == 0
    kinds = [record.kind for record in journal.read_all()]
    assert "provider.error" in kinds and "provider.fallback" not in kinds


def test_all_providers_failing_is_one_provider_error() -> None:
    primary = FailingProvider("primary down")
    backup = FailingProvider("backup down")
    backup.name = "backup"
    loop, journal = loop_for(primary, [backup])
    result = loop.run("hello")
    assert result.reason == "provider_error" and "backup down" in result.answer
    kinds = [record.kind for record in journal.read_all()]
    assert kinds.count("provider.fallback") == 1 and "provider.error" in kinds


# ---------------------------------------------------------------- anthropic


class _AnthropicStub(BaseHTTPRequestHandler):
    seen: list[dict[str, object]] = []
    mode = "stream"

    def log_message(self, *args):  # noqa: D401 - quiet test server
        return

    def do_POST(self):
        length = int(self.headers.get("Content-Length", "0"))
        body = json.loads(self.rfile.read(length))
        type(self).seen.append(
            {
                "path": self.path,
                "headers": {key.lower(): value for key, value in self.headers.items()},
                "body": body,
            }
        )
        if type(self).mode == "stream":
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.end_headers()
            events = [
                {"type": "message_start", "message": {"usage": {"input_tokens": 11, "output_tokens": 1}}},
                {"type": "content_block_start", "index": 0, "content_block": {"type": "text", "text": ""}},
                {"type": "content_block_delta", "index": 0, "delta": {"type": "text_delta", "text": "Hi "}},
                {"type": "content_block_delta", "index": 0, "delta": {"type": "text_delta", "text": "there"}},
                {"type": "content_block_stop", "index": 0},
                {"type": "content_block_start", "index": 1, "content_block": {"type": "tool_use", "id": "toolu_1", "name": "run"}},
                {"type": "content_block_delta", "index": 1, "delta": {"type": "input_json_delta", "partial_json": '{"cmd":'}},
                {"type": "content_block_delta", "index": 1, "delta": {"type": "input_json_delta", "partial_json": '"ls"}'}},
                {"type": "content_block_stop", "index": 1},
                {"type": "message_delta", "delta": {"stop_reason": "tool_use"}, "usage": {"output_tokens": 7}},
                {"type": "message_stop"},
            ]
            for event in events:
                self.wfile.write(f"event: {event['type']}\ndata: {json.dumps(event)}\n\n".encode())
            return

        payload = {
            "content": [
                {"type": "text", "text": "plain answer"},
                {"type": "tool_use", "id": "toolu_9", "name": "run", "input": {"cmd": "id"}},
            ],
            "stop_reason": "tool_use",
            "usage": {"input_tokens": 5, "output_tokens": 8},
        }
        raw = json.dumps(payload).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)


def _serve():
    _AnthropicStub.seen = []
    server = HTTPServer(("127.0.0.1", 0), _AnthropicStub)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server, f"http://127.0.0.1:{server.server_address[1]}"


def _anthropic_config(tmp_path: Path, base_url: str, mode: str):
    _AnthropicStub.mode = mode
    config = write(
        tmp_path,
        f'''
[providers.claude]
base_url = "{base_url}"
model = "claude-test"
api_key_env = "ANTHROPIC_KEY"
kind = "anthropic"
stream = {"true" if mode == "stream" else "false"}
''',
    )
    config.values["provider.name"] = "claude"
    return config


def test_anthropic_streams_text_and_tool_use_into_the_same_events(tmp_path: Path) -> None:
    from kraken.provider import collect

    server, base_url = _serve()
    try:
        config = _anthropic_config(tmp_path, base_url, "stream")
        provider = AnthropicProvider(resolve_specs(config)[0], "sk-ant-test")
        request = CompletionRequest(
            messages=[
                {"role": "system", "content": "be brief"},
                {"role": "user", "content": "hi"},
                {"role": "assistant", "content": "", "tool_calls": [
                    {"id": "call_1", "type": "function", "function": {"name": "run", "arguments": '{"cmd": "pwd"}'}}
                ]},
                {"role": "tool", "tool_call_id": "call_1", "content": "/workspace"},
            ],
            tools=[{"type": "function", "function": {"name": "run", "description": "run a command",
                                                     "parameters": {"type": "object", "properties": {"cmd": {"type": "string"}}}}}],
        )
        reply = collect(provider.stream(request))
    finally:
        server.shutdown()

    assert reply.text == "Hi there"
    assert [call.name for call in reply.tool_calls] == ["run"]
    assert reply.tool_calls[0].arguments == {"cmd": "ls"}
    assert reply.usage.prompt_tokens == 11 and reply.usage.completion_tokens == 7
    assert reply.stop_reason == "tool_calls"

    seen = _AnthropicStub.seen[-1]
    assert seen["path"] == "/messages"
    assert seen["headers"]["x-api-key"] == "sk-ant-test"
    assert seen["headers"]["anthropic-version"] == "2023-06-01"
    body = seen["body"]
    assert body["system"] == [
        {"type": "text", "text": "be brief", "cache_control": {"type": "ephemeral"}}
    ]
    assert body["tools"][-1]["cache_control"] == {"type": "ephemeral"}
    assert "cache_control" not in body["tools"][0] or body["tools"][0] is body["tools"][-1]
    assert body["tools"][0]["input_schema"]["properties"]["cmd"]["type"] == "string"
    # assistant tool_use + tool_result blocks belong to the same user turn
    roles = [message["role"] for message in body["messages"]]
    assert roles == ["user", "assistant", "user"]
    assert body["messages"][1]["content"][0]["type"] == "tool_use"
    assert body["messages"][2]["content"][0]["type"] == "tool_result"
    assert body["messages"][2]["content"][0]["tool_use_id"] == "call_1"


def test_anthropic_non_streaming_parses_content_blocks(tmp_path: Path) -> None:
    from kraken.provider import collect

    server, base_url = _serve()
    try:
        config = _anthropic_config(tmp_path, base_url, "plain")
        provider = AnthropicProvider(resolve_specs(config)[0], "sk-ant-test")
        reply = collect(provider.stream(CompletionRequest(messages=[{"role": "user", "content": "hi"}])))
    finally:
        server.shutdown()
    assert reply.text == "plain answer"
    assert [call.id for call in reply.tool_calls] == ["toolu_9"]
    assert reply.tool_calls[0].arguments == {"cmd": "id"}
    assert reply.usage.prompt_tokens == 5 and reply.usage.completion_tokens == 8


def test_anthropic_http_error_keeps_the_providers_words(tmp_path: Path) -> None:
    class _Err(BaseHTTPRequestHandler):
        def log_message(self, *args):
            return

        def do_POST(self):
            raw = b'{"type":"error","error":{"type":"overloaded_error","message":"Overloaded"}}'
            self.send_response(529)
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

    server = HTTPServer(("127.0.0.1", 0), _Err)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        config = _anthropic_config(tmp_path, f"http://127.0.0.1:{server.server_address[1]}", "plain")
        provider = AnthropicProvider(resolve_specs(config)[0], "sk-ant-test")
        import pytest

        with pytest.raises(ProviderError) as error:
            from kraken.provider import collect

            collect(provider.stream(CompletionRequest(messages=[{"role": "user", "content": "hi"}])))
    finally:
        server.shutdown()
    assert error.value.status == 529
    assert "overloaded_error" in str(error.value)


# ---------------------------------------------------------------- cli


def test_cli_providers_list_shows_role_and_key_presence(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    extra = '''
[providers.backup]
base_url = "https://api.backup.test/v1"
model = "backup-model"
api_key_env = "BACKUP_KEY"
'''
    home = tmp_path / "kh"
    home.mkdir()
    (home / "config.toml").write_text(
        BASE.replace("retries = 0", 'retries = 0\nname = "default"\nfallbacks = ["backup"]') + extra,
        encoding="utf-8",
    )
    monkeypatch.delenv("BACKUP_KEY", raising=False)
    monkeypatch.setenv("TEST_KEY", "sk-test")
    assert cli.main(["--home", str(home), "providers", "list", "--json"]) == 0
    rows = json.loads(capsys.readouterr().out)
    assert [row["name"] for row in rows] == ["default", "backup"]
    assert rows[0]["role"] == "active" and rows[0]["key_present"] is True
    assert rows[1]["role"] == "fallback" and rows[1]["key_present"] is False
    assert cli.main(["--home", str(home), "providers", "list"]) == 0
    text = capsys.readouterr().out
    assert "backup" in text and "key missing (BACKUP_KEY)" in text


# ---------------------------------------------------------------- presets


def test_a_preset_fills_base_url_key_and_kind_and_its_own_keys_win(tmp_path: Path) -> None:
    config = write(
        tmp_path,
        '''
[providers.router]
preset = "openrouter"
model = "deepseek/deepseek-chat"

[providers.local]
preset = "ollama"
model = "qwen2.5-coder:7b"
base_url = "http://127.0.0.1:11435/v1"
api_key_env = "MY_LOCAL_KEY"

[providers.claude]
preset = "minimax"
model = "MiniMax-M3"
''',
    )
    config.values["provider.fallbacks"] = ["router", "local", "claude"]
    specs = resolve_specs(config)
    assert [spec.name for spec in specs] == ["default", "router", "local", "claude"]
    router = specs[1]
    assert router.base_url == "https://openrouter.ai/api/v1"
    assert router.api_key_env == "OPENROUTER_API_KEY" and router.kind == "openai"
    local = specs[2]
    assert local.base_url == "http://127.0.0.1:11435/v1" and local.api_key_env == "MY_LOCAL_KEY"
    claude = specs[3]
    assert claude.kind == "anthropic" and claude.base_url == "https://api.minimax.io/anthropic"


def test_unknown_preset_and_preset_without_model_are_refused(tmp_path: Path) -> None:
    with pytest.raises(ConfigError) as error:
        write(
            tmp_path / "a",
            '\n[providers.x]\npreset = "nope"\nmodel = "m"\n',
        )
    assert "providers presets" in str(error.value)
    with pytest.raises(ConfigError) as error:
        write(tmp_path / "b", '\n[providers.y]\npreset = "openrouter"\n')
    assert "providers.y.model" in str(error.value)


def test_every_preset_is_wellformed() -> None:
    from kraken.provider_presets import PRESETS, UNSUPPORTED, preset_rows

    assert len(PRESETS) >= 40
    for name, entry in PRESETS.items():
        assert name.replace("-", "").replace("_", "").isalnum() and name == name.lower(), name
        assert entry["base_url"].startswith(("https://", "http://127.0.0.1:")), name
        assert entry["kind"] in ("openai", "anthropic", "responses"), name
        assert entry["api_key_env"].isupper() or "_" in entry["api_key_env"], name
        assert entry["api_key_env"] not in PRESETS or entry["api_key_env"] == name, name
    for name in UNSUPPORTED:
        assert name not in PRESETS
    rows = preset_rows()
    assert [row["name"] for row in rows] == sorted(PRESETS)


def test_cli_providers_presets_lists_supported_and_unsupported(
    capsys: pytest.CaptureFixture[str],
) -> None:
    assert cli.main(["providers", "presets"]) == 0
    text = capsys.readouterr().out
    assert "openrouter" in text and "OPENROUTER_API_KEY" in text
    assert "bedrock" in text and "not dialable" in text
    assert cli.main(["providers", "presets", "--json"]) == 0
    payload = json.loads(capsys.readouterr().out)
    names = [row["name"] for row in payload["supported"]]
    assert "anthropic" in names and "ollama" in names and "openrouter" in names
    assert any(row["name"] == "bedrock" for row in payload["unsupported"])
