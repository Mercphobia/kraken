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
import json
import re
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

from kraken.hooks import EVENTS as HOOK_EVENTS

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
    "harness": {
        "allow": [],
        "tool_env": [],
        "redact_env": [],
        # Identical (call, result) this many times in a row ends the turn as
        # loop_detected; 3 is what the loop did before it was configurable.
        "repeat_limit": 3,
        # Concurrent read-only tool calls in one assistant message; 4 keeps
        # independent reads fast without changing call order.
        "parallel_tools": 4,
        # Snapshot the bytes a write/edit is about to replace so /undo can put
        # them back; the checkpoint line lives beside the journal.
        "checkpoints": True,
        # Put only the tier-1 core on the wire and let the model find the
        # rest with tool_search; off keeps every declared tool on the wire.
        "tool_search": False,
    },
    "agent": {"on_blocked": "ask_user"},
    # Observational hooks: a command (event JSON on stdin) or an http(s)
    # endpoint, per lifecycle event. They cannot veto anything; empty is off.
    # `after_tool`/`after_turn` are the old names for PostToolUse/Stop.
    "hooks": {**{event: "" for event in HOOK_EVENTS}, "after_tool": "", "after_turn": ""},
    # why: zero retries is the default -- a retry is a decision the operator
    # makes in config, and each one is recorded as provider.retry (docs/05)
    "provider": {
        "retries": 0,
        # Which named [providers.<name>] table is active, and which to try in
        # order when it fails. "default" means "no named table": the inline
        # [provider] block is the whole provider.
        "name": "default",
        "fallbacks": [],
        "kind": "openai",
        # Extra request headers, "Name: value" each (OpenRouter's HTTP-Referer
        # and X-Title, a gateway's tenant header). Empty by default.
        "headers": [],
        # Anthropic prompt caching: cache_control breakpoints on the system
        # prompt and the tool table. Other wires cache on their own.
        "prompt_cache": True,
    },
    # why: 128k tokens is the smallest window among the models this targets, so
    # compaction starts early enough for every config that names one of them
    "context": {
        "window_tokens": 128000,
        # The workspace file whose text lands in the prompt as project notes
        # (AGENTS.md and friends); empty turns the section off.
        "agents_file": "AGENTS.md",
    },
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
    "harness.repeat_limit": "posint",
    "harness.parallel_tools": "count",
    "harness.checkpoints": "bool",
    "harness.tool_search": "bool",
    "tui.theme": "str",
    "agent.identity_file": "str",
    "agent.authority": "str",
    "agent.style": "str",
    "agent.on_blocked": "str",
    **{f"hooks.{event}": "text" for event in HOOK_EVENTS},
    "hooks.after_tool": "text",
    "hooks.after_turn": "text",
    "context.window_tokens": "posint",
    "context.agents_file": "str",
    "provider.retries": "count",
    "provider.name": "str",
    "provider.fallbacks": "strlist",
    "provider.kind": "str",
    "provider.headers": "strlist",
    "provider.prompt_cache": "bool",
}

# [providers.<name>] tables: the same provider vocabulary as [provider], one
# table per backend. Three levels is the deepest this config goes
# (providers.<name>.<key>); anything deeper is refused in _flatten.
PROVIDER_KINDS = ("openai", "anthropic", "responses")
PROVIDER_TABLE_KINDS: dict[str, str] = {
    "preset": "str",
    "auth": "str",
    "base_url": "str",
    "model": "str",
    "api_key_env": "str",
    "kind": "str",
    "timeout_s": "posint",
    "stream": "bool",
    "retries": "count",
    "headers": "strlist",
    "prompt_cache": "bool",
}
PROVIDER_TABLE_REQUIRED = ("base_url", "model", "api_key_env")
MCP_TABLE_KINDS: dict[str, str] = {"command": "str", "env": "strlist", "url": "str"}
PROVIDER_NAME = re.compile(r"^[a-z0-9][a-z0-9_-]{0,31}$")
AUTH_MODES = ("api_key", "oauth")
HEADER_LINE = re.compile(r"^[A-Za-z0-9-]+:\s*\S.*$")

# Only two modes: `never` behaved exactly like `auto` while recording a
# different story, and two names for one behaviour is a trap.
APPROVAL_MODES = ("ask", "auto", "wild", "plan")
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


def _put(flat: dict[str, ConfigValue], dotted: str, value: object) -> None:
    if not isinstance(value, (str, int, bool, list)):
        raise ConfigError(f"config: {dotted} has unsupported type {type(value).__name__}")
    if isinstance(value, list) and not all(isinstance(item, str) for item in value):
        raise ConfigError(f"config: {dotted} must be a list of strings")
    flat[dotted] = value


def _flatten(raw: dict[str, object], target: Path) -> dict[str, ConfigValue]:
    flat: dict[str, ConfigValue] = {}
    for section, entries in raw.items():
        if not isinstance(entries, dict):
            # A top-level scalar has no section to live in, and guessing a
            # section for it would hide the author's mistake.
            raise ConfigError(f"config: {section!r} must be a section ([{section}]), not a value")
        if section == "providers":
            # Named provider tables: [providers.<name>] with the same scalar
            # keys as [provider]. This is the one place three levels are legal.
            for name, table in entries.items():
                if not isinstance(table, dict):
                    raise ConfigError(
                        f"config: providers.{name} must be a table ([providers.{name}]), not a value"
                    )
                for key, value in table.items():
                    if isinstance(value, dict):
                        raise ConfigError(
                            f"config: providers.{name}.{key} is nested deeper than "
                            "providers.<name>.<key>"
                        )
                    _put(flat, f"providers.{name}.{key}", value)
            continue
        if section == "mcp":
            # Named MCP server tables: [mcp.<name>] with command and env.
            for name, table in entries.items():
                if not isinstance(table, dict):
                    raise ConfigError(
                        f"config: mcp.{name} must be a table ([mcp.{name}]), not a value"
                    )
                for key, value in table.items():
                    if isinstance(value, dict):
                        raise ConfigError(
                            f"config: mcp.{name}.{key} is nested deeper than mcp.<name>.<key>"
                        )
                    _put(flat, f"mcp.{name}.{key}", value)
            continue
        for key, value in entries.items():
            if isinstance(value, dict):
                raise ConfigError(f"config: {section}.{key} is nested deeper than two levels (nesting stops at two)")
            _put(flat, f"{section}.{key}", value)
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

    provider_tables = _validate_providers(values)
    _validate_mcp(values)

    for dotted in values:
        if dotted.startswith("providers."):
            continue  # checked in _validate_providers, key by key
        if dotted.startswith("mcp."):
            continue  # checked in _validate_mcp, key by key
        if dotted not in known:
            raise ConfigError(f"config: unknown key {dotted}")

    # The secret is refused by name: a config copied between machines is exactly
    # where a value that should have stayed in the environment leaks.
    if "provider.api_key" in values:
        raise ConfigError("config: provider.api_key is not allowed; use provider.api_key_env")

    for dotted, kind in KINDS.items():
        if dotted in values:
            _check_kind(dotted, values[dotted], kind)

    if "provider.headers" in values:
        _check_headers("provider.headers", values["provider.headers"])

    mode = values.get("harness.approval")
    if mode not in APPROVAL_MODES:
        raise ConfigError(
            f"config: harness.approval must be one of {', '.join(APPROVAL_MODES)}, got {mode!r}"
        )

    parallel = values.get("harness.parallel_tools")
    if isinstance(parallel, int) and parallel > 16:
        raise ConfigError(
            f"config: harness.parallel_tools is {parallel}; the cap is 16 concurrent reads"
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

    active = values.get("provider.name", "default")
    if active != "default" and active not in provider_tables:
        raise ConfigError(
            f"config: provider.name names {active!r}, which has no [providers.{active}] table"
        )
    provider_kind = values.get("provider.kind")
    if provider_kind is not None and provider_kind not in PROVIDER_KINDS:
        raise ConfigError(
            f"config: provider.kind must be one of {', '.join(PROVIDER_KINDS)}, got {provider_kind!r}"
        )
    fallbacks_raw = values.get("provider.fallbacks")
    fallbacks = [str(item) for item in fallbacks_raw] if isinstance(fallbacks_raw, list) else []
    seen: set[str] = set()
    for name in fallbacks:
        if name in seen:
            raise ConfigError(f"config: provider.fallbacks lists {name!r} twice")
        seen.add(name)
        if name == active:
            raise ConfigError(
                f"config: provider.fallbacks includes {name!r}, which is already the active provider"
            )
        if name not in provider_tables:
            raise ConfigError(
                f"config: provider.fallbacks names {name!r}, which has no [providers.{name}] table"
            )


def _check_headers(dotted: str, value: ConfigValue) -> None:
    """Each header is one "Name: value" line: no newlines, a token name."""
    if not isinstance(value, list):
        raise ConfigError(f"config: {dotted} must be a list of strings")
    for item in value:
        if not isinstance(item, str) or "\n" in item or "\r" in item or not HEADER_LINE.match(item):
            raise ConfigError(
                f"config: {dotted} entry {item!r} is not 'Name: value' (header names are "
                "letters, digits and '-')"
            )


def _validate_mcp(values: dict[str, ConfigValue]) -> set[str]:
    """[mcp.<name>] tables: a slug name, a non-empty command, optional env."""
    tables: dict[str, set[str]] = {}
    for dotted, value in values.items():
        if not dotted.startswith("mcp."):
            continue
        parts = dotted.split(".")
        if len(parts) != 3:
            raise ConfigError(f"config: {dotted} is not mcp.<name>.<key>")
        _, name, key = parts
        if not PROVIDER_NAME.match(name):
            raise ConfigError(
                f"config: mcp server name {name!r} must be a lowercase slug "
                "(letters, digits, - and _)"
            )
        if key not in MCP_TABLE_KINDS:
            raise ConfigError(
                f"config: unknown key {dotted} (an mcp table takes command and env)"
            )
        _check_kind(dotted, value, MCP_TABLE_KINDS[key])
        tables.setdefault(name, set()).add(key)
    for name, keys in tables.items():
        has_command = "command" in keys
        has_url = "url" in keys
        if has_command and has_url:
            raise ConfigError(
                f"config: mcp.{name} has both command and url; pick one transport"
            )
        if not has_command and not has_url:
            raise ConfigError(f"config: mcp.{name} needs a command (stdio) or a url (http)")
        if has_command and not str(values[f"mcp.{name}.command"]).strip():
            raise ConfigError(f"config: mcp.{name}.command must not be empty")
        if has_url and not str(values[f"mcp.{name}.url"]).strip().startswith(("http://", "https://")):
            raise ConfigError(f"config: mcp.{name}.url must be an http:// or https:// URL")
    return set(tables)


def _validate_providers(values: dict[str, ConfigValue]) -> dict[str, set[str]]:
    """Check every [providers.<name>] table; return name -> keys seen.

    A table that is the active provider may lean on [provider] for the three
    required fields (the merge happens in resolve_specs); every other table
    has to be complete on its own, because a fallback is exactly the thing
    that must work when the primary's values are in doubt.
    """
    tables: dict[str, set[str]] = {}
    active = values.get("provider.name", "default")
    for dotted in values:
        if not dotted.startswith("providers."):
            continue
        rest = dotted[len("providers."):]
        name, _, key = rest.partition(".")
        if not PROVIDER_NAME.match(name) or not key:
            raise ConfigError(
                f"config: {dotted} is not a valid provider key (names are "
                "lowercase letters, digits, - and _; shape is providers.<name>.<key>)"
            )
        if key == "api_key":
            raise ConfigError(
                f"config: {dotted} is not allowed; use providers.{name}.api_key_env"
            )
        if key not in PROVIDER_TABLE_KINDS:
            raise ConfigError(f"config: unknown key {dotted}")
        _check_kind(dotted, values[dotted], PROVIDER_TABLE_KINDS[key])
        if key == "headers":
            _check_headers(dotted, values[dotted])
        tables.setdefault(name, set()).add(key)
    from kraken.provider_presets import PRESETS

    for name, keys in tables.items():
        preset_used = "preset" in keys
        if preset_used:
            preset = values[f"providers.{name}.preset"]
            if preset not in PRESETS:
                raise ConfigError(
                    f"config: providers.{name}.preset {preset!r} is unknown; "
                    "run `kraken providers presets` for the list"
                )
        if name == active:
            needed: tuple[str, ...] = ("model",) if preset_used else ()
        else:
            needed = ("model",) if preset_used else PROVIDER_TABLE_REQUIRED
        for key in needed:
            if key not in keys:
                raise ConfigError(
                    f"config: providers.{name} is missing required key providers.{name}.{key}"
                )
        if "auth" in keys and values[f"providers.{name}.auth"] not in AUTH_MODES:
            raise ConfigError(
                f"config: providers.{name}.auth must be one of {', '.join(AUTH_MODES)}, "
                f"got {values[f'providers.{name}.auth']!r}"
            )
        if "kind" in keys and values[f"providers.{name}.kind"] not in PROVIDER_KINDS:
            raise ConfigError(
                f"config: providers.{name}.kind must be one of {', '.join(PROVIDER_KINDS)}, "
                f"got {values[f'providers.{name}.kind']!r}"
            )
    if active in tables and "auth" in tables[active] and values[f"providers.{active}.auth"] not in AUTH_MODES:
        raise ConfigError(
            f"config: providers.{active}.auth must be one of {', '.join(AUTH_MODES)}, "
            f"got {values[f'providers.{active}.auth']!r}"
        )
    if active in tables and "kind" in tables[active] and values[f"providers.{active}.kind"] not in PROVIDER_KINDS:
        raise ConfigError(
            f"config: providers.{active}.kind must be one of {', '.join(PROVIDER_KINDS)}, "
            f"got {values[f'providers.{active}.kind']!r}"
        )
    return tables


def _check_kind(dotted: str, value: ConfigValue, kind: str) -> None:
    if kind == "str":
        if not isinstance(value, str) or not value:
            raise ConfigError(f"config: {dotted} must be a non-empty string, got {value!r}")
        return
    if kind == "text":
        # A string that may be empty: an unset hook, an empty file name that
        # turns a section off. Unlike "str" there is no non-empty rule.
        if not isinstance(value, str):
            raise ConfigError(f"config: {dotted} must be a string, got {value!r}")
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


def set_allow(path: Path, commands: list[str]) -> None:
    """Rewrite `harness.allow` in config.toml as text, keeping comments.

    The file is edited line by line and validated with the normal loader on a
    temp file before it replaces the original: a rewrite that does not parse
    never lands. Used by `/allow <exact command>` so an operator can stop being
    asked for one exact command without leaving the session.
    """
    text = Path(path).read_text(encoding="utf-8")
    rendered = "allow = [" + ", ".join(json.dumps(command) for command in commands) + "]"
    lines = text.splitlines()
    start = next((i for i, line in enumerate(lines) if line.strip() == "[harness]"), None)
    if start is None:
        raise ConfigError(f"config: {path} has no [harness] section")
    end = len(lines)
    for index in range(start + 1, len(lines)):
        if lines[index].lstrip().startswith("["):
            end = index
            break
    replaced = False
    for index in range(start + 1, end):
        if re.match(r"^\s*allow\s*=", lines[index]):
            lines[index] = rendered
            replaced = True
            break
    if not replaced:
        lines.insert(start + 1, rendered)
    updated = "\n".join(lines) + "\n"
    tmp = Path(path).with_name(Path(path).name + ".tmp")
    tmp.write_text(updated, encoding="utf-8")
    try:
        load_config(tmp)
    except ConfigError:
        tmp.unlink(missing_ok=True)
        raise
    tmp.replace(path)
