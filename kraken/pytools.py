"""Python tool implementations: the tier-3 tools (docs/06-tools.md).

These tools manipulate engine state -- claims, memory, skills -- so they
run in the engine process rather than in the tools binary, and their
declarations say `impl="python"`. This module is only the adapter: it
turns tool arguments into calls on the domain stores rooted at the engine
home, and domain errors into tool failures with the reason attached. A
tool failure is data for the model, not an exception in the loop.

The tier-1 fallback for `read`, `write` and `list` lives in
`kraken/pytools_fallback.py`: it is what runs on a machine where the Rust
binary was never built, so it is kept apart from the engine-state tools.
"""

from __future__ import annotations

from pathlib import Path
from typing import Callable

from kraken.browser import BrowserClient, BrowserError
from kraken.clock import SystemClock
from kraken.cron import CronStore
from kraken.knowledge import KnowledgeStore
from kraken.memory import MemoryFullError, MemoryStore
from kraken.processes import ProcessRegistry
from kraken.pytools_fallback import (
    PYTHON_FALLBACK,
    ToolNotWired,
    fail,
    ok,
    run_fallback,
)
from kraken.skills import SkillError, SkillStore
from kraken.todo import TodoStore

# Re-exported for the wire layer (harness/run.py reads the fallback table).
__all__ = ["PYTHON_FALLBACK", "run_fallback"]
from kraken.toolproc import ToolResult
from kraken.web import SEARCH_ENDPOINT, WebError, extract_text, fetch_url, search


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
        return ok(f"claim {claim.id}: {claim.text}", {"id": claim.id})
    if action == "query":
        needle = args.get("text")
        claims = store.query(str(needle) if needle is not None else None)
        if not claims:
            return ok("no live claims")
        return ok("\n".join(f"{claim.id} {claim.text}" for claim in claims))
    if action == "get":
        found = store.get(str(args.get("id", "")))
        if found is None:
            raise ValueError(f"unknown claim {args.get('id')!r}")
        detail = f"{found.id} [{found.state}] {found.text}"
        if found.reason:
            detail += f" (reason: {found.reason})"
        return ok(detail)
    if action == "retract":
        claim = store.retract(str(args.get("id", "")), str(args.get("reason", "")))
        return ok(f"claim {claim.id} archived: {claim.reason}")
    if action == "supersede":
        claim = store.supersede(str(args.get("id", "")), str(args.get("superseded_by", "")))
        return ok(f"claim {claim.id} superseded by {claim.superseded_by}")
    raise ValueError(f"unknown action {action!r}")


def _memory(home: Path, args: dict[str, object]) -> ToolResult:
    store = MemoryStore(home / "memory.json")
    action = str(args.get("action", ""))
    if action == "add":
        fact = str(args.get("fact", ""))
        store.add(str(args.get("target", "")), fact)
        return ok(f"remembered: {fact}")
    if action == "list":
        facts = store.all_facts()
        return ok("\n".join(f"- {fact}" for fact in facts) if facts else "memory is empty")
    if action == "remove":
        removed = store.remove(str(args.get("target", "")), int(str(args.get("index", 0))))
        return ok(f"forgot: {removed}")
    raise ValueError(f"unknown action {action!r}")


def _skill_view(home: Path, args: dict[str, object]) -> ToolResult:
    skill = SkillStore(home / "skills").view(str(args.get("name", "")))
    return ok(f"{skill.description}\n\n{skill.body}")


def _skill_manage(home: Path, args: dict[str, object]) -> ToolResult:
    store = SkillStore(home / "skills")
    action = str(args.get("action", ""))
    name = str(args.get("name", ""))
    if action == "create":
        skill = store.create(name, str(args.get("description", "")), str(args.get("body", "")))
        return ok(f"skill {skill.name} created")
    if action == "update":
        skill = store.update(
            name,
            description=str(args["description"]) if "description" in args else None,
            body=str(args["body"]) if "body" in args else None,
        )
        return ok(f"skill {skill.name} updated")
    if action == "delete":
        store.delete(name)
        return ok(f"skill {name} deleted")
    raise ValueError(f"unknown action {action!r}")


def _web_search(home: Path, args: dict[str, object]) -> ToolResult:
    endpoint = args.get("endpoint")
    found = search(
        str(args.get("query", "")),
        endpoint=str(endpoint) if isinstance(endpoint, str) and endpoint else SEARCH_ENDPOINT,
    )
    if not found:
        return ok("no results")
    return ok("\n".join(f"{title}\n  {url}" for title, url in found))


def _web_extract(home: Path, args: dict[str, object]) -> ToolResult:
    return ok(extract_text(str(args.get("url", ""))))


def _fetch(home: Path, args: dict[str, object]) -> ToolResult:
    return ok(fetch_url(str(args.get("url", ""))))


def _todo(home: Path, args: dict[str, object]) -> ToolResult:
    store = TodoStore(home / "todo.json")
    action = str(args.get("action", ""))
    if action == "add":
        item = store.add(str(args.get("text", "")))
        return ok(f"added {item.id}: {item.text}", {"id": item.id})
    if action == "list":
        items = store.items()
        if not items:
            return ok("no tasks")
        return ok("\n".join(f"[{'x' if item.done else ' '}] {item.id} {item.text}" for item in items))
    if action == "done":
        item = store.complete(str(args.get("id", "")))
        return ok(f"done: {item.text}")
    if action == "clear":
        store.clear_completed()
        return ok("cleared completed tasks")
    raise ValueError(f"unknown action {action!r}")


def _recall(home: Path, args: dict[str, object]) -> ToolResult:
    from kraken.recall import MAX_HITS, search

    session = args.get("session")
    limit = args.get("limit")
    hits = search(
        home,
        str(args.get("query", "")),
        clock=SystemClock(),
        session=str(session) if isinstance(session, str) and session else None,
        limit=int(limit) if isinstance(limit, int) and not isinstance(limit, bool) and limit > 0 else MAX_HITS,
    )
    if not hits:
        return ok("no matches in past sessions")
    return ok("\n".join(hit.line() for hit in hits))


def _cron(home: Path, args: dict[str, object]) -> ToolResult:
    store = CronStore(home / "cron.json")
    action = str(args.get("action", ""))
    if action == "add":
        job = store.add(str(args.get("schedule", "")), str(args.get("command", "")))
        return ok(f"scheduled {job.id}: {store.crontab_line(job)}", {"id": job.id})
    if action == "list":
        jobs = store.jobs()
        if not jobs:
            return ok("no jobs scheduled")
        return ok("\n".join(f"{job.id} {store.crontab_line(job)}" for job in jobs))
    if action == "cancel":
        job = store.cancel(str(args.get("id", "")))
        return ok(f"cancelled {job.id}: {store.crontab_line(job)}")
    raise ValueError(f"unknown action {action!r}")


def _process(home: Path, args: dict[str, object]) -> ToolResult:
    registry = ProcessRegistry(home)
    action = str(args.get("action", ""))
    if action == "start":
        entry = registry.start(str(args.get("cmd", "")), cwd=str(args["cwd"]) if "cwd" in args else None)
        return ok(f"started {entry.id} (pid {entry.pid}); log: {entry.log}", {"id": entry.id, "pid": entry.pid})
    if action == "list":
        entries = registry.entries()
        if not entries:
            return ok("no processes started")
        return ok(
            "\n".join(
                f"{entry.id} pid {entry.pid} {registry.status(entry.id).state}: {entry.cmd}"
                for entry in entries
            )
        )
    if action == "poll":
        status = registry.status(str(args.get("id", "")))
        suffix = f" (exit {status.exit_code})" if status.exit_code is not None else ""
        return ok(f"{status.state}{suffix}")
    if action == "kill":
        entry = registry.kill(str(args.get("id", "")))
        return ok(f"killed {entry.id} (pid {entry.pid})")
    raise ValueError(f"unknown action {action!r}")


def _browser(home: Path, args: dict[str, object]) -> ToolResult:
    base = args.get("cdp_url")
    client = BrowserClient(str(base) if isinstance(base, str) and base else "http://127.0.0.1:9222")
    action = str(args.get("action", ""))
    if action == "tabs":
        tabs = client.tabs()
        if not tabs:
            return ok("no tabs")
        return ok("\n".join(f"{tab.get('id')} {tab.get('title', '')} {tab.get('url', '')}" for tab in tabs))
    if action == "open":
        tab = client.open(str(args.get("url", "")))
        return ok(f"opened {tab.get('id')}: {tab.get('url', '')}", {"id": str(tab.get("id", ""))})
    if action == "close":
        client.close(str(args.get("id", "")))
        return ok(f"closed {args.get('id')}")
    if action == "eval":
        tabs = client.tabs()
        tab_id = str(args.get("id", ""))
        eval_tab: dict[str, object] | None = None
        if tabs:
            eval_tab = next((held for held in tabs if str(held.get("id")) == tab_id), tabs[0])
        if eval_tab is None:
            raise BrowserError("browser: no tab to evaluate in")
        value = client.evaluate(eval_tab, str(args.get("expression", "")))
        return ok(str(value))
    raise ValueError(f"unknown action {action!r}")


_HANDLERS = {
    "knowledge": _knowledge,
    "memory": _memory,
    "skill_view": _skill_view,
    "skill_manage": _skill_manage,
    "web_search": _web_search,
    "web_extract": _web_extract,
    "fetch": _fetch,
    "todo": _todo,
    "cron": _cron,
    "recall": _recall,
    "process": _process,
    "browser": _browser,
}


def run_python_tool(
    name: str,
    arguments: dict[str, object],
    home: Path,
    delegate_fn: Callable[[str], str] | None = None,
) -> ToolResult:
    if name == "delegate":
        if delegate_fn is None:
            raise ToolNotWired(
                "delegate: no delegator is wired into this engine; "
                "delegation runs through the loop, not the tool adapter"
            )
        answer = delegate_fn(str(arguments.get("prompt", "")))
        return ok(answer if answer else "(the delegated turn produced no answer)")
    handler = _HANDLERS.get(name)
    if handler is None:
        return ToolResult(
            ok=False, text="", meta={}, error=f"{name}: no python implementation is registered"
        )
    try:
        return handler(Path(home), arguments)
    except (KeyError, ValueError, IndexError, SkillError, MemoryFullError, WebError, BrowserError) as error:
        return fail(name, error)
