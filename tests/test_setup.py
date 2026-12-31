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
from kraken.config import load_config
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


def test_overwrite_config_replaces_only_the_config_and_keeps_a_backup(tmp_path: Path) -> None:
    home = tmp_path / "kh"
    home.mkdir()
    (home / "config.toml").write_text("# tuned\n", encoding="utf-8")
    (home / "IDENTITY.md").write_text("my identity\n", encoding="utf-8")

    report = run_setup(home, model="fresh-model", overwrite_config=True)

    assert report["config"] == "written" and report["identity"] == "kept"
    assert load_config(home / "config.toml").get("provider.model") == "fresh-model"
    backup = home / "config.toml.bak"
    assert backup.read_text(encoding="utf-8") == "# tuned\n"
    assert report["backup"] == str(backup)


def test_a_kept_config_makes_no_backup(tmp_path: Path) -> None:
    home = tmp_path / "kh"
    home.mkdir()
    (home / "config.toml").write_text("[provider]\n", encoding="utf-8")

    report = run_setup(home, model="other")

    assert report["config"] == "kept" and report["backup"] == ""
    assert not (home / "config.toml.bak").exists()


def test_force_backs_up_the_config_it_replaces(tmp_path: Path) -> None:
    home = tmp_path / "kh"
    home.mkdir()
    (home / "config.toml").write_text("# old\n", encoding="utf-8")

    report = run_setup(home, model="fresh", force=True)

    assert report["config"] == "written"
    assert (home / "config.toml.bak").read_text(encoding="utf-8") == "# old\n"
    assert report["backup"] == str(home / "config.toml.bak")


def test_no_identity_skips_the_file(tmp_path: Path) -> None:
    report = run_setup(tmp_path / "kh", identity=False)
    assert report["identity"] == "skipped"
    assert not (tmp_path / "kh" / "IDENTITY.md").exists()


def test_ask_is_called_with_each_default(tmp_path: Path) -> None:
    answers = {
        "provider preset": "",
        "provider base_url": "https://example.test/v1",
        "provider model": "picked-model",
        "name of the env var holding the API key": "PICKED_KEY",
        "approval mode (ask|auto|wild|plan)": "auto",
    }
    asked: list[tuple[str, str]] = []

    def ask(label: str, default: str) -> str:
        asked.append((label, default))
        for key, value in answers.items():
            if key in label:
                return value
        return default

    report = run_setup(tmp_path / "kh", ask=ask)
    values = report["values"]
    assert report["preset"] == ""
    assert values["base_url"] == "https://example.test/v1"
    assert values["model"] == "picked-model"
    assert values["api_key_env"] == "PICKED_KEY"
    assert values["approval"] == "auto"
    assert len(asked) == 6
    assert asked[1][1] == DEFAULTS["base_url"], "the default is offered with the question"
    assert any("API key" in label and default == "" for label, default in asked)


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


def test_setup_with_a_preset_fills_the_provider_fields(tmp_path: Path) -> None:
    from kraken.provider import resolve_specs

    home = tmp_path / "kh"
    report = run_setup(home, preset="openrouter", model="deepseek/deepseek-chat")
    assert report["preset"] == "openrouter"
    config = load_config(home / "config.toml")
    assert config.get("provider.name") == "openrouter"
    assert config.get("providers.openrouter.preset") == "openrouter"
    spec = resolve_specs(config)[0]
    assert spec.name == "openrouter"
    assert spec.base_url == "https://openrouter.ai/api/v1"
    assert spec.api_key_env == "OPENROUTER_API_KEY" and spec.kind == "openai"
    assert spec.model == "deepseek/deepseek-chat"


def test_an_anthropic_preset_sets_the_wire_kind(tmp_path: Path) -> None:
    from kraken.provider import resolve_specs

    home = tmp_path / "kh"
    report = run_setup(home, preset="anthropic", model="claude-sonnet-4-5")
    assert report["preset"] == "anthropic"
    spec = resolve_specs(load_config(home / "config.toml"))[0]
    assert spec.kind == "anthropic" and spec.base_url == "https://api.anthropic.com"
    assert spec.api_key_env == "ANTHROPIC_API_KEY"


def test_flags_override_the_preset_and_the_env_name(tmp_path: Path) -> None:
    home = tmp_path / "kh"
    report = run_setup(
        home,
        preset="ollama",
        model="qwen2.5-coder:7b",
        base_url="http://127.0.0.1:11435/v1",
        api_key_env="MY_LOCAL_KEY",
    )
    assert report["values"]["base_url"] == "http://127.0.0.1:11435/v1"
    assert report["values"]["api_key_env"] == "MY_LOCAL_KEY"
    assert "http://127.0.0.1:11435/v1" in (home / "config.toml").read_text(encoding="utf-8")


def test_a_preset_needs_a_model_and_must_exist(tmp_path: Path) -> None:
    with pytest.raises(ValueError) as error:
        run_setup(tmp_path / "a", preset="openrouter")
    assert "--model" in str(error.value)
    with pytest.raises(ValueError) as error:
        run_setup(tmp_path / "b", preset="not-a-preset", model="m")
    assert "providers presets" in str(error.value)


def test_the_ask_flow_takes_a_preset_number(tmp_path: Path) -> None:
    from kraken.provider import resolve_specs
    from kraken.provider_presets import preset_rows

    names = [row["name"] for row in preset_rows()]
    number = names.index("anthropic") + 1
    answers = {
        "preset": str(number),
        "model": "claude-sonnet-4-5",
        "approval": "auto",
    }
    asked: list[tuple[str, str]] = []

    def ask(label: str, default: str) -> str:
        asked.append((label, default))
        for key, value in answers.items():
            if key in label:
                return value
        return default

    report = run_setup(tmp_path / "kh", ask=ask)
    assert report["preset"] == "anthropic"
    # the model question is asked with an empty bracket for a preset
    model_labels = [default for label, default in asked if "model" in label]
    assert model_labels == [""]
    config = load_config(tmp_path / "kh" / "config.toml")
    spec = resolve_specs(config)[0]
    assert spec.kind == "anthropic" and spec.model == "claude-sonnet-4-5"


def test_cli_setup_preset_flag(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    home = tmp_path / "kh"
    code = cli.main(
        [
            "--home",
            str(home),
            "setup",
            "--preset",
            "deepseek",
            "--model",
            "deepseek-chat",
            "--yes",
            "--json",
        ]
    )
    assert code == 0
    report = json.loads(capsys.readouterr().out)
    assert report["preset"] == "deepseek"
    config = load_config(home / "config.toml")
    assert config.get("provider.name") == "deepseek"
    assert config.get("providers.deepseek.preset") == "deepseek"


def test_a_preset_with_a_default_model_needs_no_model_flag(tmp_path: Path) -> None:
    # kiro and muse ship their own default model, so `setup --preset kiro --yes`
    # writes a usable config without asking for one.
    home = tmp_path / "kh"
    report = run_setup(home, preset="kiro", identity=False, skills=False)
    assert report["preset"] == "kiro"
    config = load_config(home / "config.toml")
    assert config.get("providers.kiro.model") == "claude-sonnet-4.5"
    assert config.get("provider.model") == "claude-sonnet-4.5"

    home2 = tmp_path / "kh2"
    report2 = run_setup(home2, preset="muse", identity=False, skills=False)
    assert report2["preset"] == "muse"
    assert load_config(home2 / "config.toml").get("providers.muse.model") == "muse-spark-1.3"


def test_a_preset_without_a_default_model_still_requires_one(tmp_path: Path) -> None:
    home = tmp_path / "kh"
    with pytest.raises(ValueError) as error:
        run_setup(home, preset="openrouter", identity=False, skills=False)
    assert "--model is required with --preset openrouter" in str(error.value)
