"""API key storage (secrets.env), oauth device login, setup integration.

The config still never holds a key. Setup may take it once and write it to
`<home>/secrets.env` (mode 0600); the engine reads that file when resolving a
provider key and lets the shell environment win. OAuth (device code, the flow
hermes uses for the Nous Portal) writes tokens to `<home>/auth/<name>.json`,
and `auth = "oauth"` providers take their key from there.
"""

from __future__ import annotations

import json
import stat
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pytest

from kraken import cli, oauth, secrets
from kraken.config import ConfigError, load_config
from kraken.provider import ProviderError, build_chain, resolve_specs
from kraken.setup import run_setup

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


def write(home: Path, extra: str = "", base: str = BASE):
    home.mkdir(parents=True, exist_ok=True)
    (home / "config.toml").write_text(base + extra, encoding="utf-8")
    return load_config(home / "config.toml")


# ---------------------------------------------------------------- secrets


def test_secrets_file_round_trip_and_mode(tmp_path: Path) -> None:
    home = tmp_path / "kh"
    path = secrets.save(home, "OPENROUTER_API_KEY", "sk-or-v1-abcdef123456")
    assert path == home / "secrets.env"
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert secrets.load(home) == {"OPENROUTER_API_KEY": "sk-or-v1-abcdef123456"}

    # replacing one key keeps the others and does not duplicate the line
    secrets.save(home, "OTHER_KEY", "v1")
    secrets.save(home, "OPENROUTER_API_KEY", "sk-or-v1-new")
    text = path.read_text(encoding="utf-8")
    assert text.count("OPENROUTER_API_KEY=") == 1
    assert secrets.load(home) == {"OPENROUTER_API_KEY": "sk-or-v1-new", "OTHER_KEY": "v1"}
    assert "sk-or-v1-new" not in secrets.mask("sk-or-v1-new")


def test_secrets_reject_a_bad_variable_name(tmp_path: Path) -> None:
    with pytest.raises(ValueError):
        secrets.save(tmp_path, "bad name", "x")
    with pytest.raises(ValueError):
        secrets.save(tmp_path, "9STARTS_WITH_DIGIT", "x")


def test_shell_environment_wins_over_the_stored_secret(tmp_path: Path) -> None:
    home = tmp_path / "kh"
    secrets.save(home, "OPENROUTER_API_KEY", "stored")
    merged = secrets.effective(home, {"OPENROUTER_API_KEY": "shell"})
    assert merged["OPENROUTER_API_KEY"] == "shell"


# ---------------------------------------------------------------- setup


def test_setup_api_key_flag_stores_the_secret_not_the_config(tmp_path: Path) -> None:
    home = tmp_path / "kh"
    report = run_setup(
        home,
        preset="openrouter",
        model="deepseek/deepseek-chat",
        api_key="sk-or-v1-abcdef123456",
    )
    assert report["api_key"]["status"] == "stored"
    assert report["api_key"]["env"] == "OPENROUTER_API_KEY"
    assert report["api_key"]["masked"] == "sk-...3456"
    assert "sk-or-v1-abcdef123456" not in (home / "config.toml").read_text(encoding="utf-8")
    assert secrets.load(home) == {"OPENROUTER_API_KEY": "sk-or-v1-abcdef123456"}

    config = load_config(home / "config.toml")
    provider = build_chain(config, {}, home=home)[0]
    assert provider.api_key == "sk-or-v1-abcdef123456"


def test_setup_interactive_asks_for_the_api_key(tmp_path: Path) -> None:
    answers = {
        "provider preset": "openrouter",
        "provider model": "m",
        "API key": "sk-or-v1-asked",
        "approval mode": "ask",
    }
    asked: list[str] = []

    def ask(label: str, default: str) -> str:
        asked.append(label)
        for key, value in answers.items():
            if key in label:
                return value
        return default

    report = run_setup(tmp_path / "kh", ask=ask)
    assert report["api_key"]["status"] == "stored"
    assert any("API key" in label for label in asked)
    assert secrets.load(tmp_path / "kh") == {"OPENROUTER_API_KEY": "sk-or-v1-asked"}


def test_setup_without_a_key_writes_no_secrets_file(tmp_path: Path) -> None:
    report = run_setup(tmp_path / "kh", preset="deepseek", model="deepseek-chat")
    assert report["api_key"]["status"] == "skipped"
    assert not (tmp_path / "kh" / "secrets.env").exists()


def test_setup_for_an_oauth_preset_points_at_auth_login(tmp_path: Path) -> None:
    home = tmp_path / "kh"
    report = run_setup(home, preset="nous", model="hermes-4-405b", api_key="ignored-key")
    assert report["api_key"]["status"] == "oauth"
    assert report["api_key"]["hint"] == "kraken auth login nous"
    assert not (home / "secrets.env").exists()
    config = load_config(home / "config.toml")
    with pytest.raises(ProviderError) as error:
        build_chain(config, {}, home=home)
    assert "kraken auth login nous" in str(error.value)


def test_providers_auth_table_key_is_validated(tmp_path: Path) -> None:
    with pytest.raises(ConfigError):
        write(
            tmp_path / "a",
            '\n[providers.x]\npreset = "openrouter"\nmodel = "m"\nauth = "magic"\n',
        )


# ---------------------------------------------------------------- oauth


class _OAuthStub(BaseHTTPRequestHandler):
    calls: list[dict[str, object]] = []
    token_responses: list[tuple[int, dict[str, object]]] = []

    def log_message(self, *args):
        return

    def do_POST(self):
        length = int(self.headers.get("Content-Length", "0"))
        form = self.rfile.read(length).decode()
        type(self).calls.append(
            {"path": self.path, "form": form, "refresh_header": self.headers.get("x-nous-refresh-token")}
        )
        if self.path == "/api/oauth/device/code":
            payload = {
                "device_code": "dev-123",
                "user_code": "ABCD-EFGH",
                "verification_uri": "https://portal.example/device",
                "verification_uri_complete": "https://portal.example/device?code=ABCD-EFGH",
                "expires_in": 30,
                "interval": 1,
            }
            raw = json.dumps(payload).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)
            return
        if self.path == "/api/oauth/token":
            status, payload = type(self).token_responses.pop(0)
            raw = json.dumps(payload).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)
            return
        self.send_response(404)
        self.end_headers()


@pytest.fixture
def oauth_server(monkeypatch: pytest.MonkeyPatch):
    _OAuthStub.calls = []
    server = HTTPServer(("127.0.0.1", 0), _OAuthStub)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    spec = dict(oauth.OAUTH_PROVIDERS["nous"])
    spec["portal"] = f"http://127.0.0.1:{server.server_address[1]}"
    monkeypatch.setitem(oauth.OAUTH_PROVIDERS, "nous", spec)
    try:
        yield _OAuthStub
    finally:
        server.shutdown()


def test_device_login_polls_until_approved_and_stores_tokens(tmp_path: Path, oauth_server) -> None:
    oauth_server.token_responses = [
        (400, {"error": "authorization_pending"}),
        (400, {"error": "slow_down"}),
        (200, {"access_token": "tok-1", "refresh_token": "ref-1", "token_type": "Bearer", "expires_in": 3600}),
    ]
    lines: list[str] = []
    payload = oauth.login(tmp_path / "kh", "nous", sleep=lambda _s: None, output=lines.append)
    assert payload["access_token"] == "tok-1"
    assert any("ABCD-EFGH" in line for line in lines)
    assert any("logged in" in line for line in lines)

    stored = oauth.read_tokens(tmp_path / "kh", "nous")
    assert stored is not None
    assert stored["access_token"] == "tok-1" and stored["refresh_token"] == "ref-1"
    assert stat.S_IMODE(oauth.token_file(tmp_path / "kh", "nous").stat().st_mode) == 0o600
    assert oauth.access_token(tmp_path / "kh", "nous") == "tok-1"

    device_call = next(call for call in oauth_server.calls if call["path"] == "/api/oauth/device/code")
    assert "client_id=hermes-cli" in str(device_call["form"])
    assert "scope=inference%3Ainvoke" in str(device_call["form"])


def test_login_reports_denied_and_timeout(tmp_path: Path, oauth_server) -> None:
    oauth_server.token_responses = [(400, {"error": "access_denied", "error_description": "user refused"})]
    with pytest.raises(oauth.OAuthError) as error:
        oauth.login(tmp_path / "kh", "nous", sleep=lambda _s: None)
    assert "access_denied" in str(error.value) and "user refused" in str(error.value)

    oauth_server.token_responses = [(400, {"error": "authorization_pending"})] * 5
    ticks = iter([0.0, 0.0, 100.0, 100.0])
    with pytest.raises(oauth.OAuthError) as error:
        oauth.login(
            tmp_path / "kh",
            "nous",
            sleep=lambda _s: None,
            monotonic=lambda: next(ticks),
        )
    assert "timed out" in str(error.value)


def test_expired_access_token_refreshes_and_keeps_the_refresh_token(
    tmp_path: Path, oauth_server
) -> None:
    oauth.write_tokens(
        tmp_path / "kh",
        "nous",
        {"access_token": "old", "refresh_token": "ref-1", "expires_in": 10},
        now=1000.0,
    )
    oauth_server.token_responses = [(200, {"access_token": "tok-2", "expires_in": 3600})]
    token = oauth.access_token(tmp_path / "kh", "nous", now=1500.0)
    assert token == "tok-2"
    stored = oauth.read_tokens(tmp_path / "kh", "nous")
    assert stored is not None and stored["refresh_token"] == "ref-1"
    refresh_call = next(call for call in oauth_server.calls if call["path"] == "/api/oauth/token")
    assert "grant_type=refresh_token" in str(refresh_call["form"])
    assert refresh_call["refresh_header"] == "ref-1"


def test_oauth_provider_uses_the_token_cache(tmp_path: Path, oauth_server) -> None:
    oauth.write_tokens(
        tmp_path / "kh",
        "nous",
        {"access_token": "tok-live", "refresh_token": "ref", "expires_in": 3600},
    )
    config = write(
        tmp_path / "kh",
        '\n[providers.nous]\npreset = "nous"\nmodel = "hermes-4-405b"\n',
    )
    config.values["provider.name"] = "nous"
    spec = resolve_specs(config)[0]
    assert spec.auth == "oauth"
    provider = build_chain(config, {}, home=tmp_path / "kh")[0]
    assert provider.api_key == "tok-live"
    assert provider.base_url == "https://inference-api.nousresearch.com/v1"


def test_cli_auth_status_and_logout(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], oauth_server
) -> None:
    home = tmp_path / "kh"
    assert cli.main(["--home", str(home), "auth", "status", "--json"]) == 0
    rows = json.loads(capsys.readouterr().out)
    assert [row["provider"] for row in rows] == ["kiro", "muse", "nous"]
    assert all(row["logged_in"] is False for row in rows)
    assert all(row["has_refresh"] is False for row in rows)
    assert cli.main(["--home", str(home), "auth", "status"]) == 0
    assert "not logged in" in capsys.readouterr().out

    oauth.write_tokens(home, "nous", {"access_token": "t", "refresh_token": "r", "expires_in": 3600})
    assert cli.main(["--home", str(home), "auth", "status"]) == 0
    assert "logged in" in capsys.readouterr().out
    assert cli.main(["--home", str(home), "auth", "logout", "nous"]) == 0
    assert "logged out" in capsys.readouterr().out
    assert oauth.read_tokens(home, "nous") is None


def test_cli_providers_list_reports_secrets_and_oauth(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    home = tmp_path / "kh"
    write(
        home,
        '\n[providers.openrouter]\npreset = "openrouter"\nmodel = "m1"\n\n'
        '[providers.nous]\npreset = "nous"\nmodel = "m2"\n',
    )
    text = (home / "config.toml").read_text(encoding="utf-8")
    (home / "config.toml").write_text(
        text.replace("retries = 0\n", 'retries = 0\nname = "default"\nfallbacks = ["openrouter", "nous"]\n', 1),
        encoding="utf-8",
    )
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    secrets.save(home, "OPENROUTER_API_KEY", "sk-or-v1-x")
    assert cli.main(["--home", str(home), "providers", "list", "--json"]) == 0
    rows = json.loads(capsys.readouterr().out)
    by_name = {row["name"]: row for row in rows}
    assert by_name["openrouter"]["credential"] == "secret stored"
    assert by_name["nous"]["auth"] == "oauth"
    assert "kraken auth login nous" in by_name["nous"]["credential"]
