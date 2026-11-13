"""Config: `config.yaml` under `KRAKEN_HOME` (default `~/.config/kraken`).

The parser is deliberately small: two-level mapping, string/int/bool, flat
lists. Anything else is rejected with the offending key or line number, never
guessed. A parser that silently ignores what it cannot read turns a typo into a
default, and a default is a decision nobody made.

Value kinds are declared per key and checked, not inferred. `timeout_s: 300s` is
a mistake, and the only useful moment to say so is while the author is still
looking at the file.

The API key itself is never a config value. Only the name of the environment
variable that holds it, so a config copied between machines carries no secret.
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from pathlib import Path

ConfigValue = str | int | bool | list[str]

# The required key set. Sections and every key in them must be present: a
# half-written config that starts anyway is how a wrong model name gets
# discovered three turns later.
SCHEMA: dict[str, tuple[str, ...]] = {
    "provider": ("base_url", "model", "api_key_env", "timeout_s", "stream"),
    "budget": ("max_tokens_per_turn", "max_tool_calls_per_turn", "max_wall_s_per_turn"),
    "harness": ("approval", "sandbox", "journal_fsync"),
    "tui": ("theme",),
}

# Declared kinds for every key the engine reads. A key absent here is not read
# by anything yet, so it is accepted as parsed; a key present here must match.
KINDS: dict[str, str] = {
    "provider.base_url": "str",
    "provider.model": "str",
    "provider.api_key_env": "str",
    "provider.timeout_s": "posint",
    "provider.stream": "bool",
    "budget.max_tokens_per_turn": "posint",
    "budget.max_tool_calls_per_turn": "posint",
    "budget.max_wall_s_per_turn": "posint",
    "agent.identity_file": "str",
    "agent.authority": "str",
    "agent.style": "str",
    "agent.max_steps": "posint",
    "agent.on_blocked": "str",
    "harness.approval": "str",
    "harness.sandbox": "bool",
    "harness.journal_fsync": "bool",
    "tui.theme": "str",
}

APPROVAL_MODES = ("ask", "auto", "never")
ON_BLOCKED = ("ask_user", "stop")

# Two spaces is the only indentation this format has. A third level at three or
# four spaces means the author expected more structure than exists.
SECTION_INDENT = "  "

# A comment glued to a value, or an unclosed quote, both mean the author
# expected a parser that handles them. Guessing would ship the comment as data.
TRAILING_COMMENT = re.compile(r"\s#")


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
    return config_home() / "config.yaml"


def load_config(path: Path | None = None) -> Config:
    target = Path(path) if path else config_path()
    if not target.exists():
        raise ConfigError(f"config: {target} not found (searched KRAKEN_HOME and ~/.config/kraken)")
    values = _parse(target.read_text(encoding="utf-8"))
    _validate(values)
    return Config(values=values, path=target)


def _parse(text: str) -> dict[str, ConfigValue]:
    values: dict[str, dict[str, ConfigValue]] = {}
    section: str | None = None
    list_key: str | None = None

    # Manual iteration rather than `for ... enumerate`, because a `|` block
    # consumes the lines after it and the loop has to be able to skip them.
    lines = text.splitlines()
    index = 0
    while index < len(lines):
        raw = lines[index]
        number = index + 1
        index += 1
        line = raw.rstrip()
        if not line.strip() or line.lstrip().startswith("#"):
            continue

        stripped = line.strip()

        if not line.startswith(" "):
            if not stripped.endswith(":"):
                raise ConfigError(f"config line {number}: expected 'section:' at top level")
            section = stripped[:-1]
            if section in values:
                raise ConfigError(f"config line {number}: duplicate section {section}")
            values[section] = {}
            list_key = None
            continue

        if section is None:
            raise ConfigError(f"config line {number}: indented key before any section")

        if stripped.startswith("- "):
            if list_key is None:
                raise ConfigError(f"config line {number}: list item without a list key")
            bucket = values[section][list_key]
            if not isinstance(bucket, list):
                raise ConfigError(f"config line {number}: {list_key} is not a list")
            item = _inline(stripped[2:].strip(), number)
            if not isinstance(item, str):
                raise ConfigError(f"config line {number}: list items must be strings")
            bucket.append(item)
            continue

        if not raw.startswith(SECTION_INDENT) or raw.startswith(SECTION_INDENT + " "):
            raise ConfigError(f"config line {number}: nesting deeper than two levels")

        if ":" not in stripped:
            raise ConfigError(f"config line {number}: expected 'key: value'")

        key, _, raw_value = stripped.partition(":")
        key = key.strip()
        raw_value = raw_value.strip()

        if not key or " " in key or "." in key:
            # A dot in a key would silently create a second namespace inside a
            # section, and the flattened form could not tell the two apart.
            raise ConfigError(f"config line {number}: invalid key {key!r}")

        if raw_value == "":
            # A bare key opens a flat list; the next indented '-' fills it. An
            # unfilled list is rejected by the kind check for declared keys.
            values[section][key] = []
            list_key = key
            continue

        if raw_value.startswith("|"):
            # A literal block: every following line indented deeper than the key
            # belongs to it. This is the only way to write a multi-line
            # authority or style without escaping.
            block: list[str] = []
            while index < len(lines):
                candidate = lines[index]
                if not candidate.strip():
                    # Blank lines inside a block are kept, but a blank line at
                    # the end of the file must not loop forever.
                    block.append("")
                    index += 1
                    continue
                if not candidate.startswith(SECTION_INDENT + " "):
                    break
                block.append(candidate)
                index += 1
            # Strip the common indentation the author used, not a fixed width,
            # so a block written with three spaces still comes out flush.
            widths = [len(item) - len(item.lstrip()) for item in block if item.strip()]
            cut = min(widths) if widths else 0
            body = [item[cut:] if item.strip() else "" for item in block]
            while body and not body[-1].strip():
                body.pop()
            values[section][key] = "\n".join(body)
            list_key = None
            continue

        values[section][key] = _inline(raw_value, number)
        list_key = None

    flat: dict[str, ConfigValue] = {}
    for name, entries in values.items():
        for key, value in entries.items():
            flat[f"{name}.{key}"] = value
    return flat


def _inline(raw: str, number: int) -> str | int | bool:
    """Parse one inline scalar. Strings come from quoted or plain text only."""
    quoted = raw.startswith('"') or raw.startswith("'")
    if quoted:
        if len(raw) < 2 or not raw.endswith(raw[0]):
            raise ConfigError(f"config line {number}: unclosed quote in value {raw!r}")
        return raw[1:-1]
    if TRAILING_COMMENT.search(raw):
        raise ConfigError(f"config line {number}: inline comment after a value is not supported")
    if raw.startswith("[") or raw.startswith("{"):
        raise ConfigError(f"config line {number}: inline collections are not supported")
    if raw in ("true", "false"):
        return raw == "true"
    if re.fullmatch(r"-?\d+", raw):
        return int(raw)
    # Values that look numeric but are not (`300s`, `1.5`) stay strings here and
    # are refused by the kind check, which can name both the key and the kind.
    return raw


def _validate(values: dict[str, ConfigValue]) -> None:
    for section, keys in SCHEMA.items():
        if not any(key.startswith(f"{section}.") for key in values):
            raise ConfigError(f"config: missing required section {section}")
        for key in keys:
            dotted = f"{section}.{key}"
            if dotted not in values:
                raise ConfigError(f"config: missing required key {dotted}")

    # Only the secret is refused by name: it is the one value whose presence in
    # a file that gets copied between machines is the hazard itself.
    if values.get("provider.api_key") is not None:
        raise ConfigError("config: provider.api_key is not allowed; use provider.api_key_env")

    for dotted, kind in KINDS.items():
        if dotted in values:
            _check_kind(dotted, values[dotted], kind)

    mode = values.get("harness.approval")
    if mode not in APPROVAL_MODES:
        raise ConfigError(
            f"config: harness.approval must be one of {', '.join(APPROVAL_MODES)}, got {mode!r}"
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
    raise ConfigError(f"config: {dotted} declares unknown kind {kind!r}")
