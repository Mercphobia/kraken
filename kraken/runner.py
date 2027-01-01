"""`kraken run`: one prompt, one turn, through the harness.

The CLI half of a working engine. Until this existed the only way to reach the
loop was from a test, and a milestone that says "the subcommands run from a
terminal" cannot be satisfied by an in-process call.

What this module owns is wiring: config in, provider in, tool path in, journal
out. It makes no decisions of its own -- approval, budget and loop-detection
live where the plan puts them, and a second copy of any of them here would be a
second source of truth.

Printing is the contract: the answer goes to stdout unedited, and everything
else goes to stderr. A prompt piped into `kraken run` must be safe to pipe out
of, which means the answer cannot share a stream with progress notes.

Unverified: only the echo provider has been run end to end here. The
OpenAI-compatible path has no credentials on this machine
(docs/12-risiko.md R5).
"""

from __future__ import annotations

import json
import os
import re
import shlex
import sys
from dataclasses import dataclass
from pathlib import Path

from kraken.clock import SystemClock
from kraken.config import Config, ConfigError, config_home, load_config
from kraken.delegate import Delegator
from kraken.harness import approval, audit, taint, wiring
from kraken.journal import Journal, JournalError
from kraken.knowledge import KnowledgeStore
from kraken.loop import Budget, Loop, TurnResult
from kraken.memory import MemoryStore
from kraken.prompt import build_from_config, identity_for
from kraken import secrets
from kraken.provider import Provider, ProviderError, build_chain
from kraken.session import SessionStore
from kraken.skills import SkillStore
from kraken.tools import CATALOG, ToolSpec

EXIT_OK = 0
EXIT_FAILED = 1
EXIT_BAD_CALL = 2

# docs/05-engine.md fixes these ceilings. They are used only when the config
# omits a key, and a missing key is reported rather than silently defaulted:
# a ceiling nobody chose is a ceiling nobody can review.
DEFAULT_TOKENS = 100_000
DEFAULT_TOOL_CALLS = 40
DEFAULT_WALL_S = 900
# why: same 128k floor as the config default (kraken/config.py) so a config
# without [context] still compacts before the smallest supported window
DEFAULT_WINDOW = 128_000


@dataclass(frozen=True)
class TurnRun:
    """Everything one `run` produced, so the caller decides what to print."""

    session: str
    turn: str
    answer: str
    reason: str
    tool_calls: int
    tokens: int


def _limit(config: Config, key: str, fallback: int) -> int:
    value = config.get(key)
    return value if isinstance(value, int) else fallback


def _str_list(config: Config, key: str) -> list[str]:
    value = config.get(key)
    if isinstance(value, list):
        return [item for item in value if isinstance(item, str)]
    return []


def _oauth_tokens(home: Path) -> list[str]:
    """Access and refresh tokens cached under `<home>/auth`, for redaction."""
    values: list[str] = []
    directory = Path(home) / "auth"
    if not directory.is_dir():
        return values
    for file in sorted(directory.glob("*.json")):
        try:
            record = json.loads(file.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        if isinstance(record, dict):
            for field in ("access_token", "refresh_token"):
                value = record.get(field)
                if isinstance(value, str) and value:
                    values.append(value)
    return values


def _secrets(config: Config, env: dict[str, str], home: Path | None = None) -> tuple[str, ...]:
    """Exact values the journal must redact wherever they appear.

    `harness.redact_env` names variables; the provider's API key variable is
    always one of them, because a bearer token inside a shell command string
    has no `token=` name for the name-based redactor to see.
    """
    names = _str_list(config, "harness.redact_env")
    for dotted, key_env in config.values.items():
        if dotted in ("provider.api_key_env",) or (
            dotted.startswith("providers.") and dotted.endswith(".api_key_env")
        ):
            if isinstance(key_env, str) and key_env and key_env not in names:
                names.append(key_env)
    stored = secrets.load(home) if home is not None else {}
    values = [value for name in names if (value := env.get(name) or stored.get(name))]
    if home is not None:
        values.extend(_oauth_tokens(home))
    return tuple(values)


def _binary_hint() -> str:
    from kraken import toolproc

    try:
        return str(toolproc.find_binary())
    except toolproc.ToolProcessError as error:
        # Into the prompt so the model can tell a tool that failed from a tool
        # that was never there.
        return str(error)


# why: an AGENTS.md is a notes file, not a book; 12k characters is more than
# any agent instruction file needs and small enough to keep the prompt cheap.
MAX_PROJECT_NOTES_CHARS = 12000


def project_notes(config: Config, workspace: Path) -> str:
    """The workspace's AGENTS.md (context.agents_file), trimmed to a cap.

    A missing or unreadable file is simply no notes: the section only exists
    when there is something to say. Past the cap the text keeps a marker so
    the model knows it is reading a truncated file.
    """
    name = str(config.get("context.agents_file") or "").strip()
    if not name:
        return ""
    path = Path(workspace) / name
    if not path.is_file():
        return ""
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""
    text = text.strip()
    if len(text) > MAX_PROJECT_NOTES_CHARS:
        text = text[:MAX_PROJECT_NOTES_CHARS] + "\n\n[truncated at 12000 characters]"
    return text


def _mcp_specs(config: Config) -> dict[str, ToolSpec]:
    """ToolSpecs for every configured [mcp.<name>] server, discovered now.

    Discovery is one short subprocess per server (`initialize` + `tools/list`);
    a server that cannot start is a ConfigError naming the server, because a
    silent skip would make the model think the tool does not exist.
    """
    from kraken import mcp
    from kraken.tools import highest_risk

    servers: dict[str, dict[str, object]] = {}
    for dotted, value in config.values.items():
        if not dotted.startswith("mcp."):
            continue
        parts = dotted.split(".", 2)
        if len(parts) != 3:
            continue
        servers.setdefault(parts[1], {})[parts[2]] = value
    specs: dict[str, ToolSpec] = {}
    for name in sorted(servers):
        entry = servers[name]
        command = shlex.split(str(entry.get("command") or ""))
        url = str(entry.get("url") or "").strip()
        raw_env_lines = entry.get("env")
        env_items = raw_env_lines if isinstance(raw_env_lines, list) else []
        env_lines = tuple(str(item) for item in env_items)
        try:
            tools = mcp.list_tools(name, command, env_lines, url=url)
        except mcp.McpError as error:
            raise ConfigError(f"config: mcp.{name}: {error}") from error
        for tool in tools:
            clean = re.sub(r"[^A-Za-z0-9_-]", "_", tool.name)
            spec_name = f"mcp__{name}__{clean}"
            specs[spec_name] = ToolSpec(
                name=spec_name,
                description=tool.description,
                # Arbitrary external process: exec-shaped, always asks in ask mode.
                effects=frozenset({"proc", "net"}),
                risk=highest_risk(frozenset({"proc", "net"})),
                reversible=False,
                schema=tool.schema,
                impl="mcp",
                mcp_server=name,
                mcp_command=tuple(command),
                mcp_url=url,
                mcp_env=env_lines,
                mcp_tool=tool.name,
            )
    return specs


def build_loop(
    config: Config,
    home: Path,
    provider,
    approver=None,
    env: dict[str, str] | None = None,
    session=None,
    fallbacks=None,
    asker=None,
) -> tuple[Loop, Journal]:
    """Wire one loop for a single prompt. Every detail is injected.

    `session` lets a long-lived caller (the wire server) keep one journal
    across turns; without it each call starts a new session, which is right
    for `kraken run`.
    """
    clock = SystemClock()
    store = SessionStore(Path(home) / "sessions", clock)
    if session is None:
        session = store.create(cwd=os.getcwd())
    journal = store.journal_for(session.id)

    source_env = env if env is not None else dict(os.environ)
    # KRAKEN_APPROVAL=wild (or --wild) overrides the config for this run only.
    mode = approval.parse_mode(
        str(source_env.get("KRAKEN_APPROVAL") or config.get("harness.approval") or "ask")
    )
    # No provider handed in: build the whole chain from config, active first.
    # A loop can still be built with no provider (prompt assembly, panels);
    # the missing key is reported when a turn actually needs the model.
    if provider is None:
        try:
            chain = build_chain(config, dict(source_env), home=home)
        except ProviderError:
            chain = []
        if chain:
            provider = chain[0]
            fallbacks = chain[1:]
    fallback_providers = list(fallbacks or [])
    taint_enabled = str(config.get("harness.taint") or "on") != "off"
    try:
        journal_records = journal.read_all()
    except JournalError:
        # A chain this bad cannot be appended to either; the session load
        # will report it. Starting untainted is the honest default here.
        journal_records = []
    taint_state = taint.TaintState.from_records(journal_records)
    from kraken.harness import isolation as isolation_mod

    found_isolation = isolation_mod.detect(env=dict(source_env)).mode
    from kraken.plugins import hook_commands

    after_turn_commands = tuple(
        command
        for command in (
            str(config.get("hooks.after_turn") or ""),
            *hook_commands(home, "after_turn"),
        )
        if command.strip()
    )

    def after_turn_hook(result: TurnResult) -> None:
        """hooks.after_turn: one JSON event on stdin after the turn is closed."""
        if not after_turn_commands:
            return
        from kraken import hooks

        for command in after_turn_commands:
            hooks.run_hook(
                command,
                {
                    "event": "turn",
                    "session": journal.session,
                    "turn": result.turn,
                    "answer": result.answer,
                    "reason": result.reason,
                    "tool_calls": result.tool_calls,
                    "tokens": result.tokens,
                },
                journal,
            )

    # Named lifecycle events (docs/22) once per turn build; config `hooks.<Event>`
    # and plugin manifests feed the same bus, and observers cannot veto.
    from kraken import hooks as hooks_mod

    hook_bus = hooks_mod.bus_for(
        journal, config=config, home=home, env=dict(source_env)
    )

    mcp_specs = _mcp_specs(config)
    tools = wiring.AuditedTools(
        audit.Audit(journal, clock, secrets=_secrets(config, source_env, home)),
        mode=mode,
        approver=approver,
        specs={**wiring.catalog_specs(), **mcp_specs},
        home=home,
        # The workspace is the directory the turn was started in; that is what
        # `inside` meant in the approval table and what the sandbox cages paths
        # to. Without it every write counted as inside, so nothing was asked.
        workspace=Path.cwd(),
        confine=bool(config.get("harness.sandbox")),
        allow=tuple(_str_list(config, "harness.allow")),
        tool_env=tuple(_str_list(config, "harness.tool_env")),
        control_root=Path(home),
        taint_state=taint_state,
        taint_enabled=taint_enabled,
        isolation=found_isolation,
        after_tool=(
            str(config.get("hooks.after_tool") or ""),
            *hook_commands(home, "after_tool"),
        ),
        snapshots=bool(config.get("harness.checkpoints")),
        bus=hook_bus,
    )
    environment = {
        "os": sys.platform,
        "shell": (env or os.environ).get("SHELL", ""),
        "cwd": os.getcwd(),
        "tools": _binary_hint(),
    }
    # Memory and live knowledge are context, not tool state: the store is read
    # here because this is the one place a turn's prompt is assembled. Before
    # this, `memory` and `knowledge` could be written but never reached the
    # model, so section 5 and 6 were always empty.
    identity_text = identity_for(config).text
    prompt_environment = {key: value for key, value in environment.items() if value}

    def build_prompt() -> str:
        """The system prompt for a turn, rebuilt at the start of each turn.

        Memory and knowledge are read fresh here: a fact the agent saved with
        the memory or knowledge tool during one turn has to reach the model in
        the next one without restarting the engine. Identity and environment
        stay as the session opened with -- identity changes go through the
        pinned-hash approval, not through a silent re-read.
        """
        return build_from_config(
            config,
            identity=identity_text,
            project_notes=project_notes(config, Path.cwd()),
            environment=prompt_environment,
            memory=MemoryStore(Path(home) / "memory.json").all_facts(),
            knowledge=[
                (claim.state, claim.text)
                for claim in KnowledgeStore(Path(home) / "knowledge.json", clock).query()
            ],
            # Skill names and descriptions are re-read each turn: a skill the
            # agent just wrote is on the menu of its next turn.
            skills=[
                (skill.name, skill.description)
                for skill in SkillStore(Path(home) / "skills").list_skills()
            ],
        )

    system = build_prompt()
    budget_limits = (
        _limit(config, "budget.max_tokens_per_turn", DEFAULT_TOKENS),
        _limit(config, "budget.max_tool_calls_per_turn", DEFAULT_TOOL_CALLS),
        _limit(config, "budget.max_wall_s_per_turn", DEFAULT_WALL_S),
    )
    if bool(config.get("harness.tool_search")):
        # Only the core tier goes on the wire; the rest is found by name
        # through tool_search and appended by the loop as it arrives.
        wire_tools = [spec.wire() for spec in CATALOG if "tier1" in spec.tags]
    else:
        wire_tools = [spec.wire() for spec in CATALOG]
    wire_tools += [spec.wire() for spec in mcp_specs.values()]
    window_tokens = _limit(config, "context.window_tokens", DEFAULT_WINDOW)
    retries = _limit(config, "provider.retries", 0)
    # The asker answers the clarify tool: the wire server owns the question,
    # the tool only waits on it.
    tools.asker = asker
    # The delegator executes through the same audited tool path the loop
    # uses, so a delegated turn's tool calls are journaled like any other.
    tools.delegator = Delegator(
        journal=journal,
        provider=provider,
        clock=clock,
        execute=tools,
        system=system,
        tools=wire_tools,
        budget_limits=budget_limits,
        max_depth=_limit(config, "budget.max_delegation_depth", 3),
        window_tokens=window_tokens,
        retries=retries,
        fallbacks=fallback_providers,
        tainted=lambda: taint_state.on,
        bus=hook_bus,
    )
    loop = Loop(
        journal=journal,
        provider=provider,
        clock=clock,
        execute=tools,
        budget=Budget(
            max_tokens=budget_limits[0],
            max_tool_calls=budget_limits[1],
            max_wall_s=budget_limits[2],
        ),
        tools=wire_tools,
        system=system,
        prompt_builder=build_prompt,
        window_tokens=window_tokens,
        retries=retries,
        fallbacks=fallback_providers,
        tainted=lambda: taint_state.on,
        repeat_limit=_limit(config, "harness.repeat_limit", 3),
        parallel_workers=_limit(config, "harness.parallel_tools", 0),
        post_turn=after_turn_hook,
        bus=hook_bus,
    )
    hooks_mod.emit_event(
        hook_bus,
        "SessionStart",
        {
            "session": journal.session,
            "cwd": os.getcwd(),
            "model": getattr(provider, "model", ""),
        },
    )
    return loop, journal


def run_once(
    prompt: str,
    home: Path,
    *,
    env: dict[str, str] | None = None,
    provider=None,
    approver=None,
    provider_name: str | None = None,
    images: list[str] | None = None,
) -> TurnRun:
    """One prompt, one turn. Raises ConfigError/ProviderError with the real text.

    `env` is passed explicitly so a test never reads the developer's real
    credentials, and so the provider choice is visible at the call site.
    """
    environment = dict(os.environ) if env is None else env
    config = load_config(Path(home) / "config.toml")
    fallbacks: list[Provider] = []
    if provider is None:
        chain_env = dict(environment)
        if provider_name:
            chain_env["KRAKEN_PROVIDER"] = provider_name
        chain = build_chain(config, chain_env, home=home)
        provider, fallbacks = chain[0], chain[1:]
    loop, journal = build_loop(
        config, home, provider, approver=approver, env=environment, fallbacks=fallbacks
    )
    result = loop.run(prompt, images=images)
    return TurnRun(
        session=journal.session,
        turn=result.turn,
        answer=result.answer,
        reason=result.reason,
        tool_calls=result.tool_calls,
        tokens=result.tokens,
    )


def run_command(args, out=None, err=None) -> int:
    """`kraken run` from argparse. Answer on stdout, everything else on stderr."""
    out = sys.stdout if out is None else out
    err = sys.stderr if err is None else err
    text = args.prompt if args.prompt else sys.stdin.read()
    if not text.strip():
        print("run: empty prompt", file=err)
        return EXIT_BAD_CALL

    home = Path(args.home) if getattr(args, "home", None) else config_home()
    try:
        environment = dict(os.environ)
        if getattr(args, "model", None):
            environment["KRAKEN_MODEL"] = str(args.model)
        result = run_once(
            text,
            home,
            env=environment,
            provider_name=getattr(args, "provider", None),
            images=getattr(args, "image", None),
        )
    except (ConfigError, ProviderError) as error:
        # The config's or the provider's own words, whole: a summary here is the
        # operator losing the one line that explains the failure.
        print(str(error), file=err)
        return EXIT_FAILED

    if getattr(args, "json", False):
        print(json.dumps(_as_dict(result), ensure_ascii=False), file=out)
    else:
        print(result.answer, file=out)
        print(
            f"turn {result.turn} reason={result.reason} "
            f"tools={result.tool_calls} tokens={result.tokens}",
            file=err,
        )
    return EXIT_OK


def _as_dict(result: TurnRun) -> dict[str, object]:
    return {
        "session": result.session,
        "turn": result.turn,
        "answer": result.answer,
        "reason": result.reason,
        "tool_calls": result.tool_calls,
        "tokens": result.tokens,
    }
