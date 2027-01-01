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

import ast
import os
import subprocess
from concurrent.futures import ThreadPoolExecutor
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
    from kraken.skills import SKILL_STANDARD

    skill = SkillStore(home / "skills").view(str(args.get("name", "")))
    return ok(f"{skill.description}\n\n{SKILL_STANDARD}\n{skill.body}")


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


def _http(home: Path, args: dict[str, object]) -> ToolResult:
    from kraken.web import http_request

    raw_headers = args.get("headers")
    if raw_headers is not None:
        if not isinstance(raw_headers, dict) or not all(
            isinstance(key, str) and isinstance(value, str)
            for key, value in raw_headers.items()
        ):
            raise ValueError("http: headers must be an object of strings")
        headers = {str(key): str(value) for key, value in raw_headers.items()}
    else:
        headers = {}
    body = args.get("body")
    if body is not None and not isinstance(body, str):
        raise ValueError("http: body must be a string")
    timeout = args.get("timeout_s", 15)
    response = http_request(
        str(args.get("url", "")),
        method=str(args.get("method", "GET")),
        headers=headers,
        body=body if isinstance(body, str) else None,
        timeout_s=float(timeout) if isinstance(timeout, (int, float)) else 15.0,
    )
    header_rows = "\n".join(f"{key}: {value}" for key, value in response.headers.items())
    text = f"HTTP {response.status} {response.reason}"
    if header_rows:
        text += f"\n{header_rows}"
    if response.body:
        text += f"\n\n{response.body}"
    return ok(text, {"status": response.status})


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
        rank=args.get("rank") is True,
    )
    if not hits:
        return ok("no matches in past sessions")
    return ok("\n".join(hit.line() for hit in hits))


def _cron(home: Path, args: dict[str, object]) -> ToolResult:
    store = CronStore(home / "cron.json")
    action = str(args.get("action", ""))
    if action == "add":
        kind = str(args.get("kind") or "command")
        prompt = str(args.get("prompt") or "")
        job = store.add(
            str(args.get("schedule", "")),
            str(args.get("command", "")),
            kind=kind,
            prompt=prompt,
        )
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
        entry = registry.start(
            str(args.get("cmd", "")),
            cwd=str(args["cwd"]) if "cwd" in args else None,
            interactive=args.get("interactive") is True,
            pty_mode=args.get("pty") is True,
        )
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
    if action == "input":
        registry.send(
            str(args.get("id", "")),
            str(args.get("data", "")),
            newline=args.get("newline") is not False,
        )
        return ok(f"sent {len(str(args.get('data', '')))} bytes")
    if action == "log":
        raw_bytes = args.get("max_bytes")
        max_bytes = int(str(raw_bytes)) if isinstance(raw_bytes, (int, str)) and str(raw_bytes).isdigit() else 32_768
        text = registry.log_tail(str(args.get("id", "")), max_bytes=max_bytes)
        return ok(text or "(no output)")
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


def _resolve_path(workspace: Path, raw: object) -> Path:
    if not isinstance(raw, str) or not raw.strip():
        raise ValueError("path is required")
    root = workspace.expanduser().resolve()
    target = Path(raw).expanduser()
    if not target.is_absolute():
        target = root / target
    resolved = target.resolve()
    try:
        resolved.relative_to(root)
    except ValueError as error:
        raise ValueError(f"path escapes workspace: {raw}") from error
    return resolved


def _read_text(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8")
    except UnicodeDecodeError as error:
        raise ValueError(f"not a UTF-8 text file: {path.name}") from error


def _apply_patch(home: Path, args: dict[str, object], cwd: Path) -> ToolResult:
    """Apply several file edits atomically; validate everything before writing."""
    raw_edits = args.get("edits")
    if not isinstance(raw_edits, list) or not raw_edits:
        raise ValueError("apply_patch: edits must be a non-empty list")
    state: dict[Path, str | None] = {}
    original: dict[Path, str | None] = {}
    for index, item in enumerate(raw_edits):
        if not isinstance(item, dict):
            raise ValueError(f"apply_patch: edits[{index}] must be an object")
        path = _resolve_path(cwd, item.get("path"))
        if path not in state:
            original[path] = _read_text(path) if path.is_file() else None
            state[path] = original[path]
        current = state[path]
        create = item.get("create") is True
        delete = item.get("delete") is True
        if create and delete:
            raise ValueError(f"apply_patch: edits[{index}] cannot both create and delete")
        if create:
            if current is not None:
                raise ValueError(f"apply_patch: {item.get('path')!r} already exists")
            content = item.get("content")
            if not isinstance(content, str):
                raise ValueError(f"apply_patch: edits[{index}] create needs content")
            state[path] = content
            continue
        if delete:
            if current is None:
                raise ValueError(f"apply_patch: {item.get('path')!r} does not exist")
            state[path] = None
            continue
        old = item.get("old")
        new = item.get("new")
        if not isinstance(old, str) or not isinstance(new, str):
            raise ValueError(f"apply_patch: edits[{index}] needs old and new strings")
        if current is None:
            raise ValueError(f"apply_patch: {item.get('path')!r} does not exist")
        count = current.count(old)
        if count == 0:
            raise ValueError(f"apply_patch: old text not found in {item.get('path')!r}")
        replace_all = item.get("replace_all") is True
        if count > 1 and not replace_all:
            raise ValueError(
                f"apply_patch: old text occurs {count} times in {item.get('path')!r}; "
                "pass replace_all or make it unique"
            )
        state[path] = current.replace(old, new, -1 if replace_all else 1)

    changed = [path for path in state if state[path] != original[path]]
    if not changed:
        return ok("apply_patch: no changes")
    temporary: dict[Path, Path] = {}
    try:
        for path in changed:
            new_text = state[path]
            if new_text is None:
                continue
            path.parent.mkdir(parents=True, exist_ok=True)
            tmp = path.with_name(f".{path.name}.kraken.tmp.{os.getpid()}")
            tmp.write_text(new_text, encoding="utf-8")
            temporary[path] = tmp
        for path, tmp in temporary.items():
            os.replace(tmp, path)
        for path in changed:
            if state[path] is None:
                path.unlink(missing_ok=True)
    except OSError:
        for tmp in temporary.values():
            try:
                tmp.unlink(missing_ok=True)
            except OSError:
                pass
        raise
    names = ", ".join(str(path.relative_to(cwd.expanduser().resolve())) for path in changed)
    return ok(f"apply_patch: changed {len(changed)} file(s): {names}")


def _sqlite(home: Path, args: dict[str, object], cwd: Path) -> ToolResult:
    import sqlite3

    raw_path = args.get("path")
    if not isinstance(raw_path, str) or not raw_path:
        raise ValueError("sqlite: path is required")
    path = _resolve_path(cwd, raw_path)
    query = args.get("query")
    if not isinstance(query, str) or not query.strip():
        raise ValueError("sqlite: query is required")
    raw_params = args.get("params", [])
    if not isinstance(raw_params, list):
        raise ValueError("sqlite: params must be a list")
    params = [item for item in raw_params if isinstance(item, (str, int, float, type(None)))]
    if len(params) != len(raw_params):
        raise ValueError("sqlite: params must be strings, numbers, or null")
    raw_limit = args.get("limit", 200)
    limit = raw_limit if isinstance(raw_limit, int) and not isinstance(raw_limit, bool) else 200
    limit = max(1, min(limit, 1000))
    try:
        connection = sqlite3.connect(path)
        try:
            cursor = connection.execute(query, params)
            if cursor.description is not None:
                columns = [str(column[0]) for column in cursor.description]
                rows = cursor.fetchmany(limit)
                lines = ["\t".join(columns)]
                lines.extend("\t".join(str(value) for value in row) for row in rows)
                return ok("\n".join(lines), {"rows": len(rows)})
            connection.commit()
            changed = cursor.rowcount if cursor.rowcount is not None else 0
            return ok(f"ok ({changed} rows affected)", {"rows": changed})
        finally:
            connection.close()
    except sqlite3.Error as error:
        raise ValueError(f"sqlite: {error}") from error


def _git(cwd: Path, argv: list[str]) -> str:
    done = subprocess.run(
        ["git", "-C", str(cwd), *argv],
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    if done.returncode != 0:
        detail = (done.stderr or done.stdout).strip() or f"git exited {done.returncode}"
        raise ValueError(detail)
    return done.stdout.strip()


def _git_status(home: Path, args: dict[str, object], cwd: Path) -> ToolResult:
    text = _git(cwd, ["status", "--short", "--branch"])
    return ok(text or "clean")


def _git_diff(home: Path, args: dict[str, object], cwd: Path) -> ToolResult:
    argv = ["diff"]
    if args.get("staged") is True:
        argv.append("--cached")
    raw_path = args.get("path")
    if isinstance(raw_path, str) and raw_path.strip():
        path = _resolve_path(cwd, raw_path)
        try:
            argv.append(str(path.relative_to(cwd.expanduser().resolve())))
        except ValueError:
            argv.append(raw_path)
    text = _git(cwd, argv)
    return ok(text or "(no diff)")


def _git_commit(home: Path, args: dict[str, object], cwd: Path) -> ToolResult:
    message = args.get("message")
    if not isinstance(message, str) or not message.strip():
        raise ValueError("git_commit: message is required")
    if args.get("stage_all") is True:
        _git(cwd, ["add", "-A"])
    text = _git(cwd, ["commit", "-m", message.strip()])
    return ok(text)


def _repo_map(home: Path, args: dict[str, object], cwd: Path) -> ToolResult:
    limit = args.get("limit")
    limit_n = int(limit) if isinstance(limit, (int, str)) and str(limit).isdigit() else 200
    skip_dirs = {".git", ".venv", "node_modules", "__pycache__", ".pytest_cache", "target", "dist", "build"}
    files: list[Path] = []
    root = cwd.expanduser().resolve()
    for current, dirs, names in os.walk(root):
        dirs[:] = sorted(d for d in dirs if d not in skip_dirs and not d.startswith("."))
        for name in sorted(names):
            if name.startswith("."):
                continue
            files.append(Path(current) / name)
            if len(files) >= limit_n:
                break
        if len(files) >= limit_n:
            break
    lines: list[str] = []
    for path in files:
        rel = path.relative_to(root)
        try:
            text = path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        lines.append(f"{rel} ({len(text.splitlines())} lines)")
        symbols: list[str] = []
        if path.suffix == ".py":
            try:
                tree = ast.parse(text)
                symbols = [
                    node.name
                    for node in tree.body
                    if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))
                ]
            except SyntaxError:
                symbols = []
        if symbols:
            lines.append("  " + ", ".join(symbols[:12]))
    return ok("\n".join(lines) if lines else "no files")


_WORKSPACE_HANDLERS: dict[str, Callable[[Path, dict[str, object], Path], ToolResult]] = {
    "apply_patch": _apply_patch,
    "git_status": _git_status,
    "git_diff": _git_diff,
    "git_commit": _git_commit,
    "repo_map": _repo_map,
    "sqlite": _sqlite,
}


def _tool_search(home: Path, args: dict[str, object]) -> ToolResult:
    from kraken.tools import search_tools

    query = str(args.get("query") or "").strip()
    if not query:
        return fail("tool_search", ValueError("tool_search: query is required"))
    raw_limit = args.get("limit", 8)
    try:
        limit = max(1, min(20, int(str(raw_limit))))
    except ValueError:
        limit = 8
    matches = search_tools(query, limit)
    if not matches:
        return ok("tool_search: no tool matches that query", {"tools": []})
    lines = [f"{spec.name}: {spec.description}" for spec in matches]
    return ok("\n".join(lines), {"tools": [spec.name for spec in matches]})


_HANDLERS = {
    "knowledge": _knowledge,
    "memory": _memory,
    "skill_view": _skill_view,
    "skill_manage": _skill_manage,
    "web_search": _web_search,
    "web_extract": _web_extract,
    "fetch": _fetch,
    "http": _http,
    "todo": _todo,
    "cron": _cron,
    "recall": _recall,
    "process": _process,
    "browser": _browser,
    "tool_search": _tool_search,
}


def run_python_tool(
    name: str,
    arguments: dict[str, object],
    home: Path,
    delegate_fn: Callable[..., str] | None = None,
    cwd: Path | None = None,
    ask_fn: Callable[..., str | None] | None = None,
) -> ToolResult:
    if name == "clarify":
        if ask_fn is None:
            raise ToolNotWired(
                "clarify: no asker is wired into this engine; "
                "questions run through the wire server, not the tool adapter"
            )
        question = str(arguments.get("question", "")).strip()
        if question == "":
            return fail(name, ValueError("clarify: question is required"))
        raw_choices = arguments.get("choices")
        choices = (
            [str(item) for item in raw_choices if isinstance(item, str)]
            if isinstance(raw_choices, list)
            else []
        )
        secret = arguments.get("secret") is True
        answer = ask_fn(question, choices=choices, secret=secret)
        return ok(answer if answer else "(the person gave no answer)")
    if name == "delegate":
        if delegate_fn is None:
            raise ToolNotWired(
                "delegate: no delegator is wired into this engine; "
                "delegation runs through the loop, not the tool adapter"
            )
        prompt = str(arguments.get("prompt", ""))
        model = str(arguments.get("model") or "").strip()
        answer = delegate_fn(prompt, model=model) if model else delegate_fn(prompt)
        return ok(answer if answer else "(the delegated turn produced no answer)")
    if name == "delegate_parallel":
        if delegate_fn is None:
            raise ToolNotWired(
                "delegate_parallel: no delegator is wired into this engine"
            )
        raw_prompts = arguments.get("prompts")
        if not isinstance(raw_prompts, list) or not all(
            isinstance(item, str) for item in raw_prompts
        ):
            return fail(name, ValueError("delegate_parallel: prompts must be a list of strings"))
        prompts = [item for item in raw_prompts if item.strip()]
        if not prompts:
            return fail(name, ValueError("delegate_parallel: at least one prompt is required"))
        workers = min(4, len(prompts))
        model = str(arguments.get("model") or "").strip()
        runner = (lambda item: delegate_fn(item, model=model)) if model else delegate_fn
        with ThreadPoolExecutor(max_workers=workers) as pool:
            answers = list(pool.map(runner, prompts))
        text = "\n\n".join(
            f"[{index + 1}] {answer or '(no answer)'}" for index, answer in enumerate(answers)
        )
        return ok(text, {"answers": len(answers)})
    handler = _HANDLERS.get(name)
    if handler is None:
        workspace_handler = _WORKSPACE_HANDLERS.get(name)
        if workspace_handler is None:
            return ToolResult(
                ok=False,
                text="",
                meta={},
                error=f"{name}: no python implementation is registered",
            )
        try:
            return workspace_handler(Path(home), arguments, cwd or Path.cwd())
        except (KeyError, ValueError, IndexError, SkillError, MemoryFullError, WebError, BrowserError) as error:
            return fail(name, error)
    try:
        return handler(Path(home), arguments)
    except (KeyError, ValueError, IndexError, SkillError, MemoryFullError, WebError, BrowserError) as error:
        return fail(name, error)
