"""CLI entry point, and the one rule that shapes it: `replay` is read-only.

"Always read-only" is a claim that has to be enforced structurally, not by a
comment. If `replay` shared an import path with the engine, a future refactor
would let a journal replay execute the shell commands it contains -- the exact
inverse of what a forensic tool is for. So `replay` is a separate module that
imports the journal and nothing that can execute.

`--stdio` is the wire server: one session, requests on stdin, events on stdout.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path
from typing import Sequence

from kraken import __version__
from kraken.clock import SystemClock
from kraken.config import ConfigError, config_home, load_config
from kraken.journal import GENESIS, Journal, JournalError
from kraken.session import SESSION_ID, SessionStore

EXIT_OK = 0
EXIT_FAILED = 1
EXIT_BAD_CALL = 2


def sessions_root(home: Path) -> Path:
    return Path(home) / "sessions"


def _home(args: argparse.Namespace) -> Path:
    """The home every subcommand reads: --home when given, KRAKEN_HOME otherwise.

    One resolver, because the flag is global and a subcommand that reads only
    the environment silently diagnoses or edits a different home than the one
    on the command line.
    """
    value = getattr(args, "home", None)
    return Path(value) if value else config_home()


def run_sessions(args: argparse.Namespace) -> int:
    root = sessions_root(_home(args))
    store = SessionStore(root, SystemClock())
    rows = store.rows(include_deleted=bool(getattr(args, "all", False)))
    if not args.json:
        if not rows:
            print("no sessions")
            return EXIT_OK
        for row in rows:
            if row["broken"] != -1:
                print(f"BROKEN {row['id']} at record {row['broken']}")
                continue
            marker = " (deleted)" if row["deleted"] else ""
            print(f"{row['id']}  {row['label']}  turns={row['turns']}{marker}")
    else:
        print(json.dumps(rows, ensure_ascii=False))
    return EXIT_FAILED if any(row["broken"] != -1 for row in rows) else EXIT_OK


def _anchor_state(
    home: Path, session: str, records: list, signers: Path, principal: str
) -> tuple[str, str]:
    """Compare a written anchor with the chain, then check its signature.

    The head comparison is what catches a full re-hash: the chain itself
    verifies after every record is rewritten, and only the signed head that
    was written earlier disagrees with it.
    """
    from kraken.anchor import AnchorError, read_anchor, verify as verify_anchor

    try:
        anchor = read_anchor(home, session)
    except AnchorError as error:
        return ("unreadable", str(error))
    if anchor is None:
        return ("none", "no anchor written")
    if anchor.count > len(records):
        return (
            "head-mismatch",
            f"anchor count {anchor.count} exceeds {len(records)} record(s)",
        )
    written = records[anchor.count - 1].hash if anchor.count else GENESIS
    if written != anchor.head:
        return (
            "head-mismatch",
            f"record {anchor.count - 1} ends at {written[:12]}, anchor says {anchor.head[:12]}",
        )
    if not signers.exists():
        # Without the signer list the head still matches; the signature cannot
        # be checked, and saying "ok" would claim it was.
        return ("ok", f"signature unverified: no allowed_signers at {signers}")
    if not verify_anchor(anchor, signers, principal=principal):
        return ("bad-signature", f"signature does not verify against {signers}")
    return ("ok", f"count={anchor.count} head={anchor.head[:12]}")


def run_verify(args: argparse.Namespace) -> int:
    home = _home(args)
    root = sessions_root(home)
    target = args.session
    anchor_home = home
    if target is None:
        journals = sorted(root.glob("*.ndjson")) if root.exists() else []
    elif (
        Path(target).expanduser().exists()
        and (Path(target).expanduser().is_dir() or Path(target).suffix == ".ndjson")
    ):
        candidate = Path(target).expanduser()
        if candidate.is_dir():
            journals = sorted(candidate.glob("*.ndjson"))
            anchor_home = candidate if (candidate / "anchors").is_dir() else candidate.parent
        else:
            journals = [candidate]
            parent = candidate.parent
            anchor_home = parent if (parent / "anchors").is_dir() else parent.parent
    else:
        if not SESSION_ID.match(target):
            print(f"verify: invalid session id {target!r}", file=sys.stderr)
            return EXIT_BAD_CALL
        journals = [root / f"{target}.ndjson"]
    signers = Path(args.signers).expanduser()
    principal = args.principal

    results: list[dict[str, object]] = []
    for path in journals:
        if not path.exists():
            results.append(
                {"session": path.stem, "intact": False, "broken": -1, "anchor": "none"}
            )
            continue
        journal = Journal(path, SystemClock(), session=path.stem)
        intact, broken = journal.verify()
        row: dict[str, object] = {"session": path.stem, "intact": intact, "broken": broken}
        if not intact:
            # The reader's own words are the useful part: "schema 2, this build
            # reads schema 1" says what to do, an index alone does not.
            try:
                journal.read_all()
            except JournalError as error:
                row["error"] = str(error)
        if intact:
            state, detail = _anchor_state(
                anchor_home, path.stem, journal.read_all(), signers, principal
            )
            row["anchor"] = state
            row["anchor_detail"] = detail
        results.append(row)

    if args.json:
        print(json.dumps(results, ensure_ascii=False))
    else:
        if not results:
            print("no journals")
        for row in results:
            if not row["intact"]:
                # The broken index is the point. "corrupt" with no number sends
                # the reader hunting through the file by hand.
                reason = str(row.get("error", ""))
                suffix = f": {reason}" if reason else ""
                print(f"BROKEN {row['session']} at record {row['broken']}{suffix}")
                continue
            state = str(row.get("anchor", "none"))
            detail = str(row.get("anchor_detail", ""))
            if state == "none":
                print(f"ok    {row['session']}")
            elif state == "ok":
                print(f"ok    {row['session']}  anchor=ok ({detail})")
            else:
                print(f"ANCHOR {row['session']} {state}: {detail}")

    failed = any(not row["intact"] for row in results)
    failed = failed or any(
        str(row.get("anchor", "none")) in {"head-mismatch", "bad-signature", "unreadable"}
        for row in results
    )
    return EXIT_FAILED if failed else EXIT_OK


def run_identity(args: argparse.Namespace) -> int:
    from kraken.identity import IdentityError
    from kraken.prompt import identity_for

    try:
        config = load_config(_home(args) / "config.toml")
        identity = identity_for(config)
    except (ConfigError, IdentityError) as exc:
        if args.json:
            print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False))
        else:
            print(f"identity unavailable: {exc}", file=sys.stderr)
        return EXIT_FAILED

    if args.json:
        print(
            json.dumps(
                {"ok": True, "path": str(identity.path), "pin": identity.pin},
                ensure_ascii=False,
            )
        )
    else:
        print(f"{identity.path} pin={identity.pin}")
    return EXIT_OK


def run_doctor(args: argparse.Namespace) -> int:
    from kraken.doctor import run as doctor_run

    root = Path.cwd()
    # --home names the Kraken home for every other subcommand; the doctor
    # reads its config and journals there too, or it would diagnose the
    # default home while `sessions` lists another one.
    home = Path(args.home) if getattr(args, "home", None) else None
    report = doctor_run(root, home=home, probe=bool(getattr(args, "probe", False)))
    if args.json:
        print(
            json.dumps(
                {
                    "checks": [
                        {"name": c.name, "status": c.status, "detail": c.detail}
                        for c in report.checks
                    ],
                    "fatal": report.fatal,
                },
                ensure_ascii=False,
            )
        )
    else:
        print(report.render())
    return EXIT_FAILED if report.fatal else EXIT_OK


def run_knowledge(args: argparse.Namespace) -> int:
    """List live claims, or retract one by id. The store is the same file the
    engine reads at prompt time, so a retracted claim stops reaching the model."""
    from kraken.knowledge import KnowledgeStore

    store = KnowledgeStore(_home(args) / "knowledge.json", SystemClock())
    if args.retract is not None:
        try:
            claim = store.retract(args.retract, args.reason or "")
        except KeyError as error:
            print(str(error), file=sys.stderr)
            return EXIT_BAD_CALL
        if args.json:
            print(json.dumps(claim.to_dict(), ensure_ascii=False))
        else:
            print(f"retracted {claim.id}")
        return EXIT_OK

    claims = store.all_claims() if args.all else store.query()
    if args.json:
        print(json.dumps([claim.to_dict() for claim in claims], ensure_ascii=False))
        return EXIT_OK
    if not claims:
        print("no claims")
        return EXIT_OK
    for claim in claims:
        suffix = "" if claim.state == "live" else f"  [{claim.state}]"
        print(f"{claim.id}  {claim.text}{suffix}")
    return EXIT_OK


def run_untaint(args: argparse.Namespace) -> int:
    """Clear the taint flag for a session by appending `taint.clear`.

    The running client clears the flag through the wire; this is the same
    decision made offline, for a session whose engine is not running. The
    record is the whole point: the next engine start rebuilds taint from the
    journal, so a clear that is not written down did not happen.
    """
    home = _home(args)
    root = sessions_root(home)
    store = SessionStore(root, SystemClock())
    session = args.session
    if session is None:
        ids = store.session_ids()
        if not ids:
            print("untaint: no sessions", file=sys.stderr)
            return EXIT_FAILED
        session = ids[-1]
    if not SESSION_ID.match(session):
        print(f"untaint: invalid session id {session!r}", file=sys.stderr)
        return EXIT_BAD_CALL
    path = root / f"{session}.ndjson"
    if not path.exists():
        print(f"untaint: no journal for {session}", file=sys.stderr)
        return EXIT_FAILED
    journal = Journal(path, SystemClock(), session=session)
    try:
        journal.append("taint.clear", {})
    except JournalError as error:
        print(f"untaint: {error}", file=sys.stderr)
        return EXIT_FAILED
    if args.json:
        print(json.dumps({"session": session, "tainted": False}))
    else:
        print(f"taint: off ({session})")
    return EXIT_OK


def _usage_row(path: Path) -> dict[str, object]:
    """Token and tool-call totals from one journal's turn.end records."""
    journal = Journal(path, SystemClock(), session=path.stem)
    intact, broken = journal.verify()
    if not intact:
        return {"session": path.stem, "broken": broken}
    tokens = 0
    turns = 0
    tool_calls = 0
    for record in journal.read_all():
        if record.kind != "turn.end":
            continue
        turns += 1
        for key, total in (("tokens", "tokens"), ("tool_calls", "tool_calls")):
            value = record.payload.get(key)
            # bool is an int in Python; a true/false here is a malformed record,
            # not a count of one.
            if isinstance(value, int) and not isinstance(value, bool):
                if total == "tokens":
                    tokens += value
                else:
                    tool_calls += value
    return {"session": path.stem, "tokens": tokens, "turns": turns, "tool_calls": tool_calls}


def run_usage(args: argparse.Namespace) -> int:
    home = _home(args)
    root = sessions_root(home)
    if args.session is not None:
        if not SESSION_ID.match(args.session):
            print(f"usage: invalid session id {args.session!r}", file=sys.stderr)
            return EXIT_BAD_CALL
        paths = [root / f"{args.session}.ndjson"]
    else:
        paths = sorted(root.glob("*.ndjson")) if root.exists() else []

    rows: list[dict[str, object]] = []
    for path in paths:
        if not path.exists():
            rows.append({"session": path.stem, "missing": True})
            continue
        rows.append(_usage_row(path))

    total = {"tokens": 0, "turns": 0, "tool_calls": 0}
    for row in rows:
        for key in total:
            value = row.get(key)
            if isinstance(value, int):
                total[key] += value

    if args.json:
        print(json.dumps({"sessions": rows, "total": total}, ensure_ascii=False))
    elif not rows:
        print("no sessions")
    else:
        for row in rows:
            if "broken" in row:
                print(f"BROKEN {row['session']} at record {row['broken']}")
            elif "missing" in row:
                print(f"missing {row['session']}")
            else:
                print(
                    f"{row['session']}  tokens={row['tokens']}  turns={row['turns']}  "
                    f"tool_calls={row['tool_calls']}"
                )
        print(
            f"total  tokens={total['tokens']}  turns={total['turns']}  "
            f"tool_calls={total['tool_calls']}"
        )

    failed = any("broken" in row or "missing" in row for row in rows)
    return EXIT_FAILED if failed else EXIT_OK


def run_config(args: argparse.Namespace) -> int:
    try:
        config = load_config(_home(args) / "config.toml")
    except ConfigError as exc:
        print(f"config error: {exc}", file=sys.stderr)
        return EXIT_FAILED
    values = {key: value for key, value in config.values.items() if key != "provider.api_key"}
    if args.json:
        print(json.dumps(values, ensure_ascii=False, sort_keys=True))
    else:
        for key in sorted(values):
            print(f"{key}: {values[key]}")
    return EXIT_OK


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="kraken", description="Kraken agent engine")
    parser.add_argument("--version", action="version", version=f"kraken {__version__}")
    parser.add_argument("--home", default=None, help="override the Kraken home directory")
    # Not a subcommand: --stdio replaces the command line entirely with a wire
    # session, so a client can spawn `kraken --stdio` and speak NDJSON at it.
    parser.add_argument(
        "--stdio",
        nargs="?",
        const="stdio",
        default=None,
        metavar="SESSION",
        help="serve one wire session on stdin/stdout",
    )
    parser.add_argument(
        "--wild",
        action="store_true",
        help="never ask for approval in this invocation (harness.approval=wild)",
    )

    sub = parser.add_subparsers(dest="command", required=False)

    gateway = sub.add_parser("gateway", help="serve the JSON-RPC TUI gateway on stdin/stdout")
    gateway.add_argument("--session", default="stdio")
    gateway.add_argument("--home", default=None)
    gateway.set_defaults(func=run_gateway)

    fork = sub.add_parser("fork", help="new session from a prefix of another session")
    fork.add_argument("session")
    fork.add_argument("--turns", type=int, default=None, help="keep only the first N finished turns")
    fork.add_argument("--json", action="store_true")
    fork.set_defaults(func=run_fork)

    sessions = sub.add_parser("sessions", help="list sessions")
    sessions.add_argument("--json", action="store_true")
    sessions.add_argument(
        "--all", action="store_true", help="include sessions that were deleted"
    )
    sessions.set_defaults(func=run_sessions)

    verify = sub.add_parser("verify", help="check journal hash chains and anchors")
    verify.add_argument("session", nargs="?", default=None)
    verify.add_argument("--json", action="store_true")
    verify.add_argument("--signers", default="~/.ssh/allowed_signers")
    verify.add_argument("--principal", default="op")
    verify.set_defaults(func=run_verify)

    identity = sub.add_parser("identity", help="show the pinned identity")
    identity.add_argument("--json", action="store_true")
    identity.set_defaults(func=run_identity)

    doctor = sub.add_parser("doctor", help="report platform and wiring state")
    doctor.add_argument("--json", action="store_true")
    doctor.add_argument(
        "--probe", action="store_true", help="send one ping through the provider and report the reply"
    )
    doctor.set_defaults(func=run_doctor)

    knowledge = sub.add_parser("knowledge", help="list or retract learned claims")
    knowledge.add_argument("--json", action="store_true")
    knowledge.add_argument("--all", action="store_true", help="include retracted claims")
    knowledge.add_argument("--retract", default=None, metavar="ID")
    knowledge.add_argument("--reason", default="", metavar="TEXT")
    knowledge.set_defaults(func=run_knowledge)

    untaint = sub.add_parser("untaint", help="clear the taint flag for a session")
    untaint.add_argument("session", nargs="?", default=None)
    untaint.add_argument("--json", action="store_true")
    untaint.set_defaults(func=run_untaint)

    usage = sub.add_parser("usage", help="token and tool-call totals from turn records")
    usage.add_argument("--json", action="store_true")
    usage.add_argument("--session", default=None)
    usage.set_defaults(func=run_usage)

    config = sub.add_parser("config", help="print resolved config")
    config.add_argument("--json", action="store_true")
    config.set_defaults(func=run_config)

    replay = sub.add_parser("replay", help="read a journal back (never executes)")
    replay.add_argument("session")
    replay.add_argument("--summary", action="store_true")
    replay.add_argument("--json", action="store_true")
    replay.set_defaults(func=None)

    anchor = sub.add_parser("anchor", help="sign or verify a session journal head")
    anchor.add_argument("session")
    anchor.add_argument("--key", default="~/.ssh/id_ed25519")
    anchor.add_argument("--verify", action="store_true")
    anchor.add_argument("--signers", default="~/.ssh/allowed_signers")
    anchor.add_argument("--principal", default="op")
    anchor.set_defaults(func=run_anchor)

    cron = sub.add_parser("cron", help="list schedules, or fire the due ones once")
    cron.add_argument("action", choices=["list", "tick"])
    cron.add_argument("--json", action="store_true")
    cron.add_argument(
        "--now",
        type=_datetime,
        default=None,
        help="tick as if it were this moment (ISO 8601), for testing",
    )
    cron.set_defaults(func=run_cron)

    skills = sub.add_parser("skills", help="list installed skills, or install the bundled pack")
    skills.add_argument("action", choices=["list", "install"])
    skills.add_argument("--force", action="store_true", help="overwrite installed skills")
    skills.add_argument("--from", dest="source", default=None, help="install skills from a folder or zip")
    skills.add_argument("--json", action="store_true")
    skills.set_defaults(func=run_skills)

    providers = sub.add_parser("providers", help="list the chain, show presets, or add a table")
    providers.add_argument(
        "action", choices=["list", "presets", "add", "remove"], nargs="?", default="list"
    )
    providers.add_argument("preset", nargs="?", default=None, help="preset name for `add`")
    providers.add_argument("--name", default=None, help="table name for `add` (default: the preset)")
    providers.add_argument("--model", default=None, help="model for `add` (required)")
    providers.add_argument("--base-url", default=None, help="override base_url for `add`")
    providers.add_argument("--api-key-env", default=None, help="override api_key_env for `add`")
    providers.add_argument("--kind", default=None, help="override kind (openai|anthropic) for `add`")
    providers.add_argument("--auth", default=None, help="override auth (api_key|oauth) for `add`")
    providers.add_argument("--fallback", action="store_true", help="also append it to provider.fallbacks")
    providers.add_argument("--force", action="store_true", help="replace an existing table")
    providers.add_argument("--json", action="store_true")
    providers.set_defaults(func=run_providers)

    setup = sub.add_parser("setup", help="write a working config.toml and IDENTITY.md")
    setup.add_argument("--base-url", default=None)
    setup.add_argument("--model", default=None)
    setup.add_argument("--api-key-env", default=None)
    setup.add_argument("--approval", choices=("ask", "auto", "wild"), default=None)
    # A catalog entry (see `kraken providers presets`): fills base_url,
    # api_key_env and kind, so --model is the only other thing it needs.
    setup.add_argument("--preset", default=None, metavar="NAME")
    setup.add_argument("--api-key", default=None, help="store the key in <home>/secrets.env")
    setup.add_argument("--plain", action="store_true", help="line prompts instead of the setup screen")
    setup.add_argument("--force", action="store_true", help="overwrite existing files")
    setup.add_argument("--no-identity", action="store_true", help="skip IDENTITY.md")
    setup.add_argument("--no-skills", action="store_true", help="skip the bundled skill pack")
    setup.add_argument("--yes", action="store_true", help="do not ask; take the flags/defaults")
    setup.add_argument("--json", action="store_true")
    setup.set_defaults(func=run_setup)

    worktree = sub.add_parser("worktree", help="git worktrees tied to a session")
    worktree.add_argument("action", choices=["create", "list", "remove", "pr"])
    worktree.add_argument("session", nargs="?", default=None)
    worktree.add_argument("--base", default="HEAD", help="base ref for create")
    worktree.add_argument("--branch", default=None, help="branch name for create")
    worktree.add_argument("--path", default=None, help="worktree path for create")
    worktree.add_argument("--force", action="store_true", help="force worktree remove")
    worktree.add_argument("--title", default=None, help="PR title")
    worktree.add_argument("--body", default=None, help="PR body")
    worktree.add_argument("--json", action="store_true")
    worktree.set_defaults(func=run_worktree)

    ev = sub.add_parser("eval", help="run prompt assertion cases against the active provider")
    ev.add_argument("file", help="JSON list of cases")
    ev.add_argument("--json", action="store_true")
    ev.set_defaults(func=run_eval)

    plugins = sub.add_parser("plugins", help="list installed plugins, install one, or remove one")
    plugins.add_argument("action", choices=["list", "install", "remove"], nargs="?", default="list")
    plugins.add_argument("source", nargs="?", default=None, help="plugin folder or name")
    plugins.add_argument("--force", action="store_true")
    plugins.add_argument("--json", action="store_true")
    plugins.set_defaults(func=run_plugins)

    mcp_serve = sub.add_parser("mcp-serve", help="serve Kraken tools over MCP on stdio")
    mcp_serve.add_argument("--cwd", default=None, help="workspace directory for tool calls")
    mcp_serve.set_defaults(func=run_mcp_serve)

    auth = sub.add_parser("auth", help="oauth device-code login, status, logout")
    auth.add_argument("action", choices=["login", "status", "logout"])
    auth.add_argument("name", nargs="?", default=None, help="oauth provider (nous, muse, kiro)")
    auth.add_argument(
        "--login-provider",
        default=None,
        metavar="PROVIDER",
        help="kiro sign-in provider: Google (default), Github, or BuilderId (AWS Builder ID)",
    )
    auth.add_argument("--json", action="store_true")
    auth.set_defaults(func=run_auth)

    run = sub.add_parser("run", help="send one prompt through the engine")
    # Optional so `echo "..." | kraken run` reads the prompt from stdin, which is
    # what makes it usable from a script and from a shell pipeline.
    run.add_argument("prompt", nargs="?", default=None)
    run.add_argument("--json", action="store_true")
    # One turn on a named [providers.<name>] table instead of the active one.
    run.add_argument("--provider", default=None, metavar="NAME")
    run.add_argument(
        "--model", default=None, metavar="NAME", help="override the active provider's model for this run"
    )
    run.add_argument(
        "--image",
        action="append",
        default=None,
        metavar="PATH",
        help="attach an image (PNG/JPEG/GIF/WebP) to this prompt; repeatable",
    )
    run.set_defaults(func=run_prompt)

    return parser


def run_anchor(args) -> int:
    """Sign the current head of a session journal, or check an existing anchor."""
    from kraken.anchor import Anchor, read_anchor, sign, verify, write_anchor
    from kraken.clock import SystemClock
    from kraken.journal import Journal

    home = _home(args)
    path = home / "sessions" / f"{args.session}.ndjson"
    if args.verify:
        anchor = read_anchor(home, args.session)
        if anchor is None:
            print(f"anchor: none for {args.session}")
            return 1
        ok = verify(anchor, Path(args.signers).expanduser(), principal=args.principal)
        print(f"anchor: {'ok' if ok else 'BAD'} {anchor.session} count={anchor.count} head={anchor.head[:12]}")
        return 0 if ok else 1
    if not path.exists():
        print(f"anchor: journal missing at {path}")
        return 2
    journal = Journal(path, SystemClock(), session=args.session)
    records = journal.read_all()
    unsigned = Anchor(session=args.session, count=len(records), head=journal.head, signature="")
    signed = Anchor(
        session=unsigned.session,
        count=unsigned.count,
        head=unsigned.head,
        signature=sign(unsigned, Path(args.key).expanduser()),
    )
    written = write_anchor(home, signed)
    print(f"anchored {args.session}: count={signed.count} head={signed.head[:12]} -> {written}")
    return 0


def _datetime(text: str):
    """argparse type: an ISO 8601 timestamp for `cron tick --now`."""
    from datetime import datetime

    try:
        return datetime.fromisoformat(text)
    except ValueError as error:
        raise argparse.ArgumentTypeError(f"not an ISO 8601 time: {text!r}") from error


def run_skills(args) -> int:
    """`kraken skills list` shows what is installed; `install` copies the pack."""
    from kraken.skills import SkillError, SkillStore, install_bundled, install_source

    home = _home(args)
    if args.action == "install":
        if getattr(args, "source", None):
            try:
                report = install_source(home, Path(args.source), force=args.force)
            except SkillError as error:
                print(str(error), file=sys.stderr)
                return EXIT_FAILED
            if args.json:
                print(json.dumps(report))
            else:
                print(
                    f"skills: {len(report['installed'])} installed, "
                    f"{len(report['updated'])} updated, {len(report['skipped'])} skipped"
                )
            return 0
        report = install_bundled(home, force=args.force)
        if args.json:
            print(json.dumps(report))
        else:
            print(
                f"skills: {len(report['written'])} written, {len(report['kept'])} kept "
                f"in {home / 'skills'}"
            )
        return 0
    installed = SkillStore(home / "skills").list_skills()
    if args.json:
        print(json.dumps([{"name": s.name, "description": s.description} for s in installed]))
    elif not installed:
        print("no skills installed (kraken skills install)")
    else:
        for skill in installed:
            print(f"{skill.name}  {skill.description}")
    return 0


def run_setup(args) -> int:
    """`kraken setup`: write config.toml and IDENTITY.md into the home.

    On a terminal (and without --yes) it asks the four answers that matter,
    with defaults in brackets. Piped or scripted it takes the flags and the
    defaults. Existing files are kept unless --force: someone's tuned config
    is not a template to overwrite.
    """
    from kraken.config import ConfigError
    from kraken.setup import run_setup as setup_home

    home = _home(args)
    interactive = sys.stdin.isatty() and sys.stdout.isatty()
    if interactive and not args.yes and not args.json and not getattr(args, "plain", False):
        from kraken.setupui import run as setup_screen

        return setup_screen(
            home,
            preset=args.preset,
            model=args.model,
            api_key_env=args.api_key_env,
            approval=args.approval,
            api_key=args.api_key,
        )
    ask = None
    if sys.stdin.isatty() and not args.yes and not args.json:
        from kraken.provider_presets import preset_rows

        rows = preset_rows()
        print(f"providers ({len(rows)} presets; a key var counts as set when it is in this shell):")
        for number, row in enumerate(rows, 1):
            key = "key set" if os.environ.get(row["api_key_env"]) else "key missing"
            print(
                f"  {number:>2}. {row['name']:<20} {row['kind']:<9} "
                f"{row['base_url']}  [{key}: {row['api_key_env']}]"
            )

        def ask(label: str, default: str) -> str:
            answer = input(f"{label} [{default}]: ").strip()
            return answer or default

    try:
        report = setup_home(
            home,
            base_url=args.base_url,
            model=args.model,
            api_key_env=args.api_key_env,
            approval=args.approval,
            preset=args.preset,
            api_key=args.api_key,
            force=args.force,
            identity=not args.no_identity,
            skills=not args.no_skills,
            ask=ask,
        )
    except (ValueError, ConfigError) as error:
        print(str(error), file=sys.stderr)
        return 2
    if args.json:
        print(json.dumps(report, ensure_ascii=False))
    else:
        from kraken.setupui import _print_report as print_setup_report

        print_setup_report(report, sys.stdout)
    return 0


def run_fork(args) -> int:
    """`kraken fork <session> [--turns N]`: a new session replaying a prefix.

    The cut is always after a finished turn; the new journal has its own chain
    and a session.forked record naming the source. The source is untouched.
    """
    from kraken.clock import SystemClock
    from kraken.journal import JournalError
    from kraken.session import SessionStore

    home = _home(args)
    if args.turns is not None and args.turns < 0:
        print("fork: --turns must be 0 or more", file=sys.stderr)
        return EXIT_BAD_CALL
    store = SessionStore(home / "sessions", SystemClock())
    try:
        session = store.fork(args.session, turns=args.turns)
    except (KeyError, JournalError) as error:
        print(f"fork: {error}", file=sys.stderr)
        return EXIT_FAILED
    if getattr(args, "json", False):
        print(json.dumps({"session": session.id, "from": args.session}))
    else:
        print(f"session: {session.id} (forked from {args.session})")
    return EXIT_OK


def run_auth(args) -> int:
    """`kraken auth login <name>`: OAuth device code; tokens in <home>/auth.

    Hermes signs in to the Nous Portal with a device code and needs no
    browser callback, which is the flow that also works on a headless VPS:
    open the printed URL on any device, approve, the poll lands the token.
    """
    from kraken import oauth

    home = _home(args)
    if args.action == "status":
        rows = oauth.status(home)
        if getattr(args, "json", False):
            print(json.dumps(rows, ensure_ascii=False))
            return EXIT_OK
        for row in rows:
            if row["logged_in"]:
                expires = row.get("expires_at")
                when = (
                    time.strftime("%Y-%m-%d %H:%M", time.gmtime(expires)) + " UTC"
                    if isinstance(expires, (int, float))
                    else "no expiry"
                )
                print(f"{row['provider']:<10} logged in (expires {when})")
            else:
                print(f"{row['provider']:<10} not logged in (kraken auth login {row['provider']})")
        return EXIT_OK
    if not args.name:
        print(f"auth {args.action}: a provider name is required (e.g. nous)", file=sys.stderr)
        return EXIT_BAD_CALL
    try:
        if args.action == "login":
            options = {"login_provider": args.login_provider} if args.login_provider else None
            oauth.login(home, args.name, output=lambda line: print(line, flush=True), options=options)
        else:
            removed = oauth.logout(home, args.name)
            print(f"{args.name}: {'logged out' if removed else 'was not logged in'}")
    except KeyboardInterrupt:
        print("\ncancelled", file=sys.stderr)
        return 130
    except oauth.OAuthError as error:
        print(str(error), file=sys.stderr)
        return EXIT_FAILED
    return EXIT_OK


def run_worktree(args) -> int:
    """`kraken worktree create|list|remove|pr` manages per-session git trees."""
    from kraken import worktree

    try:
        root = worktree.repo_root(Path.cwd())
        session = str(getattr(args, "session", "") or "")
        if args.action == "list":
            rows = worktree.list_worktrees(root)
            if args.json:
                print(
                    json.dumps(
                        [
                            {
                                "session": row.session,
                                "path": str(row.path),
                                "branch": row.branch,
                                "head": row.head,
                            }
                            for row in rows
                        ]
                    )
                )
            else:
                for row in rows:
                    print(f"{row.session}\t{row.branch}\t{row.path}")
            return EXIT_OK
        if not session:
            print("worktree: a session id is required", file=sys.stderr)
            return EXIT_BAD_CALL
        if args.action == "create":
            path = Path(args.path) if args.path else None
            info = worktree.create(
                root, session, base=args.base, branch=args.branch, path=path
            )
            if args.json:
                print(
                    json.dumps(
                        {
                            "session": info.session,
                            "path": str(info.path),
                            "branch": info.branch,
                            "head": info.head,
                        }
                    )
                )
            else:
                print(f"worktree {info.session} at {info.path} on {info.branch}")
            return EXIT_OK
        if args.action == "remove":
            row = worktree.remove(root, session, force=bool(args.force))
            print(f"removed worktree {row.session} at {row.path}")
            return EXIT_OK
        if args.action == "pr":
            url = worktree.open_pr(root, session, title=args.title, body=args.body)
            print(url or "pull request created")
            return EXIT_OK
    except worktree.WorktreeError as error:
        print(f"worktree: {error}", file=sys.stderr)
        return EXIT_FAILED
    return EXIT_BAD_CALL


def run_gateway(args) -> int:
    """`kraken gateway`: the JSON-RPC TUI gateway (Hermes tui_gateway shape)."""
    from kraken import tui_gateway

    argv = ["--session", args.session]
    if args.home:
        argv += ["--home", args.home]
    return tui_gateway.main(argv)


def run_mcp_serve(args) -> int:
    """`kraken mcp-serve` exposes the tool catalog over MCP on stdin/stdout."""
    from kraken.mcpserver import serve

    return serve(
        sys.stdin,
        sys.stdout,
        home=_home(args),
        cwd=Path(args.cwd) if args.cwd else Path.cwd(),
    )


def run_plugins(args) -> int:
    """`kraken plugins list|install|remove` manages hook plugins in <home>/plugins."""
    from kraken.plugins import PluginError, install_plugin, load_plugins, remove_plugin

    home = _home(args)
    action = args.action or "list"
    if action == "list":
        plugins = load_plugins(home)
        if args.json:
            print(
                json.dumps(
                    [
                        {
                            "name": plugin.name,
                            "description": plugin.description,
                            "after_tool": list(plugin.after_tool),
                            "after_turn": list(plugin.after_turn),
                        }
                        for plugin in plugins
                    ]
                )
            )
        elif not plugins:
            print("no plugins installed")
        else:
            for plugin in plugins:
                count = len(plugin.after_tool) + len(plugin.after_turn)
                print(f"{plugin.name}  {count} hook(s)  {plugin.description}")
        return EXIT_OK
    if not args.source:
        print(f"plugins: {action} needs a plugin folder or name", file=sys.stderr)
        return EXIT_BAD_CALL
    try:
        if action == "install":
            plugin = install_plugin(home, Path(args.source), force=bool(args.force))
            print(f"installed plugin {plugin.name}")
            return EXIT_OK
        removed = remove_plugin(home, str(args.source))
        print(f"removed plugin {removed.name}")
        return EXIT_OK
    except PluginError as error:
        print(str(error), file=sys.stderr)
        return EXIT_FAILED


def run_eval(args) -> int:
    """`kraken eval cases.json` runs each prompt and checks its assertions."""
    from kraken import eval as eval_mod
    from kraken.runner import run_once

    home = _home(args)
    try:
        cases = eval_mod.load_cases(Path(args.file))
    except eval_mod.EvalError as error:
        print(str(error), file=sys.stderr)
        return EXIT_BAD_CALL

    def run(prompt: str) -> str:
        return run_once(prompt, home).answer

    results = eval_mod.evaluate(cases, run)
    if args.json:
        print(
            json.dumps(
                [
                    {"id": row.id, "ok": row.ok, "answer": row.answer, "detail": row.detail}
                    for row in results
                ]
            )
        )
    else:
        for row in results:
            mark = "ok" if row.ok else "FAIL"
            tail = f" -- {row.detail}" if row.detail else ""
            print(f"{mark} {row.id}{tail}")
    return EXIT_OK if all(row.ok for row in results) else EXIT_FAILED


def run_cron(args) -> int:
    """`kraken cron list` prints schedules; `kraken cron tick` fires due ones.

    Tick is what a system crontab entry calls every minute: it reads the jobs,
    runs the due commands through the harness (no model in the path), and
    prints a line per job. A job that needs approval fails with
    approval_unavailable and does not run.
    """
    from datetime import datetime

    from kraken.clock import SystemClock
    from kraken.config import ConfigError, load_config
    from kraken.cron import CronStore
    from kraken.cronrun import tick

    home = _home(args)
    store = CronStore(home / "cron.json")
    if args.action == "list":
        for job in store.jobs():
            print(f"{job.id} {store.crontab_line(job)}")
        return 0
    try:
        config = load_config(home / "config.toml")
    except ConfigError as error:
        print(str(error), file=sys.stderr)
        return 1
    now = args.now if args.now is not None else datetime.now()
    runs = tick(home, now, SystemClock(), config)
    if args.json:
        print(json.dumps([{"job": run.job.id, "ran": run.ran, "text": run.text} for run in runs]))
    else:
        for run in runs:
            print(f"{run.job.id} {'ran' if run.ran else 'not run'} {store.crontab_line(run.job)}")
            if not run.ran:
                print(f"  {run.text}")
    return 0


def run_providers(args) -> int:
    """`kraken providers list`: the chain from config, keys never printed.

    Shows what `kraken run` would dial and in what order: the active provider
    first, then fallbacks. `key` says whether the named environment variable is
    set in this shell -- the one thing that decides if the entry can be built.
    """
    from kraken import oauth, secrets
    from kraken.config import ConfigError, load_config
    from kraken.provider import resolve_specs

    if args.action == "add":
        return _providers_add(args)
    if args.action == "remove":
        return _providers_remove(args)

    if args.action == "presets":
        from kraken.provider_presets import UNSUPPORTED, preset_rows

        rows = preset_rows()
        if getattr(args, "json", False):
            print(
                json.dumps(
                    {
                        "supported": rows,
                        "unsupported": [
                            {"name": name, "reason": reason}
                            for name, reason in sorted(UNSUPPORTED.items())
                        ],
                    },
                    ensure_ascii=False,
                )
            )
            return EXIT_OK
        for row in rows:
            print(
                f"{row['name']:<20} {row['kind']:<9} {row['base_url']:<58} {row['api_key_env']}"
            )
        print("\nnot dialable with the built-in wires:")
        for name, reason in sorted(UNSUPPORTED.items()):
            print(f"  {name}: {reason}")
        return EXIT_OK

    home = _home(args)
    try:
        config = load_config(home / "config.toml")
        specs = resolve_specs(config)
    except ConfigError as error:
        print(str(error), file=sys.stderr)
        return EXIT_BAD_CALL

    stored = secrets.load(home)
    spec_rows: list[dict[str, object]] = []
    for index, spec in enumerate(specs):
        if spec.auth == "oauth":
            logged_in = oauth.read_tokens(home, spec.name) is not None if spec.name in oauth.OAUTH_PROVIDERS else False
            credential = "oauth" if logged_in else f"oauth login needed (kraken auth login {spec.name})"
            key_present = logged_in
        elif os.environ.get(spec.api_key_env, ""):
            credential, key_present = "key set", True
        elif stored.get(spec.api_key_env, ""):
            credential, key_present = "secret stored", True
        else:
            credential, key_present = f"key missing ({spec.api_key_env})", False
        spec_rows.append(
            {
                "name": spec.name,
                "role": "active" if index == 0 else "fallback",
                "kind": spec.kind,
                "model": spec.model,
                "base_url": spec.base_url,
                "api_key_env": spec.api_key_env,
                "auth": spec.auth,
                "key_present": key_present,
                "credential": credential,
                "timeout_s": spec.timeout_s,
                "stream": spec.stream,
                "retries": spec.retries,
            }
        )
    if getattr(args, "json", False):
        print(json.dumps(spec_rows, ensure_ascii=False))
        return EXIT_OK
    for spec_row in spec_rows:
        print(
            f"{spec_row['name']:<16} {spec_row['role']:<8} {spec_row['kind']:<9} "
            f"{spec_row['model']} at {spec_row['base_url']} [{spec_row['credential']}]"
        )
    return EXIT_OK


def _set_fallbacks(text: str, names: list[str]) -> str:
    """Rewrite provider.fallbacks inside [provider]; insert it when absent."""
    import re as _re

    block = "fallbacks = [" + ", ".join(f'"{name}"' for name in names) + "]"
    lines = text.splitlines()
    start = next((i for i, line in enumerate(lines) if line.strip() == "[provider]"), None)
    if start is None:
        raise ValueError("providers add: config has no [provider] section")
    end = len(lines)
    for index in range(start + 1, len(lines)):
        if lines[index].lstrip().startswith("["):
            end = index
            break
    for index in range(start + 1, end):
        if _re.match(r"^\s*fallbacks\s*=", lines[index]):
            lines[index] = block
            return "\n".join(lines) + "\n"
    lines.insert(start + 1, block)
    return "\n".join(lines) + "\n"


def _drop_table(text: str, header: str) -> str:
    """Remove one [providers.<name>] block (header line up to the next header)."""
    kept: list[str] = []
    skipping = False
    for line in text.splitlines():
        stripped = line.strip()
        if stripped == header:
            skipping = True
            continue
        if skipping and stripped.startswith("["):
            skipping = False
        if not skipping:
            kept.append(line)
    return "\n".join(kept) + "\n"


def _providers_add(args) -> int:
    """Append one [providers.<name>] table to config.toml; comments survive.

    The file is edited as text (a config round-trip through tomllib would drop
    every comment), then the result is loaded with the normal loader before it
    replaces the file: a table that does not validate never lands.
    """
    import re as _re

    from kraken.config import ConfigError, load_config
    from kraken.provider_presets import PRESETS

    home = _home(args)
    path = home / "config.toml"
    if not path.exists():
        print(f"providers add: no config at {path} (run `kraken setup`)", file=sys.stderr)
        return EXIT_BAD_CALL
    preset = (args.preset or "").strip()
    if preset and preset not in PRESETS:
        print(
            f"providers add: unknown preset {preset!r}; run `kraken providers presets`",
            file=sys.stderr,
        )
        return EXIT_BAD_CALL
    name = (args.name or preset or "").strip().lower()
    if not name or not _re.match(r"^[a-z0-9][a-z0-9_-]{0,31}$", name):
        print(
            "providers add: name a preset or pass --name (lowercase letters, digits, - _)",
            file=sys.stderr,
        )
        return EXIT_BAD_CALL
    model = (args.model or "").strip()
    if not model:
        print("providers add: --model is required", file=sys.stderr)
        return EXIT_BAD_CALL

    text = path.read_text(encoding="utf-8")
    header = f"[providers.{name}]"
    exists = _re.search(rf"(?m)^{_re.escape(header)}\s*$", text) is not None
    if exists and not args.force:
        print(
            f"providers add: {header} already exists (pass --force to replace it)",
            file=sys.stderr,
        )
        return EXIT_BAD_CALL
    if exists:
        text = _drop_table(text, header)
    lines = [header]
    if preset:
        lines.append(f'preset = "{preset}"')
    lines.append(f'model = "{model}"')
    for key, value in (
        ("base_url", args.base_url),
        ("api_key_env", args.api_key_env),
        ("kind", args.kind),
        ("auth", args.auth),
    ):
        if value:
            lines.append(f'{key} = "{value}"')
    updated = text.rstrip("\n") + "\n\n" + "\n".join(lines) + "\n"
    if args.fallback:
        try:
            raw_fallbacks = load_config(path).get("provider.fallbacks")
            current = (
                [str(item) for item in raw_fallbacks]
                if isinstance(raw_fallbacks, list)
                else []
            )
        except ConfigError:
            current = []
        updated = _set_fallbacks(updated, [n for n in current if n != name] + [name])
    tmp = path.with_name("config.toml.tmp")
    tmp.write_text(updated, encoding="utf-8")
    try:
        load_config(tmp)
    except ConfigError as error:
        tmp.unlink(missing_ok=True)
        print(str(error), file=sys.stderr)
        return EXIT_BAD_CALL
    tmp.replace(path)
    if getattr(args, "json", False):
        print(
            json.dumps(
                {
                    "added": name,
                    "preset": preset or None,
                    "model": model,
                    "fallback": bool(args.fallback),
                }
            )
        )
    else:
        line = f"providers: added {name}"
        if preset:
            line += f" (preset {preset})"
        if args.fallback:
            line += ", appended to provider.fallbacks"
        print(line)
    return EXIT_OK


def _providers_remove(args) -> int:
    """Delete one [providers.<name>] table (and drop it from fallbacks).

    The active provider is refused: removing the table under provider.name
    would leave the config pointing at a backend that no longer exists. Edit
    provider.name first, or use another name.
    """
    import re as _re

    from kraken.config import ConfigError, load_config

    home = _home(args)
    path = home / "config.toml"
    if not path.exists():
        print(f"providers remove: no config at {path} (run `kraken setup`)", file=sys.stderr)
        return EXIT_BAD_CALL
    name = (args.preset or args.name or "").strip().lower()
    if not name or not _re.match(r"^[a-z0-9][a-z0-9_-]{0,31}$", name):
        print("providers remove: name a provider table to remove", file=sys.stderr)
        return EXIT_BAD_CALL
    text = path.read_text(encoding="utf-8")
    header = f"[providers.{name}]"
    if _re.search(rf"(?m)^{_re.escape(header)}\s*$", text) is None:
        print(f"providers remove: no {header} table in {path}", file=sys.stderr)
        return EXIT_BAD_CALL
    try:
        current = load_config(path)
    except ConfigError as error:
        print(str(error), file=sys.stderr)
        return EXIT_BAD_CALL
    if str(current.get("provider.name") or "default") == name:
        print(
            f"providers remove: {name!r} is the active provider; switch provider.name first",
            file=sys.stderr,
        )
        return EXIT_BAD_CALL
    updated = _drop_table(text, header)
    raw_fallbacks = current.get("provider.fallbacks")
    fallback_list = raw_fallbacks if isinstance(raw_fallbacks, list) else []
    fallbacks = [str(item) for item in fallback_list]
    dropped_fallback = name in fallbacks
    if dropped_fallback:
        updated = _set_fallbacks(updated, [item for item in fallbacks if item != name])
    tmp = path.with_name("config.toml.tmp")
    tmp.write_text(updated, encoding="utf-8")
    try:
        load_config(tmp)
    except ConfigError as error:
        tmp.unlink(missing_ok=True)
        print(str(error), file=sys.stderr)
        return EXIT_BAD_CALL
    tmp.replace(path)
    if getattr(args, "json", False):
        print(json.dumps({"removed": name, "fallback": dropped_fallback}))
    else:
        line = f"providers: removed {name}"
        if dropped_fallback:
            line += " (also dropped from provider.fallbacks)"
        print(line)
    return EXIT_OK


def run_prompt(args) -> int:
    # Imported inside the function, arg-parser time stays cheap and a broken
    # engine cannot stop `kraken verify` from reading old journals.
    from kraken.runner import run_command

    return run_command(args)


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if getattr(args, "wild", False):
        os.environ["KRAKEN_APPROVAL"] = "wild"

    if args.stdio is not None:
        from kraken.server import main as serve

        session = str(args.stdio)
        command = ["--session", session]
        if args.home is not None:
            command += ["--home", str(args.home)]
        return serve(command)

    if args.command == "replay":
        from kraken.replay import run_replay

        return run_replay(args)

    if args.command is None:
        parser.error("a command is required")
    result: int = args.func(args)
    return result


if __name__ == "__main__":
    raise SystemExit(main())
