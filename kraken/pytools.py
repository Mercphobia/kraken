"""Python tool implementations: the tier-3 tools (docs/06-tools.md).

These tools manipulate engine state -- claims, memory, skills -- so they
run in the engine process rather than in the tools binary, and their
declarations say `impl="python"`. This module is only the adapter: it
turns tool arguments into calls on the domain stores rooted at the engine
home, and domain errors into tool failures with the reason attached. A
tool failure is data for the model, not an exception in the loop.
"""

from __future__ import annotations

from pathlib import Path

from kraken.clock import SystemClock
from kraken.knowledge import KnowledgeStore
from kraken.memory import MemoryFullError, MemoryStore
from kraken.skills import SkillError, SkillStore
from kraken.toolproc import ToolResult


def _ok(text: str, meta: dict[str, object] | None = None) -> ToolResult:
    return ToolResult(ok=True, text=text, meta=meta or {}, error=None)


def _fail(name: str, error: Exception) -> ToolResult:
    return ToolResult(ok=False, text="", meta={}, error=f"{name}: {error}")


def _knowledge(home: Path, args: dict[str, object]) -> ToolResult:
    store = KnowledgeStore(home / "knowledge.json", SystemClock())
    action = str(args.get("action", ""))
    if action == "add":
        claim = store.add(
            str(args.get("text", "")),
            source=str(args.get("source", "")),
            session=str(args.get("session", "")),
            confidence=float(str(args.get("confidence", 1.0))),
        )
        return _ok(f"claim {claim.id}: {claim.text}", {"id": claim.id})
    if action == "query":
        needle = args.get("text")
        claims = store.query(str(needle) if needle is not None else None)
        if not claims:
            return _ok("no live claims")
        return _ok("\n".join(f"{claim.id} {claim.text}" for claim in claims))
    if action == "get":
        claim = store.get(str(args.get("id", "")))
        if claim is None:
            raise ValueError(f"unknown claim {args.get('id')!r}")
        detail = f"{claim.id} [{claim.state}] {claim.text}"
        if claim.reason:
            detail += f" (reason: {claim.reason})"
        return _ok(detail)
    if action == "retract":
        claim = store.retract(str(args.get("id", "")), str(args.get("reason", "")))
        return _ok(f"claim {claim.id} archived: {claim.reason}")
    if action == "supersede":
        claim = store.supersede(str(args.get("id", "")), str(args.get("superseded_by", "")))
        return _ok(f"claim {claim.id} superseded by {claim.superseded_by}")
    raise ValueError(f"unknown action {action!r}")


def _memory(home: Path, args: dict[str, object]) -> ToolResult:
    store = MemoryStore(home / "memory.json")
    action = str(args.get("action", ""))
    if action == "add":
        fact = str(args.get("fact", ""))
        store.add(str(args.get("target", "")), fact)
        return _ok(f"remembered: {fact}")
    if action == "list":
        facts = store.all_facts()
        return _ok("\n".join(f"- {fact}" for fact in facts) if facts else "memory is empty")
    if action == "remove":
        removed = store.remove(str(args.get("target", "")), int(str(args.get("index", 0))))
        return _ok(f"forgot: {removed}")
    raise ValueError(f"unknown action {action!r}")


def _skill_view(home: Path, args: dict[str, object]) -> ToolResult:
    skill = SkillStore(home / "skills").view(str(args.get("name", "")))
    return _ok(f"{skill.description}\n\n{skill.body}")


def _skill_manage(home: Path, args: dict[str, object]) -> ToolResult:
    store = SkillStore(home / "skills")
    action = str(args.get("action", ""))
    name = str(args.get("name", ""))
    if action == "create":
        skill = store.create(name, str(args.get("description", "")), str(args.get("body", "")))
        return _ok(f"skill {skill.name} created")
    if action == "update":
        skill = store.update(
            name,
            description=str(args["description"]) if "description" in args else None,
            body=str(args["body"]) if "body" in args else None,
        )
        return _ok(f"skill {skill.name} updated")
    if action == "delete":
        store.delete(name)
        return _ok(f"skill {name} deleted")
    raise ValueError(f"unknown action {action!r}")


_HANDLERS = {
    "knowledge": _knowledge,
    "memory": _memory,
    "skill_view": _skill_view,
    "skill_manage": _skill_manage,
}


def run_python_tool(name: str, arguments: dict[str, object], home: Path) -> ToolResult:
    handler = _HANDLERS.get(name)
    if handler is None:
        return ToolResult(
            ok=False, text="", meta={}, error=f"{name}: no python implementation is registered"
        )
    try:
        return handler(Path(home), arguments)
    except (KeyError, ValueError, IndexError, SkillError, MemoryFullError) as error:
        return _fail(name, error)
