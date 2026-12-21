"""Header overrides per provider, `doctor --probe`, and `providers add`."""

from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pytest

from kraken import cli
from kraken.config import ConfigError, load_config
from kraken.doctor import run as doctor_run
from kraken.provider import (
    CompletionRequest,
    OpenAIProvider,
    collect,
    resolve_specs,
    resolve_specs as specs_of,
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


def write(home: Path, extra: str = "", base: str = BASE):
    home.mkdir(parents=True, exist_ok=True)
    (home / "config.toml").write_text(base + extra, encoding="utf-8")
    return load_config(home / "config.toml")


# ---------------------------------------------------------------- headers


def test_headers_are_validated_and_inherited(tmp_path: Path) -> None:
    config = write(
        tmp_path / "kh",
        '\n[providers.backup]\nbase_url = "https://api.backup.test/v1"\nmodel = "m"\n'
        'api_key_env = "BACKUP_KEY"\nheaders = ["X-Tenant: backup"]\n',
        BASE.replace(
            "retries = 0\n",
            'retries = 0\nheaders = ["HTTP-Referer: https://kraken.example", "X-Title: kraken"]\n',
            1,
        ),
    )
    assert config.get("provider.headers") == [
        "HTTP-Referer: https://kraken.example",
        "X-Title: kraken",
    ]
    config.values["provider.fallbacks"] = ["backup"]
    specs = resolve_specs(config)
    assert specs[0].headers == (
        "HTTP-Referer: https://kraken.example",
        "X-Title: kraken",
    )
    assert specs[1].headers == ("X-Tenant: backup",)


def test_bad_header_lines_are_refused(tmp_path: Path) -> None:
    for label, value in {
        "no_colon": '["not a header"]',
        "bad_name": '["X Tenant: spaced"]',
        "empty_value": '["X-Empty:"]',
        "newline": '["X-A: a\\nb"]',
    }.items():
        with pytest.raises(ConfigError):
            write(
                tmp_path / label,
                "",
                BASE.replace("retries = 0\n", f"retries = 0\nheaders = {value}\n", 1),
            )
    with pytest.raises(ConfigError):
        write(
            tmp_path / "table",
            '\n[providers.x]\nbase_url = "http://x"\nmodel = "m"\napi_key_env = "K"\n'
            'headers = ["bad"]\n',
        )


class _Capture(BaseHTTPRequestHandler):
    seen: list[dict[str, str]] = []

    def log_message(self, *args):
        return

    def do_POST(self):
        length = int(self.headers.get("Content-Length", "0"))
        self.rfile.read(length)
        type(self).seen.append({key.lower(): value for key, value in self.headers.items()})
        raw = json.dumps(
            {
                "choices": [{"message": {"role": "assistant", "content": "ok"}, "finish_reason": "stop"}],
                "usage": {"prompt_tokens": 1, "completion_tokens": 1},
            }
        ).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)


def test_custom_headers_reach_the_request(tmp_path: Path) -> None:
    _Capture.seen = []
    server = HTTPServer(("127.0.0.1", 0), _Capture)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        base = (
            BASE.replace(
                "https://api.example.test/v1", f"http://127.0.0.1:{server.server_address[1]}/v1"
            )
            .replace("stream = true", "stream = false")
            .replace(
                "retries = 0\n",
                'retries = 0\nheaders = ["HTTP-Referer: https://kraken.example", "X-Title: kraken"]\n',
                1,
            )
        )
        config = write(tmp_path / "kh", "", base)
        provider = OpenAIProvider(specs_of(config)[0], "sk-test")
        reply = collect(provider.stream(CompletionRequest(messages=[{"role": "user", "content": "hi"}])))
    finally:
        server.shutdown()
    assert reply.text == "ok"
    headers = _Capture.seen[-1]
    assert headers["http-referer"] == "https://kraken.example"
    assert headers["x-title"] == "kraken"
    assert headers["authorization"] == "Bearer sk-test"


# ---------------------------------------------------------------- doctor probe


def test_doctor_probe_classifies_the_reply(tmp_path: Path) -> None:
    home = tmp_path / "kh"
    write(home)
    report = doctor_run(tmp_path, home=home, env={"KRAKEN_PROVIDER": "echo"}, probe=True)
    check = report.get("probe")
    assert check is not None and check.status == "probe answered"
    assert "ping" in check.detail  # echo returns the prompt


def test_doctor_without_probe_stays_offline(tmp_path: Path) -> None:
    home = tmp_path / "kh"
    write(home)
    report = doctor_run(tmp_path, home=home, env={"TEST_KEY": "x", "KRAKEN_PROVIDER": "echo"})
    assert report.get("probe") is None


def test_a_failing_probe_is_a_missing_check_not_a_crash(tmp_path: Path) -> None:
    home = tmp_path / "kh"
    config_text = BASE.replace("https://api.example.test/v1", "http://127.0.0.1:9/v1").replace(
        "timeout_s = 60", "timeout_s = 5"
    )
    write(home, base=config_text)
    report = doctor_run(tmp_path, home=home, env={"TEST_KEY": "x"}, probe=True)
    check = report.get("probe")
    assert check is not None and check.status == "missing"
    assert "default" in check.detail and "transport" in check.detail


def test_cli_doctor_probe_flag(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    home = tmp_path / "kh"
    write(home)
    monkeypatch.setenv("KRAKEN_PROVIDER", "echo")
    assert cli.main(["--home", str(home), "doctor", "--probe", "--json"]) == 0
    payload = json.loads(capsys.readouterr().out)
    probe = next(check for check in payload["checks"] if check["name"] == "probe")
    assert probe["status"] == "probe answered"


# ---------------------------------------------------------------- providers add


def test_providers_add_appends_a_table_and_keeps_comments(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    home = tmp_path / "kh"
    write(home, "\n# my own note\n")
    assert cli.main(
        [
            "--home", str(home),
            "providers", "add", "openrouter",
            "--model", "deepseek/deepseek-chat",
            "--fallback",
            "--json",
        ]
    ) == 0
    report = json.loads(capsys.readouterr().out)
    assert report == {
        "added": "openrouter",
        "preset": "openrouter",
        "model": "deepseek/deepseek-chat",
        "fallback": True,
    }
    text = (home / "config.toml").read_text(encoding="utf-8")
    assert "# my own note" in text and "[providers.openrouter]" in text
    config = load_config(home / "config.toml")
    assert config.get("provider.fallbacks") == ["openrouter"]
    spec = resolve_specs(config)[1]
    assert spec.name == "openrouter" and spec.base_url == "https://openrouter.ai/api/v1"


def test_providers_add_requires_model_and_known_preset(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    home = tmp_path / "kh"
    write(home)
    assert cli.main(["--home", str(home), "providers", "add", "openrouter"]) == 2
    assert "--model is required" in capsys.readouterr().err
    assert cli.main(["--home", str(home), "providers", "add", "nope", "--model", "m"]) == 2
    assert "unknown preset" in capsys.readouterr().err


def test_providers_add_refuses_duplicates_and_force_replaces(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    home = tmp_path / "kh"
    write(home)
    assert cli.main(["--home", str(home), "providers", "add", "openrouter", "--model", "m1"]) == 0
    capsys.readouterr()
    assert cli.main(["--home", str(home), "providers", "add", "openrouter", "--model", "m2"]) == 2
    assert "already exists" in capsys.readouterr().err
    assert cli.main(
        ["--home", str(home), "providers", "add", "openrouter", "--model", "m2", "--force"]
    ) == 0
    text = (home / "config.toml").read_text(encoding="utf-8")
    assert text.count("[providers.openrouter]") == 1
    assert load_config(home / "config.toml").get("providers.openrouter.model") == "m2"


def test_providers_add_with_a_bad_override_leaves_the_file_untouched(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    home = tmp_path / "kh"
    write(home)
    before = (home / "config.toml").read_text(encoding="utf-8")
    assert cli.main(
        [
            "--home", str(home),
            "providers", "add", "openrouter",
            "--model", "m",
            "--kind", "gemini",
        ]
    ) == 2
    assert "kind" in capsys.readouterr().err
    assert (home / "config.toml").read_text(encoding="utf-8") == before
    assert not (home / "config.toml.tmp").exists()


def test_providers_add_custom_table_without_preset(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    home = tmp_path / "kh"
    write(home)
    assert cli.main(
        [
            "--home", str(home),
            "providers", "add",
            "--name", "local",
            "--model", "qwen2.5-coder:7b",
            "--base-url", "http://127.0.0.1:11434/v1",
            "--api-key-env", "OLLAMA_KEY",
        ]
    ) == 0
    config = load_config(home / "config.toml")
    assert config.get("providers.local.base_url") == "http://127.0.0.1:11434/v1"
    assert config.get("providers.local.model") == "qwen2.5-coder:7b"
