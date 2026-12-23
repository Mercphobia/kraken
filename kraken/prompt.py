"""Wiring config into the system prompt.

`context.build_system_prompt` is a pure function of its arguments;
this module is the one place that reads the config and the identity
file to produce them. Keeping the two apart is what makes the prompt
testable without a filesystem and the file handling testable without a
prompt.

Empty authority is refused rather than defaulted. A prompt with no
authority section leaves the model to infer its own limits, and an
inferring model picks the narrowest ones, which is the exact failure
this milestone exists to prevent.
"""

from __future__ import annotations

from pathlib import Path

from kraken.config import Config
from kraken.context import build_system_prompt
from kraken.identity import Identity, load_identity
from kraken.tools import wire_specs


def _required_text(config: Config, dotted: str) -> str:
    value = config.get(dotted)
    if not isinstance(value, str) or not value.strip():
        raise ValueError(
            f"config: {dotted} must be a non-empty string; "
            "an agent prompt without it leaves the model to infer its own limits"
        )
    return value


def identity_for(config: Config) -> Identity:
    """Resolve the identity path named in config, relative to the config's home.

    A relative path is resolved against the config file's directory so a whole
    Kraken home can be copied to another machine and still point at its own
    identity, not at whatever happens to sit in the current directory.
    """
    name = config.get("agent.identity_file")
    if not isinstance(name, str) or not name.strip():
        name = "IDENTITY.md"
    path = Path(name).expanduser()
    if not path.is_absolute():
        base = config.path.parent if config.path else Path.cwd()
        path = base / path
    return load_identity(path)


def build_from_config(
    config: Config,
    identity: str | None = None,
    environment: dict[str, str] | None = None,
    memory: list[str] | None = None,
    knowledge: list[tuple[str, str]] | None = None,
    skills: list[tuple[str, str]] | None = None,
    project_notes: str = "",
) -> str:
    """Assemble the eight-section prompt from config plus live facts.

    `identity` is passed in when the caller already loaded it (and therefore
    already knows the pin); otherwise the configured file is read here.
    """
    authority = _required_text(config, "agent.authority")
    style = _required_text(config, "agent.style")

    identity_text = identity if identity is not None else identity_for(config).text

    return build_system_prompt(
        identity=identity_text,
        environment=environment or {},
        authority=authority,
        style=style,
        memory=memory or [],
        knowledge=knowledge or [],
        tools=wire_specs(),
        skills=skills or [],
        project_notes=project_notes,
    )
