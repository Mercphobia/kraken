"""Plugin manifests: load, install, remove, and contribute hook commands."""

from __future__ import annotations

import json
from pathlib import Path

from kraken import cli
from kraken.plugins import (
    PluginError,
    hook_commands,
    install_plugin,
    load_plugins,
    remove_plugin,
)


def _plugin(root: Path, name: str = "audit") -> Path:
    folder = root / name
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "plugin.json").write_text(
        json.dumps(
            {
                "name": name,
                "description": "audit hooks",
                "hooks": {"after_tool": "true", "after_turn": ["true", "echo done"]},
            }
        ),
        encoding="utf-8",
    )
    return folder


def test_install_list_and_remove_a_plugin(tmp_path: Path) -> None:
    home = tmp_path / "home"
    source = _plugin(tmp_path / "src")

    plugin = install_plugin(home, source)
    assert plugin.name == "audit"
    assert load_plugins(home)[0].description == "audit hooks"
    assert hook_commands(home, "after_tool") == ("true",)
    assert hook_commands(home, "after_turn") == ("true", "echo done")

    remove_plugin(home, "audit")
    assert load_plugins(home) == []


def test_install_refuses_duplicates_unless_forced(tmp_path: Path) -> None:
    home = tmp_path / "home"
    source = _plugin(tmp_path / "src")
    install_plugin(home, source)
    try:
        install_plugin(home, source)
    except PluginError as error:
        assert "already exists" in str(error)
    else:
        raise AssertionError("expected duplicate refusal")
    assert install_plugin(home, source, force=True).name == "audit"


def test_bad_manifests_are_skipped_at_runtime(tmp_path: Path) -> None:
    home = tmp_path / "home"
    broken = home / "plugins" / "broken"
    broken.mkdir(parents=True)
    (broken / "plugin.json").write_text("{not json", encoding="utf-8")
    assert load_plugins(home) == []


def test_cli_plugins_install_and_list(tmp_path: Path, capsys) -> None:
    home = tmp_path / "home"
    source = _plugin(tmp_path / "src")
    assert cli.main(["--home", str(home), "plugins", "install", str(source)]) == 0
    capsys.readouterr()
    assert cli.main(["--home", str(home), "plugins", "list", "--json"]) == 0
    rows = json.loads(capsys.readouterr().out)
    assert rows == [
        {
            "name": "audit",
            "description": "audit hooks",
            "after_tool": ["true"],
            "after_turn": ["true", "echo done"],
        }
    ]
