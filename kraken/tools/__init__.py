"""Tool declarations: the Python half of every tool (P10).

A tool exists because it is declared here, not because a binary happens to
answer. Registration without a declaration is refused instead of defaulted,
because a tool that runs without stating its effects has effects nobody has
considered.

The declaration lives in Python because the engine decides whether to confirm;
the implementation lives in Rust because it is the thing touching files. `impl`
names which path runs, and it is explicit: a `rust` tool with a hidden Python
implementation is a second path that never gets tested and will drift quietly,
which is worse than having no path at all.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal

EFFECTS = {"read", "write", "net", "proc"}
RISKS = ("read", "write", "exec", "net", "destructive")


@dataclass(frozen=True)
class ToolSpec:
    name: str
    description: str
    effects: frozenset[str]
    risk: str
    reversible: bool
    schema: dict[str, object]
    impl: Literal["rust", "python"]
    version: str = "1.0"
    tags: tuple[str, ...] = field(default_factory=tuple)

    def __post_init__(self) -> None:
        if not self.name:
            raise ValueError("tool: name is required")
        if not self.effects:
            # "No effects" is not a tool; it is a lie about what it does.
            raise ValueError(f"tool {self.name}: effects must not be empty")
        unknown = self.effects - EFFECTS
        if unknown:
            raise ValueError(f"tool {self.name}: unknown effects {sorted(unknown)}")
        if self.risk not in RISKS:
            raise ValueError(f"tool {self.name}: unknown risk {self.risk!r}")
        expected = highest_risk(self.effects)
        if RISKS.index(self.risk) < RISKS.index(expected):
            # Understating risk makes the harness skip a confirmation it owed.
            raise ValueError(
                f"tool {self.name}: risk {self.risk!r} is lower than its effects "
                f"require ({expected!r})"
            )
        if not self.description:
            raise ValueError(f"tool {self.name}: description is required")
        if not isinstance(self.schema, dict) or self.schema.get("type") != "object":
            raise ValueError(f"tool {self.name}: schema must be an object schema")
        if self.impl not in ("rust", "python"):
            raise ValueError(f"tool {self.name}: impl must be rust or python")

    def wire(self) -> dict[str, object]:
        """The model-facing form, which is the OpenAI tool shape."""
        return {
            "type": "function",
            "function": {
                "name": self.name,
                "description": self.description,
                "parameters": self.schema,
            },
        }


def highest_risk(effects: frozenset[str] | set[str]) -> str:
    """The risk a set of effects implies. `exec` outranks `write`, which outranks read."""
    if "proc" in effects:
        return "exec"
    if "net" in effects:
        return "net"
    if "write" in effects:
        return "write"
    return "read"


READ_SCHEMA: dict[str, object] = {
    "type": "object",
    "properties": {
        "path": {"type": "string", "description": "File to read"},
        "offset": {"type": "integer", "minimum": 0, "description": "Byte offset"},
        "limit": {"type": "integer", "minimum": 1, "description": "Max bytes returned"},
    },
    "required": ["path"],
    "additionalProperties": False,
}

WRITE_SCHEMA: dict[str, object] = {
    "type": "object",
    "properties": {
        "path": {"type": "string", "description": "File to write"},
        "content": {"type": "string", "description": "Full new contents"},
        "create_parents": {"type": "boolean", "description": "Create parent directories"},
    },
    "required": ["path", "content"],
    "additionalProperties": False,
}

LIST_SCHEMA: dict[str, object] = {
    "type": "object",
    "properties": {
        "path": {"type": "string", "description": "Directory to list"},
        "recursive": {"type": "boolean", "description": "Descend into subdirectories"},
    },
    "required": [],
    "additionalProperties": False,
}

SHELL_SCHEMA: dict[str, object] = {
    "type": "object",
    "properties": {
        "cmd": {"type": "string", "description": "Command line, run by the shell"},
        "cwd": {"type": "string", "description": "Working directory"},
        "timeout_s": {"type": "integer", "minimum": 1, "description": "Wall clock limit"},
        "env": {
            "type": "object",
            "description": "Extra environment variables",
            "additionalProperties": {"type": "string"},
        },
        "stream": {
            "type": "string",
            "enum": ["stdout", "stderr", "both"],
            "description": "Which stream to return; both is labelled",
        },
    },
    "required": ["cmd"],
    "additionalProperties": False,
}

EDIT_SCHEMA: dict[str, object] = {
    "type": "object",
    "properties": {
        "path": {"type": "string", "description": "File to edit"},
        "old": {"type": "string", "description": "Text to replace; must occur once"},
        "new": {"type": "string", "description": "Replacement text"},
        "all": {"type": "boolean", "description": "Replace every occurrence"},
    },
    "required": ["path", "old", "new"],
    "additionalProperties": False,
}

SEARCH_SCHEMA: dict[str, object] = {
    "type": "object",
    "properties": {
        "pattern": {"type": "string", "description": "Text or pattern to find"},
        "path": {"type": "string", "description": "File or directory to search"},
        "ignore_case": {"type": "boolean", "description": "Case-insensitive match"},
        "literal": {"type": "boolean", "description": "Treat pattern as literal text"},
        "glob": {"type": "string", "description": "Only files with this extension"},
        "exclude": {"type": "string", "description": "Skip paths containing this text"},
    },
    "required": ["pattern"],
    "additionalProperties": False,
}

CATALOG: tuple[ToolSpec, ...] = (
    ToolSpec(
        name="shell",
        description="Run one command through the shell; output and exit code returned.",
        # proc outranks read and write, so the declared risk is exec. The
        # declaration is what decides whether a person is asked first -- the
        # command text is never inspected (docs/14-tanpa-filter.md).
        effects=frozenset({"proc", "read", "write"}),
        risk="exec",
        reversible=False,
        schema=SHELL_SCHEMA,
        impl="rust",
        tags=("tier1",),
    ),
    ToolSpec(
        name="read",
        description="Read a file with an optional byte offset and limit.",
        effects=frozenset({"read"}),
        risk="read",
        reversible=True,
        schema=READ_SCHEMA,
        impl="rust",
        tags=("tier1",),
    ),
    ToolSpec(
        name="write",
        description="Write a whole file atomically through a temp file and a rename.",
        effects=frozenset({"write"}),
        risk="write",
        reversible=True,
        schema=WRITE_SCHEMA,
        impl="rust",
        tags=("tier1",),
    ),
    ToolSpec(
        name="list",
        description="List directory entries with size and kind, sorted by name.",
        effects=frozenset({"read"}),
        risk="read",
        reversible=True,
        schema=LIST_SCHEMA,
        impl="rust",
        tags=("tier1",),
    ),
    ToolSpec(
        name="edit",
        description="Replace text that occurs exactly once; an ambiguous needle fails.",
        # read+write: it reads to find, writes to change. Reversible because the
        # old text is in the arguments and in the journal.
        effects=frozenset({"read", "write"}),
        risk="write",
        reversible=True,
        schema=EDIT_SCHEMA,
        impl="rust",
        tags=("tier1",),
    ),
    ToolSpec(
        name="search",
        description="Find a pattern in files; ripgrep when present, a walk otherwise.",
        effects=frozenset({"read"}),
        risk="read",
        reversible=True,
        schema=SEARCH_SCHEMA,
        impl="rust",
        tags=("tier1",),
    ),
)


def by_name(name: str) -> ToolSpec:
    for spec in CATALOG:
        if spec.name == name:
            return spec
    raise KeyError(f"unknown tool {name!r}")


def wire_specs() -> list[dict[str, object]]:
    """Every declared tool, in a stable order so two runs send the same list."""
    return [spec.wire() for spec in CATALOG]
