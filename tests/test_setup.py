"""`kraken setup`: config.toml and IDENTITY.md written, kept, or refused.

The first run used to mean copying a config out of the source tree by hand
(which a pip install does not have). Setup writes the file, loads it back
with the same loader every command uses, and never overwrites a file someone
tuned unless asked to.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from kraken import cli
from kraken.config import ConfigError, load_config
from kraken.setup import DEFAULTS, render_config, run_setup

REPO = Path(__file__).resolve().parent.parent


def test_a_fresh_home_gets_a_config_that_loads_and_an_identity(tmp_path: Path) -> None:
    home = tmp_path / "kh"
    report = run_setup(
        home,
        base_url="https://api.deepseek.com/v1",
        model="deepseek-chat",
        api_key_env="DEEPSEEK_API_KEY",
        approval="auto",
    )
    assert report["config"] == "written" and report["identity"] == "written"
    config = load_config(home / "config.toml")
    assert config.get("provider.base_url") == "https://api.deepseek.com/v1"
    assert config.get("provider.model") == "deepseek-chat"
    assert config.get("provider.api_key_env") == "DEEPSEEK_API_KEY"
    assert config.get("harness.approval") == "auto"
    assert config.get("provider.retries") == 0
    assert config.get("context.window_tokens") == 128000
    assert (home / "IDENTITY.md").read_text(encoding="utf-8").strip() != ""


def test_existing_files_are_kept_without_force(tmp_path: Path) -> None:
    home = tmp_path / "kh"
    home.mkdir()
    tuned = "[provider]\n# my own file\n"
    (home / "config.toml").write_text(tuned, encoding="utf-8")
    (home / "IDENTITY.md").write_text("my identity\n", encoding="utf-8")

    report = run_setup(home, model="other")
    assert report["config"] == "kept" and report["identity"] == "kept"
    assert (home / "config.toml").read_text(encoding="utf-8") == tuned
    assert (home / "IDENTITY.md").read_text(encoding="utf-8") == "my identity\n"


def test_force_overwrites_both_files(tmp_path: Path) -> None:
    home = tmp_path / "kh"
    home.mkdir()
    (home / "config.toml").write_text("junk", encoding="utf-8")
    (home / "IDENTITY.md").write_text("old identity", encoding="utf-8")

    report = run_setup(home, model="fresh-model", force=True)
    assert report["config"] == "written" and report["identity"] == "written"
    assert load_config(home / "config.toml").get("provider.model") == "fresh-model"
    assert "Identity" in (home / "IDENTITY.md").read_text(encoding="utf-8")


def test_no_identity_skips_the_file(tmp_path: Path) -> None:
    report = run_setup(tmp_path / "kh", identity=False)
    assert report["identity"] == "skipped"
    assert not (tmp_path / "kh" / "IDENTITY.md").exists()


def test_ask_is_called_with_each_default(tmp_path: Path) -> None:
    answers = {
        "provider base_url": "https://example.test/v1",
        "provider model": "picked-model",
        "name of the env var holding the API key": "PICKED_KEY",
        "approval mode (ask|auto)": "auto",
    }
    asked: list[tuple[str, str]] = []

    def ask(label: str, default: str) -> str:
        asked.append((label, default))
        return answers[label]

    report = run_setup(tmp_path / "kh", ask=ask)
    values = report["values"]
    assert values["base_url"] == "https://example.test/v1"
    assert values["model"] == "picked-model"
    assert values["api_key_env"] == "PICKED_KEY"
    assert values["approval"] == "auto"
    assert len(asked) == 4
    assert asked[0][1] == DEFAULTS["base_url"], "the default is offered with the question"


def test_empty_values_and_bad_approval_are_refused(tmp_path: Path) -> None:
    with pytest.raises(ValueError):
        run_setup(tmp_path / "kh", model="")
    with pytest.raises(ValueError):
        run_setup(tmp_path / "kh", approval="never")


def test_the_template_has_the_same_keys_as_the_example_config(tmp_path: Path) -> None:
    generated = tmp_path / "config.toml"
    generated.write_text(
        render_config("http://x/v1", "m", "K", "ask"), encoding="utf-8"
    )
    ours = set(load_config(generated).values)
    example = REPO / "config.example.toml"
    assert example.exists()
    theirs = set(load_config(example).values)
    assert ours == theirs, "run_setup and config.example.toml drifted apart"


def test_cli_setup_writes_and_reports_json(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    home = tmp_path / "kh"
    code = cli.main(
        [
            "--home",
            str(home),
            "setup",
            "--base-url",
            "http://127.0.0.1:9/v1",
            "--model",
            "cli-model",
            "--api-key-env",
            "CLI_KEY",
            "--approval",
            "auto",
            "--yes",
            "--json",
        ]
    )
    assert code == 0
    report = json.loads(capsys.readouterr().out)
    assert report["config"] == "written"
    assert load_config(home / "config.toml").get("provider.model") == "cli-model"


def test_cli_setup_prints_next_steps(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    code = cli.main(["--home", str(tmp_path / "kh"), "setup", "--yes"])
    assert code == 0
    out = capsys.readouterr().out
    assert "config:   written" in out
    assert "export OPENAI_API_KEY=..." in out
    assert "kraken doctor" in out


def test_cli_setup_rejects_a_bad_approval_mode(tmp_path: Path) -> None:
    with pytest.raises(SystemExit) as caught:
        cli.main(["--home", str(tmp_path / "kh"), "setup", "--approval", "never", "--yes"])
    assert caught.value.code == 2
