"""The stdio wire server: one session, requests in, events out.

Design notes that are decisions, not preferences:

- Every request gets exactly one reply event. A request that cannot be served
  produces `error`, never silence, because silence is indistinguishable from a
  hung engine in a client UI.
- A fatal error stops the loop and the reason is written whole. A truncated
  fatal message is how an operator learns nothing at the moment they need it.
- EOF on stdin stops the loop. The client dying must not leave an orphan.
- Approval is asked over the wire and answered over the wire. The reader that
  waits for the answer is the same iterator that feeds the request loop, so an
  approval cannot be overtaken by a later prompt.
"""

from __future__ import annotations

import json
import os
import queue
import re
import sys
import threading
import time
from pathlib import Path
from typing import IO, Iterable

from kraken import wire

# pi's thinking levels, in cycle order; "off" sends no reasoning effort.
THINKING_LEVELS = ("off", "minimal", "low", "medium", "high")
from kraken.clock import SystemClock
from kraken import preview
from kraken.config import Config, ConfigError, config_home, load_config
from kraken.harness import approval
from kraken.identity import load_identity
from kraken.journal import Journal, JournalError, Record, new_id
from kraken.knowledge import KnowledgeStore
from kraken.loop import Loop
from kraken.prompt import identity_for
from kraken.provider import (
    Provider,
    ProviderError,
    ToolCall,
    abort_inflight,
    build_chain,
)
from kraken.replay import summarize
from kraken.session import Session, SessionStore
from kraken.tools import CATALOG, ToolSpec

CATALOG_BY_NAME: dict[str, ToolSpec] = {spec.name: spec for spec in CATALOG}

# Custom slash commands live as `.kraken/commands/<name>.md`; the name is a
# slug so it can never walk out of that directory.
_COMMAND_NAME = re.compile(r"^[a-z0-9][a-z0-9_-]{0,40}$")

# Directories the `files` picker never walks: dependency and VCS trees are not
# files the user is about to reference, and walking them makes the reply slow.
_SKIP_DIRS = frozenset(
    {
        ".git",
        "node_modules",
        ".venv",
        "venv",
        "target",
        "__pycache__",
        ".mypy_cache",
        ".pytest_cache",
        "dist",
        "build",
        ".next",
    }
)
_FILES_LIMIT = 400


def _fuzzy(text: str, query: str) -> bool:
    """Subsequence match, case-insensitive: the query's letters appear in order."""
    at = 0
    lowered = text.lower()
    for ch in query.lower():
        found = lowered.find(ch, at)
        if found < 0:
            return False
        at = found + 1
    return True


def _workspace_files(query: str, root: Path | None = None) -> list[str]:
    """Relative paths under the engine's workspace, optionally fuzzy-filtered."""
    base = Path.cwd() if root is None else root
    found: list[str] = []
    for dirpath, dirnames, filenames in os.walk(base):
        dirnames[:] = sorted(name for name in dirnames if name not in _SKIP_DIRS)
        relative_dir = Path(dirpath).relative_to(base)
        for name in sorted(filenames):
            relative = name if relative_dir == Path(".") else (relative_dir / name).as_posix()
            if query and not _fuzzy(relative, query):
                continue
            found.append(relative)
            if len(found) >= _FILES_LIMIT:
                return found
    return found

# Fixed vocabulary for the reason a client shows next to an approval prompt.
_RISK_REASON = {
    "exec": "irreversible",
    "write": "outside_workspace",
    "destructive": "destructive",
    "net": "internal_host",
}


def _reason_for_risk(risk: str) -> str:
    return _RISK_REASON.get(risk, "irreversible")

# Queue markers. EOF ends the request loop and an approval wait; CANCEL wakes
# an approval wait so a cancelled turn cannot leave the harness blocked on a
# question that no longer matters.
_EOF = object()
_CANCEL = object()


def _flags(args: str, valued: tuple[str, ...] = ()) -> tuple[list[str], dict[str, str]]:
    """Split a slash argument line into positionals and flags.

    Flags named in `valued` take the next token as their value (`--retract
    <id>`); any other `--name` is a switch stored with an empty value. Quoting
    is not parsed on purpose: the line is a few words, and a path with spaces
    is a job for the `@` picker, not for a grammar nobody asked for.
    """
    tokens = args.split()
    positionals: list[str] = []
    flags: dict[str, str] = {}
    index = 0
    while index < len(tokens):
        token = tokens[index]
        if token.startswith("--") and len(token) > 2:
            name = token[2:]
            if name in valued and index + 1 < len(tokens) and not tokens[index + 1].startswith("--"):
                flags[name] = tokens[index + 1]
                index += 2
                continue
            flags[name] = ""
            index += 1
            continue
        positionals.append(token)
        index += 1
    return positionals, flags


class StdioServer:
    def __init__(
        self,
        session: str,
        store: SessionStore,
        out: IO[str],
        model: str = "",
        version: str = "0.0.0",
        home: Path | None = None,
        provider: Provider | None = None,
        config: Config | None = None,
    ) -> None:
        self.session = session
        self.store = store
        self.out = out
        self.model = model
        self.version = version
        self.home = Path(home) if home is not None else None
        self.provider = provider
        self.config = config
        self.stopped = False
        self._loop: Loop | None = None
        self._journal: Journal | None = None
        self._session: Session | None = None
        # Requests arrive on a reader thread so a cancel can be acted on while
        # a turn (or an approval wait) is holding the request loop. The queue
        # keeps the ordering: a prompt is still served before the line after it.
        self._inbox: queue.Queue[object] = queue.Queue()
        self._emit_lock = threading.Lock()
        self._state_lock = threading.Lock()
        self._serving = False
        self._turn_active = False
        self._turn_pending = 0
        self._approval_pending = False
        self._cancel = threading.Event()
        self._turn = ""
        self._config_error = ""
        self._provider_error = ""
        # Shared with the audited tools; the only handle that can clear taint.
        self._taint_state = None
        # The harness tool table (catalog + discovered MCP tools), kept for
        # the /mcp panel and for a spec lookup that knows those tools too.
        self._tool_specs: dict[str, ToolSpec] = {}
        # The conversation so far, handed back to the loop on the next prompt
        # (docs/05: one session is one conversation). Seeded from the journal so
        # a reopened session remembers its turns; after every turn it is the
        # loop's own post-turn history, tool calls included.
        self._history: list[dict[str, object]] = []
        self._history_seeded = False
        # The two modes `ready` carries for the status line (docs/08).
        self._approval_mode = "ask"
        # pi's thinking level (/thinking): "off" or one of THINKING_LEVELS;
        # handed to the provider as reasoning effort on every request.
        self._thinking = "off"
        self._isolation = "none"
        self._question_seq = 0
        # Approvals answered "session" (or "always"): the exact call signature
        # this server answers itself for the rest of the session.
        self._session_allows: set[str] = set()

    def emit(self, evt: wire.Event) -> None:
        # The reader thread emits wire errors while a turn holds the loop, so
        # two events must not interleave halfway through a line.
        with self._emit_lock:
            self.out.write(evt.to_json() + "\n")
            self.out.flush()

    def _prepare(self) -> None:
        """Load the config and provider once, before `ready` names the model.

        A config or provider failure is announced, not raised: the session can
        still be inspected through slash commands, and the doctor's advice is
        more useful than a traceback on a pipe.
        """
        try:
            self.config = self.config or load_config(
                (self.home / "config.toml") if self.home is not None else None
            )
        except ConfigError as error:
            self._config_error = str(error)
            return
        self.model = str(self.config.get("provider.model") or "")
        self._approval_mode = str(self.config.get("harness.approval") or "ask")
        from kraken.harness import isolation as isolation_mod

        self._isolation = isolation_mod.detect(env=dict(os.environ)).mode
        home = self.home if self.home is not None else config_home()
        fallbacks: list[Provider] = []
        if self.provider is None:
            try:
                chain = build_chain(self.config, dict(os.environ), home=home)
            except ProviderError as error:
                self._provider_error = str(error)
                return
            self.provider = chain[0]
            fallbacks = chain[1:]
        from kraken.runner import build_loop

        try:
            self._session = self.store.ensure(self.session, cwd=os.getcwd())
            self._loop, self._journal = build_loop(
                self.config,
                home,
                self.provider,
                approver=self._ask,
                env=dict(os.environ),
                session=self._session,
                fallbacks=fallbacks,
                asker=self._question,
            )
            self._apply_thinking()
        except Exception as error:  # noqa: BLE001 - reported, never swallowed
            # A broken identity, config or session journal blocks the turn; it
            # must not take the whole wire session down before `ready` is even
            # written.
            self._config_error = str(error)
            return
        self._wrap_loop()

    def _wrap_loop(self) -> None:
        """Put the wire's events around the loop's execute. Re-run after the
        loop is rebuilt for another session (/rewind) so tool calls keep
        being announced on the same wire."""
        loop = self._loop
        if loop is None:
            return
        base = loop.execute
        self._taint_state = getattr(base, "taint_state", None)
        spec_table = getattr(base, "specs", {})
        self._tool_specs = spec_table if isinstance(spec_table, dict) else {}

        def execute(call):
            spec = self._tool_specs.get(call.name) or CATALOG_BY_NAME.get(call.name)
            risk = spec.risk if spec is not None else "unknown"
            summary = (
                approval.Request(call.id, spec, call.arguments).summary()
                if spec is not None
                else f"{call.name}: {json.dumps(call.arguments, sort_keys=True)}"
            )
            self.emit(wire.tool_call(self._turn, call.id, call.name, summary, risk))
            was_tainted = bool(self._taint_state.on) if self._taint_state is not None else False
            outcome = base(call)
            if self._taint_state is not None and self._taint_state.on and not was_tainted:
                # One event when the flag flips, not per tainted tool: the
                # status line changes once and the transcript says why.
                self.emit(wire.taint(True, call.name, call.id))
            self.emit(wire.tool_result(call.id, outcome.ok, outcome.text, outcome.ms))
            return outcome

        loop.execute = execute

    def _adopt_session(self, session: Session) -> None:
        """Point this server at another session in place: the journal, the
        loop and the history follow, so the next prompt continues the adopted
        session. /rewind calls this with the fork it just wrote."""
        config = self.config
        if config is None:
            # The caller refused already; a server without a config has no
            # loop to rebuild.
            return
        home = self.home if self.home is not None else config_home()
        from kraken.runner import build_loop

        fallbacks = getattr(self._loop, "fallbacks", []) if self._loop is not None else []
        loop, journal = build_loop(
            config,
            home,
            self.provider,
            approver=self._ask,
            env=dict(os.environ),
            session=session,
            fallbacks=fallbacks,
            asker=self._question,
        )
        self._apply_thinking()
        self.session = session.id
        self._session = session
        self._loop = loop
        self._journal = journal
        self._history = []
        self._history_seeded = False
        self._wrap_loop()

    def _approval_timeout(self) -> float:
        value = self.config.get("harness.approval_timeout_s") if self.config is not None else None
        return float(value) if isinstance(value, int) and value > 0 else 300.0

    def _ask(self, request: approval.Request, summary: str) -> str | None:
        """Ask the client and wait for the answer for this call only.

        EOF while waiting is silence, and silence is not consent: the same rule
        the harness applies in-process. Requests that are not the answer are
        refused with a reason instead of being silently queued. A cancel wakes
        the wait with `deny`, because a question whose turn is gone is not
        still waiting to be answered.
        """
        if not self._serving:
            return None
        signature = self._allow_signature(request)
        if signature in self._session_allows:
            # A session allow already answered this exact call: approve without
            # asking again.
            return "approve"
        with self._state_lock:
            self._approval_pending = True
        try:
            # The reader may have set the flag between the loop's last check
            # and this call. Without this check the approval would wait for an
            # answer to a question whose turn is already cancelled.
            if self._cancel.is_set():
                return "deny"
            self.emit(
                wire.approval_request(
                    request.call_id,
                    summary,
                    _reason_for_risk(request.tool.risk),
                    preview.diff_lines(request.tool.name, request.arguments, Path.cwd()),
                    str(request.arguments.get("path") or ""),
                    timeout_s=int(self._approval_timeout()),
                )
            )
            from kraken import hooks as hooks_mod

            hooks_mod.emit_event(
                getattr(self._loop, "bus", None) if self._loop is not None else None,
                "Notification",
                {
                    "kind": "approval_request",
                    "call_id": request.call_id,
                    "tool": request.tool.name,
                    "risk": request.tool.risk,
                    "summary": summary,
                },
            )
            deadline = time.monotonic() + self._approval_timeout()
            while True:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    # Silence past the deadline is not consent (docs/07), and
                    # "timeout" is recorded apart from a silent EOF.
                    return "timeout"
                try:
                    item = self._inbox.get(timeout=remaining)
                except queue.Empty:
                    # The wait itself ran out: a timeout, not silence.
                    return "timeout"
                if item is _EOF:
                    # Put it back so the request loop also stops.
                    self._inbox.put(_EOF)
                    return None
                if item is _CANCEL:
                    return "deny"
                if self.stopped:
                    return None
                answer = item
                if not isinstance(answer, wire.Request):
                    continue
                if answer.t == "shutdown":
                    self.stopped = True
                    return None
                if answer.t == "cancel":
                    self._cancel.set()
                    return "deny"
                if answer.t == "approval":
                    if answer.fields.get("call_id") != request.call_id:
                        self.emit(
                            wire.error(
                                "harness",
                                "approval does not answer the pending call",
                                f"pending call_id={request.call_id}",
                            )
                        )
                        continue
                    intent = answer.fields.get("intent")
                    if intent == "approve":
                        return "approve"
                    if intent == "deny":
                        return "deny"
                    if intent in ("session", "always"):
                        # "session": remember this exact call for the rest of
                        # this run. "always": also write the persistent rule
                        # the config has (an exact shell cmd in harness.allow).
                        self._session_allows.add(signature)
                        if intent == "always":
                            self._persist_allow(request)
                        return "approve"
                    self.emit(wire.error("wire", f"unknown approval intent {intent!r}"))
                    return None
                self.emit(
                    wire.error(
                        "harness",
                        "an approval is pending",
                        f"answer call_id={request.call_id} before sending {answer.t}",
                    )
                )
        finally:
            with self._state_lock:
                self._approval_pending = False

    def _allow_signature(self, request: approval.Request) -> str:
        """Identity of one approval question: the tool and its exact arguments.
        A session allow remembers this signature and nothing broader."""
        return f"{request.tool.name}:{json.dumps(request.arguments, sort_keys=True, default=str)}"

    def _persist_allow(self, request: approval.Request) -> None:
        """The persistent rule an "always" answer stands for: an exact shell
        command in harness.allow (the only persistent allow rule the config
        has). Other tools stay at the session allow."""
        if request.tool.name != "shell" or self.config is None or self.config.path is None:
            return
        cmd = request.arguments.get("cmd")
        if not isinstance(cmd, str) or cmd.strip() == "":
            return
        from kraken.config import ConfigError as _ConfigError
        from kraken.config import set_allow

        allow_raw = self.config.get("harness.allow")
        allow_items = allow_raw if isinstance(allow_raw, list) else []
        current = [str(item) for item in allow_items]
        if cmd in current:
            return
        try:
            set_allow(self.config.path, [*current, cmd])
            self.config.values["harness.allow"] = [*current, cmd]
        except (_ConfigError, OSError):
            return
        if self._loop is not None:
            setattr(self._loop.execute, "allow", (*current, cmd))

    def _cost_rate(self, key: str) -> float:
        """USD per million tokens from the config (`cost.input_per_m`,
        `cost.output_per_m`); 0 when unset, so the footer shows no money."""
        if self.config is None:
            return 0.0
        value = self.config.get(key)
        if isinstance(value, (int, float)) and not isinstance(value, bool) and value > 0:
            return float(value)
        return 0.0

    def _apply_thinking(self) -> None:
        """Hand the pi thinking level to the loop as reasoning effort ("off"
        means the endpoint's default, so the request carries none)."""
        if self._loop is None:
            return
        self._loop.reasoning_effort = "" if self._thinking == "off" else self._thinking

    def _question(
        self,
        question: str,
        choices: list[str] | None = None,
        secret: bool = False,
    ) -> str | None:
        """Ask the client one question and wait for its answer (the clarify
        tool). EOF, shutdown, cancel or the timeout is `None`: no answer, not
        an empty one."""
        if not self._serving:
            return None
        self._question_seq += 1
        qid = f"q{self._question_seq}"
        with self._state_lock:
            self._approval_pending = True
        try:
            if self._cancel.is_set():
                return None
            self.emit(
                wire.question_request(
                    qid,
                    question,
                    list(choices or []),
                    secret,
                    timeout_s=int(self._approval_timeout()),
                )
            )
            deadline = time.monotonic() + self._approval_timeout()
            while True:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    return None
                try:
                    item = self._inbox.get(timeout=remaining)
                except queue.Empty:
                    return None
                if item is _EOF:
                    self._inbox.put(_EOF)
                    return None
                if item is _CANCEL:
                    return None
                if self.stopped:
                    return None
                if not isinstance(item, wire.Request):
                    continue
                if item.t == "shutdown":
                    self.stopped = True
                    return None
                if item.t == "cancel":
                    self._cancel.set()
                    return None
                if item.t == "question":
                    if item.fields.get("id") != qid:
                        self.emit(
                            wire.error(
                                "harness",
                                "question answer does not match the pending question",
                                f"pending id={qid}",
                            )
                        )
                        continue
                    answer = item.fields.get("answer")
                    return answer if isinstance(answer, str) else ""
                self.emit(
                    wire.error(
                        "harness",
                        "a question is pending",
                        f"answer id={qid} before sending {item.t}",
                    )
                )
        finally:
            with self._state_lock:
                self._approval_pending = False

    def _pump(self, lines: Iterable[str]) -> None:
        """Read stdin on a thread, so cancel is seen while a turn is running.

        Parsing here is deliberate: a cancel is a flag for the running turn,
        not a request queued behind it. Everything else keeps its order in the
        inbox, and a malformed line is answered the moment it arrives.
        """
        try:
            for line in lines:
                try:
                    request = wire.parse_request(line)
                except wire.WireError as error:
                    self.emit(wire.error("wire", str(error), fatal=False))
                    continue
                if request.t == "cancel":
                    with self._state_lock:
                        busy = self._turn_active or self._turn_pending > 0
                        waiting = self._approval_pending
                    if busy:
                        self._cancel.set()
                        if waiting:
                            self._inbox.put(_CANCEL)
                        # A turn blocked in a socket read would otherwise sit
                        # until its timeout: close the response under it.
                        abort_inflight()
                        continue
                if request.t == "prompt":
                    # Only a prompt that can become a turn counts as pending;
                    # a prompt with no text is answered with an error and must
                    # not leave the server thinking a turn is waiting.
                    if isinstance(request.fields.get("text"), str):
                        with self._state_lock:
                            self._turn_pending += 1
                self._inbox.put(request)
        except Exception as error:  # noqa: BLE001 - a dead reader must be an event
            self.emit(wire.error("wire", f"reading stdin failed: {error}", fatal=True))
            self.stopped = True
        finally:
            self._inbox.put(_EOF)

    def handle(self, request: wire.Request) -> None:
        if request.t == "shutdown":
            self.stopped = True
            return
        if request.t == "prompt":
            text = request.fields.get("text")
            if not isinstance(text, str):
                self.emit(wire.error("wire", "prompt without text"))
                return
            raw_images = request.fields.get("images")
            images = (
                [str(item) for item in raw_images]
                if isinstance(raw_images, list) and raw_images
                else None
            )
            self._prompt(text, images=images)
            return
        if request.t == "slash":
            command = request.fields.get("command")
            if not isinstance(command, str):
                self.emit(wire.error("wire", "slash without command"))
                return
            args = request.fields.get("args")
            try:
                self._slash(command, args if isinstance(args, str) else "")
            except Exception as error:  # noqa: BLE001 - one bad panel must not end the session
                # A `slash.result` is also how the client's pending-panel queue
                # advances. An `error` here left the panel pending forever and
                # the next reply filled the wrong panel.
                self.emit(wire.slash_result(False, 1, stdout="", stderr=str(error)))
            return
        if request.t == "approval":
            self.emit(
                wire.error(
                    "harness",
                    "no approval is outstanding",
                    f"call_id={request.fields.get('call_id')!r}",
                )
            )
            return
        if request.t == "cancel":
            self.emit(wire.error("engine", "nothing to cancel"))
            return

    def _emit_delta(self, text: str) -> None:
        """Forward one streamed fragment with the turn it belongs to."""
        if text:
            self.emit(wire.delta(self._turn, text))

    def _emit_thinking(self, text: str) -> None:
        """Forward one reasoning fragment on its own delta channel."""
        if text:
            self.emit(wire.delta(self._turn, text, channel="reasoning"))

    def _seed_history(self) -> None:
        """Rebuild the conversation from the journal once, on the first prompt.

        Reopening a session id must not start a blank conversation, and a
        restart between prompts must not lose the earlier turns. Delegated
        child turns carry `parent_turn` and are skipped: they are not this
        conversation's messages.
        """
        if self._history_seeded or self._journal is None:
            return
        self._history_seeded = True
        try:
            records = self._journal.read_all()
        except JournalError:
            # A chain this bad cannot be appended to either; the session load
            # reports it. Starting from an empty history is the honest default.
            return
        history: list[dict[str, object]] = []
        pending_prompt: str | None = None
        for record in records:
            if record.kind == "turn.start" and not record.payload.get("parent_turn"):
                prompt = record.payload.get("prompt")
                pending_prompt = prompt if isinstance(prompt, str) else None
            elif record.kind == "turn.end" and pending_prompt is not None:
                answer = record.payload.get("answer")
                history.append({"role": "user", "content": pending_prompt})
                if isinstance(answer, str) and answer:
                    history.append({"role": "assistant", "content": answer})
                pending_prompt = None
        self._history = history

    def _prompt(self, text: str, images: list[str] | None = None) -> None:
        turn = new_id(SystemClock().now_ms())
        with self._state_lock:
            self._turn_pending = max(0, self._turn_pending - 1)
            self._turn_active = True
        try:
            self.emit(wire.turn_start(turn, text))
            if self._loop is None or self.provider is None:
                # A turn needs a provider. Without one the honest answer is that
                # the engine is not wired, not a fabricated reply. The provider's
                # own words are the detail: naming the variable to set is the
                # fix. A provider that exists but whose loop failed names that
                # cause instead of blaming a provider already configured.
                if self.provider is None:
                    message = "no provider configured for the stdio server"
                    detail = (
                        self._provider_error
                        or self._config_error
                        or "set provider.base_url and provider.api_key_env, or use the "
                        "in-process runner"
                    )
                else:
                    message = "engine not wired"
                    detail = self._config_error or "the loop could not be built"
                self.emit(wire.error("engine", message, detail))
                self.emit(wire.turn_end(turn, "", 0, reason="error"))
                return
            if self._session is not None and not self._session.title:
                try:
                    self.store.set_title(self.session, text.strip().splitlines()[0][:80])
                    self._session = self.store.load(self.session)
                except (KeyError, IndexError, OSError, JournalError):
                    # A title is a convenience; an empty prompt or a journal that
                    # went bad between turns is not a reason to lose the turn.
                    pass

            self._turn = turn
            self._loop.delta_sink = self._emit_delta
            self._loop.thinking_sink = self._emit_thinking
            self._loop.cancelled = self._cancel.is_set
            self._seed_history()
            started = SystemClock().now_ms()
            try:
                result = self._loop.run(
                    text, messages=list(self._history), turn=turn, images=images
                )
            except KeyboardInterrupt:
                # Ctrl+C lands inside a blocked socket read as a
                # BaseException, so the `except Exception` below never saw
                # it: the whole engine died with a traceback and the client
                # lost the session. One interrupted turn ends the turn and
                # nothing else -- the client owns the lifecycle and can
                # still send cancel or shutdown.
                self.emit(wire.error("engine", "interrupted", fatal=False))
                self.emit(
                    wire.turn_end(
                        turn, "", SystemClock().now_ms() - started, reason="cancelled"
                    )
                )
                return
            except Exception as error:
                self.emit(wire.error("engine", str(error), fatal=True))
                self.emit(
                    wire.turn_end(
                        turn, "", SystemClock().now_ms() - started, reason="aborted"
                    )
                )
                self.stopped = True
                return
            # What the next prompt sees: this turn's messages on top of the
            # earlier ones, already compacted by the loop if they were big.
            self._history = [dict(message) for message in result.history]
            elapsed = SystemClock().now_ms() - started
            if result.reason == "provider_error":
                self.emit(wire.error("provider", result.answer, fatal=False))
                self.emit(wire.turn_end(turn, "", elapsed, reason="provider_error"))
                return
            if result.reason == "budget":
                kind = result.budget_kind or "tokens"
                if kind == "tool_calls":
                    used = result.tool_calls
                    limit = self._loop.budget.max_tool_calls
                elif kind == "wall_s":
                    used = elapsed // 1000
                    limit = self._loop.budget.max_wall_s
                else:
                    kind = "tokens"
                    used = result.tokens
                    limit = self._loop.budget.max_tokens
                self.emit(wire.budget(kind, used, limit))
                if kind != "tokens":
                    self.emit(wire.budget("tokens", result.tokens, self._loop.budget.max_tokens))
            else:
                # The status line's "tokens left": the engine says what it spent
                # and what the ceiling was, and the client only draws it.
                self.emit(wire.budget("tokens", result.tokens, self._loop.budget.max_tokens))
            self.emit(
                wire.turn_end(
                    turn,
                    result.answer,
                    elapsed,
                    reason=result.reason,
                    prompt_tokens=result.usage.prompt_tokens,
                    completion_tokens=result.usage.completion_tokens,
                    cache_read_tokens=result.usage.cache_read_tokens,
                    cache_write_tokens=result.usage.cache_write_tokens,
                    tool_calls=result.tool_calls,
                )
            )
        finally:
            if self._loop is not None:
                self._loop.delta_sink = None
                self._loop.thinking_sink = None
                self._loop.cancelled = None
            with self._state_lock:
                self._turn_active = False
                self._cancel.clear()

    def _slash(self, command: str, args: str) -> None:
        """The panel fetches (docs/08-tui.md): data on open, over the wire.

        Each answer is stdout the client parses itself -- JSON for the
        panels that render rows, plain lines for the replay summary. A
        command this server cannot answer keeps the honest error.
        """
        if command == "compact":
            # Compaction itself runs inside a turn (loop.py) the moment the
            # request passes 80% of the window; this slash reports the numbers
            # so an operator can see the window, the mark and past squeezes.
            from kraken.context import COMPACT_AT

            window = self.config.get("context.window_tokens") if self.config is not None else None
            window_tokens = window if isinstance(window, int) else 0
            lines = [
                f"window={window_tokens} threshold={int(window_tokens * COMPACT_AT)} automatic=on"
            ]
            compactions: list[Record] = (
                [r for r in self._journal.read_all() if r.kind == "context.compact"]
                if self._journal is not None
                else []
            )
            if not compactions:
                lines.append("compactions=0")
            else:
                last = compactions[-1].payload
                lines.append(
                    f"compactions={len(compactions)} last={last.get('before')}->{last.get('after')}"
                )
            self.emit(wire.slash_result(True, 0, stdout="\n".join(lines)))
            return
        if command == "verify":
            if self._journal is None:
                self.emit(wire.slash_result(False, 2, stderr="verify: no journal in this session"))
                return
            intact, broken = self._journal.verify()
            if not intact:
                detail = ""
                try:
                    self._journal.read_all()
                except JournalError as error:
                    detail = f" ({error})"
                self.emit(
                    wire.slash_result(
                        False,
                        1,
                        stderr=f"BROKEN {self.session} at record {broken}{detail}",
                    )
                )
                return
            from kraken.anchor import AnchorError, read_anchor

            records = self._journal.read_all()
            lines = [f"ok {self.session}: {len(records)} record(s), chain intact"]
            try:
                anchor = read_anchor(self.home if self.home is not None else Path("."), self.session)
            except AnchorError as error:
                self.emit(wire.slash_result(False, 1, stderr=f"ANCHOR unreadable: {error}"))
                return
            if anchor is None:
                lines.append("anchor: none")
            else:
                head = (
                    records[anchor.count - 1].hash
                    if 0 < anchor.count <= len(records)
                    else None
                )
                if head != anchor.head:
                    lines.append(f"anchor: head-mismatch at count {anchor.count}")
                else:
                    lines.append(f"anchor: ok (count {anchor.count})")
            self.emit(wire.slash_result(True, 0, stdout="\n".join(lines)))
            return
        if command == "thinking":
            level = args.strip().lower()
            if level == "":
                self.emit(
                    wire.slash_result(
                        True,
                        0,
                        stdout=f"thinking: {self._thinking} "
                        f"(levels: {', '.join(THINKING_LEVELS)})",
                    )
                )
                return
            if level not in THINKING_LEVELS:
                self.emit(
                    wire.slash_result(
                        False,
                        2,
                        stderr=f"thinking: unknown level {level!r}; "
                        f"try {', '.join(THINKING_LEVELS)}",
                    )
                )
                return
            self._thinking = level
            self._apply_thinking()
            self.emit(wire.settings(level))
            self.emit(wire.slash_result(True, 0, stdout=f"thinking: {level}"))
            return

        if command == "usage":
            positionals, flags = _flags(args, ("session",))
            target = flags.get("session") or (positionals[0] if positionals else self.session)
            try:
                journal = (
                    self._journal
                    if target == self.session and self._journal is not None
                    else self.store.journal_for(target)
                )
                records = journal.read_all()
            except (JournalError, ValueError) as error:
                self.emit(wire.slash_result(False, 1, stderr=f"usage: {error}"))
                return
            tokens = turns = tool_calls = 0
            for record in records:
                if record.kind != "turn.end":
                    continue
                turns += 1
                value = record.payload.get("tokens")
                if isinstance(value, int) and not isinstance(value, bool):
                    tokens += value
                calls = record.payload.get("tool_calls")
                if isinstance(calls, int) and not isinstance(calls, bool):
                    tool_calls += calls
            totals = {"session": target, "tokens": tokens, "turns": turns, "tool_calls": tool_calls}
            if "json" in flags:
                self.emit(wire.slash_result(True, 0, stdout=json.dumps(totals)))
            else:
                self.emit(
                    wire.slash_result(
                        True,
                        0,
                        stdout=f"tokens={tokens} turns={turns} tool_calls={tool_calls}",
                    )
                )
            return

        if command == "config":
            if self.config is None:
                self.emit(wire.slash_result(False, 2, stderr="config: not loaded"))
                return
            values = {
                key: value
                for key, value in self.config.values.items()
                if key != "provider.api_key"
            }
            if args.strip() == "--json":
                self.emit(
                    wire.slash_result(
                        True, 0, stdout=json.dumps(values, ensure_ascii=False, sort_keys=True)
                    )
                )
            else:
                lines = [f"{key}: {values[key]}" for key in sorted(values)]
                self.emit(wire.slash_result(True, 0, stdout="\n".join(lines)))
            return
        if command == "doctor":
            from kraken.doctor import TerminalInfo, run as doctor_run

            home = self.home if self.home is not None else Path(".")
            report = doctor_run(
                Path.cwd(),
                home=home,
                env=dict(os.environ),
                terminal=TerminalInfo(tier="plain", width=80, height=24),
            )
            if args.strip() == "--json":
                payload = [
                    {"name": check.name, "status": check.status, "detail": check.detail}
                    for check in report.checks
                ]
                self.emit(wire.slash_result(True, 0, stdout=json.dumps(payload)))
            else:
                self.emit(wire.slash_result(True, 0, stdout=report.render()))
            return
        if command == "rename":
            # `rename <session> <name>` names any session; `rename <name>` names
            # the one you are talking through. The first token picks the form
            # only when it really is a session id: a name with spaces must not
            # be mistaken for a session that happens not to exist.
            rename_tokens = args.split()
            rename_target, rename_name = self.session, " ".join(rename_tokens)
            if len(rename_tokens) >= 2:
                try:
                    self.store.get(rename_tokens[0])
                    rename_target, rename_name = rename_tokens[0], " ".join(rename_tokens[1:])
                except (KeyError, ValueError):
                    pass
            if rename_name == "":
                self.emit(wire.slash_result(False, 2, stderr="rename: name a session"))
                return
            try:
                updated = self.store.rename(rename_target, rename_name)
            except (KeyError, ValueError, JournalError) as error:
                self.emit(wire.slash_result(False, 1, stderr=f"rename: {error}"))
                return
            if rename_target == self.session:
                self._session = updated
            self.emit(
                wire.slash_result(
                    True, 0, stdout=f"renamed {rename_target}: {rename_name or '(no name)'}"
                )
            )
            return

        if command == "shell":
            # `!command` from a client: run it through the same audited shell
            # tool a model call uses -- approval, journal, isolation and all.
            # The client never executes anything itself (docs/08).
            if self._loop is None:
                self.emit(wire.slash_result(False, 2, stderr="shell: engine not wired"))
                return
            script = args.strip()
            if script == "":
                self.emit(wire.slash_result(False, 2, stderr="shell: no command"))
                return
            call = ToolCall(id=new_id(SystemClock().now_ms()), name="shell", arguments={"cmd": script})
            outcome = self._loop.execute(call)
            self.emit(
                wire.slash_result(
                    outcome.ok,
                    0 if outcome.ok else 1,
                    stdout=outcome.text,
                    stderr="" if outcome.ok else outcome.text,
                )
            )
            return
        if command == "files":
            self.emit(wire.slash_result(True, 0, stdout=json.dumps(_workspace_files(args))))
            return
        if command == "map":
            from kraken import pytools

            raw_limit = args.strip()
            limit = int(raw_limit) if raw_limit.isdigit() else 80
            result = pytools.run_python_tool(
                "repo_map",
                {"limit": limit},
                self.home if self.home is not None else config_home(),
                cwd=Path.cwd(),
            )
            self.emit(wire.slash_result(result.ok, 0 if result.ok else 1, stdout=result.text))
            return
        if command == "git":
            from kraken import pytools

            words = args.strip().split()
            action = words[0] if words else "status"
            if action not in ("status", "diff"):
                self.emit(wire.slash_result(False, 2, stderr="git: usage: git status|diff [--staged]"))
                return
            git_tool = "git_status" if action == "status" else "git_diff"
            tool_args: dict[str, object] = {
                "staged": "--staged" in words or "staged" in words
            }
            diff_paths = [word for word in words[1:] if not word.startswith("-") and word != "staged"]
            if action == "diff" and diff_paths:
                tool_args["path"] = diff_paths[0]
            result = pytools.run_python_tool(
                git_tool,
                tool_args,
                self.home if self.home is not None else config_home(),
                cwd=Path.cwd(),
            )
            self.emit(wire.slash_result(result.ok, 0 if result.ok else 1, stdout=result.text))
            return
        if command == "todo":
            from kraken.todo import TodoStore

            home = self.home if self.home is not None else config_home()
            todo_store = TodoStore(home / "todo.json")
            words = args.strip().split(None, 1)
            action = words[0] if words else "list"
            rest = words[1] if len(words) > 1 else ""
            try:
                if action == "list":
                    items = todo_store.items()
                    text = (
                        "\n".join(
                            f"[{'x' if item.done else ' '}] {item.id} {item.text}"
                            for item in items
                        )
                        if items
                        else "no tasks"
                    )
                elif action == "add" and rest.strip():
                    item = todo_store.add(rest.strip())
                    text = f"added {item.id}: {item.text}"
                elif action == "done" and rest.strip():
                    item = todo_store.complete(rest.strip())
                    text = f"done: {item.text}"
                elif action == "clear":
                    todo_store.clear_completed()
                    text = "cleared completed tasks"
                else:
                    self.emit(
                        wire.slash_result(
                            False, 2, stderr="todo: usage: todo [list|add <text>|done <id>|clear]"
                        )
                    )
                    return
            except KeyError as error:
                self.emit(wire.slash_result(False, 1, stderr=f"todo: {error}"))
                return
            self.emit(wire.slash_result(True, 0, stdout=text))
            return
        if command == "worktree":
            from kraken import worktree

            words = args.strip().split()
            action = words[0] if words else "list"
            try:
                root = worktree.repo_root(Path.cwd())
                if action == "list":
                    trees = worktree.list_worktrees(root)
                    text = "\n".join(
                        f"{tree.session}\t{tree.branch}\t{tree.path}" for tree in trees
                    )
                    self.emit(wire.slash_result(True, 0, stdout=text or "no worktrees"))
                    return
                if action not in ("create", "remove") or len(words) < 2:
                    self.emit(
                        wire.slash_result(
                            False, 2, stderr="worktree: usage: worktree list|create <session>|remove <session>"
                        )
                    )
                    return
                if action == "create":
                    info = worktree.create(root, words[1])
                    from kraken import hooks as hooks_mod

                    hooks_mod.emit_event(
                        getattr(self._loop, "bus", None),
                        "WorktreeCreate",
                        {
                            "session": info.session,
                            "path": str(info.path),
                            "branch": info.branch,
                        },
                    )
                    self.emit(
                        wire.slash_result(
                            True, 0, stdout=f"worktree {info.session} at {info.path} on {info.branch}"
                        )
                    )
                    return
                removed = worktree.remove(root, words[1])
                from kraken import hooks as hooks_mod

                hooks_mod.emit_event(
                    getattr(self._loop, "bus", None),
                    "WorktreeRemove",
                    {"session": removed.session, "path": str(removed.path)},
                )
                self.emit(wire.slash_result(True, 0, stdout=f"removed worktree {removed.session} at {removed.path}"))
                return
            except worktree.WorktreeError as error:
                self.emit(wire.slash_result(False, 1, stderr=f"worktree: {error}"))
                return
        if command == "providers":
            if self.config is None:
                self.emit(wire.slash_result(False, 2, stderr="providers: config not loaded"))
                return
            from kraken.provider import resolve_specs

            try:
                specs = resolve_specs(self.config)
            except Exception as error:  # noqa: BLE001 - a panel answer, never a crash
                self.emit(wire.slash_result(False, 1, stderr=f"providers: {error}"))
                return
            rows = [
                {
                    "name": spec.name,
                    "role": "active" if index == 0 else "fallback",
                    "kind": spec.kind,
                    "model": spec.model,
                    "base_url": spec.base_url,
                }
                for index, spec in enumerate(specs)
            ]
            if args.strip() == "--json":
                self.emit(wire.slash_result(True, 0, stdout=json.dumps(rows, ensure_ascii=False)))
            else:
                lines = [
                    f"{row['role']:<8} {row['name']} {row['kind']} {row['model']} at {row['base_url']}"
                    for row in rows
                ]
                self.emit(wire.slash_result(True, 0, stdout="\n".join(lines)))
            return
        if command == "provider":
            # Switch the active provider for the rest of this session. The
            # table has to exist and the chain has to build (oauth login,
            # key env) before the switch is kept; a failed switch changes
            # nothing and records nothing.
            if self.config is None or self._loop is None:
                self.emit(wire.slash_result(False, 2, stderr="provider: engine not wired"))
                return
            words = args.strip().split()
            target = words[0] if words else ""
            if not target:
                self.emit(wire.slash_result(False, 2, stderr="provider: usage: /provider <name>"))
                return
            known = target == "default" or any(
                str(key).startswith(f"providers.{target}.") for key in self.config.values
            )
            if not known:
                self.emit(
                    wire.slash_result(
                        False, 2, stderr=f"provider: no [providers.{target}] table in the config"
                    )
                )
                return
            previous = str(self.config.get("provider.name") or "default")
            if previous == target:
                self.emit(wire.slash_result(True, 0, stdout=f"provider: already on {target}"))
                return
            from kraken.provider import build_chain
            from kraken import hooks as hooks_mod

            previous_model = self.model
            hooks_mod.emit_event(
                getattr(self._loop, "bus", None),
                "PreModelSwitch",
                {"from": previous_model, "to": target, "turn": None},
            )
            home = self.home if self.home is not None else config_home()
            self.config.values["provider.name"] = target
            try:
                chain = build_chain(self.config, dict(os.environ), home=home)
            except ProviderError as error:
                self.config.values["provider.name"] = previous
                self.emit(wire.slash_result(False, 1, stderr=f"provider: {error}"))
                return
            self.provider = chain[0]
            self._loop.provider = chain[0]
            self._loop.fallbacks = chain[1:]
            self.model = chain[0].model
            if self._journal is not None:
                self._journal.append(
                    "provider.switch", {"from": previous, "to": target, "turn": None}
                )
            hooks_mod.emit_event(
                getattr(self._loop, "bus", None),
                "PostModelSwitch",
                {"from": previous_model, "to": chain[0].model, "turn": None},
            )
            hooks_mod.emit_event(
                getattr(self._loop, "bus", None),
                "ConfigChange",
                {"key": "provider.name", "from": previous, "to": target, "turn": None},
            )
            self.emit(
                wire.slash_result(
                    True,
                    0,
                    stdout=f"provider: {previous} -> {target} ({chain[0].kind} {chain[0].model})",
                )
            )
            return
        if command == "mcp":
            # The MCP panel: configured servers, the session state the pool
            # knows about, and the tools discovery registered for the loop.
            servers: dict[str, dict[str, object]] = {}
            if self.config is not None:
                for dotted, mcp_value in self.config.values.items():
                    if not dotted.startswith("mcp."):
                        continue
                    mcp_parts = dotted.split(".", 2)
                    if len(mcp_parts) == 3:
                        servers.setdefault(mcp_parts[1], {})[mcp_parts[2]] = mcp_value
            from kraken import mcp as mcp_mod

            live = set(mcp_mod.open_servers())
            mcp_specs = self._tool_specs
            mcp_rows: list[dict[str, object]] = []
            for name in sorted(servers):
                entry = servers[name]
                raw_env = entry.get("env")
                env_items = raw_env if isinstance(raw_env, list) else []
                tool_rows: list[dict[str, str]] = []
                for spec in mcp_specs.values():
                    if getattr(spec, "impl", "") == "mcp" and spec.mcp_server == name:
                        tool_rows.append(
                            {
                                "name": spec.name,
                                "tool": spec.mcp_tool,
                                "risk": spec.risk,
                                "description": spec.description,
                            }
                        )
                mcp_rows.append(
                    {
                        "name": name,
                        "command": str(entry.get("command") or ""),
                        "url": str(entry.get("url") or ""),
                        "env": [str(item) for item in env_items],
                        "session": "open" if name in live else "idle",
                        "tools": tool_rows,
                    }
                )
            if args.strip() == "--json":
                self.emit(
                    wire.slash_result(True, 0, stdout=json.dumps(mcp_rows, ensure_ascii=False))
                )
            elif not mcp_rows:
                self.emit(wire.slash_result(True, 0, stdout="no mcp servers configured"))
            else:
                mcp_lines: list[str] = []
                for row in mcp_rows:
                    row_tools = row.get("tools")
                    tool_rows = row_tools if isinstance(row_tools, list) else []
                    where = row.get("url") or row.get("command") or ""
                    mcp_lines.append(
                        f"{row['name']:<12} {row['session']:<5} {len(tool_rows)} tool(s)  {where}"
                    )
                    for tool in tool_rows:
                        if isinstance(tool, dict):
                            mcp_lines.append(
                                f"  {tool.get('name', '')}  {tool.get('risk', '')}  {tool.get('description', '')}"
                            )
                self.emit(wire.slash_result(True, 0, stdout="\n".join(mcp_lines)))
            return
        if command == "allow":
            # Persist one exact shell command in harness.allow so this and
            # later sessions stop asking for it. The rule never refuses
            # anything; it only removes that one question (docs/07).
            if self.config is None or self.config.path is None:
                self.emit(wire.slash_result(False, 2, stderr="allow: config not loaded"))
                return
            exact = args.strip()
            if not exact:
                self.emit(
                    wire.slash_result(False, 2, stderr="allow: usage: /allow <exact command>")
                )
                return
            from kraken.config import ConfigError as _ConfigError
            from kraken.config import set_allow

            allow_raw = self.config.get("harness.allow")
            allow_items = allow_raw if isinstance(allow_raw, list) else []
            current = [str(item) for item in allow_items]
            if exact in current:
                self.emit(wire.slash_result(True, 0, stdout="allow: already allowed"))
                return
            try:
                set_allow(self.config.path, [*current, exact])
                self.config.values["harness.allow"] = [*current, exact]
            except (_ConfigError, OSError) as error:
                self.emit(wire.slash_result(False, 1, stderr=f"allow: {error}"))
                return
            if self._loop is not None:
                setattr(self._loop.execute, "allow", (*current, exact))
            from kraken import hooks as hooks_mod

            hooks_mod.emit_event(
                getattr(self._loop, "bus", None),
                "ConfigChange",
                {"key": "harness.allow", "added": exact, "turn": None},
            )
            self.emit(
                wire.slash_result(True, 0, stdout="allow: added exact command to harness.allow")
            )
            return
        if command == "mode":
            # Switch the approval mode for the rest of this session: ask, auto,
            # wild or plan. The user asks; the model has no tool for this.
            if self.config is None or self._loop is None:
                self.emit(wire.slash_result(False, 2, stderr="mode: engine not wired"))
                return
            wanted = args.strip().lower()
            if wanted not in ("ask", "auto", "wild", "plan"):
                self.emit(
                    wire.slash_result(False, 2, stderr="mode: usage: /mode ask|auto|wild|plan")
                )
                return
            previous = self._approval_mode
            if previous == wanted:
                self.emit(wire.slash_result(True, 0, stdout=f"mode: already on {wanted}"))
                return
            setattr(self._loop.execute, "mode", approval.parse_mode(wanted))
            self._approval_mode = wanted
            if self._journal is not None:
                self._journal.append(
                    "approval.mode", {"from": previous, "to": wanted, "turn": None}
                )
            from kraken import hooks as hooks_mod

            hooks_mod.emit_event(
                getattr(self._loop, "bus", None),
                "ConfigChange",
                {"key": "harness.approval", "from": previous, "to": wanted, "turn": None},
            )
            self.emit(wire.slash_result(True, 0, stdout=f"mode: {previous} -> {wanted}"))
            return
        if command == "image":
            # Attach one image to a prompt in the wire: `/image <path> [text]`.
            # The path is read and sniffed first, so a bad file fails the slash
            # instead of starting a turn that dies before the provider answers.
            if self._loop is None or self.provider is None:
                self.emit(wire.slash_result(False, 2, stderr="image: engine not wired"))
                return
            words = args.strip().split(None, 1)
            if not words:
                self.emit(wire.slash_result(False, 2, stderr="image: usage: /image <path> [prompt]"))
                return
            path = words[0]
            text = words[1] if len(words) > 1 else "Describe this image."
            from kraken import images as images_mod

            try:
                images_mod.read_image(path)
            except images_mod.ImageError as error:
                self.emit(wire.slash_result(False, 1, stderr=f"image: {error}"))
                return
            self.emit(wire.slash_result(True, 0, stdout=f"image: {path}"))
            with self._state_lock:
                self._turn_pending += 1
            self._prompt(text, images=[path])
            return
        if command == "undo":
            # Put back the bytes the newest write/edit replaced. One /undo per
            # checkpoint; the restore itself is a journal record.
            if self._journal is None:
                self.emit(wire.slash_result(False, 2, stderr="undo: engine not wired"))
                return
            from kraken import checkpoints

            home = self.home if self.home is not None else config_home()
            checkpoint_record = checkpoints.restore_last(home, self._journal.session)
            if checkpoint_record is None:
                self.emit(wire.slash_result(False, 1, stderr="undo: no checkpoint to restore"))
                return
            self._journal.append(
                "checkpoint.restore",
                {
                    "path": str(checkpoint_record.get("path") or ""),
                    "call_id": str(checkpoint_record.get("call_id") or ""),
                    "existed": bool(checkpoint_record.get("existed")),
                },
            )
            self.emit(
                wire.slash_result(
                    True,
                    0,
                    stdout=(
                        f"undo: restored {checkpoint_record.get('path')} "
                        f"(call {checkpoint_record.get('call_id')})"
                    ),
                )
            )
            return
        if command == "init":
            # Write the workspace notes file (context.agents_file) skeleton with
            # the build/test commands the detected project files imply.
            name = "AGENTS.md"
            if self.config is not None:
                name = str(self.config.get("context.agents_file") or "AGENTS.md")
            init_target = Path.cwd() / name
            if init_target.exists():
                self.emit(
                    wire.slash_result(
                        False, 2, stderr=f"init: {name} already exists in {Path.cwd()}"
                    )
                )
                return
            init_text = _init_agents_text(Path.cwd())
            try:
                init_target.write_text(init_text, encoding="utf-8")
            except OSError as error:
                self.emit(wire.slash_result(False, 1, stderr=f"init: {error}"))
                return
            self.emit(wire.slash_result(True, 0, stdout=f"init: wrote {name}\n{init_text}"))
            return
        if command == "model":
            # Switch the model on the active provider for the rest of this
            # session (the provider's base_url, key and kind stay put). The
            # chain has to build with the new name before the switch is kept.
            if self.config is None or self._loop is None:
                self.emit(wire.slash_result(False, 2, stderr="model: engine not wired"))
                return
            positionals, flags = _flags(args, ())
            wanted = positionals[0] if positionals else ""
            if not wanted:
                if "json" in flags:
                    # The picker asks for the list: what the config already
                    # names (current model, a preset roster, fallback models).
                    # No network call -- an offline engine still answers.
                    self.emit(
                        wire.slash_result(True, 0, stdout=json.dumps(self._model_choices()))
                    )
                    return
                self.emit(wire.slash_result(False, 2, stderr="model: usage: /model <name>"))
                return
            previous = str(self.config.get("provider.model") or "")
            if previous == wanted:
                self.emit(wire.slash_result(True, 0, stdout=f"model: already on {wanted}"))
                return
            from kraken.provider import build_chain
            from kraken import hooks as hooks_mod

            hooks_mod.emit_event(
                getattr(self._loop, "bus", None),
                "PreModelSwitch",
                {"from": previous, "to": wanted, "turn": None},
            )
            home = self.home if self.home is not None else config_home()
            env = {**os.environ, "KRAKEN_MODEL": wanted}
            try:
                chain = build_chain(self.config, env, home=home)
            except ProviderError as error:
                self.emit(wire.slash_result(False, 1, stderr=f"model: {error}"))
                return
            self.provider = chain[0]
            self._loop.provider = chain[0]
            self._loop.fallbacks = chain[1:]
            self.model = chain[0].model
            if self._journal is not None:
                self._journal.append(
                    "provider.model", {"from": previous, "to": wanted, "turn": None}
                )
            hooks_mod.emit_event(
                getattr(self._loop, "bus", None),
                "PostModelSwitch",
                {"from": previous, "to": chain[0].model, "turn": None},
            )
            hooks_mod.emit_event(
                getattr(self._loop, "bus", None),
                "ConfigChange",
                {"key": "provider.model", "from": previous, "to": wanted, "turn": None},
            )
            self.emit(wire.slash_result(True, 0, stdout=f"model: {previous} -> {wanted}"))
            return
        if command == "untaint":
            # Only the user clears taint. The model has no tool for this, and
            # the record says who did it: `taint.clear` with no tool or call.
            if self._taint_state is None:
                self.emit(
                    wire.slash_result(False, 2, stderr="untaint: no taint state in this session")
                )
                return
            self._taint_state.clear()
            if self._journal is not None:
                self._journal.append("taint.clear", {})
            self.emit(wire.taint(False))
            self.emit(wire.slash_result(True, 0, stdout="taint: off"))
            return
        if command == "sessions":
            # Listing is the command a person runs when a session is corrupt,
            # so one broken chain must not take the panel down: rows() reports
            # the broken record per row and the list still opens.
            positionals, flags = _flags(args, ("scope", "sort"))
            try:
                session_rows = self.store.rows(include_deleted="all" in flags)
            except OSError as error:
                self.emit(wire.slash_result(False, 1, stderr=f"sessions: {error}"))
                return
            scope = flags.get("scope", "")
            here = str(Path.cwd())
            if scope == "current":
                session_rows = [row for row in session_rows if row.get("cwd") == here]
            elif scope == "repo":
                session_rows = [
                    row
                    for row in session_rows
                    if str(row.get("cwd", "")) == here
                    or str(row.get("cwd", "")).startswith(here + os.sep)
                ]
            elif scope not in ("", "all"):
                self.emit(
                    wire.slash_result(False, 2, stderr=f"sessions: unknown scope {scope!r}")
                )
                return
            sort = flags.get("sort", "recent")
            if sort == "recent":

                def session_key(row: dict[str, object]) -> tuple[int, str]:
                    created = row.get("created")
                    stamp = int(created) if isinstance(created, (int, float, str)) else 0
                    return (stamp, str(row.get("id")))

                session_rows.sort(key=session_key, reverse=True)
            elif sort == "name":
                session_rows.sort(key=lambda row: str(row.get("label") or row.get("id")))
            elif sort not in ("", "recent"):
                self.emit(
                    wire.slash_result(False, 2, stderr=f"sessions: unknown sort {sort!r}")
                )
                return
            ids = [str(row["id"]) for row in session_rows]
            if "json" in flags:
                stdout = json.dumps(ids)
            else:
                stdout = "\n".join(ids) if ids else "no sessions"
            self.emit(wire.slash_result(True, 0, stdout=stdout))
            return

        if command == "knowledge":
            if self.home is None:
                self.emit(wire.slash_result(False, 2, stderr="knowledge: no home configured"))
                return
            positionals, flags = _flags(args, ("retract", "reason"))
            store = KnowledgeStore(self.home / "knowledge.json", SystemClock())
            retract_id = flags.get("retract")
            if retract_id is not None:
                try:
                    claim = store.retract(retract_id, flags.get("reason", ""))
                except KeyError as error:
                    self.emit(wire.slash_result(False, 1, stderr=f"knowledge: {error}"))
                    return
                self.emit(
                    wire.slash_result(True, 0, stdout=f"retracted {claim.id}: {claim.text}")
                )
                return
            claims = store.all_claims() if "all" in flags else store.query()
            if "json" in flags:
                stdout = json.dumps([claim.to_dict() for claim in claims])
            elif claims:
                stdout = "\n".join(f"{claim.id} [{claim.state}] {claim.text}" for claim in claims)
            else:
                stdout = "no claims"
            self.emit(wire.slash_result(True, 0, stdout=stdout))
            return

        if command == "identity":
            positionals, flags = _flags(args)
            identity = self._identity()
            if "json" in flags:
                if not identity.present:
                    identity_payload: object = {"present": False, "path": str(identity.path)}
                else:
                    identity_payload = identity.text.splitlines()
                stdout = json.dumps(identity_payload)
            elif not identity.present:
                stdout = f"identity: none ({identity.path})"
            else:
                stdout = identity.text
            self.emit(wire.slash_result(True, 0, stdout=stdout))
            return

        if command == "replay":
            positionals, flags = _flags(args)
            target = positionals[0] if positionals else self.session
            try:
                journal = (
                    self._journal
                    if target == self.session and self._journal is not None
                    else self.store.journal_for(target)
                )
                records = journal.read_all()
            except (JournalError, ValueError) as error:
                self.emit(wire.slash_result(False, 1, stderr=f"replay: {error}"))
                return
            if "json" in flags:
                # Raw NDJSON, the journal's own lines byte for byte, so `| jq`
                # works without an adapter.
                stdout = journal.path.read_text(encoding="utf-8").strip()
                self.emit(wire.slash_result(True, 0, stdout=stdout))
                return
            summary = summarize(records)
            text = "\n".join(
                f"{key}: {summary[key]}" for key in ("records", "turns", "tool_calls", "failures")
            )
            self.emit(wire.slash_result(True, 0, stdout=text))
            return

        if command == "recall":
            from kraken.recall import search

            positionals, flags = _flags(args)
            query = " ".join(positionals)
            if query == "":
                self.emit(wire.slash_result(False, 2, stderr="recall: give a query"))
                return
            home = self.home if self.home is not None else Path(".")
            hits = search(home, query, clock=SystemClock(), rank="rank" in flags)
            stdout = "\n".join(hit.line() for hit in hits) if hits else "no matches in past sessions"
            self.emit(wire.slash_result(True, 0, stdout=stdout))
            return
        if command == "find":
            from kraken.recall import search

            positionals, flags = _flags(args)
            query = " ".join(positionals)
            if query == "":
                self.emit(wire.slash_result(False, 2, stderr="find: give a query"))
                return
            home = self.home if self.home is not None else Path(".")
            hits = search(home, query, clock=SystemClock(), session=self.session, rank="rank" in flags)
            stdout = "\n".join(hit.line() for hit in hits) if hits else "no matches in this session"
            self.emit(wire.slash_result(True, 0, stdout=stdout))
            return
        if command == "delete":
            positionals, _ = _flags(args)
            target = positionals[0] if positionals else ""
            if target == "":
                self.emit(wire.slash_result(False, 2, stderr="delete: name a session"))
                return
            if target == self.session:
                self.emit(
                    wire.slash_result(
                        False, 2, stderr="delete: that is this session; close it instead"
                    )
                )
                return
            try:
                self.store.delete(target)
            except (KeyError, ValueError, JournalError) as error:
                self.emit(wire.slash_result(False, 1, stderr=f"delete: {error}"))
                return
            self.emit(wire.slash_result(True, 0, stdout=f"deleted {target}"))
            return
        if command == "anchor":
            positionals, _ = _flags(args)
            target = positionals[0] if positionals else self.session
            from kraken.anchor import AnchorError, read_anchor

            home = self.home if self.home is not None else Path(".")
            try:
                anchor = read_anchor(home, target)
            except AnchorError as error:
                self.emit(wire.slash_result(False, 1, stderr=f"anchor: {error}"))
                return
            if anchor is None:
                self.emit(
                    wire.slash_result(
                        True,
                        0,
                        stdout=f"anchor: none for {target} (sign it: kraken anchor {target})",
                    )
                )
                return
            self.emit(
                wire.slash_result(
                    True,
                    0,
                    stdout=(
                        f"anchor: {target} count={anchor.count} head={anchor.head[:12]} "
                        f"(verify on the machine: kraken anchor {target} --verify)"
                    ),
                )
            )
            return
        if command == "rewind":
            # Rewind by forking: the fork keeps the records of the first N
            # finished turns and nothing after them. The old session's chain
            # stays intact as evidence; this server adopts the fork, so the
            # next prompt continues from the kept prefix.
            if self.config is None or self._loop is None or self._journal is None:
                self.emit(wire.slash_result(False, 2, stderr="rewind: engine not wired"))
                return
            positionals, flags = _flags(args, ("turns",))
            try:
                records = self._journal.read_all()
            except JournalError as error:
                self.emit(wire.slash_result(False, 1, stderr=f"rewind: {error}"))
                return
            finished = sum(1 for record in records if record.kind == "turn.end")
            raw = flags.get("turns") or (positionals[0] if positionals else "")
            if raw == "":
                keep = max(0, finished - 1)
            else:
                try:
                    keep = int(raw)
                except ValueError:
                    self.emit(
                        wire.slash_result(False, 2, stderr=f"rewind: not a turn count: {raw!r}")
                    )
                    return
            if keep < 0:
                self.emit(wire.slash_result(False, 2, stderr="rewind: turns must be 0 or more"))
                return
            if keep >= finished:
                self.emit(
                    wire.slash_result(
                        False, 1, stderr=f"rewind: session has only {finished} finished turn(s)"
                    )
                )
                return
            source = self.session
            try:
                forked = self.store.fork(source, turns=keep)
            except (OSError, ValueError) as error:
                self.emit(wire.slash_result(False, 1, stderr=f"rewind: {error}"))
                return
            self._adopt_session(forked)
            # The fork keeps only a prefix of the turns: the client resets its
            # transcript so rows from the dropped turns do not linger.
            self.emit(wire.session_switched(self.session, self.model, cleared=True))
            self.emit(
                wire.slash_result(
                    True, 0, stdout=f"rewind: {source} -> {self.session} (kept {keep} turn(s))"
                )
            )
            return
        if command in ("clear", "new"):
            # A fresh session in place: create one, adopt it (journal, loop,
            # history) and tell the client to reset its transcript.
            if self.store is None or self.config is None:
                self.emit(wire.slash_result(False, 2, stderr=f"{command}: engine not wired"))
                return
            previous = self.session
            fresh = self.store.create(cwd=os.getcwd())
            self._adopt_session(fresh)
            self.emit(wire.session_switched(self.session, self.model, cleared=True))
            self.emit(
                wire.slash_result(
                    True, 0, stdout=f"new session: {self.session} (was {previous})"
                )
            )
            return
        if command == "resume":
            # Switch to an existing session in place (its journal, loop and
            # history follow), so the panel's session id is one command away.
            if self.store is None or self.config is None:
                self.emit(wire.slash_result(False, 2, stderr="resume: engine not wired"))
                return
            positionals_resume, _ = _flags(args, ())
            wanted = positionals_resume[0] if positionals_resume else ""
            if not wanted:
                self.emit(wire.slash_result(False, 2, stderr="resume: usage: /resume <session>"))
                return
            try:
                target_session = self.store.get(wanted)
            except (KeyError, ValueError, OSError) as error:
                self.emit(wire.slash_result(False, 1, stderr=f"resume: {error}"))
                return
            previous = self.session
            self._adopt_session(target_session)
            self.emit(wire.session_switched(self.session, self.model, cleared=True))
            self.emit(wire.slash_result(True, 0, stdout=f"resume: {previous} -> {self.session}"))
            return
        if command in ("skills", "plugins"):
            # Installed skills / plugins live in the home; listing them is what
            # the hubs ask for. Install and remove stay on the CLI.
            if self.home is None:
                self.emit(wire.slash_result(False, 2, stderr=f"{command}: no home configured"))
                return
            from kraken.plugins import PluginError, load_plugins
            from kraken.skills import SkillError, SkillStore

            hub_rows: list[str] = []
            try:
                if command == "skills":
                    hub_rows = [
                        f"{skill.name}  {skill.description}"
                        for skill in SkillStore(self.home / "skills").list_skills()
                    ]
                else:
                    hub_rows = [
                        f"{plugin.name}  {plugin.description}"
                        for plugin in load_plugins(self.home)
                    ]
            except (SkillError, PluginError, OSError, ValueError) as error:
                self.emit(wire.slash_result(False, 1, stderr=f"{command}: {error}"))
                return
            _, flags_hub = _flags(args, ())
            if "json" in flags_hub:
                self.emit(wire.slash_result(True, 0, stdout=json.dumps(hub_rows)))
            else:
                empty_hub = f"no {command} installed"
                self.emit(
                    wire.slash_result(
                        True, 0, stdout="\n".join(hub_rows) if hub_rows else empty_hub
                    )
                )
            return
        if command == "tools":
            # The tool names the harness exposes this session (discovered MCP
            # tools included when the catalog is known).
            names = sorted(self._tool_specs) if self._tool_specs else sorted(CATALOG_BY_NAME)
            _, flags_tools = _flags(args, ())
            if "json" in flags_tools:
                self.emit(wire.slash_result(True, 0, stdout=json.dumps(names)))
            else:
                self.emit(
                    wire.slash_result(
                        True, 0, stdout="\n".join(names) if names else "no tools in the catalog"
                    )
                )
            return
        if command == "agents":
            # Delegated child turns live in this session's own journal: a
            # turn.start carrying `parent_turn` is a child of that turn. The
            # panel lists them with the outcome from the matching turn.end.
            records = self._journal.read_all() if self._journal is not None else []
            child_entries: list[dict[str, str]] = []
            child_by_turn: dict[str, dict[str, str]] = {}
            for record in records:
                value = record.payload.get("turn")
                if not isinstance(value, str):
                    continue
                if record.kind == "turn.start":
                    parent = record.payload.get("parent_turn")
                    if not isinstance(parent, str):
                        continue
                    prompt_raw = record.payload.get("prompt")
                    prompt = (
                        prompt_raw.replace("\n", " ") if isinstance(prompt_raw, str) else ""
                    )
                    child: dict[str, str] = {
                        "turn": value,
                        "parent": parent,
                        "status": "open",
                        "prompt": prompt[:80],
                    }
                    child_by_turn[value] = child
                    child_entries.append(child)
                elif record.kind == "turn.end" and value in child_by_turn:
                    reason = record.payload.get("reason")
                    child_by_turn[value]["status"] = reason if isinstance(reason, str) else "stop"
            agent_rows = [
                f"{child['turn']} parent={child['parent']} {child['status']} {child['prompt']}".strip()
                for child in child_entries
            ]
            _, flags_agents = _flags(args, ())
            if "json" in flags_agents:
                self.emit(wire.slash_result(True, 0, stdout=json.dumps(agent_rows)))
            else:
                self.emit(
                    wire.slash_result(
                        True,
                        0,
                        stdout="\n".join(agent_rows)
                        if agent_rows
                        else "no delegated turns in this session",
                    )
                )
            return
        if command == "commands":
            names = self._workspace_command_names()
            self.emit(
                wire.slash_result(
                    True,
                    0,
                    stdout="\n".join(f"/{name}" for name in names)
                    if names
                    else "no custom commands in .kraken/commands/",
                )
            )
            return
        template = self._workspace_command(command)
        if template is not None:
            # A custom command is a prompt template: what followed the slash
            # fills $ARGUMENTS and the text becomes a normal user turn, so the
            # model reads it as the user's words and every harness rule applies.
            expanded = template.replace("$ARGUMENTS", args.strip()).replace("$ARGS", args.strip())
            self.emit(wire.slash_result(True, 0, stdout=f"command: {command}"))
            with self._state_lock:
                self._turn_pending += 1
            self._prompt(expanded)
            return
        self.emit(
            wire.slash_result(False, 2, stdout="", stderr=f"unknown slash command {command!r}")
        )

    def _model_choices(self) -> list[str]:
        """Models the picker offers: the current one first, then a preset
        roster when the active or a fallback provider names one, then the
        model every configured provider table holds. Config only -- no
        network call, so an offline engine still answers."""
        from kraken.provider_presets import PRESETS

        choices: list[str] = []

        def add(name: object) -> None:
            if isinstance(name, str) and name and name not in choices:
                choices.append(name)

        add(self.model)
        config = self.config
        if config is None:
            return choices
        names: list[str] = []
        active = config.get("provider.name")
        if isinstance(active, str) and active:
            names.append(active)
        fallbacks = config.get("provider.fallbacks")
        if isinstance(fallbacks, list):
            names.extend(item for item in fallbacks if isinstance(item, str))
        preset_names: list[object] = [config.get(f"providers.{name}.preset") for name in names]
        preset_names.append(config.get("provider.preset"))
        for preset_name in preset_names:
            if not isinstance(preset_name, str) or not preset_name:
                continue
            preset = PRESETS.get(preset_name)
            if preset is None:
                continue
            roster = preset.get("models")
            if isinstance(roster, list):
                for model in roster:
                    add(model)
        for name in names:
            add(config.get(f"providers.{name}.model"))
        return choices

    def _workspace_command_names(self) -> list[str]:
        directory = Path.cwd() / ".kraken" / "commands"
        if not directory.is_dir():
            return []
        return sorted(
            path.stem
            for path in directory.glob("*.md")
            if path.is_file() and _COMMAND_NAME.match(path.stem)
        )

    def _workspace_command(self, name: str) -> str | None:
        """`.kraken/commands/<name>.md` in the workspace as a prompt template."""
        if not _COMMAND_NAME.match(name):
            return None
        path = Path.cwd() / ".kraken" / "commands" / f"{name}.md"
        if not path.is_file():
            return None
        try:
            text = path.read_text(encoding="utf-8", errors="replace").strip()
        except OSError:
            return None
        return text[:20000] if text else None

    def _identity(self):
        try:
            config = self.config or load_config(
                (self.home / "config.toml") if self.home is not None else None
            )
            return identity_for(config)
        except ConfigError:
            home = self.home if self.home is not None else Path(".")
            return load_identity(home / "IDENTITY.md")

    def serve(self, lines: Iterable[str]) -> int:
        self._serving = True
        self._prepare()
        self.emit(
            wire.ready(
                self.version,
                self.model,
                self.session,
                approval=self._approval_mode,
                isolation=self._isolation,
                cwd=os.getcwd(),
                thinking=self._thinking,
                cost_input_per_m=self._cost_rate("cost.input_per_m"),
                cost_output_per_m=self._cost_rate("cost.output_per_m"),
            )
        )
        if self._config_error:
            # Announced once, non-fatally: the session can still be inspected.
            self.emit(wire.error("config", self._config_error, fatal=False))

        # Read ahead on a thread. Without it a cancel sits behind the turn it
        # is meant to stop, and the client sees a request ignored until the
        # answer it no longer wants has finished.
        reader = threading.Thread(target=self._pump, args=(lines,), daemon=True)
        reader.start()
        while not self.stopped:
            item = self._inbox.get()
            if item is _EOF:
                break
            if not isinstance(item, wire.Request):
                continue
            try:
                self.handle(item)
            except KeyboardInterrupt:
                # An interrupt between turns ends nothing: report it and keep
                # serving, the same rule the turn-level handler applies.
                self.emit(wire.error("engine", "interrupted", fatal=False))
            except Exception as error:  # noqa: BLE001 - a bare traceback over the pipe is no event
                # One bad request must still produce a wire event: a traceback
                # on stderr is invisible to a client reading stdout, and it
                # leaves the turn looking alive after the engine is gone.
                self.emit(
                    wire.error(
                        "engine",
                        str(error),
                        type(error).__name__,
                        fatal=True,
                    )
                )
                self.stopped = True

        self._serving = False
        # A live stdin may still be blocked in read(); the thread is a daemon,
        # so the short join only lets an already-finished reader settle.
        reader.join(timeout=0.1)
        from kraken import hooks as hooks_mod

        hooks_mod.emit_event(
            getattr(self._loop, "bus", None) if self._loop is not None else None,
            "SessionEnd",
            {"session": self.session},
        )
        return 0


def build_for_session(session: str, home: Path, out: IO[str], version: str) -> StdioServer:
    from kraken.session import SESSION_ID

    if not SESSION_ID.match(session):
        raise ValueError(f"invalid session id {session!r}")
    store = SessionStore(home / "sessions", SystemClock())
    return StdioServer(
        session=session, store=store, out=out, version=version, home=home
    )


def main(argv: list[str] | None = None) -> int:
    from kraken.config import config_home

    args = list(sys.argv[1:] if argv is None else argv)
    session = "stdio"
    home = config_home()
    for index, value in enumerate(args):
        if value == "--session" and index + 1 < len(args):
            session = args[index + 1]
        if value == "--home" and index + 1 < len(args):
            home = Path(args[index + 1])

    from kraken import __version__

    server = build_for_session(session, home, sys.stdout, __version__)
    return server.serve(sys.stdin)


# Project files that imply a build or test command, in the order a person
# would look for them. The skeleton only lists what exists; it never guesses
# a command for a file that is not there.
_INIT_HINTS: tuple[tuple[str, str, str], ...] = (
    ("pyproject.toml", "python", "`pytest -q` and `ruff check .`"),
    ("requirements.txt", "python", "`pytest -q`"),
    ("package.json", "node", "`npm test` (and `npm run build` when present)"),
    ("Cargo.toml", "rust", "`cargo test` and `cargo clippy`"),
    ("go.mod", "go", "`go test ./...` and `go vet ./...`"),
    ("Makefile", "make", "`make`"),
)


def _init_agents_text(root: Path) -> str:
    """The AGENTS.md skeleton `/init` writes: detected commands plus prompts."""
    found = [
        f"- {language}: {command}  ({marker})"
        for marker, language, command in _INIT_HINTS
        if (root / marker).exists()
    ]
    if not found:
        found = ["- no build files detected; write the commands a person runs here"]
    lines = [
        "# AGENTS.md",
        "",
        "Project notes Kraken reads at the start of every turn (context.agents_file).",
        "",
        "## Build and test",
        "",
        *found,
        "",
        "## Conventions",
        "",
        "- style, naming, files that must not be touched without asking",
        "",
        "## Done means",
        "",
        "- the build and test commands above pass on the change",
        "",
    ]
    return "\n".join(lines)
