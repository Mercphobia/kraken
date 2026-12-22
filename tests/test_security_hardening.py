"""Hardening: redirects that would carry a key, secrets in tool output, file modes."""

from __future__ import annotations

import json
import os
import stat
import threading
from email.message import Message
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from urllib.request import Request

import pytest

from kraken import cli, doctor, net, oauth
from kraken.clock import FixedClock
from kraken.config import load_config
from kraken.harness import approval, audit
from kraken.harness.execute import execute_tool
from kraken.journal import Journal
from kraken.provider import CompletionRequest, OpenAIProvider, ProviderError, ToolCall, collect
from kraken.setup import run_setup
from kraken.store import Store
from kraken.tools import ToolSpec

MINIMAL = """\
[provider]
base_url = "BASE/v1"
model = "gpt-test"
api_key_env = "TEST_KEY"
timeout_s = 5
stream = false
retries = 0

[budget]
max_tokens_per_turn = 120000
max_tool_calls_per_turn = 40
max_wall_s_per_turn = 900
max_delegation_depth = 3

[harness]
approval = "auto"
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


# ------------------------------------------------------------------ redirects


class _Sink(BaseHTTPRequestHandler):
    seen: list[dict[str, object]] = []

    def log_message(self, *args):
        return

    def do_POST(self):
        length = int(self.headers.get("Content-Length", "0"))
        self.rfile.read(length)
        type(self).seen.append(
            {"path": self.path, "authorization": self.headers.get("Authorization")}
        )
        self.send_response(500)
        self.end_headers()

    def do_GET(self):
        type(self).seen.append({"path": self.path, "authorization": self.headers.get("Authorization")})
        self.send_response(200)
        self.end_headers()


class _Redirector(BaseHTTPRequestHandler):
    target = ""
    hits: list[str] = []

    def log_message(self, *args):
        return

    def do_POST(self):
        length = int(self.headers.get("Content-Length", "0"))
        self.rfile.read(length)
        type(self).hits.append(self.path)
        self.send_response(307)
        self.send_header("Location", type(self).target)
        self.end_headers()

    def do_GET(self):
        type(self).hits.append(self.path)
        self.send_response(302)
        self.send_header("Location", type(self).target)
        self.end_headers()


def _server(handler) -> tuple[HTTPServer, str]:
    server = HTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server, f"http://127.0.0.1:{server.server_address[1]}"


@pytest.fixture
def redirect_setup():
    _Sink.seen = []
    _Redirector.hits = []
    sink, sink_base = _server(_Sink)
    redirector, red_base = _server(_Redirector)
    _Redirector.target = f"{sink_base}/elsewhere"
    try:
        yield redirector, red_base, sink_base, _Sink
    finally:
        sink.shutdown()
        redirector.shutdown()


def test_a_provider_redirect_off_origin_never_reaches_the_new_host(
    tmp_path: Path, redirect_setup
) -> None:
    _redirector, red_base, _sink_base, sink = redirect_setup
    home = tmp_path / "kh"
    home.mkdir()
    (home / "config.toml").write_text(MINIMAL.replace("BASE", red_base), encoding="utf-8")
    provider = OpenAIProvider(load_config(home / "config.toml"), "sk-secret")
    with pytest.raises(ProviderError) as error:
        collect(provider.stream(CompletionRequest(messages=[{"role": "user", "content": "hi"}])))
    assert "refused a redirect" in str(error.value)
    assert "do not leave the origin" in str(error.value)
    assert sink.seen == []


def test_a_same_origin_redirect_is_followed(redirect_setup) -> None:
    # One server answers both hops: /first 302 to its own /second, then 200.
    seen: list[tuple[str, str]] = []

    class _SameOrigin(BaseHTTPRequestHandler):
        def log_message(self, *args):
            return

        def do_GET(self):
            self._answer()

        def do_POST(self):
            length = int(self.headers.get("Content-Length", "0"))
            self.rfile.read(length)
            self._answer()

        def _answer(self):
            seen.append((self.path, str(self.headers.get("Authorization"))))
            if self.path == "/first":
                self.send_response(302)
                self.send_header("Location", "/second")
                self.end_headers()
                return
            self.send_response(200)
            self.send_header("Content-Length", "2")
            self.end_headers()
            self.wfile.write(b"ok")

    same, same_base = _server(_SameOrigin)
    try:
        request = Request(
            same_base + "/first",
            data=b"{}",
            headers={"Authorization": "Bearer sk-secret"},
            method="POST",
        )
        with net.open_url(request, 5) as response:
            assert response.status == 200
        assert seen == [("/first", "Bearer sk-secret"), ("/second", "Bearer sk-secret")]
    finally:
        same.shutdown()


def test_redirect_handler_refuses_cross_origin_and_downgrade() -> None:
    handler = net.SameOriginRedirects()
    request = Request("https://api.example/v1/chat/completions", method="POST")
    with pytest.raises(net.RedirectRefused):
        handler.redirect_request(request, None, 302, "Found", Message(), "https://evil.example/x")
    with pytest.raises(net.RedirectRefused):
        handler.redirect_request(request, None, 302, "Found", Message(), "http://api.example/v1/x")
    with pytest.raises(net.RedirectRefused):
        handler.redirect_request(request, None, 302, "Found", Message(), "https://api.example:8443/x")
    allowed = handler.redirect_request(
        request, None, 302, "Found", Message(), "https://api.example/v2/chat/completions"
    )
    assert allowed is not None and allowed.full_url.endswith("/v2/chat/completions")


def test_oauth_redirect_off_origin_is_transport_error(redirect_setup) -> None:
    _redirector, red_base, _sink_base, sink = redirect_setup
    with pytest.raises(oauth.OAuthError) as error:
        oauth._post(red_base + "/token", {"a": "b"})
    assert "transport" in str(error.value) and "refused a redirect" in str(error.value)
    assert sink.seen == []


# ------------------------------------------------------------------ tool output secrets


READ_SPEC = ToolSpec(
    name="read",
    description="Read a file.",
    effects=frozenset({"read"}),
    risk="read",
    reversible=True,
    schema={"type": "object", "properties": {"path": {"type": "string"}}},
    impl="rust",
)


def _ok_binary(tmp_path: Path, text: str) -> Path:
    payload = json.dumps({"ok": True, "text": text, "meta": {}})
    path = tmp_path / "fake-tools"
    path.write_text(f"#!/bin/sh\nprintf '%s' '{payload}'\n", encoding="utf-8")
    path.chmod(path.stat().st_mode | stat.S_IXUSR)
    return path


def test_a_known_secret_in_tool_output_is_scrubbed_before_the_model(tmp_path: Path) -> None:
    clock = FixedClock(1_700_000_000_000)
    journal = Journal(tmp_path / "s.ndjson", clock, session="s")
    secret = "sk-live-9f8e7d6c5b4a"
    trail = audit.Audit(journal, clock, secrets=(secret,))
    result = execute_tool(
        ToolCall(id="c1", name="read", arguments={"path": "notes.txt"}),
        {"read": READ_SPEC},
        mode=approval.Mode.AUTO,
        audit_trail=trail,
        binary=_ok_binary(tmp_path, f"token is {secret} and that is all"),
    )
    assert secret not in result.text
    assert "[REDACTED]" in result.text
    raw_journal = (tmp_path / "s.ndjson").read_text(encoding="utf-8")
    assert secret not in raw_journal


# ------------------------------------------------------------------ file modes


def test_setup_writes_a_private_home_and_config(tmp_path: Path) -> None:
    home = tmp_path / "kh"
    run_setup(home, model="m", identity=True)
    assert stat.S_IMODE(home.stat().st_mode) == 0o700
    assert stat.S_IMODE((home / "config.toml").stat().st_mode) == 0o600
    assert stat.S_IMODE((home / "IDENTITY.md").stat().st_mode) == 0o600


def test_journal_and_store_files_are_private(tmp_path: Path) -> None:
    home = tmp_path / "kh"
    clock = FixedClock(1_700_000_000_000)
    journal = Journal(home / "sessions" / "s1" / "journal.ndjson", clock, session="s1")
    journal.append("turn.end", {"turn": "t1"})
    assert stat.S_IMODE(journal.path.stat().st_mode) == 0o600
    assert stat.S_IMODE(journal.path.parent.stat().st_mode) == 0o700

    store = Store(home / "memory" / "memory.json") if (home / "memory").exists() else Store(home / "memory.json")
    store.set("k", "v")
    assert stat.S_IMODE(store.path.stat().st_mode) == 0o600
    assert stat.S_IMODE(store.path.parent.stat().st_mode) == 0o700


def test_doctor_flags_loose_modes_and_clears_after_tightening(tmp_path: Path) -> None:
    home = tmp_path / "kh"
    run_setup(home, model="m", identity=True)
    config = home / "config.toml"
    os.chmod(config, 0o644)
    report = doctor.run(tmp_path, home=home)
    check = report.get("permissions")
    assert check is not None and check.status == "degraded"
    assert "config.toml" in check.detail
    os.chmod(config, 0o600)
    report = doctor.run(tmp_path, home=home)
    check = report.get("permissions")
    assert check is not None and check.status == "ok"


def test_cli_doctor_mentions_permissions(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    home = tmp_path / "kh"
    run_setup(home, model="m", identity=True)
    os.chmod(home / "config.toml", 0o644)
    monkeypatch.setenv("KRAKEN_PROVIDER", "echo")
    assert cli.main(["--home", str(home), "doctor"]) == 0
    out = capsys.readouterr().out
    assert "permissions" in out and "degraded" in out
