"""Python tool implementations: the tier-3 tools (docs/06-tools.md).

These tools manipulate engine state -- claims, memory, skills -- so they
run in the engine process rather than in the tools binary, and their
declarations say `impl="python"`. This module is only the adapter: it
turns tool arguments into calls on the domain stores rooted at the engine
home, and domain errors into tool failures with the reason attached. A
tool failure is data for the model, not an exception in the loop.

It also holds the tier-1 fallback for `read`, `write` and `list`. The plan
says the engine still works on a machine where the Rust binary was never
built; without this, the binary's absence turned every file tool into a
skip. The fallback mirrors the binary's output shape (same truncation, same
messages) because the model reads one or the other and must not have to
learn two dialects.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Callable

from kraken.browser import BrowserClient, BrowserError
from kraken.clock import SystemClock
from kraken.cron import CronStore
from kraken.knowledge import KnowledgeStore
from kraken.memory import MemoryFullError, MemoryStore
from kraken.processes import ProcessRegistry
from kraken.skills import SkillError, SkillStore
from kraken.todo import TodoStore
from kraken.toolproc import ToolResult
from kraken.web import SEARCH_ENDPOINT, WebError, extract_text, fetch_url, search


class ToolNotWired(RuntimeError):
    """A python tool whose engine wiring is absent (e.g. no delegator).

    Distinct from a tool failure: nothing ran, so the harness records it
    the way it records a missing binary, not as a result the tool gave.
    """


def _ok(text: str, meta: dict[str, object] | None = None) -> ToolResult:
    return ToolResult(ok=True, text=text, meta=meta or {}, error=None)


def _fail(name: str, error: Exception) -> ToolResult:
    return ToolResult(ok=False, text="", meta={}, error=f"{name}: {error}")


# Tools whose implementation exists in Python for the case where the binary is
# missing. Only these fall back; a missing binary for anything else is still a
# skip, because pretending a shell ran would be a lie.
PYTHON_FALLBACK = frozenset({"read", "write", "list"})

# Mirrors tools-rs/crates/cli/src/contract.rs. Kept as literals rather than read
# from the Rust source: the fallback must work on a machine with no source tree.
DEFAULT_LIMIT = 32 * 1024
READ_CEILING = 4 * 1024 * 1024


def truncate_middle(text: str, limit: int = DEFAULT_LIMIT) -> tuple[str, bool]:
    """Cut to roughly `limit` bytes, keeping head and tail (contract.rs).

    Head-only loses the last lines, and the last lines of a long output are
    usually the interesting ones. The cut lands on a character boundary: slicing
    raw bytes splits a multi-byte character and the caller then holds text that
    is not valid UTF-8.
    """
    raw = text.encode("utf-8")
    size = len(raw)
    if size <= limit:
        return text, False

    marker_budget = 48
    keep = max(0, limit - marker_budget)
    head_target = keep * 2 // 3
    tail_target = keep - head_target

    head_end = _floor_boundary(raw, head_target)
    tail_start = _ceil_boundary(raw, size - tail_target)
    dropped = max(0, tail_start - head_end)
    head = raw[:head_end].decode("utf-8")
    tail = raw[tail_start:].decode("utf-8")
    marker = f"\n\u2026 [truncated {dropped} bytes] \u2026\n"
    return f"{head}{marker}{tail}", True


def _floor_boundary(raw: bytes, index: int) -> int:
    at = min(index, len(raw))
    while at > 0 and at < len(raw) and raw[at] & 0xC0 == 0x80:
        at -= 1
    return at


def _ceil_boundary(raw: bytes, index: int) -> int:
    at = min(index, len(raw))
    while at < len(raw) and raw[at] & 0xC0 == 0x80:
        at += 1
    return at


def _read(home: Path, args: dict[str, object]) -> ToolResult:
    path = args.get("path")
    if not isinstance(path, str) or not path:
        raise ValueError("read: path is required")
    offset = int(str(args.get("offset", 0) or 0))
    if offset < 0:
        raise ValueError("read: offset must be zero or greater")
    limit = args.get("limit")
    limit = int(str(limit)) if limit is not None else DEFAULT_LIMIT
    if limit < 1:
        raise ValueError("read: limit must be at least 1")
    ceiling = args.get("max_bytes")
    ceiling = int(str(ceiling)) if ceiling is not None else READ_CEILING

    with open(path, "rb") as handle:
        if offset:
            handle.seek(offset)
        # One byte over the ceiling is enough to know it was cut.
        buffer = handle.read(ceiling + 1)

    beyond_ceiling = len(buffer) > ceiling
    text, truncated = truncate_middle(buffer.decode("utf-8", errors="replace"), limit)
    if beyond_ceiling:
        text += (
            f"\n[read stopped at the {ceiling} byte ceiling for this call; "
            "pass offset to continue]"
        )
    return _ok(
        text,
        {
            "bytes": len(buffer),
            "truncated": truncated or beyond_ceiling,
            "impl": "python-fallback",
        },
    )


def _write(home: Path, args: dict[str, object]) -> ToolResult:
    path_text = args.get("path")
    if not isinstance(path_text, str) or not path_text:
        raise ValueError("write: path is required")
    content = args.get("content")
    if not isinstance(content, str):
        raise ValueError("write: content must be a string")
    path = Path(path_text)

    if args.get("create_parents"):
        parent = path.parent
        if str(parent) not in ("", "."):
            parent.mkdir(parents=True, exist_ok=True)

    # Same commit point as the Rust tool: write beside the target and rename,
    # so a crash mid-write leaves the old file intact instead of empty.
    temporary = path.with_name(path.name + ".kraken-tmp")
    data = content.encode("utf-8")
    try:
        temporary.write_bytes(data)
        os.replace(temporary, path)
    except OSError:
        try:
            temporary.unlink()
        except OSError:
            pass
        raise

    return _ok(
        f"wrote {len(data)} bytes to {path_text}",
        {"bytes": len(data), "truncated": False, "impl": "python-fallback"},
    )


def _list(home: Path, args: dict[str, object]) -> ToolResult:
    raw_path = args.get("path")
    root = Path(raw_path) if isinstance(raw_path, str) and raw_path else Path(".")
    recursive = bool(args.get("recursive", False))
    limit = args.get("limit")
    limit = int(str(limit)) if limit is not None else DEFAULT_LIMIT

    lines: list[str] = []
    if recursive:
        _collect(root, root, lines, set())
    else:
        try:
            entries = list(os.scandir(root))
        except OSError as error:
            raise ValueError(f"{root}: {error.strerror or error}") from error
        for entry in entries:
            lines.append(_describe(entry, root))

    lines.sort()
    joined = "\n".join(lines)
    text, truncated = truncate_middle(joined, limit)
    return _ok(
        text,
        {
            "bytes": len(joined.encode("utf-8")),
            "truncated": truncated,
            "impl": "python-fallback",
        },
    )


def _collect(root: Path, directory: Path, lines: list[str], seen: set[str]) -> None:
    """Recursive listing, with a visited set so a symlink loop cannot hang.

    The Rust tool recurses into symlinked directories without a guard; a cycle
    there never terminates. The fallback is the path taken on a machine that
    already has less working, so it does not reproduce that failure.
    """
    try:
        marker = str(directory.resolve())
    except OSError:
        marker = ""
    if marker:
        if marker in seen:
            return
        seen.add(marker)

    try:
        entries = list(os.scandir(directory))
    except OSError as error:
        lines.append(f"{directory}: {error}")
        return
    for entry in entries:
        lines.append(_describe(entry, root))
        try:
            descend = entry.is_dir(follow_symlinks=True)
        except OSError:
            descend = False
        if descend:
            _collect(root, Path(entry.path), lines, seen)


def _describe(entry: os.DirEntry[str], root: Path) -> str:
    path = Path(entry.path)
    try:
        relative = path.relative_to(root)
    except ValueError:
        relative = path
    try:
        if entry.is_dir(follow_symlinks=True):
            kind = "dir "
        elif entry.is_symlink():
            kind = "link"
        else:
            kind = "file"
    except OSError:
        kind = "file"
    try:
        size = entry.stat(follow_symlinks=False).st_size
    except OSError:
        size = 0
    return f"{kind} {size:>10} {relative}"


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


def _web_search(home: Path, args: dict[str, object]) -> ToolResult:
    endpoint = args.get("endpoint")
    found = search(
        str(args.get("query", "")),
        endpoint=str(endpoint) if isinstance(endpoint, str) and endpoint else SEARCH_ENDPOINT,
    )
    if not found:
        return _ok("no results")
    return _ok("\n".join(f"{title}\n  {url}" for title, url in found))


def _web_extract(home: Path, args: dict[str, object]) -> ToolResult:
    return _ok(extract_text(str(args.get("url", ""))))


def _fetch(home: Path, args: dict[str, object]) -> ToolResult:
    return _ok(fetch_url(str(args.get("url", ""))))


def _todo(home: Path, args: dict[str, object]) -> ToolResult:
    store = TodoStore(home / "todo.json")
    action = str(args.get("action", ""))
    if action == "add":
        item = store.add(str(args.get("text", "")))
        return _ok(f"added {item.id}: {item.text}", {"id": item.id})
    if action == "list":
        items = store.items()
        if not items:
            return _ok("no tasks")
        return _ok("\n".join(f"[{'x' if item.done else ' '}] {item.id} {item.text}" for item in items))
    if action == "done":
        item = store.complete(str(args.get("id", "")))
        return _ok(f"done: {item.text}")
    if action == "clear":
        store.clear_completed()
        return _ok("cleared completed tasks")
    raise ValueError(f"unknown action {action!r}")


def _cron(home: Path, args: dict[str, object]) -> ToolResult:
    store = CronStore(home / "cron.json")
    action = str(args.get("action", ""))
    if action == "add":
        job = store.add(str(args.get("schedule", "")), str(args.get("command", "")))
        return _ok(f"scheduled {job.id}: {store.crontab_line(job)}", {"id": job.id})
    if action == "list":
        jobs = store.jobs()
        if not jobs:
            return _ok("no jobs scheduled")
        return _ok("\n".join(f"{job.id} {store.crontab_line(job)}" for job in jobs))
    if action == "cancel":
        job = store.cancel(str(args.get("id", "")))
        return _ok(f"cancelled {job.id}: {store.crontab_line(job)}")
    raise ValueError(f"unknown action {action!r}")


def _process(home: Path, args: dict[str, object]) -> ToolResult:
    registry = ProcessRegistry(home)
    action = str(args.get("action", ""))
    if action == "start":
        entry = registry.start(str(args.get("cmd", "")), cwd=str(args["cwd"]) if "cwd" in args else None)
        return _ok(f"started {entry.id} (pid {entry.pid}); log: {entry.log}", {"id": entry.id, "pid": entry.pid})
    if action == "list":
        entries = registry.entries()
        if not entries:
            return _ok("no processes started")
        return _ok(
            "\n".join(
                f"{entry.id} pid {entry.pid} {registry.status(entry.id).state}: {entry.cmd}"
                for entry in entries
            )
        )
    if action == "poll":
        status = registry.status(str(args.get("id", "")))
        suffix = f" (exit {status.exit_code})" if status.exit_code is not None else ""
        return _ok(f"{status.state}{suffix}")
    if action == "kill":
        entry = registry.kill(str(args.get("id", "")))
        return _ok(f"killed {entry.id} (pid {entry.pid})")
    raise ValueError(f"unknown action {action!r}")


def _browser(home: Path, args: dict[str, object]) -> ToolResult:
    base = args.get("cdp_url")
    client = BrowserClient(str(base) if isinstance(base, str) and base else "http://127.0.0.1:9222")
    action = str(args.get("action", ""))
    if action == "tabs":
        tabs = client.tabs()
        if not tabs:
            return _ok("no tabs")
        return _ok("\n".join(f"{tab.get('id')} {tab.get('title', '')} {tab.get('url', '')}" for tab in tabs))
    if action == "open":
        tab = client.open(str(args.get("url", "")))
        return _ok(f"opened {tab.get('id')}: {tab.get('url', '')}", {"id": str(tab.get("id", ""))})
    if action == "close":
        client.close(str(args.get("id", "")))
        return _ok(f"closed {args.get('id')}")
    if action == "eval":
        tabs = client.tabs()
        tab_id = str(args.get("id", ""))
        tab = next((held for held in tabs if str(held.get("id")) == tab_id), tabs[0] if tabs else None)
        if tab is None:
            raise BrowserError("browser: no tab to evaluate in")
        value = client.evaluate(tab, str(args.get("expression", "")))
        return _ok(str(value))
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
    "process": _process,
    "browser": _browser,
}

# Handlers that run when the binary is absent, not declarations with impl
# "python". Kept apart so a Python tool and a fallback cannot be confused for
# one another by `run_python_tool`.
_FALLBACKS = {
    "read": _read,
    "write": _write,
    "list": _list,
}


def run_fallback(name: str, arguments: dict[str, object]) -> ToolResult:
    """Run a file tool in-process, for a machine without the binary.

    Called only for a name in `PYTHON_FALLBACK`; anything else stays a skip.
    Errors become `ok=False` results with the reason, the same contract the
    binary uses, because the model reads both.
    """
    handler = _FALLBACKS.get(name)
    if handler is None:
        raise ToolNotWired(f"{name}: no python fallback exists for this tool")
    try:
        return handler(Path("."), arguments)
    except (OSError, ValueError, TypeError, RecursionError) as error:
        return _fail(name, error)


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
        return _ok(answer if answer else "(the delegated turn produced no answer)")
    handler = _HANDLERS.get(name)
    if handler is None:
        return ToolResult(
            ok=False, text="", meta={}, error=f"{name}: no python implementation is registered"
        )
    try:
        return handler(Path(home), arguments)
    except (KeyError, ValueError, IndexError, SkillError, MemoryFullError, WebError, BrowserError) as error:
        return _fail(name, error)
