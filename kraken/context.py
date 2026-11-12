"""Context assembly.

M1 builds the message list and the tool list. The seven-part system prompt is
M1b: it is a milestone of its own because an identity written to open
capability is the thing that makes an abliterated model behave, not a comment
block added on the way past.

Built once per turn, never per message: a prompt that changes mid-turn leaves
the model without a stable frame for the turn it is in.
"""

from __future__ import annotations

from dataclasses import dataclass, field

Message = dict[str, object]
ToolSpec = dict[str, object]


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
