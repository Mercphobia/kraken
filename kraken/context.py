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
    skills: list[tuple[str, str]] | None = None,
    project_notes: str = "",
) -> str:
    """Eight sections, in this order; a ninth only when the workspace has notes.

    `project_notes` is the text of the workspace's AGENTS.md (context.agents_file):
    the project's own instructions for an agent, read by the engine once per
    turn. It is the project's data, placed after the catalog so the identity
    and authority sections keep their position.

    The last section is the skill catalog -- names and descriptions, never
    bodies: a description is what decides whether loading a skill is worth
    the context (docs/10-skills.md), and the body arrives on demand through
    `skill_view`.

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

    skill_rows = skills or []
    parts.append(f"\n# 8. Skills ({len(skill_rows)})\n")
    if skill_rows:
        parts.extend(f'- "{name}" {description}' for name, description in skill_rows)
        parts.append(
            "Load one with skill_view before using its procedure; the catalog is\n"
            "the menu, not the recipe."
        )
    else:
        parts.append("No skills installed yet.")

    if project_notes.strip():
        parts.append(f"\n# 9. Project notes (from the workspace)\n\n{project_notes.strip()}\n")

    return "\n".join(parts) + "\n"


# why: 80% of the window, from docs/05-engine.md -- compact before the window
# is full; a request refused for size has already lost the turn
COMPACT_AT = 0.80
# why: ~4 characters per token is the usual rough ratio for prose and code;
# the estimate only has to warn early, exact counts come from provider usage
CHARS_PER_TOKEN = 4
# why: the newest four messages are the exchange in flight (assistant call,
# tool result, assistant call, result); compacting them turns current work
# into history before it is done
KEEP_RECENT = 4
# why: each digest entry is one capped line, so one huge tool result cannot
# push every other entry out of the summary
ENTRY_CHARS = 160
# why: at most this many entries per digest section; compaction can repeat, so
# the summary itself has to stay bounded
SUMMARY_ENTRIES = 12


def estimate_tokens(
    messages: list[Message], system: str = "", tools: list[ToolSpec] | None = None
) -> int:
    """Rough token count of what would be sent: characters over four."""
    chars = len(system)
    for message in messages:
        chars += len(json.dumps(message, sort_keys=True, ensure_ascii=False))
    for tool in tools or []:
        chars += len(json.dumps(tool, sort_keys=True, ensure_ascii=False))
    return chars // CHARS_PER_TOKEN


def needs_compaction(tokens: int, window_tokens: int) -> bool:
    """True once the context passes the 80% mark of a real window."""
    return window_tokens > 0 and tokens >= int(window_tokens * COMPACT_AT)


def _clip(text: str) -> str:
    """One line, capped, with the omitted count stated (docs/14-tanpa-filter)."""
    flat = " ".join(text.split())
    if len(flat) <= ENTRY_CHARS:
        return flat
    omitted = len(flat) - ENTRY_CHARS
    return f"{flat[:ENTRY_CHARS]} ... ({omitted} chars omitted)"


def _entries(items: list[str]) -> list[str]:
    if len(items) <= SUMMARY_ENTRIES:
        return [f"- {item}" for item in items]
    hidden = len(items) - SUMMARY_ENTRIES
    # Newest entries kept: they describe the work closest to now.
    return [f"- ({hidden} earlier entries omitted)", *(f"- {item}" for item in items[-SUMMARY_ENTRIES:])]


def digest(messages: list[Message]) -> str:
    """Structured summary of dropped messages: asked, tried, result.

    Not a transcript and not a paraphrase: the bullets are the messages' own
    words, clipped with the omitted count. Nothing here judges content.
    """
    asked: list[str] = []
    tried: list[str] = []
    got: list[str] = []
    for message in messages:
        role = message.get("role")
        content = message.get("content")
        text = content if isinstance(content, str) else ""
        if role == "user" and text.strip():
            asked.append(_clip(text))
        elif role == "assistant":
            if text.strip():
                got.append(_clip(text))
            calls = message.get("tool_calls")
            for call in calls if isinstance(calls, list) else []:
                if not isinstance(call, dict):
                    continue
                function = call.get("function")
                if not isinstance(function, dict):
                    continue
                tried.append(_clip(f"{function.get('name')} {function.get('arguments')}"))
        elif role == "tool" and text.strip():
            got.append(_clip(text))
    parts = ["[compacted context] Earlier in this session (raw transcript in the journal):"]
    if asked:
        parts.append("Asked:")
        parts.extend(_entries(asked))
    if tried:
        parts.append("Tried:")
        parts.extend(_entries(tried))
    if got:
        parts.append("Result:")
        parts.extend(_entries(got))
    return "\n".join(parts)


def compact(
    messages: list[Message],
    *,
    keep_recent: int = KEEP_RECENT,
    tainted: bool = False,
    nonce: str = "",
) -> tuple[list[Message], str]:
    """Replace all but the newest messages with a structured summary.

    Returns the new list and the summary text. A summary built from a tainted
    history is wrapped in the same nonce marker a tainted tool result carries:
    compaction does not launder provenance (docs/05-engine.md). `nonce` is for
    tests that pin the marker; production callers leave it empty.
    """
    if len(messages) <= keep_recent + 1:
        return [dict(message) for message in messages], ""
    dropped = messages[: len(messages) - keep_recent]
    kept = messages[len(messages) - keep_recent :]
    summary = digest(dropped)
    if tainted:
        from kraken.harness import taint

        summary = taint.wrap(
            summary,
            tool="context.compact",
            call_id="summary",
            nonce=nonce or taint.new_nonce(),
        )
    packed: Message = {"role": "user", "content": summary}
    return [packed, *(dict(message) for message in kept)], summary
