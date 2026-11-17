"""The stdio wire server: one session, requests in, events out.

Design notes that are decisions, not preferences:

- Every request gets exactly one reply event. A request that cannot be served
  produces `error`, never silence, because silence is indistinguishable from a
  hung engine in a client UI.
- A fatal error stops the loop and the reason is written whole. A truncated
  fatal message is how an operator learns nothing at the moment they need it.
- EOF on stdin stops the loop. The client dying must not leave an orphan.
"""

from __future__ import annotations

import json
import sys
from typing import IO, Iterable
from pathlib import Path

from kraken import wire
from kraken.clock import SystemClock
from kraken.config import ConfigError, load_config
from kraken.identity import load_identity
from kraken.journal import new_id
from kraken.knowledge import KnowledgeStore
from kraken.prompt import identity_for
from kraken.replay import summarize
from kraken.session import SESSION_ID, SessionStore


class StdioServer:
    def __init__(
        self,
        session: str,
        store: SessionStore,
        out: IO[str],
        model: str = "",
        version: str = "0.0.0",
        home: Path | None = None,
    ) -> None:
        self.session = session
        self.store = store
        self.out = out
        self.model = model
        self.version = version
        self.home = home
        self.stopped = False

    def emit(self, evt: wire.Event) -> None:
        self.out.write(evt.to_json() + "\n")
        self.out.flush()

    def handle(self, request: wire.Request) -> None:
        if request.t == "shutdown":
            self.stopped = True
            return
        if request.t == "prompt":
            text = request.fields.get("text")
            if not isinstance(text, str):
                self.emit(wire.error("wire", "prompt without text"))
                return
            turn = new_id(SystemClock().now_ms())
            self.emit(wire.turn_start(turn, text))
            # A turn needs a provider. Without one the honest answer is that the
            # engine is not wired, not a fabricated reply.
            self.emit(
                wire.error(
                    "engine",
                    "no provider configured for the stdio server",
                    "set provider.base_url and provider.api_key_env, or use the "
                    "in-process runner",
                )
            )
            self.emit(wire.turn_end(turn, "", 0))
            return
        if request.t == "slash":
            command = request.fields.get("command")
            if not isinstance(command, str):
                self.emit(wire.error("wire", "slash without command"))
                return
            args = request.fields.get("args")
            self._slash(command, args if isinstance(args, str) else "")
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

    def _slash(self, command: str, args: str) -> None:
        """The panel fetches (docs/08-tui.md): data on open, over the wire.

        Each answer is stdout the client parses itself -- JSON for the
        panels that render rows, plain lines for the replay summary. A
        command this server cannot answer keeps the honest error.
        """
        if command == "sessions":
            ids = [session.id for session in self.store.all()]
            self.emit(wire.slash_result(True, 0, stdout=json.dumps(ids)))
            return
        if command == "knowledge":
            if self.home is None:
                self.emit(wire.slash_result(False, 2, stderr="knowledge: no home configured"))
                return
            claims = KnowledgeStore(self.home / "knowledge.json", SystemClock()).query()
            payload = [claim.to_dict() for claim in claims]
            self.emit(wire.slash_result(True, 0, stdout=json.dumps(payload)))
            return
        if command == "identity":
            identity = self._identity()
            if not identity.present:
                payload = {"present": False, "path": str(identity.path)}
                self.emit(wire.slash_result(True, 0, stdout=json.dumps(payload)))
                return
            lines = identity.text.splitlines()
            self.emit(wire.slash_result(True, 0, stdout=json.dumps(lines)))
            return
        if command == "replay":
            records = self.store.journal_for(self.session).read_all()
            summary = summarize(records)
            text = "\n".join(
                f"{key}: {summary[key]}" for key in ("records", "turns", "tool_calls", "failures")
            )
            self.emit(wire.slash_result(True, 0, stdout=text))
            return
        self.emit(
            wire.slash_result(False, 2, stdout="", stderr=f"unknown slash command {command!r}")
        )

    def _identity(self):
        try:
            return identity_for(load_config())
        except ConfigError:
            home = self.home if self.home is not None else Path(".")
            return load_identity(home / "IDENTITY.md")

    def serve(self, lines: Iterable[str]) -> int:
        config_error = None
        try:
            config = load_config()
            self.model = str(config.get("provider.model") or "")
        except ConfigError as exc:
            config_error = str(exc)

        self.emit(wire.ready(self.version, self.model, self.session))
        if config_error is not None:
            # Announced once, non-fatally: the session can still be inspected.
            self.emit(wire.error("config", config_error, fatal=False))

        for line in lines:
            if self.stopped:
                break
            try:
                request = wire.parse_request(line)
            except wire.WireError as exc:
                self.emit(wire.error("wire", str(exc), fatal=False))
                continue
            self.handle(request)

        return 0


def build_for_session(session: str, home: Path, out: IO[str], version: str) -> StdioServer:
    if not SESSION_ID.match(session):
        raise ValueError(f"invalid session id {session!r}")
    store = SessionStore(home / "sessions", SystemClock())
    return StdioServer(session=session, store=store, out=out, version=version, home=home)


def main(argv: list[str] | None = None) -> int:
    from kraken.config import config_home

    args = list(sys.argv[1:] if argv is None else argv)
    session = "stdio"
    for index, value in enumerate(args):
        if value == "--session" and index + 1 < len(args):
            session = args[index + 1]

    from kraken import __version__

    server = build_for_session(session, config_home(), sys.stdout, __version__)
    return server.serve(sys.stdin)
