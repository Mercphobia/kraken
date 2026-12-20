"""Config: `config.toml` under `KRAKEN_HOME` (default `~/.config/kraken`).

Parsed with `tomllib` from the standard library. Comments, multiline strings
and escapes come from the format instead of a parser maintained here; the six
lines of the old hand-written YAML reader were a bug surface with no upside.

Kraken never writes config, so a round-trip that drops comments is not a
problem: the operator edits the file.

Unknown keys are rejected by name. A typo (`approvall`) that silently falls back
to a default is a decision nobody made. Missing keys stop with the path that was
searched. The API key itself is never a config value, only the name of the
environment variable that holds it.
"""

from __future__ import annotations

import os
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

ConfigValue = str | int | bool | list[str]

# Sections and keys that must be present. A half-written config that starts
# anyway is how a wrong model name gets discovered three turns later.
REQUIRED: dict[str, tuple[str, ...]] = {
    "provider": ("base_url", "model", "api_key_env", "timeout_s", "stream"),
    "budget": (
        "max_tokens_per_turn",
        "max_tool_calls_per_turn",
        "max_wall_s_per_turn",
        "max_delegation_depth",
    ),
    "harness": ("approval", "approval_timeout_s", "taint", "sandbox", "journal_fsync"),
    "tui": ("theme",),
    "agent": ("identity_file", "authority", "style"),
}

# Keys with a default the plan states, so an old config does not have to carry
# every list. Empty is the only default used here: an allow-list nobody wrote
# has to be empty, not generous.
OPTIONAL: dict[str, dict[str, ConfigValue]] = {
    "harness": {"allow": [], "tool_env": [], "redact_env": []},
    "agent": {"on_blocked": "ask_user"},
    # why: zero retries is the default -- a retry is a decision the operator
    # makes in config, and each one is recorded as provider.retry (docs/05)
    "provider": {"retries": 0},
    # why: 128k tokens is the smallest window among the models this targets, so
    # compaction starts early enough for every config that names one of them
    "context": {"window_tokens": 128000},
}

KINDS: dict[str, str] = {
    "provider.base_url": "str",
    "provider.model": "str",
    "provider.api_key_env": "str",
    "provider.timeout_s": "posint",
    "provider.stream": "bool",
    "budget.max_tokens_per_turn": "posint",
    "budget.max_tool_calls_per_turn": "posint",
    "budget.max_wall_s_per_turn": "posint",
    "budget.max_delegation_depth": "posint",
    "harness.approval": "str",
    "harness.approval_timeout_s": "posint",
    "harness.taint": "str",
    "harness.sandbox": "bool",
    "harness.journal_fsync": "bool",
    "harness.allow": "strlist",
    "harness.tool_env": "strlist",
    "harness.redact_env": "strlist",
    "tui.theme": "str",
    "agent.identity_file": "str",
    "agent.authority": "str",
    "agent.style": "str",
    "agent.on_blocked": "str",
    "context.window_tokens": "posint",
    "provider.retries": "count",
}

# Only two modes: `never` behaved exactly like `auto` while recording a
# different story, and two names for one behaviour is a trap.
APPROVAL_MODES = ("ask", "auto")
TAINT_MODES = ("on", "off")
ON_BLOCKED = ("ask_user", "stop")


class ConfigError(RuntimeError):
    pass


@dataclass
class Config:
    values: dict[str, ConfigValue] = field(default_factory=dict)
    path: Path | None = None

    def get(self, dotted: str, default: ConfigValue | None = None) -> ConfigValue | None:
        return self.values.get(dotted, default)

    def require(self, dotted: str) -> ConfigValue:
        """For required keys, so `None` is never a branch a caller has to guess."""
        value = self.values.get(dotted)
        if value is None:
            raise ConfigError(f"config: {dotted} is required but absent")
        return value


def config_home() -> Path:
    override = os.environ.get("KRAKEN_HOME")
    if override:
        return Path(override).expanduser()
    return Path.home() / ".config" / "kraken"


def config_path() -> Path:
    return config_home() / "config.toml"


def load_config(path: Path | None = None) -> Config:
    target = Path(path) if path else config_path()
    if not target.exists():
        raise ConfigError(f"config: {target} not found (searched KRAKEN_HOME and ~/.config/kraken)")
    try:
        raw = tomllib.loads(target.read_text(encoding="utf-8"))
    except tomllib.TOMLDecodeError as error:
        raise ConfigError(f"config: {target} is not valid TOML: {error}") from error
    values = _flatten(raw, target)
    values = _with_defaults(values)
    _validate(values)
    return Config(values=values, path=target)


def _flatten(raw: dict[str, object], target: Path) -> dict[str, ConfigValue]:
    flat: dict[str, ConfigValue] = {}
    for section, entries in raw.items():
        if not isinstance(entries, dict):
            # A top-level scalar has no section to live in, and guessing a
            # section for it would hide the author's mistake.
            raise ConfigError(f"config: {section!r} must be a section ([{section}]), not a value")
        for key, value in entries.items():
            if isinstance(value, dict):
                raise ConfigError(f"config: {section}.{key} is nested deeper than two levels (nesting stops at two)")
            dotted = f"{section}.{key}"
            if not isinstance(value, (str, int, bool, list)):
                raise ConfigError(f"config: {dotted} has unsupported type {type(value).__name__}")
            if isinstance(value, list) and not all(isinstance(item, str) for item in value):
                raise ConfigError(f"config: {dotted} must be a list of strings")
            flat[dotted] = value
    return flat


def _with_defaults(values: dict[str, ConfigValue]) -> dict[str, ConfigValue]:
    merged = dict(values)
    for section, defaults in OPTIONAL.items():
        for key, value in defaults.items():
            merged.setdefault(f"{section}.{key}", list(value) if isinstance(value, list) else value)
    return merged


def _validate(values: dict[str, ConfigValue]) -> None:
    known: set[str] = set()
    for section, keys in REQUIRED.items():
        known.update(f"{section}.{key}" for key in keys)
        if not any(dotted.startswith(f"{section}.") for dotted in values):
            raise ConfigError(f"config: missing required section [{section}]")
        for key in keys:
            dotted = f"{section}.{key}"
            if dotted not in values:
                raise ConfigError(f"config: missing required key {dotted}")
    for section, defaults in OPTIONAL.items():
        known.update(f"{section}.{key}" for key in defaults)

    for dotted in values:
        if dotted not in known:
            raise ConfigError(f"config: unknown key {dotted}")

    # The secret is refused by name: a config copied between machines is exactly
    # where a value that should have stayed in the environment leaks.
    if "provider.api_key" in values:
        raise ConfigError("config: provider.api_key is not allowed; use provider.api_key_env")

    for dotted, kind in KINDS.items():
        if dotted in values:
            _check_kind(dotted, values[dotted], kind)

    mode = values.get("harness.approval")
    if mode not in APPROVAL_MODES:
        raise ConfigError(
            f"config: harness.approval must be one of {', '.join(APPROVAL_MODES)}, got {mode!r}"
        )

    taint = values.get("harness.taint")
    if taint not in TAINT_MODES:
        raise ConfigError(
            f"config: harness.taint must be one of {', '.join(TAINT_MODES)}, got {taint!r}"
        )

    blocked = values.get("agent.on_blocked")
    if blocked is not None and blocked not in ON_BLOCKED:
        raise ConfigError(
            f"config: agent.on_blocked must be one of {', '.join(ON_BLOCKED)}, got {blocked!r}"
        )


def _check_kind(dotted: str, value: ConfigValue, kind: str) -> None:
    if kind == "str":
        if not isinstance(value, str) or not value:
            raise ConfigError(f"config: {dotted} must be a non-empty string, got {value!r}")
        return
    if kind == "bool":
        if not isinstance(value, bool):
            raise ConfigError(f"config: {dotted} must be true or false, got {value!r}")
        return
    if kind == "posint":
        # bool is an int subclass, so `stream: true` on an int key has to be
        # refused before the numeric check or it passes as 1.
        if isinstance(value, bool) or not isinstance(value, int):
            raise ConfigError(f"config: {dotted} must be an integer, got {value!r}")
        if value <= 0:
            raise ConfigError(f"config: {dotted} must be positive, got {value}")
        return
    if kind == "count":
        # zero is a legal value here: "no retries" is the default and has to
        # be writable in the config like any other choice
        if isinstance(value, bool) or not isinstance(value, int):
            raise ConfigError(f"config: {dotted} must be an integer, got {value!r}")
        if value < 0:
            raise ConfigError(f"config: {dotted} must not be negative, got {value}")
        return
    if kind == "strlist":
        if not isinstance(value, list) or not all(isinstance(item, str) for item in value):
            raise ConfigError(f"config: {dotted} must be a list of strings, got {value!r}")
        return
    raise ConfigError(f"config: {dotted} declares unknown kind {kind!r}")
