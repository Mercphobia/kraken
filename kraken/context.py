"""Context assembly and the seven-part system prompt.

The prompt is built, not hardcoded, and the order is the contract from
docs/09-abliterated.md: identity, environment, authority, how to work, memory,
knowledge, tools.

Two rules here are tests elsewhere because they are the ones that go wrong
quietly: the prompt is built once per turn (a prompt that shifts mid-turn
leaves the model without a frame), and archived knowledge never enters it (a
retracted claim that still reaches the model makes retraction meaningless).
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field

Message = dict[str, object]
ToolSpec = dict[str, object]
Knowledge = tuple[str, str]


@dataclass
class Context:
    messages: list[Message]
    tools: list[ToolSpec] = field(default_factory=list)
    system: str = ""

    def as_messages(self) -> list[Message]:
        """The wire form: the system prompt, if any, is the first message."""
        if not self.system:
            return [dict(message) for message in self.messages]
        return [{"role": "system", "content": self.system}, *self.messages]


def build(messages: list[Message], tools: list[ToolSpec] | None = None, system: str = "") -> Context:
    """Assemble one turn's context from history plus the tool surface.

    The history is copied rather than referenced: a provider that mutates the
    list it was handed would otherwise rewrite the session's own history.
    """
    return Context(
        messages=[dict(message) for message in messages],
        tools=[dict(tool) for tool in (tools or [])],
        system=system,
    )


def build_system_prompt(
    identity: str,
    environment: dict[str, str],
    authority: str,
    style: str,
    memory: list[str],
    knowledge: list[Knowledge],
    tools: list[ToolSpec],
) -> str:
    """Seven sections, in this order, nothing else.

    `authority` and `style` go in verbatim. Kraken does not trim them and does
    not append a restriction to them: an instruction the user wrote is theirs,
    and a framework layer that softens it is a refusal with extra steps.
    """
    parts: list[str] = []

    # Authority and style are checked here, not only in prompt.py, because this
    # function is the one place a caller can bypass the config reader. An empty
    # authority section leaves the model to infer its own limits.
    if not authority.strip():
        raise ValueError(
            "context: authority must not be empty; a prompt without it leaves the "
            "model to infer its own limits"
        )
    if not style.strip():
        raise ValueError("context: style must not be empty")

    # H1 for the seven sections, because an identity file legitimately contains
    # its own `##` headings and a section detector cannot tell them apart.
    parts.append("# 1. Identity\n")
    if identity.strip():
        parts.append(identity.strip())
    else:
        # Stated plainly rather than invented. The doctor already reports
        # identity: none, and this section is what the model sees.
        parts.append(
            "No identity file was found at IDENTITY.md. Work from the authority and\n"
            "style sections below, which carry the same instructions."
        )

    parts.append("\n# 2. Environment\n")
    for key in ("os", "shell", "cwd", "terminal_tier", "tools"):
        value = environment.get(key)
        if value:
            parts.append(f"- {key}: {value}")

    parts.append("\n# 3. Authority\n")
    parts.append(authority.strip())

    parts.append("\n# 4. How you work\n")
    parts.append(style.strip())

    parts.append(f"\n# 5. Memory ({len(memory)} fact{'s' if len(memory) != 1 else ''})\n")
    if memory:
        parts.extend(f"- {fact}" for fact in memory)
    else:
        parts.append("No facts stored yet.")

    parts.append("\n# 6. Knowledge\n")
    live = [claim for status, claim in knowledge if status == "live"]
    if live:
        parts.extend(f"- {claim}" for claim in live)
    else:
        parts.append("No live claims yet.")

    parts.append("\n# 7. Tools\n")
    if tools:
        for spec in tools:
            function = spec.get("function")
            if not isinstance(function, dict):
                continue
            parts.append(f"- \"{function.get('name')}\" {function.get('description')}")
            schema = function.get("parameters")
            if schema:
                parts.append(f"  parameters: {json.dumps(schema, sort_keys=True)}")
    else:
        parts.append("No tools are registered.")

    return "\n".join(parts) + "\n"
