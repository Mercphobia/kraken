"""Plugins: a directory of manifests that contribute observational hooks.

A plugin is a folder under ``<home>/plugins/<name>`` with ``plugin.json``:
``{"name": "...", "description": "...", "hooks": {"after_tool": "...",
"after_turn": "..."}}``. Hook values may be one command or a list. Hooks are
observational only -- they run after the journal records the event and cannot
veto anything -- so a plugin cannot become a content filter.
"""

from __future__ import annotations

import json
import re
import shutil
from dataclasses import dataclass, field
from pathlib import Path

from kraken.hooks import EVENTS as HOOK_EVENTS
from kraken.hooks import canonical as canonical_event

_NAME = re.compile(r"^[a-z0-9][a-z0-9-]*$")
EVENTS = ("after_tool", "after_turn", *HOOK_EVENTS)


class PluginError(RuntimeError):
    """A plugin manifest or install operation is invalid."""


@dataclass(frozen=True)
class Plugin:
    name: str
    description: str
    after_tool: tuple[str, ...] = ()
    after_turn: tuple[str, ...] = ()
    # Named lifecycle events from `hooks.EVENTS`; legacy fields above map into
    # PostToolUse / Stop so one manifest vocabulary and the old one agree.
    events: dict[str, tuple[str, ...]] = field(default_factory=dict)

    def hooks_for(self, event: str) -> tuple[str, ...]:
        if event == "after_tool":
            return self.after_tool
        if event == "after_turn":
            return self.after_turn
        named = canonical_event(event)
        commands = tuple(self.events.get(named, ()))
        if named == "PostToolUse":
            return (*self.after_tool, *commands)
        if named == "Stop":
            return (*self.after_turn, *commands)
        return commands


def _commands(value: object, name: str, event: str) -> tuple[str, ...]:
    if value is None:
        return ()
    if isinstance(value, str):
        return (value,) if value.strip() else ()
    if isinstance(value, list) and all(isinstance(item, str) for item in value):
        return tuple(item for item in value if item.strip())
    raise PluginError(f"plugin {name!r}: hooks.{event} must be a string or list of strings")


def read_manifest(directory: Path) -> Plugin:
    path = Path(directory) / "plugin.json"
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise PluginError(f"plugin: cannot read {path}: {error}") from error
    if not isinstance(raw, dict):
        raise PluginError(f"plugin: {path} must contain a JSON object")
    name = raw.get("name") or Path(directory).name
    if not isinstance(name, str) or not _NAME.match(name):
        raise PluginError(f"plugin: name {name!r} is not a slug")
    description = raw.get("description") or ""
    if not isinstance(description, str):
        raise PluginError(f"plugin {name!r}: description must be a string")
    hooks = raw.get("hooks") or {}
    if not isinstance(hooks, dict):
        raise PluginError(f"plugin {name!r}: hooks must be an object")
    extra: dict[str, tuple[str, ...]] = {}
    for key, value in hooks.items():
        if key in ("after_tool", "after_turn"):
            continue
        event = canonical_event(str(key))
        if event not in HOOK_EVENTS:
            raise PluginError(f"plugin {name!r}: unknown hook event {key!r}")
        extra[event] = _commands(value, name, str(key))
    return Plugin(
        name=name,
        description=description,
        after_tool=_commands(hooks.get("after_tool"), name, "after_tool"),
        after_turn=_commands(hooks.get("after_turn"), name, "after_turn"),
        events=extra,
    )


def load_plugins(home: Path) -> list[Plugin]:
    root = Path(home) / "plugins"
    if not root.is_dir():
        return []
    plugins: list[Plugin] = []
    for child in sorted(root.iterdir()):
        if not child.is_dir() or not (child / "plugin.json").is_file():
            continue
        try:
            plugins.append(read_manifest(child))
        except PluginError:
            # A broken manifest is skipped at runtime so one bad folder cannot
            # stop every hook; `kraken plugins list` still shows valid ones.
            continue
    return plugins


def hook_commands(home: Path, event: str) -> tuple[str, ...]:
    commands: list[str] = []
    for plugin in load_plugins(home):
        commands.extend(plugin.hooks_for(event))
    return tuple(commands)


def install_plugin(home: Path, source: Path, *, force: bool = False) -> Plugin:
    source_path = Path(source).expanduser().resolve()
    plugin = read_manifest(source_path)
    target = Path(home) / "plugins" / plugin.name
    if target.exists():
        if not force:
            raise PluginError(f"plugin: {plugin.name!r} already exists; pass --force")
        shutil.rmtree(target)
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copytree(source_path, target, symlinks=False)
    return plugin


def remove_plugin(home: Path, name: str) -> Plugin:
    if not _NAME.match(name):
        raise PluginError(f"plugin: name {name!r} is not a slug")
    target = Path(home) / "plugins" / name
    if not target.is_dir():
        raise PluginError(f"plugin: no plugin named {name!r}")
    plugin = read_manifest(target) if (target / "plugin.json").is_file() else Plugin(name, "")
    shutil.rmtree(target)
    return plugin
