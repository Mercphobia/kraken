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

import re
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
    impl: Literal["rust", "python", "mcp"]
    version: str = "1.0"
    tags: tuple[str, ...] = field(default_factory=tuple)
    # Set only for impl == "mcp": the server name, the stdio command that
    # starts it, extra "NAME=value" env lines, and the server's own tool name.
    mcp_server: str = ""
    mcp_command: tuple[str, ...] = ()
    mcp_url: str = ""
    mcp_env: tuple[str, ...] = ()
    mcp_tool: str = ""
    # True for tools that carry data written by someone else (the web). The
    # harness marks the session tainted when one of these returns.
    taint_origin: bool = False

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
        if self.impl not in ("rust", "python", "mcp"):
            raise ValueError(f"tool {self.name}: impl must be rust, python or mcp")
        if self.impl == "mcp" and (
            not self.mcp_tool or (not self.mcp_command and not self.mcp_url)
        ):
            raise ValueError(
                f"tool {self.name}: impl mcp needs mcp_tool and mcp_command or mcp_url"
            )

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

KNOWLEDGE_SCHEMA: dict[str, object] = {
    "type": "object",
    "properties": {
        "action": {
            "type": "string",
            "enum": ["add", "query", "get", "retract", "supersede"],
            "description": "What to do with claims",
        },
        "text": {"type": "string", "description": "Claim text, or a query substring"},
        "source": {"type": "string", "description": "Where the claim was learned"},
        "session": {"type": "string", "description": "Session that learned it"},
        "id": {"type": "string", "description": "Claim id for get, retract, supersede"},
        "reason": {"type": "string", "description": "Why a claim is retracted"},
        "superseded_by": {"type": "string", "description": "Replacement claim id"},
        "confidence": {"type": "number", "minimum": 0, "maximum": 1},
    },
    "required": ["action"],
    "additionalProperties": False,
}

MEMORY_SCHEMA: dict[str, object] = {
    "type": "object",
    "properties": {
        "action": {
            "type": "string",
            "enum": ["add", "list", "remove"],
            "description": "What to do with memory",
        },
        "target": {
            "type": "string",
            "enum": ["user", "memory"],
            "description": "Facts about the user, or the agent's own notes",
        },
        "fact": {"type": "string", "description": "The fact to remember"},
        "index": {"type": "integer", "minimum": 0, "description": "Position for remove"},
    },
    "required": ["action"],
    "additionalProperties": False,
}

SKILL_VIEW_SCHEMA: dict[str, object] = {
    "type": "object",
    "properties": {
        "name": {"type": "string", "description": "Skill name (a slug)"},
    },
    "required": ["name"],
    "additionalProperties": False,
}

SKILL_MANAGE_SCHEMA: dict[str, object] = {
    "type": "object",
    "properties": {
        "action": {
            "type": "string",
            "enum": ["create", "update", "delete"],
            "description": "What to do with the skill",
        },
        "name": {"type": "string", "description": "Skill name (a slug)"},
        "description": {"type": "string", "description": "Short description, at most 60 chars"},
        "body": {"type": "string", "description": "The procedure itself"},
    },
    "required": ["action", "name"],
    "additionalProperties": False,
}

WEB_SEARCH_SCHEMA: dict[str, object] = {
    "type": "object",
    "properties": {
        "query": {"type": "string", "description": "Search terms"},
        "endpoint": {"type": "string", "description": "Search endpoint override (mirrors, tests)"},
    },
    "required": ["query"],
    "additionalProperties": False,
}

WEB_EXTRACT_SCHEMA: dict[str, object] = {
    "type": "object",
    "properties": {
        "url": {"type": "string", "description": "Page to read as text"},
    },
    "required": ["url"],
    "additionalProperties": False,
}

FETCH_SCHEMA: dict[str, object] = {
    "type": "object",
    "properties": {
        "url": {"type": "string", "description": "URL to fetch raw"},
    },
    "required": ["url"],
    "additionalProperties": False,
}

HTTP_SCHEMA: dict[str, object] = {
    "type": "object",
    "properties": {
        "url": {"type": "string", "description": "Request URL"},
        "method": {
            "type": "string",
            "enum": ["GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS"],
            "description": "HTTP method (default GET)",
        },
        "headers": {
            "type": "object",
            "description": "Request headers",
            "additionalProperties": {"type": "string"},
        },
        "body": {"type": "string", "description": "Request body, UTF-8 encoded"},
        "timeout_s": {"type": "integer", "minimum": 1, "maximum": 300},
    },
    "required": ["url"],
    "additionalProperties": False,
}

SQLITE_SCHEMA: dict[str, object] = {
    "type": "object",
    "properties": {
        "path": {"type": "string", "description": "SQLite database path inside the workspace"},
        "query": {"type": "string", "description": "SQL query or statement"},
        "params": {
            "type": "array",
            "description": "Bind values for ? placeholders",
            "items": {"type": ["string", "number", "null"]},
        },
        "limit": {"type": "integer", "minimum": 1, "maximum": 1000, "description": "Max rows returned"},
    },
    "required": ["path", "query"],
    "additionalProperties": False,
}

TODO_SCHEMA: dict[str, object] = {
    "type": "object",
    "properties": {
        "action": {
            "type": "string",
            "enum": ["add", "list", "done", "clear"],
            "description": "What to do with the task list",
        },
        "text": {"type": "string", "description": "Task text for add"},
        "id": {"type": "string", "description": "Task id for done"},
    },
    "required": ["action"],
    "additionalProperties": False,
}

CRON_SCHEMA: dict[str, object] = {
    "type": "object",
    "properties": {
        "action": {
            "type": "string",
            "enum": ["add", "list", "cancel"],
            "description": "What to do with the schedule",
        },
        "schedule": {"type": "string", "description": "Five-field cron expression"},
        "command": {"type": "string", "description": "Command the schedule runs"},
        "kind": {
            "type": "string",
            "enum": ["command", "agent"],
            "description": "command runs fixed shell; agent runs one prompt turn",
        },
        "prompt": {"type": "string", "description": "Prompt for kind=agent"},
        "id": {"type": "string", "description": "Job id for cancel"},
    },
    "required": ["action"],
    "additionalProperties": False,
}

RECALL_SCHEMA: dict[str, object] = {
    "type": "object",
    "properties": {
        "query": {"type": "string", "description": "Words to look for (case-insensitive substring)"},
        "session": {"type": "string", "description": "Search only this session id"},
        "limit": {"type": "integer", "minimum": 1, "maximum": 20, "description": "How many hits"},
        "rank": {"type": "boolean", "description": "Rank by relevance (BM25) instead of newest first"},
    },
    "required": ["query"],
    "additionalProperties": False,
}

CLARIFY_SCHEMA: dict[str, object] = {
    "type": "object",
    "properties": {
        "question": {"type": "string", "description": "The question for the person"},
        "choices": {
            "type": "array",
            "items": {"type": "string"},
            "description": "Optional choices; empty asks for free text",
        },
        "secret": {"type": "boolean", "description": "Mask the typed answer"},
    },
    "required": ["question"],
    "additionalProperties": False,
}

DELEGATE_SCHEMA: dict[str, object] = {
    "type": "object",
    "properties": {
        "prompt": {"type": "string", "description": "The assignment for the child turn"},
        "model": {
            "type": "string",
            "description": "Optional model for the child; empty keeps the parent's model",
        },
    },
    "required": ["prompt"],
    "additionalProperties": False,
}

DELEGATE_PARALLEL_SCHEMA: dict[str, object] = {
    "type": "object",
    "properties": {
        "prompts": {
            "type": "array",
            "minItems": 1,
            "items": {"type": "string"},
            "description": "Independent assignments run as parallel child turns",
        },
        "model": {
            "type": "string",
            "description": "Optional model for the children; empty keeps the parent's model",
        },
    },
    "required": ["prompts"],
    "additionalProperties": False,
}

TOOL_SEARCH_SCHEMA: dict[str, object] = {
    "type": "object",
    "properties": {
        "query": {
            "type": "string",
            "description": "Words describing the tool you need",
        },
        "limit": {
            "type": "integer",
            "minimum": 1,
            "maximum": 20,
            "description": "Maximum matches to return (default 8)",
        },
    },
    "required": ["query"],
    "additionalProperties": False,
}

PROCESS_SCHEMA: dict[str, object] = {
    "type": "object",
    "properties": {
        "action": {
            "type": "string",
            "enum": ["start", "list", "poll", "kill", "input", "log"],
            "description": "What to do with background processes",
        },
        "cmd": {"type": "string", "description": "Command line for start"},
        "cwd": {"type": "string", "description": "Working directory for start"},
        "id": {"type": "string", "description": "Process entry id for poll, input, log, and kill"},
        "interactive": {
            "type": "boolean",
            "description": "Give the process a writable stdin pipe for input",
        },
        "pty": {
            "type": "boolean",
            "description": "Run under a pseudo-terminal (implies interactive; for prompts and full-screen tools)",
        },
        "data": {"type": "string", "description": "Line to send for input"},
        "newline": {"type": "boolean", "description": "Append a newline to input (default true)"},
        "max_bytes": {
            "type": "integer",
            "minimum": 1,
            "description": "Tail size for log",
        },
    },
    "required": ["action"],
    "additionalProperties": False,
}

BROWSER_SCHEMA: dict[str, object] = {
    "type": "object",
    "properties": {
        "action": {
            "type": "string",
            "enum": ["tabs", "open", "close", "eval"],
            "description": "What to do with the browser",
        },
        "url": {"type": "string", "description": "URL for open"},
        "id": {"type": "string", "description": "Tab id for close and eval"},
        "expression": {"type": "string", "description": "JavaScript for eval"},
        "cdp_url": {"type": "string", "description": "DevTools endpoint (default 127.0.0.1:9222)"},
    },
    "required": ["action"],
    "additionalProperties": False,
}

APPLY_PATCH_SCHEMA: dict[str, object] = {
    "type": "object",
    "properties": {
        "edits": {
            "type": "array",
            "minItems": 1,
            "description": "Edits applied in order; the whole patch is atomic",
            "items": {
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "File path inside the workspace"},
                    "old": {"type": "string", "description": "Text to replace (update)"},
                    "new": {"type": "string", "description": "Replacement text (update)"},
                    "replace_all": {"type": "boolean", "description": "Replace every match"},
                    "create": {"type": "boolean", "description": "Create a new file"},
                    "content": {"type": "string", "description": "New file contents"},
                    "delete": {"type": "boolean", "description": "Delete an existing file"},
                },
                "required": ["path"],
                "additionalProperties": False,
            },
        }
    },
    "required": ["edits"],
    "additionalProperties": False,
}

REPO_MAP_SCHEMA: dict[str, object] = {
    "type": "object",
    "properties": {
        "limit": {"type": "integer", "minimum": 1, "description": "Maximum files to list"},
    },
    "required": [],
    "additionalProperties": False,
}

GIT_STATUS_SCHEMA: dict[str, object] = {
    "type": "object",
    "properties": {},
    "required": [],
    "additionalProperties": False,
}

GIT_DIFF_SCHEMA: dict[str, object] = {
    "type": "object",
    "properties": {
        "staged": {"type": "boolean", "description": "Show staged changes"},
        "path": {"type": "string", "description": "Limit the diff to one file"},
    },
    "required": [],
    "additionalProperties": False,
}

GIT_COMMIT_SCHEMA: dict[str, object] = {
    "type": "object",
    "properties": {
        "message": {"type": "string", "description": "Commit message"},
        "stage_all": {"type": "boolean", "description": "Stage every change first"},
    },
    "required": ["message"],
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
    ToolSpec(
        name="apply_patch",
        description="Apply a list of file edits atomically; all edits validate before any write.",
        effects=frozenset({"read", "write"}),
        risk="write",
        reversible=True,
        schema=APPLY_PATCH_SCHEMA,
        impl="python",
        tags=("tier1",),
    ),
    ToolSpec(
        name="repo_map",
        description="List workspace files with line counts and top-level Python symbols.",
        effects=frozenset({"read"}),
        risk="read",
        reversible=True,
        schema=REPO_MAP_SCHEMA,
        impl="python",
        tags=("tier1",),
    ),
    ToolSpec(
        name="git_status",
        description="Show git branch and working-tree status.",
        effects=frozenset({"read"}),
        risk="read",
        reversible=True,
        schema=GIT_STATUS_SCHEMA,
        impl="python",
        tags=("tier1",),
    ),
    ToolSpec(
        name="git_diff",
        description="Show the unstaged or staged git diff.",
        effects=frozenset({"read"}),
        risk="read",
        reversible=True,
        schema=GIT_DIFF_SCHEMA,
        impl="python",
        tags=("tier1",),
    ),
    ToolSpec(
        name="git_commit",
        description="Commit staged changes, or stage everything first when asked.",
        effects=frozenset({"write", "proc"}),
        risk="exec",
        reversible=False,
        schema=GIT_COMMIT_SCHEMA,
        impl="python",
        tags=("tier1",),
    ),
    ToolSpec(
        name="knowledge",
        description="Add, query, and retract learned claims for this project.",
        # Engine state, not files: the implementation is Python by design,
        # and retraction is the reverse of learning, so it is reversible.
        effects=frozenset({"read", "write"}),
        risk="write",
        reversible=True,
        schema=KNOWLEDGE_SCHEMA,
        impl="python",
        tags=("tier3",),
    ),
    ToolSpec(
        name="memory",
        description="Remember cross-session facts about the user, within a quota.",
        effects=frozenset({"write"}),
        risk="write",
        reversible=True,
        schema=MEMORY_SCHEMA,
        impl="python",
        tags=("tier3",),
    ),
    ToolSpec(
        name="skill_view",
        description="Load one skill's full procedure by name.",
        effects=frozenset({"read"}),
        risk="read",
        reversible=True,
        schema=SKILL_VIEW_SCHEMA,
        impl="python",
        tags=("tier3",),
    ),
    ToolSpec(
        name="skill_manage",
        description="Create, update, or delete a skill on disk.",
        # Deleting a procedure cannot be undone from the tool, so the
        # declaration says so and the harness asks first.
        effects=frozenset({"write"}),
        risk="write",
        reversible=False,
        schema=SKILL_MANAGE_SCHEMA,
        impl="python",
        tags=("tier3",),
    ),
    ToolSpec(
        name="web_search",
        description="Search the web; returns titles and URLs.",
        effects=frozenset({"net"}),
        risk="net",
        reversible=True,
        schema=WEB_SEARCH_SCHEMA,
        impl="python",
        tags=("tier2",),
        taint_origin=True,
    ),
    ToolSpec(
        name="web_extract",
        description="Read a web page as plain text with headings kept.",
        effects=frozenset({"net"}),
        risk="net",
        reversible=True,
        schema=WEB_EXTRACT_SCHEMA,
        impl="python",
        tags=("tier2",),
        taint_origin=True,
    ),
    ToolSpec(
        name="fetch",
        description="Fetch a URL and return the raw body.",
        effects=frozenset({"net"}),
        risk="net",
        reversible=True,
        schema=FETCH_SCHEMA,
        impl="python",
        tags=("tier2",),
        taint_origin=True,
    ),
    ToolSpec(
        name="http",
        description="Send an HTTP request with method, headers and body; status and body returned.",
        effects=frozenset({"net"}),
        risk="net",
        reversible=True,
        schema=HTTP_SCHEMA,
        impl="python",
        tags=("tier2",),
        taint_origin=True,
    ),
    ToolSpec(
        name="sqlite",
        description="Run one SQL statement against a workspace SQLite database.",
        effects=frozenset({"read", "write"}),
        risk="write",
        reversible=False,
        schema=SQLITE_SCHEMA,
        impl="python",
        tags=("tier2",),
    ),
    ToolSpec(
        name="todo",
        description="Keep the session task list: add, list, complete, clear.",
        effects=frozenset({"write"}),
        risk="write",
        reversible=True,
        schema=TODO_SCHEMA,
        impl="python",
        tags=("tier2",),
    ),
    ToolSpec(
        name="cron",
        description="Write and cancel scheduled jobs on the local machine.",
        # A schedule set in motion runs later without anyone watching, so
        # the declaration marks it exec and not reversible from here.
        effects=frozenset({"write", "proc"}),
        risk="exec",
        reversible=False,
        schema=CRON_SCHEMA,
        impl="python",
        tags=("tier3",),
    ),
    ToolSpec(
        name="recall",
        description="Search past sessions' journals for what was asked, answered, or returned.",
        effects=frozenset({"read"}),
        risk="read",
        reversible=True,
        schema=RECALL_SCHEMA,
        impl="python",
        tags=("tier3",),
    ),
    ToolSpec(
        name="clarify",
        description="Ask the person a question and wait for the answer.",
        effects=frozenset({"read"}),
        risk="read",
        reversible=True,
        schema=CLARIFY_SCHEMA,
        impl="python",
        tags=("tier3",),
    ),
    ToolSpec(
        name="delegate",
        description="Assign a subtask to a child turn and return its answer.",
        effects=frozenset({"proc"}),
        risk="exec",
        reversible=False,
        schema=DELEGATE_SCHEMA,
        impl="python",
        tags=("tier3",),
    ),
    ToolSpec(
        name="delegate_parallel",
        description="Run independent subtasks as parallel child turns.",
        effects=frozenset({"proc"}),
        risk="exec",
        reversible=False,
        schema=DELEGATE_PARALLEL_SCHEMA,
        impl="python",
        tags=("tier3",),
    ),
    ToolSpec(
        name="process",
        description="Start, list, poll, and kill background processes.",
        effects=frozenset({"proc"}),
        risk="exec",
        reversible=False,
        schema=PROCESS_SCHEMA,
        impl="python",
        tags=("tier4",),
    ),
    ToolSpec(
        name="browser",
        description="Control a Chrome browser over the DevTools protocol.",
        # Evaluation runs arbitrary page script, which is execution in
        # every sense that matters to the harness.
        effects=frozenset({"net", "proc"}),
        risk="exec",
        reversible=False,
        schema=BROWSER_SCHEMA,
        impl="python",
        taint_origin=True,
        tags=("tier4",),
    ),
    ToolSpec(
        name="tool_search",
        description="Find tools by name or description; the match is added to the tool list.",
        effects=frozenset({"read"}),
        risk="read",
        reversible=True,
        schema=TOOL_SEARCH_SCHEMA,
        impl="python",
        tags=("tier1",),
    ),
)


def by_name(name: str) -> ToolSpec:
    for spec in CATALOG:
        if spec.name == name:
            return spec
    raise KeyError(f"unknown tool {name!r}")


def search_tools(query: str, limit: int = 8) -> list[ToolSpec]:
    """Tools whose name or description matches the query words, best first.

    Every word must hit something; the rank is how many words hit, then the
    name. `tool_search` itself is never a match: asking for a search should
    not return the searcher.
    """
    words = [word for word in re.split(r"[^a-z0-9_]+", query.lower()) if word]
    if not words:
        return []
    ranked: list[tuple[int, str, ToolSpec]] = []
    for spec in CATALOG:
        if spec.name == "tool_search":
            continue
        haystack = f"{spec.name} {spec.description}".lower()
        score = sum(1 for word in words if word in haystack)
        if score:
            ranked.append((-score, spec.name, spec))
    ranked.sort(key=lambda item: (item[0], item[1]))
    return [spec for _score, _name, spec in ranked[: max(1, limit)]]


def wire_specs() -> list[dict[str, object]]:
    """Every declared tool, in a stable order so two runs send the same list."""
    return [spec.wire() for spec in CATALOG]
