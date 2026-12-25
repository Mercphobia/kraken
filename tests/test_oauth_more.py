"""Muse and Kiro device logins, and the Responses wire they speak."""

from __future__ import annotations

import json
import stat
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pytest

from kraken import oauth
from kraken.config import load_config
from kraken.provider import CompletionRequest, collect, resolve_specs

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


def _serve(handler) -> tuple[HTTPServer, threading.Thread]:
    server = HTTPServer(("127.0.0.1", 0), handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server, thread


def _json_reply(handler, status: int, payload: object) -> None:
    raw = json.dumps(payload).encode()
    handler.send_response(status)
    handler.send_header("Content-Type", "application/json")
    handler.send_header("Content-Length", str(len(raw)))
    handler.end_headers()
    handler.wfile.write(raw)


# ------------------------------------------------------------------ muse


class _MuseStub(BaseHTTPRequestHandler):
    calls: list[dict[str, object]] = []
    token_answers: list[tuple[int, dict[str, object]]] = []
    keys: list[str] = []

    def log_message(self, *args):
        return

    def do_POST(self):
        length = int(self.headers.get("Content-Length", "0"))
        raw = self.rfile.read(length).decode()
        type(self).calls.append(
            {
                "path": self.path,
                "body": raw,
                "authorization": self.headers.get("Authorization"),
                "api_version": self.headers.get("x-api-version"),
                "content_type": self.headers.get("Content-Type"),
            }
        )
        if self.path == "/oidc/device/authorization/":
            _json_reply(
                self,
                200,
                {
                    "device_code": "m-dev",
                    "user_code": "MUSE-CODE",
                    "verification_uri_complete": "https://auth.example/device?code=MUSE-CODE",
                    "expires_in": 30,
                    "interval": 1,
                },
            )
            return
        if self.path == "/oidc/device/token/":
            status, payload = type(self).token_answers.pop(0)
            _json_reply(self, status, payload)
            return
        if self.path == "/muse-code/key":
            assert "dca:" in str(self.headers.get("Authorization"))
            key = type(self).keys.pop(0)
            _json_reply(self, 200, {"api_key": key})
            return
        _json_reply(self, 404, {"error": "not found"})


@pytest.fixture
def muse_server(monkeypatch: pytest.MonkeyPatch):
    _MuseStub.calls = []
    _MuseStub.keys = []
    _MuseStub.token_answers = []
    server, _thread = _serve(_MuseStub)
    base = f"http://127.0.0.1:{server.server_address[1]}"
    entry = dict(oauth.OAUTH_PROVIDERS["muse"])
    entry.update(
        {
            "device_url": base + "/oidc/device/authorization/",
            "token_url": base + "/oidc/device/token/",
            "mint_url": base + "/muse-code/key",
        }
    )
    monkeypatch.setitem(oauth.OAUTH_PROVIDERS, "muse", entry)
    try:
        yield _MuseStub
    finally:
        server.shutdown()


def test_muse_login_mints_a_key_and_refresh_re_mints(tmp_path: Path, muse_server) -> None:
    muse_server.token_answers = [
        (400, {"error": "authorization_pending"}),
        (200, {"access_token": "dca:account-token", "token_type": "Bearer"}),
    ]
    muse_server.keys = ["LLM|first-key", "LLM|second-key"]
    lines: list[str] = []
    record = oauth.login(tmp_path / "kh", "muse", sleep=lambda _s: None, output=lines.append, now=1000.0)
    assert record["access_token"] == "LLM|first-key"
    assert record["refresh_token"] == "dca:account-token"
    assert record["expires_at"] == 1000.0 + 86400
    assert any("MUSE-CODE" in line for line in lines)
    assert stat.S_IMODE(oauth.token_file(tmp_path / "kh", "muse").stat().st_mode) == 0o600

    device_call = next(call for call in muse_server.calls if call["path"] == "/oidc/device/authorization/")
    assert "client_id=1031625952748946" in str(device_call["body"])
    mint_call = next(call for call in muse_server.calls if call["path"] == "/muse-code/key")
    assert mint_call["authorization"] == "Bearer dca:account-token"
    assert mint_call["api_version"] == "1.0.0"

    # Within the 24h lifetime the stored key is used as is; past it the account
    # token is spent again for a fresh key.
    assert oauth.access_token(tmp_path / "kh", "muse", now=1000.0 + 3600) == "LLM|first-key"
    assert oauth.access_token(tmp_path / "kh", "muse", now=1000.0 + 86400) == "LLM|second-key"
    assert oauth.read_tokens(tmp_path / "kh", "muse")["access_token"] == "LLM|second-key"


# ------------------------------------------------------------------ kiro


class _KiroStub(BaseHTTPRequestHandler):
    calls: list[dict[str, object]] = []
    poll_answers: list[dict[str, object]] = []
    refresh_answers: list[tuple[int, dict[str, object]]] = []

    def log_message(self, *args):
        return

    def do_POST(self):
        length = int(self.headers.get("Content-Length", "0"))
        raw = self.rfile.read(length).decode()
        try:
            payload = json.loads(raw)
        except json.JSONDecodeError:
            payload = {"raw": raw}
        type(self).calls.append(
            {"path": self.path, "payload": payload, "content_type": self.headers.get("Content-Type")}
        )
        if self.path == "/oauth/device/authorization":
            _json_reply(
                self,
                200,
                {
                    "deviceCode": "k-dev",
                    "userCode": "KIRO-CODE",
                    "verificationUri": "https://device.example/verify",
                    "verificationUriComplete": "https://device.example/verify?code=KIRO-CODE",
                    "expiresInMilliseconds": 300000,
                    "intervalInMilliseconds": 1000,
                },
            )
            return
        if self.path == "/oauth/device/poll":
            _json_reply(self, 200, type(self).poll_answers.pop(0))
            return
        if self.path == "/refreshToken":
            status, payload = type(self).refresh_answers.pop(0)
            _json_reply(self, status, payload)
            return
        _json_reply(self, 404, {"error": "not found"})


@pytest.fixture
def kiro_server(monkeypatch: pytest.MonkeyPatch):
    _KiroStub.calls = []
    _KiroStub.poll_answers = []
    _KiroStub.refresh_answers = []
    server, _thread = _serve(_KiroStub)
    base = f"http://127.0.0.1:{server.server_address[1]}"
    entry = dict(oauth.OAUTH_PROVIDERS["kiro"])
    entry.update(
        {
            "device_url": base + "/oauth/device/authorization",
            "poll_url": base + "/oauth/device/poll",
            "refresh_url": base + "/refreshToken",
        }
    )
    monkeypatch.setitem(oauth.OAUTH_PROVIDERS, "kiro", entry)
    try:
        yield _KiroStub
    finally:
        server.shutdown()


def test_kiro_login_speaks_json_and_keeps_the_profile(tmp_path: Path, kiro_server) -> None:
    pending = {"status": "authorization_pending", "accessToken": None}
    kiro_server.poll_answers = [
        pending,
        {
            "status": "authorized",
            "accessToken": "k-access",
            "refreshToken": "k-refresh",
            "expiresIn": 3600,
            "profileArn": "arn:aws:codewhisperer:us-east-1:1:profile/P1",
            "identityProvider": "Google",
        },
    ]
    lines: list[str] = []
    record = oauth.login(
        tmp_path / "kh",
        "kiro",
        sleep=lambda _s: None,
        output=lines.append,
        options={"login_provider": "Github"},
        now=1000.0,
    )
    assert record["access_token"] == "k-access"
    assert record["refresh_token"] == "k-refresh"
    assert record["profile_arn"] == "arn:aws:codewhisperer:us-east-1:1:profile/P1"
    assert record["expires_at"] == 4600.0
    assert any("KIRO-CODE" in line for line in lines)

    device_call = next(call for call in kiro_server.calls if call["path"] == "/oauth/device/authorization")
    assert device_call["payload"] == {"clientId": "Kiro-CLI", "loginProvider": "Github"}
    assert device_call["content_type"] == "application/json"
    poll_call = next(call for call in kiro_server.calls if call["path"] == "/oauth/device/poll")
    assert poll_call["payload"] == {"deviceCode": "k-dev", "clientId": "Kiro-CLI"}
    assert oauth.profile_arn(tmp_path / "kh", "kiro") == "arn:aws:codewhisperer:us-east-1:1:profile/P1"


def test_kiro_expired_token_refreshes_with_the_refresh_token(tmp_path: Path, kiro_server) -> None:
    oauth.write_tokens(
        tmp_path / "kh",
        "kiro",
        {
            "accessToken": "old",
            "refreshToken": "k-refresh",
            "expiresIn": 10,
            "profileArn": "arn:profile",
        },
        now=1000.0,
    )
    kiro_server.refresh_answers = [(200, {"accessToken": "k-new", "expiresIn": 3600})]
    assert oauth.access_token(tmp_path / "kh", "kiro", now=1500.0) == "k-new"
    stored = oauth.read_tokens(tmp_path / "kh", "kiro")
    assert stored is not None and stored["refresh_token"] == "k-refresh"
    assert stored["profile_arn"] == "arn:profile"
    refresh_call = next(call for call in kiro_server.calls if call["path"] == "/refreshToken")
    assert refresh_call["payload"] == {"refreshToken": "k-refresh"}


def test_kiro_poll_denial_is_terminal(tmp_path: Path, kiro_server) -> None:
    kiro_server.poll_answers = [{"status": "expired_token"}]
    with pytest.raises(oauth.OAuthError) as error:
        oauth.login(tmp_path / "kh", "kiro", sleep=lambda _s: None)
    assert "expired_token" in str(error.value) and "kraken auth login kiro" in str(error.value)


# ------------------------------------------------------------------ responses wire


class _ResponsesStub(BaseHTTPRequestHandler):
    calls: list[dict[str, object]] = []
    mode = "stream"

    def log_message(self, *args):
        return

    def do_POST(self):
        length = int(self.headers.get("Content-Length", "0"))
        body = json.loads(self.rfile.read(length))
        type(self).calls.append(
            {"path": self.path, "body": body, "authorization": self.headers.get("Authorization")}
        )
        if type(self).mode == "stream":
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.end_headers()
            events = [
                {"type": "response.created", "response": {"id": "resp_1", "status": "in_progress"}},
                {
                    "type": "response.output_item.added",
                    "output_index": 0,
                    "item": {"type": "message", "role": "assistant", "content": []},
                },
                {"type": "response.output_text.delta", "output_index": 0, "delta": "Hel"},
                {"type": "response.output_text.delta", "output_index": 0, "delta": "lo"},
                {
                    "type": "response.output_item.added",
                    "output_index": 1,
                    "item": {"type": "function_call", "call_id": "call_1", "name": "run", "arguments": ""},
                },
                {
                    "type": "response.function_call_arguments.delta",
                    "output_index": 1,
                    "delta": '{"cmd":',
                },
                {
                    "type": "response.function_call_arguments.delta",
                    "output_index": 1,
                    "delta": '"ls"}',
                },
                {
                    "type": "response.completed",
                    "response": {
                        "id": "resp_1",
                        "status": "completed",
                        "usage": {"input_tokens": 12, "output_tokens": 5},
                    },
                },
            ]
            for event in events:
                self.wfile.write(f"event: {event['type']}\ndata: {json.dumps(event)}\n\n".encode())
            return

        payload = {
            "id": "resp_1",
            "status": "completed",
            "output": [
                {
                    "type": "message",
                    "role": "assistant",
                    "content": [{"type": "output_text", "text": "plain answer"}],
                },
                {
                    "type": "function_call",
                    "call_id": "call_9",
                    "name": "run",
                    "arguments": '{"cmd": "id"}',
                },
            ],
            "usage": {"input_tokens": 20, "output_tokens": 8},
        }
        _json_reply(self, 200, payload)


@pytest.fixture
def responses_server():
    _ResponsesStub.calls = []
    _ResponsesStub.mode = "stream"
    server, _thread = _serve(_ResponsesStub)
    base = f"http://127.0.0.1:{server.server_address[1]}/v1"
    try:
        yield _ResponsesStub, base
    finally:
        server.shutdown()


def _write(tmp_path: Path, name: str, extra: str = "", base_url: str = "https://api.example.test/v1"):
    home = tmp_path / name
    home.mkdir(parents=True, exist_ok=True)
    (home / "config.toml").write_text(BASE.replace("https://api.example.test/v1", base_url) + extra, encoding="utf-8")
    return load_config(home / "config.toml")


def test_responses_provider_streams_text_and_tool_calls(tmp_path: Path, responses_server) -> None:
    stub, base = responses_server
    config = _write(tmp_path, "kh", base_url=base)
    provider = __import__("kraken.provider", fromlist=["ResponsesProvider"]).ResponsesProvider(
        resolve_specs(config)[0], "sk-test"
    )
    request = CompletionRequest(
        messages=[
            {"role": "system", "content": "be brief"},
            {"role": "user", "content": "hi"},
            {"role": "assistant", "content": "", "tool_calls": [{"id": "c0", "type": "function", "function": {"name": "run", "arguments": '{"cmd": "pwd"}'}}]},
            {"role": "tool", "tool_call_id": "c0", "content": "/workspace"},
        ],
        tools=[{"type": "function", "function": {"name": "run", "description": "run a command", "parameters": {"type": "object", "properties": {"cmd": {"type": "string"}}}}}],
    )
    reply = collect(provider.stream(request))
    assert reply.text == "Hello"
    assert reply.stop_reason == "tool_calls"
    assert reply.usage.prompt_tokens == 12 and reply.usage.completion_tokens == 5
    assert len(reply.tool_calls) == 1
    assert reply.tool_calls[0].id == "call_1" and reply.tool_calls[0].name == "run"
    assert reply.tool_calls[0].arguments == {"cmd": "ls"}

    call = stub.calls[-1]
    assert call["path"] == "/v1/responses"
    assert call["authorization"] == "Bearer sk-test"
    body = call["body"]
    assert body["model"] == "gpt-test" and body["stream"] is True
    assert body["input"][0] == {"role": "system", "content": "be brief"}
    assert body["input"][2] == {
        "type": "function_call",
        "call_id": "c0",
        "name": "run",
        "arguments": '{"cmd": "pwd"}',
    }
    assert body["input"][3] == {"type": "function_call_output", "call_id": "c0", "output": "/workspace"}
    assert body["tools"] == [
        {
            "type": "function",
            "name": "run",
            "description": "run a command",
            "parameters": {"type": "object", "properties": {"cmd": {"type": "string"}}},
        }
    ]


def test_responses_provider_non_streaming(tmp_path: Path, responses_server) -> None:
    stub, base = responses_server
    stub.mode = "json"
    home = tmp_path / "kh"
    home.mkdir(parents=True, exist_ok=True)
    (home / "config.toml").write_text(
        BASE.replace("https://api.example.test/v1", base).replace("stream = true", "stream = false"),
        encoding="utf-8",
    )
    config = load_config(home / "config.toml")
    provider = __import__("kraken.provider", fromlist=["ResponsesProvider"]).ResponsesProvider(
        resolve_specs(config)[0], "sk-test"
    )
    reply = collect(provider.stream(CompletionRequest(messages=[{"role": "user", "content": "hi"}])))
    assert reply.text == "plain answer"
    assert reply.tool_calls[0].arguments == {"cmd": "id"}
    assert reply.stop_reason == "tool_calls"
    assert reply.usage.prompt_tokens == 20


def test_kiro_preset_builds_a_responses_provider_with_origin_and_profile(tmp_path: Path) -> None:
    home = tmp_path / "kh"
    home.mkdir(parents=True, exist_ok=True)
    (home / "config.toml").write_text(
        BASE.replace("https://api.example.test/v1", "https://runtime.us-east-1.kiro.dev/v1")
        + '\n[providers.kiro]\npreset = "kiro"\nmodel = "claude-sonnet-4-5"\n',
        encoding="utf-8",
    )
    oauth.write_tokens(
        home,
        "kiro",
        {"accessToken": "k-access", "refreshToken": "k-ref", "expiresIn": 3600, "profileArn": "arn:profile"},
    )
    config = load_config(home / "config.toml")
    config.values["provider.name"] = "kiro"
    spec = resolve_specs(config)[0]
    assert spec.kind == "responses" and spec.auth == "oauth"
    provider = __import__("kraken.provider", fromlist=["build_chain"]).build_chain(config, {}, home=home)[0]
    assert provider.base_url == "https://runtime.us-east-1.kiro.dev/v1"
    assert provider.api_key == "k-access"
    assert provider.extra_body == {"origin": "KIRO_CLI", "profileArn": "arn:profile"}


def test_muse_preset_carries_the_api_version_header(tmp_path: Path) -> None:
    config = _write(tmp_path, "kh", '\n[providers.muse]\npreset = "muse"\nmodel = "muse-spark-1.2-contributor"\n')
    config.values["provider.name"] = "muse"
    spec = resolve_specs(config)[0]
    assert spec.kind == "responses" and spec.auth == "oauth"
    assert spec.base_url == "https://api.meta.ai/v1"
    assert spec.headers == ("x-api-version: 1.0.0",)


def test_kiro_builder_id_runs_the_aws_sso_oidc_device_flow(tmp_path: Path) -> None:
    calls: list[tuple[str, dict[str, object]]] = []

    def fake_post(url, data, headers=None, timeout=30.0, *, as_json=False):
        calls.append((url, dict(data)))
        if url.endswith("/client/register"):
            assert data["clientType"] == "public"
            assert "codewhisperer:conversations" in data["scopes"]
            return 200, {"clientId": "cid-1", "clientSecret": "csec-1"}
        if url.endswith("/device_authorization"):
            assert data["startUrl"] == "https://view.awsapps.com/start"
            assert data["clientId"] == "cid-1" and data["clientSecret"] == "csec-1"
            return 200, {
                "deviceCode": "dev-1",
                "userCode": "WXYZ-1234",
                "verificationUriComplete": "https://device.sso.us-east-1.amazonaws.com/",
                "expiresIn": 600,
                "interval": 1,
            }
        if url.endswith("/token"):
            if data.get("grantType") == "refresh_token":
                assert data["clientId"] == "cid-1" and data["clientSecret"] == "csec-1"
                assert data["refreshToken"] == "ref-1"
                return 200, {"accessToken": "new-access", "refreshToken": "ref-2", "expiresIn": 3600}
            assert data["grantType"] == "urn:ietf:params:oauth:grant-type:device_code"
            assert data["deviceCode"] == "dev-1"
            return 200, {"accessToken": "access-1", "refreshToken": "ref-1", "expiresIn": 3600}
        raise AssertionError(url)

    assert oauth.kiro_provider({"login_provider": "builder-id"}) == "BuilderId"
    record = oauth.login(
        tmp_path / "kh",
        "kiro",
        post=fake_post,
        sleep=lambda _s: None,
        options={"login_provider": "builder-id"},
    )
    assert record["flow"] == "builder"
    assert record["identity_provider"] == "BuilderId"
    assert record["profile_arn"] == "arn:aws:codewhisperer:us-east-1:638616132270:profile/AAAACCCCXXXX"
    assert record["client_secret"] == "csec-1" and record["region"] == "us-east-1"
    assert record["access_token"] == "access-1"
    assert all("oidc.us-east-1.amazonaws.com" in url for url, _payload in calls), calls

    calls.clear()
    refreshed = oauth.refresh(tmp_path / "kh", "kiro", post=fake_post, now=10_000.0)
    assert refreshed["access_token"] == "new-access"
    assert refreshed["profile_arn"] == record["profile_arn"]
    assert calls and calls[0][0].endswith("oidc.us-east-1.amazonaws.com/token")


def test_kiro_builder_id_poll_waits_through_pending(tmp_path: Path) -> None:
    polls = {"count": 0}

    def fake_post(url, data, headers=None, timeout=30.0, *, as_json=False):
        if url.endswith("/client/register"):
            return 200, {"clientId": "cid-1", "clientSecret": "csec-1"}
        if url.endswith("/device_authorization"):
            return 200, {
                "deviceCode": "dev-1",
                "userCode": "WXYZ-1234",
                "verificationUri": "https://device.sso.us-east-1.amazonaws.com/",
                "expiresIn": 600,
                "interval": 1,
            }
        polls["count"] += 1
        if polls["count"] == 1:
            return 400, {"error": "authorization_pending"}
        return 200, {"accessToken": "access-2", "refreshToken": "ref-3", "expiresIn": 3600}

    sleeps: list[float] = []
    record = oauth.login(
        tmp_path / "kh",
        "kiro",
        post=fake_post,
        sleep=sleeps.append,
        options={"login_provider": "BuilderId"},
    )
    assert record["access_token"] == "access-2"
    assert sleeps == [1]


def test_kiro_rejects_a_unknown_sign_in_provider() -> None:
    with pytest.raises(oauth.OAuthError) as error:
        oauth.kiro_provider({"login_provider": "yahoo"})
    assert "Google, Github or BuilderId" in str(error.value)
